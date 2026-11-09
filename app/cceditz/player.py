"""Preview playback: decodes the video clips with ffmpeg, mixes their sound, and keeps the clock.

How a cut stays gapless: while playing, every video clip that starts within LOOKAHEAD seconds already has
its own ffmpeg process running, with a few decoded frames waiting. At the cut the first frame is there.
ffmpeg runs in separate processes, so the decoding does not slow down the interface.
"""

from __future__ import annotations

import threading
import time as _time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage

from . import effects, ffmpeg, remap, speedaudio
from .compositor import compose
from .model import Asset, Clip, Project

LOOKAHEAD = 0.6  # seconds before a clip starts that its decoder is started
PREVIEW_MAX_WIDTH = 960


def to_image(data: bytes, width: int, height: int) -> QImage:
    return QImage(data, width, height, width * 4, QImage.Format.Format_RGB32).copy()


PREVIEW_MAX_PIXELS = 960 * 540


QUALITIES = ["Auto", "Full", "Half", "Third", "Quarter"]  # the preview resolution, as in After Effects


def preview_size(project: Project, quality: str = "Auto") -> tuple[int, int]:
    """The size the preview is drawn at. Auto: at most about 960x540 (a vertical video is 540x960). Full: the real size of the
    composition (up to 1920x1080 pixels); Half, Third and Quarter: that fraction of the width and height."""
    area = project.width * project.height
    if quality == "Full":
        scale = min(1.0, (1920 * 1080 / area) ** 0.5)
    elif quality in ("Half", "Third", "Quarter"):
        scale = {"Half": 0.5, "Third": 1 / 3, "Quarter": 0.25}[quality]
    else:
        scale = min(1.0, (PREVIEW_MAX_PIXELS / area) ** 0.5)
    return ffmpeg.even(project.width * scale), ffmpeg.even(project.height * scale)


# --- Pictures ---------------------------------------------------------------------------------------------


SEEK_SECONDS = 1.0   # file time decoded in one go (a chunk) for a clip that plays backwards or jumps around
SEEK_BYTES = 80e6    # most memory one chunk may take (a few chunks are kept)
SEEK_AHEAD = 2       # chunks decoded ahead of the picture in the direction it moves (ffmpeg needs time to start)


