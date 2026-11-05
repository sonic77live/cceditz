"""The sound of clips whose speed is not plain 100 %.

A clip with a speed change cannot be streamed from ffmpeg in order, because the position in the file jumps around
with the speed curve. So the part of the file the clip uses is decoded once into memory, and every output sample
is looked up at the position `remap` gives for it (with linear interpolation). Like on tape, a faster clip sounds
higher and a slower one lower, which is what speed ramps in edits sound like. A frozen picture is silent.
"""

from __future__ import annotations

import threading

import numpy as np

from . import ffmpeg, remap
from .model import Asset, Clip

RATE = ffmpeg.SAMPLE_RATE


def signature(clip: Clip, asset: Asset) -> tuple:
    return (asset.path, round(clip.source_in, 4), round(remap.source_span(clip), 3))


def fade_gain(clip: Clip, local: np.ndarray) -> np.ndarray:
    """Volume (0..1) at the given times (seconds from the clip's start) for the clip's fade in and fade out."""
    gain = np.ones(len(local), dtype=np.float32)
    if clip.fade_in > 0:
        gain *= np.clip(local / clip.fade_in, 0, 1)
    if clip.fade_out > 0:
        gain *= np.clip((clip.duration - local) / clip.fade_out, 0, 1)
    return gain


def render_block(data: np.ndarray, clip: Clip, local_start: float, frames: int) -> np.ndarray:
    """`frames` stereo samples (float32, 16 bit scale) of the clip starting `local_start` seconds into it.
    `data` is the decoded file from `clip.source_in` on."""
    local = local_start + np.arange(frames) / RATE
    inside = (local >= 0) & (local < clip.duration)
    position = remap.source_offset(clip, np.clip(local, 0, clip.duration)) * RATE
    moving = np.append(np.diff(position) > 1e-9, bool(frames > 1 and (position[-1] - position[-2]) > 1e-9))
    whole = np.floor(position).astype(np.int64)
    fraction = (position - whole).astype(np.float32)[:, None]
    usable = inside & moving & (whole >= 0) & (whole + 1 < len(data))
    out = np.zeros((frames, 2), dtype=np.float32)
    if usable.any():
        i = whole[usable]
        out[usable] = data[i] * (1 - fraction[usable]) + data[i + 1] * fraction[usable]
    return out * fade_gain(clip, local)[:, None]


class SpeedAudio:
    """The decoded part of a file for one clip. Loads in the background; until then it is silent."""

    def __init__(self, clip: Clip, asset: Asset) -> None:
        self.key = signature(clip, asset)
        self.data: np.ndarray | None = None
        self._path, self._start, self._length = asset.path, clip.source_in, remap.source_span(clip) + 0.1
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            self.data = ffmpeg.decode_audio(self._path, self._start, self._length)
        except Exception:
            self.data = np.zeros((0, 2), dtype=np.int16)

    def render(self, clip: Clip, local_start: float, frames: int) -> np.ndarray:
        if self.data is None:
            return np.zeros((frames, 2), dtype=np.float32)
        return render_block(self.data, clip, local_start, frames)


def render_clip(clip: Clip, asset: Asset) -> np.ndarray:
    """The whole sound of a clip, for the export (waits for the decoder)."""
    data = ffmpeg.decode_audio(asset.path, clip.source_in, remap.source_span(clip) + 0.1)
    frames = round(clip.duration * RATE)
    return render_block(data, clip, 0.0, frames)
