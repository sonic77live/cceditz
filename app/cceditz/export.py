"""Exports the project to an mp4 with ffmpeg.

Every frame is drawn with the same compositor as the preview, at the full export size, and sent to an
ffmpeg process that encodes it. The sound of all clips is mixed by ffmpeg itself.

Long exports are rendered in parallel: the frames are split into segments, each segment is drawn and encoded by its
own worker process (`segment.py`), and ffmpeg then joins the segments (without re-encoding the picture) while it mixes
the sound. Effects are heavy, so this makes a big difference on a multi-core computer.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QImage

from . import ffmpeg, remap, speedaudio, watermark
from .compositor import compose
from .model import Clip, Project
from .player import Feed

QUALITY = {"Fast": ("veryfast", "23"), "Balanced": ("medium", "20"), "High": ("slow", "16")}
CODECS = {"H.264": ".mp4", "H.265": ".mp4", "ProRes": ".mov"}  # what the export can be (and the file ending each uses)


def video_args(codec: str, preset: str, crf: str) -> list[str]:
    """The ffmpeg options that encode the picture. H.264 plays everywhere, H.265 is about half the size, ProRes 422 HQ is a
    large, edit-friendly master for other editors."""
    if codec == "H.265":
        return ["-c:v", "libx265", "-preset", preset, "-crf", str(int(crf) + 4), "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
    if codec == "ProRes":
        return ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"]
    return ["-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p"]
PREWARM = 1.0  # seconds before a clip starts that its decoder is started
MIN_FRAMES_PER_WORKER = 60
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _Cancelled(Exception):
    pass


def export_size(project: Project, height: int) -> tuple[int, int]:
    return ffmpeg.even(height * project.width / project.height), ffmpeg.even(height)


class FrameRenderer:
    """Draws frames of a project at export size, one after the other (decoders run ahead in their own processes)."""

    def __init__(self, project: Project, size: tuple[int, int]) -> None:
        self.project, self.size = project, size
        self.first = round(project.work_range()[0] * project.fps)  # (frame 0 of the export = the start of the work area)
        self.feeds: dict[str, Feed] = {}
        self.images: dict[str, QImage] = {}

    def _frame_for(self, clip: Clip, local: float) -> QImage | None:
        project, size = self.project, self.size
        asset = project.asset(clip.asset_id)
        if asset is None or asset.kind == "audio":
            return None
        fitted = ffmpeg.layer_size(asset, clip, *size)
        if asset.kind == "image":
            if asset.id not in self.images:
                loaded = QImage(asset.path)
                self.images[asset.id] = loaded if loaded.isNull() else loaded.scaled(
                    *fitted, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            return self.images[asset.id]
        if clip.id not in self.feeds:
            self.feeds[clip.id] = Feed(clip, asset, project.fps, fitted, max(0.0, local))
        return self.feeds[clip.id].advance(local, block=True)

    def frame(self, n: int) -> QImage:
        project = self.project
        t = (n + self.first) / project.fps
        for clip in project.clips():  # start decoders a little before they are needed, stop finished ones
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is None or asset.kind != "video":
                continue
            if clip.start - PREWARM <= t < clip.end and clip.id not in self.feeds:
                self.feeds[clip.id] = Feed(clip, asset, project.fps, ffmpeg.layer_size(asset, clip, *self.size), max(0.0, t - clip.start))
            elif t >= clip.end and clip.id in self.feeds:
                self.feeds.pop(clip.id).stop()
        image = compose(project, t, *self.size, self._frame_for)
        watermark.draw(image)
        return image

    def close(self) -> None:
        for feed in self.feeds.values():
            feed.stop()
        self.feeds.clear()


def encoder_command(size: tuple[int, int], fps: int, preset: str, crf: str, out: str, codec: str = "H.264") -> list[str]:
    """ffmpeg reading raw frames from its input and writing a video (no sound)."""
    return [ffmpeg.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", ffmpeg.PIXEL_FORMAT,
            "-s", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "-", "-an", *video_args(codec, preset, crf), out]


class Exporter(QThread):
    progress = Signal(float)   # 0..1
    workers_progress = Signal(object)  # 0..1 for each render process
    finished_ok = Signal(str)  # path of the finished file
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, project: Project, path: str, height: int, quality: str, workers: int | None = None,
                 codec: str = "H.264") -> None:
        super().__init__()
        self.codec = codec if codec in CODECS else "H.264"
        self.project = Project.from_dict(project.to_dict())  # a copy: editing while exporting must not matter
        self.path, self.height, self.quality = path, height, quality
        self.workers = workers  # None: decided from the length and the computer
        self._cancel = False
        self._processes: list[subprocess.Popen] = []

    def cancel(self) -> None:
        self._cancel = True
        for process in list(self._processes):
            try:
                process.kill()
            except OSError:
                pass

    # --- sound --------------------------------------------------------------------------------------

    @staticmethod
    def _render_speed_audio(clip: Clip, asset, path: Path) -> Path:
        samples = np.clip(speedaudio.render_clip(clip, asset), -32768, 32767).astype(np.int16)
        with wave.open(str(path), "wb") as out:
            out.setnchannels(2)
            out.setsampwidth(2)
            out.setframerate(ffmpeg.SAMPLE_RATE)
            out.writeframes(samples.tobytes())
        return path

    @staticmethod
    def _level_filter(clip: Clip) -> str:
        """An ffmpeg volume filter that follows the keyframed (or wiggling) Level of the clip, or nothing if it is constant."""
        from .animation import has_expression, sampled_points

        prop = clip.transform.gain
        if not prop.keys and not has_expression(prop):
            return f"volume={prop.value / 100.0:.4f}," if abs(prop.value - 100.0) > 1e-6 else ""
        points = [(t, max(0.0, v) / 100.0) for t, v in sampled_points(prop, clip.duration)]
        expr = f"{points[-1][1]:.4f}"
        for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
            span = max(t1 - t0, 1e-6)
            expr = f"if(lt(t,{t1:.4f}),{v0:.4f}+({v1 - v0:.4f})*(t-{t0:.4f})/{span:.4f},{expr})"
        return f"volume='{expr}':eval=frame,"

    def _sound(self, folder: Path) -> tuple[list[str], list[str]]:
        """(inputs, options): every clip with sound becomes an input, delayed to its place and mixed.
        Input 0 is the picture."""
        project = self.project
        inputs: list[str] = []
        filters: list[str] = []
        labels: list[str] = []
        for clip in project.clips():
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is None or clip.muted or not (asset.kind == "audio" or (asset.kind == "video" and asset.has_audio)):
                continue
            i = len(labels) + 1
            delay = round(clip.start * ffmpeg.SAMPLE_RATE)  # in samples, so splits join exactly (the work area is cut out of the mix at the end)
            if remap.is_plain(clip):
                inputs += ["-i", asset.path]
                trim = f"atrim=start={clip.source_in:.6f}:duration={clip.duration:.6f},asetpts=PTS-STARTPTS,"
                if clip.fade_in > 0:
                    trim += f"afade=t=in:st=0:d={clip.fade_in:.4f},"
                if clip.fade_out > 0:
                    trim += f"afade=t=out:st={max(0.0, clip.duration - clip.fade_out):.4f}:d={clip.fade_out:.4f},"
            else:  # a speed change: the sound is rendered here and handed to ffmpeg as a file
                inputs += ["-i", str(self._render_speed_audio(clip, asset, folder / f"speed{i}.wav"))]
                trim = ""
            level = self._level_filter(clip)
            filters.append(
                f"[{i}:a]{trim}volume={clip.volume},{level}aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
                f"adelay={delay}S:all=1[a{i}]")
            labels.append(f"[a{i}]")
        if not labels:
            return inputs, ["-map", "0:v", "-an"]
        start = project.work_range()[0]
        cut = f",atrim=start={start:.6f},asetpts=PTS-STARTPTS" if start > 1e-6 else ""
        filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest{cut}[aout]")
        return inputs, ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]

    # --- the thread ---------------------------------------------------------------------------------

    def run(self) -> None:
        try:
            with tempfile.TemporaryDirectory(prefix="cceditz-") as folder:
                self._render(Path(folder))
        except _Cancelled:
            Path(self.path).unlink(missing_ok=True)
            self.cancelled.emit()
        except Exception as error:  # shown to the user
            Path(self.path).unlink(missing_ok=True)
            self.failed.emit(str(error))
        else:
            self.finished_ok.emit(self.path)

    def _worker_count(self, frames: int) -> int:
        if self.workers is not None:
            return max(1, self.workers)
        cpus = os.cpu_count() or 2
        return max(1, min(8, cpus - 2, frames // MIN_FRAMES_PER_WORKER))

    def _render(self, folder: Path) -> None:
        project = self.project
        first, last = project.work_range()
        duration = last - first
        if duration <= 0:
            raise RuntimeError("The timeline is empty.")
        frames = max(1, round(duration * project.fps))
        workers = self._worker_count(frames)
        if workers > 1:
            self._render_parallel(folder, frames, duration, workers)
        else:
            self._render_single(folder, frames, duration)
        if self._cancel:
            raise _Cancelled
        self.progress.emit(1.0)

    # --- one process -------------------------------------------------------------------------------------

    def _render_single(self, folder: Path, frames: int, duration: float) -> None:
        project = self.project
        size = export_size(project, self.height)
        preset, crf = QUALITY[self.quality]
        inputs, sound = self._sound(folder)
        command = [
            ffmpeg.find_tool("ffmpeg"), "-y", "-v", "error",
            "-f", "rawvideo", "-pix_fmt", ffmpeg.PIXEL_FORMAT, "-s", f"{size[0]}x{size[1]}", "-framerate", str(project.fps), "-i", "-",
            *inputs, *sound, "-t", f"{duration:.6f}",
            *video_args(self.codec, preset, crf), "-movflags", "+faststart", self.path,
        ]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
        errors: list[bytes] = []
        threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True).start()
        renderer = FrameRenderer(project, size)
        try:
            for n in range(frames):
                if self._cancel:
                    raise _Cancelled
                image = renderer.frame(n)
                try:
                    process.stdin.write(image.constBits())
                except (BrokenPipeError, OSError):
                    break  # ffmpeg stopped: its error message follows below
                if n % 4 == 0:
                    self.progress.emit(n / frames)
            process.stdin.close()
            process.wait()
            process.stderr.close()
        finally:
            renderer.close()
            if process.poll() is None:
                process.kill()
        if self._cancel:
            raise _Cancelled
        if process.returncode != 0:
            raise RuntimeError("ffmpeg failed:\n" + (errors[0].decode(errors="replace")[-800:] if errors else ""))

    # --- several processes ---------------------------------------------------------------------------------

    def _render_parallel(self, folder: Path, frames: int, duration: float, workers: int) -> None:
        project = self.project
        preset, crf = QUALITY[self.quality]
        project_file = folder / "project.json"
        project_file.write_text(json.dumps(project.to_dict()), encoding="utf-8")
        bounds = [round(i * frames / workers) for i in range(workers + 1)]
        root = str(Path(__file__).resolve().parent.parent)
        env = {**os.environ, "PYTHONPATH": root + os.pathsep + os.environ.get("PYTHONPATH", "")}
        done = [0] * workers
        errors: list[list[bytes]] = [[] for _ in range(workers)]
        segments = [folder / f"segment{i}{CODECS[self.codec]}" for i in range(workers)]

        def watch(index: int, process: subprocess.Popen) -> None:
            for line in process.stdout:
                try:
                    done[index] = int(line.strip())
                except ValueError:
                    pass

        self._processes = []
        for i in range(workers):
            worker = [sys.executable, "--segment"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "cceditz.segment"]
            command = [*worker, str(project_file), str(segments[i]), str(self.height),
                       str(bounds[i]), str(bounds[i + 1]), preset, crf, self.codec]
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=root, env=env,
                                       creationflags=_NO_WINDOW)
            self._processes.append(process)
            threading.Thread(target=watch, args=(i, process), daemon=True).start()
            threading.Thread(target=lambda i=i, p=process: errors[i].append(p.stderr.read()), daemon=True).start()
        try:
            while any(p.poll() is None for p in self._processes):
                if self._cancel:
                    raise _Cancelled
                self.progress.emit(min(0.97, sum(done) / frames * 0.97))
                self.workers_progress.emit([min(1.0, done[i] / max(1, bounds[i + 1] - bounds[i])) for i in range(workers)])
                time.sleep(0.15)
        finally:
            for p in self._processes:
                if p.poll() is None:
                    p.kill()
        if self._cancel:
            raise _Cancelled
        for i, p in enumerate(self._processes):
            if p.returncode != 0 or not segments[i].exists():
                time.sleep(0.1)
                text = b"".join(errors[i]).decode(errors="replace")[-800:]
                raise RuntimeError(f"A render process failed:\n{text}")

        # join the segments (the picture is copied as it is) and mix the sound
        listing = folder / "segments.txt"
        listing.write_text("".join(f"file '{s.as_posix()}'\n" for s in segments), encoding="utf-8")
        inputs, sound = self._sound(folder)
        command = [ffmpeg.find_tool("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                   *inputs, *sound, "-t", f"{duration:.6f}", "-c:v", "copy", "-movflags", "+faststart", self.path]
        result = subprocess.run(command, capture_output=True, creationflags=_NO_WINDOW)
        if result.returncode != 0:
            raise RuntimeError("ffmpeg failed:\n" + result.stderr.decode(errors="replace")[-800:])