class Feed:
    """One running decoder for one clip.

    The decoder delivers frames at a fixed rate (`rate`) starting at `src0`, a position in the file. For every
    moment of the clip, `remap` says which position in the file is wanted, so the right frame is picked
    whatever the speed: frames are skipped when the clip is sped up and repeated when it is slowed down."""

    def __init__(self, clip: Clip, asset: Asset, fps: int, size: tuple[int, int], base: float) -> None:
        self.clip = clip
        plain = remap.is_plain(clip)
        # At normal speed the decoder delivers exactly the project's frames; otherwise the file's own frames.
        self.rate = fps if plain else min(120.0, max(float(fps), asset.fps or float(fps)))
        self.size = size
        self.path = asset.path
        # Position in the file of frame 0. It sits on the grid that starts at the clip's first picture (one frame every
        # 1/rate), wherever the decoder starts: a worker of a parallel export that begins in the middle of the clip must
        # pick exactly the frames a single run would, or a frame is repeated / skipped where the segments meet.
        origin = float(remap.source_time(clip, 0.0))
        steps = max(0, int(np.floor((float(remap.source_time(clip, base)) - origin) * self.rate + 1e-6)))
        self.src0 = origin + steps / self.rate
        self.next_index = 0
        self.image: QImage | None = None
        # A clip that plays backwards cannot be streamed in order: it is decoded chunk by chunk, in background
        # threads, so the next chunk in the direction of travel is ready by the time the picture reaches it.
        self.seeking = not remap.is_forward(clip)
        self.reader: ffmpeg.FrameReader | None = None
        if self.seeking:
            self.chunk = max(6, min(int(self.rate * SEEK_SECONDS), int(SEEK_BYTES / (size[0] * size[1] * 4))))  # frames per chunk
            self.chunks: dict[int, Future] = {}
            self.pool = ThreadPoolExecutor(max_workers=3)
            self.closed = False
            self.active: set[ffmpeg.FrameReader] = set()
            self.last_want = -1
            self.direction = 0
            self.shown: tuple[int, int] | None = None  # (chunk, index) of the picture in self.image
        else:
            self.reader = ffmpeg.FrameReader(asset.path, self.src0, self.rate, size[0], size[1])

    def _wanted(self, local: float) -> int:
        return int((float(remap.source_time(self.clip, local)) - self.src0) * self.rate + 1e-6)

    # --- backwards playing: chunks of frames around the wanted one ------------------------------------

    def _load(self, number: int) -> list[bytes]:
        """Decodes the frames of one chunk (runs in a background thread)."""
        reader = ffmpeg.FrameReader(self.path, number * self.chunk / self.rate, self.rate, self.size[0], self.size[1],
                                    ahead=self.chunk)
        self.active.add(reader)
        frames: list[bytes] = []
        try:
            while len(frames) < self.chunk and not self.closed:
                data, finished = reader.next_frame(block=True)
                if data is None:
                    if finished:
                        break
                    continue
                frames.append(data)
        finally:
            reader.stop()
            self.active.discard(reader)
        return frames

    def _advance_seeking(self, local: float, block: bool) -> QImage | None:
        want = max(0, int(float(remap.source_time(self.clip, local)) * self.rate + 1e-6))
        if self.last_want >= 0 and want != self.last_want:
            self.direction = 1 if want > self.last_want else -1
        self.last_want = want
        number, index = divmod(want, self.chunk)
        if self.direction == 0:
            needed = [number, number - 1, number + 1]
        else:
            needed = [number + self.direction * i for i in range(SEEK_AHEAD + 1)] + [number - self.direction]
        needed = [n for n in needed if n >= 0]
        for n in needed:
            if n not in self.chunks:
                self.chunks[n] = self.pool.submit(self._load, n)
        for n in [n for n in self.chunks if n not in needed]:
            if self.chunks[n].cancel() or self.chunks[n].done():  # (a chunk that is being decoded is let finish)
                del self.chunks[n]
        future = self.chunks[number]
        if block or future.done():
            frames = future.result()
            if frames and self.shown != (number, index):
                self.image = to_image(frames[min(index, len(frames) - 1)], *self.size)  # (past the end: the last picture)
                self.shown = (number, index)
        return self.image

    def advance(self, local: float, block: bool = False) -> QImage | None:
        """Takes frames from the decoder until the one for `local` is reached. When playing, a decoder that
        is behind just keeps the last picture on screen; the export (`block=True`) waits for every frame."""
        if self.seeking:
            return self._advance_seeking(local, block)
        want = self._wanted(local)
        latest = None
        while self.next_index <= want:
            data, _ = self.reader.next_frame(block=block)
            if data is None:
                break  # the decoder is behind (or the file has ended): keep showing the last picture
            latest = data  # frames that are skipped (speed-up) are not converted
            self.next_index += 1
        if latest is not None:
            self.image = to_image(latest, *self.size)
        return self.image

    def is_behind(self, local: float) -> bool:
        """True if `local` is earlier than what was already shown (the playhead jumped back)."""
        if self.seeking:
            return False  # it finds its own way back
        return self._wanted(local) < self.next_index - 2

    def stop(self) -> None:
        if self.reader is not None:
            self.reader.stop()
            self.reader = None
        if self.seeking:
            self.closed = True
            for future in self.chunks.values():
                future.cancel()
            for reader in list(self.active):
                reader.stop()
            self.pool.shutdown(wait=False, cancel_futures=True)


