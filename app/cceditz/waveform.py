"""Waveforms for the timeline: the loudness of a file over time, computed once in the background."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QObject, Signal

from . import ffmpeg

RATE = 4000          # samples per second used for the analysis
PEAKS_PER_SECOND = 100


class WaveformCache(QObject):
    ready = Signal(str)  # the path of a file whose waveform arrived

    def __init__(self) -> None:
        super().__init__()
        self._peaks: dict[str, np.ndarray | None] = {}
        self._pool = ThreadPoolExecutor(max_workers=1)

    def peaks(self, path: str) -> np.ndarray | None:
        """Loudness (0..1) 100 times a second, or None while it is still being computed (or cannot be)."""
        if path not in self._peaks:
            self._peaks[path] = None
            self._pool.submit(self._compute, path)
        return self._peaks[path]

    def _compute(self, path: str) -> None:
        try:
            samples = np.abs(ffmpeg.decode_mono(path, RATE, 0.0, 3600.0))
            block = RATE // PEAKS_PER_SECOND
            count = len(samples) // block
            if count < 1:
                return
            peaks = samples[: count * block].reshape(count, block).max(axis=1)
            top = float(np.percentile(peaks, 99.5)) or 1.0
            self._peaks[path] = np.clip(peaks / top, 0, 1).astype(np.float32)
        except Exception:
            self._peaks[path] = np.zeros(1, dtype=np.float32)
        self.ready.emit(path)


CACHE = WaveformCache()
