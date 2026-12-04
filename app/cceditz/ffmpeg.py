"""All access to media files goes through the system ffmpeg / ffprobe programs.

ffmpeg decodes the pictures and the sound; this module starts it, reads what it prints and hands
the raw frames to the rest of the app.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

from .model import Asset, new_id
from .paths import FFMPEG_HINT

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
# Do not open a console window for every ffmpeg process.
_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class FFmpegMissing(RuntimeError):
    pass


def find_tool(name: str) -> str:
    """Path of ffmpeg / ffprobe: the CCEDITZ_FFMPEG folder if set, then an `ffmpeg` folder next to the program (the packaged
    app brings its own), otherwise the PATH."""
    folder = os.environ.get("CCEDITZ_FFMPEG")
    candidates = [str(Path(folder) / name)] if folder else []
    if getattr(sys, "frozen", False):
        beside = Path(sys.executable).resolve().parent
        candidates += [str(beside / "ffmpeg" / name), str(beside / name)]
        bundle = getattr(sys, "_MEIPASS", None)  # the macOS app keeps it inside the bundle
        if bundle:
            candidates.append(str(Path(bundle) / "ffmpeg" / name))
    # apps started from the macOS Finder do not see the shell's PATH, so look where Homebrew puts it as well
    extra = [f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"] if sys.platform == "darwin" else []
    for candidate in [*candidates, name, *extra]:
        found = shutil.which(candidate)
        if found:
            return found
    raise FFmpegMissing(f"{name} was not found. Install ffmpeg (for example: {FFMPEG_HINT}) and restart.")


def ffmpeg_available() -> bool:
    try:
        find_tool("ffmpeg")
        find_tool("ffprobe")
        return True
    except FFmpegMissing:
        return False


def even(n: float) -> int:
    return max(2, int(round(n / 2)) * 2)


def fit_size(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    """The size of a picture scaled to fit inside max_w x max_h (even numbers, as video codecs like them)."""
    scale = min(max_w / src_w, max_h / src_h)
    return even(src_w * scale), even(src_h * scale)


def layer_size(asset, clip, max_w: int, max_h: int) -> tuple[int, int]:
    """The size a clip's picture is decoded at: fitting inside the composition, or covering it for "fill"."""
    w, h = asset.width or 16, asset.height or 9
    if getattr(clip, "fit", "fit") == "fill":
        scale = max(max_w / w, max_h / h)
        return even(w * scale), even(h * scale)
    return fit_size(w, h, max_w, max_h)


# --- Looking at a file ---------------------------------------------------------------------------------


def probe(path: str) -> Asset:
    """Reads the kind, length and size of a media file with ffprobe."""
    result = subprocess.run(
        [find_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, creationflags=_FLAGS, timeout=60,
    )
    if result.returncode != 0:
        raise ValueError(f"{Path(path).name} is not a media file ffmpeg can read.")
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    name = Path(path).name

    duration = None
    for source in (info.get("format", {}), video or {}):
        try:
            duration = float(source["duration"])
            break
        except (KeyError, ValueError, TypeError):
            continue

    if video is None:
        if not has_audio:
            raise ValueError(f"{name} has no picture or sound.")
        return Asset(new_id(), "audio", name, path, duration, 0, 0, True)

    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    rotation = 0
    for side in video.get("side_data_list", []):
        rotation = int(side.get("rotation", rotation))
    if abs(rotation) % 180 == 90:
        width, height = height, width  # phone videos: the picture is stored sideways

    if Path(path).suffix.lower() in IMAGE_EXTENSIONS:
        return Asset(new_id(), "image", name, path, None, width, height, False)
    return Asset(new_id(), "video", name, path, duration, width, height, has_audio, fps=_frame_rate(video))


def _frame_rate(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            num, den = str(stream.get(key, "0/1")).split("/")
            rate = float(num) / float(den)
        except (ValueError, ZeroDivisionError):
            continue
        if 1 <= rate <= 240:
            return round(rate, 3)
    return 0.0


def _kill(process: subprocess.Popen, stopped: threading.Event) -> None:
    """Ends a running ffmpeg process and cleans up after it."""
    stopped.set()
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.stdout.close()
    except OSError:
        pass
    try:
        process.wait(timeout=2)
    except (subprocess.TimeoutExpired, OSError):
        pass


# --- Pictures ----------------------------------------------------------------------------------------------

PIXEL_FORMAT = "bgr0"  # 4 bytes per pixel; matches QImage.Format_RGB32 on little-endian machines


def grab_frame(path: str, time_sec: float, width: int, height: int) -> bytes | None:
    """One picture from a video file, scaled to width x height. Used for scrubbing and thumbnails."""
    result = subprocess.run(
        [find_tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, time_sec):.6f}", "-i", path, "-an", "-frames:v", "1",
         "-vf", f"scale={width}:{height}", "-pix_fmt", PIXEL_FORMAT, "-f", "rawvideo", "-"],
        capture_output=True, creationflags=_FLAGS, timeout=60,
    )
    expected = width * height * 4
    return result.stdout if len(result.stdout) == expected else None