class PreviewEngine(QObject):
    """Produces the picture of the composition for a time. Playing uses running decoders; paused
    (scrubbing) fetches single pictures in the background."""

    picture_ready = Signal()  # a picture arrived while paused: draw again

    def __init__(self) -> None:
        super().__init__()
        self.playing = False
        self._feeds: dict[str, Feed] = {}
        self._last: dict[str, QImage] = {}  # the most recent picture of every clip (avoids flicker)
        self._cache: OrderedDict[tuple, QImage] = OrderedDict()
        self._pending: set[tuple] = set()
        self._images: dict[tuple, QImage] = {}
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._lock = threading.Lock()  # guards _cache and _pending, which worker threads also use
        self._project: Project | None = None
        self._size = (0, 0)
        self.quality = "Auto"
        self.ready_count = 0  # grows whenever a new picture arrives (for caching of the rendered image)

    # --- rendering ----------------------------------------------------------------------------

    def set_quality(self, quality: str) -> None:
        """Another preview resolution: everything that was decoded or drawn at the old size is dropped."""
        if quality == self.quality:
            return
        self.quality = quality
        self.stop_feeds()
        with self._lock:
            self._cache.clear()
            self._pending.clear()
        self._images.clear()
        self._last.clear()

    def render(self, project: Project, time: float) -> QImage:
        self._project = project
        self._size = preview_size(project, self.quality)
        if self.playing:
            # Heavy effect stacks are drawn a little smaller while playing, to keep up with the clock.
            load = effects.pixel_load(project, time)
            scale = 1.0 if load <= 2 else 0.75 if load <= 4 else 0.6 if load <= 7 else 0.5
            if scale < 1.0:
                self._size = (ffmpeg.even(self._size[0] * scale), ffmpeg.even(self._size[1] * scale))
            self._manage_feeds(project, time)
        return compose(project, time, *self._size, self._frame_for)

    def _frame_for(self, clip: Clip, local: float) -> QImage | None:
        asset = self._project.asset(clip.asset_id) if self._project else None
        if asset is None or asset.kind == "audio":
            return None
        size = ffmpeg.layer_size(asset, clip, *self._size)
        if asset.kind == "image":
            return self._image(asset, size)

        if self.playing:
            feed = self._feeds.get(clip.id)
            if feed is not None and feed.is_behind(local):
                feed.stop()
                feed = None
            if feed is None:
                feed = self._feeds[clip.id] = Feed(clip, asset, self._project.fps, size, max(0.0, local))
            picture = feed.advance(local)
        else:
            picture = self._still(asset, float(remap.source_time(clip, local)), size)
        if picture is not None:
            self._last[clip.id] = picture
            return picture
        return self._last.get(clip.id)

    def _image(self, asset: Asset, size: tuple[int, int]) -> QImage | None:
        key = (asset.id, *size)
        if key not in self._images:
            image = QImage(asset.path)
            if not image.isNull():
                image = image.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self._images[key] = image
        return self._images[key]

    # --- single pictures (paused) ---------------------------------------------------------------

    def _still(self, asset: Asset, source_time: float, size: tuple[int, int]) -> QImage | None:
        fps = self._project.fps
        key = (asset.path, round(source_time * fps), *size)
        with self._lock:
            picture = self._cache.get(key)
            if picture is not None:
                self._cache.move_to_end(key)
                return picture
            if key in self._pending:
                return None
            self._pending.add(key)
        self._pool.submit(self._load_still, key, asset.path, round(source_time * fps) / fps, size)
        return None

    def _load_still(self, key: tuple, path: str, source_time: float, size: tuple[int, int]) -> None:
        try:
            data = ffmpeg.grab_frame(path, source_time, *size)
        except Exception:
            data = None
        picture = to_image(data, *size) if data is not None else None
        with self._lock:
            if picture is not None:
                self._cache[key] = picture
                while len(self._cache) > 150:
                    self._cache.popitem(last=False)
            self._pending.discard(key)
        self.ready_count += 1
        self.picture_ready.emit()  # emitted from a worker thread: Qt delivers it in the interface thread

    # --- decoders while playing -------------------------------------------------------------------

    def _manage_feeds(self, project: Project, time: float) -> None:
        wanted = set()
        for clip in project.layers_bottom_up():
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is None or asset.kind != "video":
                continue
            if clip.start - LOOKAHEAD <= time < clip.end:
                wanted.add(clip.id)
                if clip.id not in self._feeds:  # about to start (or playing from the middle): start decoding now
                    size = ffmpeg.layer_size(asset, clip, *self._size)
                    self._feeds[clip.id] = Feed(clip, asset, project.fps, size, max(0.0, time - clip.start))
        for clip_id in [c for c in self._feeds if c not in wanted]:
            self._feeds.pop(clip_id).stop()

    def stop_feeds(self) -> None:
        for feed in self._feeds.values():
            feed.stop()
        self._feeds.clear()

    def shutdown(self) -> None:
        self.stop_feeds()
        self._pool.shutdown(wait=False, cancel_futures=True)


# --- Sound -------------------------------------------------------------------------------------------------

CHUNK = 1024  # sample frames per write (about 23 ms)
PREROLL = 1.0  # seconds before a clip starts that its sound begins to decode (headroom while 4K pictures decode too)
START_WAIT = 1.0  # at most this long playback waits for the decoders, so that the first beats are not lost