def grab_png(path: str, time_sec: float, out_path: str) -> None:
    """The picture of a video at `time_sec`, at its full size, saved as a PNG file."""
    subprocess.run(
        [find_tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{max(0.0, time_sec):.6f}", "-i", path, "-an", "-frames:v", "1", out_path],
        capture_output=True, creationflags=_FLAGS, timeout=120,
    )


def decode_audio(path: str, start: float, length: float | None = None) -> np.ndarray:
    """A piece of a file's sound as an (n, 2) int16 array at 44.1 kHz (everything at once, not streamed)."""
    command = [find_tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-i", path]
    if length is not None:
        command += ["-t", f"{max(0.0, length):.6f}"]
    command += ["-vn", "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"]
    data = subprocess.run(command, capture_output=True, creationflags=_FLAGS).stdout
    return np.frombuffer(data[: len(data) // FRAME_BYTES * FRAME_BYTES], dtype=np.int16).reshape(-1, CHANNELS)


def decode_mono(path: str, rate: int, start: float = 0.0, length: float | None = None) -> np.ndarray:
    """A piece of a file's sound as mono float32 samples at `rate` (for analysis: beats, speech)."""
    command = [find_tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-i", path]
    if length is not None:
        command += ["-t", f"{max(0.0, length):.6f}"]
    command += ["-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    data = subprocess.run(command, capture_output=True, creationflags=_FLAGS).stdout
    return np.frombuffer(data[: len(data) // 4 * 4], dtype=np.float32).copy()


class FrameReader:
    """Decodes a video in sequence with one ffmpeg process and keeps a few frames ready.

    Frame k is the picture at `start + k / fps` in the file. ffmpeg does the scaling and the frame rate
    conversion, so the frames can be drawn as they are.
    """

    def __init__(self, path: str, start: float, fps: int, width: int, height: int, ahead: int = 6) -> None:
        self.width, self.height = width, height
        self._size = width * height * 4
        self._queue: queue.Queue[bytes | None] = queue.Queue(maxsize=ahead)
        self._stopped = threading.Event()
        self._process = subprocess.Popen(
            [find_tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-i", path, "-an",
             "-vf", f"fps={fps:g},scale={width}:{height}", "-pix_fmt", PIXEL_FORMAT, "-f", "rawvideo", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=_FLAGS,
        )
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        stream = self._process.stdout
        try:
            while not self._stopped.is_set():
                data = stream.read(self._size)
                if len(data) < self._size:
                    break  # end of the file
                while not self._stopped.is_set():
                    try:
                        self._queue.put(data, timeout=0.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError):
            pass
        finally:
            try:
                self._queue.put_nowait(None)  # end marker
            except queue.Full:
                pass

    def next_frame(self, block: bool = False) -> tuple[bytes | None, bool]:
        """(frame, finished). `frame` is None if none is ready yet."""
        try:
            item = self._queue.get(block=block, timeout=1.0 if block else None)
        except queue.Empty:
            return None, False
        return (None, True) if item is None else (item, False)

    def stop(self) -> None:
        _kill(self._process, self._stopped)


# --- Sound ----------------------------------------------------------------------------------------------------

SAMPLE_RATE = 44100
CHANNELS = 2
BYTES_PER_SAMPLE = 2
FRAME_BYTES = CHANNELS * BYTES_PER_SAMPLE


class AudioReader:
    """Decodes the sound of a file to 16 bit stereo at 44.1 kHz with one ffmpeg process."""

    def __init__(self, path: str, start: float) -> None:
        self.start = max(0.0, start)  # the second of the file that sample 0 belongs to
        self._position = 0  # the sample that `read` returns next
        self._chunks: queue.Queue[bytes | None] = queue.Queue(maxsize=64)
        self._pending = b""
        self._stopped = threading.Event()
        self.finished = False
        self._process = subprocess.Popen(
            [find_tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-i", path, "-vn",
             "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=_FLAGS,
        )
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        stream = self._process.stdout
        try:
            while not self._stopped.is_set():
                data = stream.read(16384)
                if not data:
                    break
                while not self._stopped.is_set():
                    try:
                        self._chunks.put(data, timeout=0.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError):
            pass
        finally:
            try:
                self._chunks.put_nowait(None)
            except queue.Full:
                pass

    def read(self, frames: int) -> bytes:
        """Up to `frames` sample frames, without waiting. Shorter (or empty) if the decoder is behind."""
        wanted = frames * FRAME_BYTES
        while len(self._pending) < wanted:
            try:
                chunk = self._chunks.get_nowait()
            except queue.Empty:
                break
            if chunk is None:
                self.finished = True
                break
            self._pending += chunk
        data, self._pending = self._pending[:wanted], self._pending[wanted:]
        self._position += len(data) // FRAME_BYTES
        return data

    def read_at(self, index: int, frames: int) -> bytes:
        """Up to `frames` sample frames from sample `index` on, without waiting. Sound the decoder delivers too late for
        its moment is dropped, never played late: otherwise everything after it would stay late, and off the beat."""
        behind = index - self._position
        if behind > 0 and len(self.read(behind)) < behind * FRAME_BYTES:
            return b""  # still not there; the next call catches up
        return self.read(frames)

    def ready(self) -> bool:
        """True once there is sound to read (or the decoder has finished)."""
        return bool(self._pending) or self.finished or not self._chunks.empty()

    def stop(self) -> None:
        _kill(self._process, self._stopped)