class AudioEngine(QObject):
    """Mixes the sound of all clips and plays it. Its position is the playback clock, so picture and
    sound stay together."""

    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self._sink = None
        self._io = None
        self._timer = QTimer(self)
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._pump)
        self._readers: dict[str, ffmpeg.AudioReader] = {}
        self._speeds: dict[str, speedaudio.SpeedAudio] = {}  # clips with a speed change: decoded into memory
        self._project: Project | None = None
        self._t0 = 0.0
        self._written = 0
        self._deadline = 0.0

    def start(self, project: Project, time: float) -> bool:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(ffmpeg.SAMPLE_RATE)
        fmt.setChannelCount(ffmpeg.CHANNELS)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._sink = QAudioSink(device, fmt, self)
        self._sink.setBufferSize(ffmpeg.SAMPLE_RATE * ffmpeg.FRAME_BYTES // 4)  # 250 ms
        self._project, self._t0, self._written = project, time, 0
        self._deadline = _time.perf_counter() + START_WAIT
        self.active = True  # (the clock stands still at `time` until the sink starts, see `_pump`)
        self._timer.start()
        self._pump()
        return True

    def stop(self) -> None:
        self._timer.stop()
        self.active = False
        for reader in self._readers.values():
            reader.stop()
        self._readers.clear()
        if self._sink is not None:
            self._sink.stop()
            self._sink = self._io = None

    def position(self) -> float:
        """The timeline time that is being heard right now."""
        return self._t0 + self._sink.processedUSecs() / 1e6

    def _sounding(self, project: Project) -> list[tuple[Clip, Asset]]:
        """The clips that can be heard, with their files."""
        found = []
        for clip in project.clips():
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is not None and not clip.muted and (asset.kind == "audio" or (asset.kind == "video" and asset.has_audio)):
                found.append((clip, asset))
        return found

    def _reader(self, clip: Clip, asset: Asset, t: float) -> ffmpeg.AudioReader:
        if clip.id not in self._readers:
            offset = max(0.0, t - clip.start)  # playing from the middle of the clip
            self._readers[clip.id] = ffmpeg.AudioReader(asset.path, clip.source_in + offset)
        return self._readers[clip.id]

    def _speed(self, clip: Clip, asset: Asset) -> speedaudio.SpeedAudio:
        buffer = self._speeds.get(clip.id)
        if buffer is None or buffer.key != speedaudio.signature(clip, asset):
            buffer = self._speeds[clip.id] = speedaudio.SpeedAudio(clip, asset)
        return buffer

    def _ready(self, project: Project, t: float) -> bool:
        """Starts the decoders of the clips heard from time `t` on; True once all of them have sound."""
        ready = True
        for clip, asset in self._sounding(project):
            if clip.start - PREROLL <= t < clip.end:
                if remap.is_plain(clip):
                    ready = self._reader(clip, asset, t).ready() and ready
                else:
                    ready = self._speed(clip, asset).data is not None and ready
        return ready

    def _pump(self) -> None:
        if self._sink is None:
            return
        if self._io is None:  # the sound starts when the decoders have something, so it starts on time
            if not self._ready(self._project, self._t0) and _time.perf_counter() < self._deadline:
                return
            self._io = self._sink.start()
        while self._io is not None and self._sink.bytesFree() >= CHUNK * ffmpeg.FRAME_BYTES:
            t = self._t0 + self._written / ffmpeg.SAMPLE_RATE
            self._io.write(self.mix(self._project, t, CHUNK))
            self._written += CHUNK

    def mix(self, project: Project, t: float, frames: int) -> bytes:
        """The sound of the timeline from time `t`, `frames` sample frames long."""
        rate = ffmpeg.SAMPLE_RATE
        end = t + frames / rate
        acc = np.zeros((frames, 2), dtype=np.float32)
        for clip, asset in self._sounding(project):
            if end < clip.start - PREROLL or t > clip.end + 1:
                if clip.id in self._readers:
                    self._readers.pop(clip.id).stop()
                continue
            if not remap.is_plain(clip):
                buffer = self._speed(clip, asset)  # (also shortly before the clip: it loads in the background)
                if end <= clip.start or t >= clip.end:
                    continue
                block = buffer.render(clip, t - clip.start, frames)
                level = speedaudio.level_gain(clip, (t - clip.start) + np.arange(len(block)) / rate)
                acc += block * (level[:, None] if isinstance(level, np.ndarray) else level) * clip.volume
                continue
            reader = self._reader(clip, asset, t)
            if end <= clip.start or t >= clip.end:
                continue
            head = max(0, round((clip.start - t) * rate))  # silence before the clip starts inside this chunk
            count = min(frames - head, round((clip.end - max(t, clip.start)) * rate))
            wanted = clip.source_in + max(t, clip.start) - clip.start  # the second of the file that belongs here
            data = reader.read_at(round((wanted - reader.start) * rate), count)
            if data:
                samples = np.frombuffer(data, dtype=np.int16).reshape(-1, 2).astype(np.float32)
                local = t + (head + np.arange(len(samples))) / rate - clip.start
                if clip.fade_in > 0 or clip.fade_out > 0:
                    samples = samples * speedaudio.fade_gain(clip, local)[:, None]
                level = speedaudio.level_gain(clip, local)
                acc[head : head + len(samples)] += samples * (level[:, None] if isinstance(level, np.ndarray) else level) * clip.volume
        for clip_id in [c for c in self._speeds if project.find_clip(c) is None]:
            del self._speeds[clip_id]  # the clip was deleted
        return np.clip(acc, -32768, 32767).astype(np.int16).tobytes()


# --- The player ----------------------------------------------------------------------------------------------


class Player(QObject):
    time_changed = Signal(float)
    playing_changed = Signal(bool)
    picture_changed = Signal()  # the preview should draw again

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.project = project
        self.engine = PreviewEngine()
        self.engine.picture_ready.connect(self._picture_arrived)
        self.audio = AudioEngine()
        self.time = 0.0
        self.playing = False
        self._version = 0
        self._cache_key = None
        self._cache_image: QImage | None = None
        self._wall_start = 0.0
        self._t0 = 0.0
        self._last_frame = -1
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._tick)

    # --- control --------------------------------------------------------------------------------

    def set_project(self, project: Project) -> None:
        self.project = project
        self.invalidate()

    def refresh(self) -> None:
        """Draw again with the changed project (used while dragging, so playback keeps running)."""
        self._version += 1
        self.picture_changed.emit()

    def invalidate(self) -> None:
        """The project changed: forget decoders and drawn pictures."""
        self._version += 1
        if self.playing:
            self._restart(self.time)
        self.picture_changed.emit()

    @property
    def quality(self) -> str:
        return self.engine.quality

    def set_quality(self, quality: str) -> None:
        if quality in QUALITIES and quality != self.engine.quality:
            was_playing = self.playing
            if was_playing:
                self.pause()
            self.engine.set_quality(quality)
            self.invalidate()
            self.time_changed.emit(self.time)
            self.picture_changed.emit()
            if was_playing:
                self.play()

    def seek(self, time: float) -> None:
        self.time = max(0.0, time)
        if self.playing:
            self._restart(self.time)
        self.time_changed.emit(self.time)
        self.picture_changed.emit()

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def play_range(self) -> tuple[float, float]:
        """Where playback runs: the work area, or the whole edit."""
        return self.project.work_range()

    def play(self) -> None:
        first, duration = self.play_range()
        if duration <= 0:
            return
        if self.time >= duration - 1e-6:
            self.time = first
        self.playing = True
        self.engine.playing = True
        self._begin(self.time)
        self.playing_changed.emit(True)

    def pause(self) -> None:
        if not self.playing:
            return
        self.playing = False
        self.engine.playing = False
        self._timer.stop()
        self.audio.stop()
        self.engine.stop_feeds()
        self.time = round(self.time * self.project.fps) / self.project.fps  # stop on a whole frame
        self.playing_changed.emit(False)
        self.time_changed.emit(self.time)
        self.picture_changed.emit()

    def shutdown(self) -> None:
        self.playing = False
        self._timer.stop()
        self.audio.stop()
        self.engine.shutdown()

    # --- internals -------------------------------------------------------------------------------

    def _begin(self, time: float) -> None:
        self._t0, self._wall_start = time, _time.perf_counter()
        self._last_frame = -1
        self.audio.start(self.project, time)
        self._timer.start()

    def _restart(self, time: float) -> None:
        self.audio.stop()
        self.engine.stop_feeds()
        self._begin(time)

    def _clock(self) -> float:
        if self.audio.active:
            return self.audio.position()
        return self._t0 + _time.perf_counter() - self._wall_start

    def _tick(self) -> None:
        duration = self.play_range()[1]
        self.time = min(self._clock(), duration)
        if self.time >= duration:
            self.pause()
            return
        frame = int(self.time * self.project.fps)
        if frame != self._last_frame:  # the clock is polled often, but a new picture is needed once per frame
            self._last_frame = frame
            self.time_changed.emit(self.time)
            self.picture_changed.emit()

    def _picture_arrived(self) -> None:
        if not self.playing:
            self.picture_changed.emit()

    def image(self) -> QImage:
        """The picture of the composition at the current time."""
        if self.playing:
            return self._remember(None, self.engine.render(self.project, self.time))
        key = (round(self.time * self.project.fps), self._version, self.engine.ready_count)
        if key == self._cache_key and self._cache_image is not None:
            return self._cache_image
        return self._remember(key, self.engine.render(self.project, self.time))

    def _remember(self, key, image: QImage) -> QImage:
        self._cache_key, self._cache_image = key, image
        return image
