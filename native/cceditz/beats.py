"""Finding the beats of a piece of music (numpy only, no extra libraries).

1. The sound is decoded to mono and cut into short overlapping windows. For each window the loudness in
   about 40 frequency bands is compared with the previous window: a sudden increase is an *onset*
   (a kick, a snare, a cowbell, ...). That gives an onset curve over time.
2. The tempo is the spacing at which the onset curve repeats most strongly (autocorrelation), with a mild
   preference for tempos typical for edits.
3. The beats are found with dynamic programming (Ellis 2007): the best path through the onset curve that
   keeps close to the tempo. If the tempo is steady (electronic music), the beats are then replaced by a
   perfectly regular grid fitted through them, so every beat is exactly where it belongs.
4. Drums are told apart by where their energy is: a *kick* is a thump in the lowest bands, a *snare* (or clap) is a
   sudden burst in the middle and upper bands at once, a hi-hat is only a tick in the highest bands and is ignored.
   `kicks` and `snares` are listed separately; `hits` are the two together, for cutting to the drums that are not on
   the beat grid.

Times are seconds from the start of the analyzed file. Beats are made sample accurate to about 6 ms, finer than
a frame at any frame rate the editor offers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import ffmpeg
from .model import Asset

SR = 22050
N_FFT = 512
HOP = 128                      # 5.8 ms between measurements
BANDS = 40
MIN_BPM, MAX_BPM, REF_BPM = 60.0, 200.0, 125.0
MAX_SECONDS = 15 * 60          # longer files are analyzed up to here
# Measured with synthetic drum hits at known times: the onset curve peaks this much (seconds) before the attack.
LATENCY = -0.006


@dataclass
class BeatInfo:
    bpm: float
    beats: list[float]
    hits: list[float]   # kicks and snares together
    regular: bool       # True if the beats are a perfectly even grid
    kicks: list[float] = field(default_factory=list)
    snares: list[float] = field(default_factory=list)


# --- 1. onsets -------------------------------------------------------------------------------------------------------


def _band_matrix() -> np.ndarray:
    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
    edges = np.geomspace(40.0, SR / 2 * 0.95, BANDS + 1)
    matrix = np.zeros((len(freqs), BANDS), dtype=np.float32)
    for b in range(BANDS):
        selected = (freqs >= edges[b]) & (freqs < edges[b + 1])
        if not selected.any():  # very narrow low bands: take the nearest bin
            selected[np.argmin(np.abs(freqs - (edges[b] + edges[b + 1]) / 2))] = True
        matrix[selected, b] = 1.0 / selected.sum()
    return matrix


def band_levels(samples: np.ndarray) -> np.ndarray:
    """(steps, BANDS): the loudness of each frequency band (a log scale) at each step of HOP samples."""
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if peak <= 0:
        return np.zeros((1, BANDS), dtype=np.float32)
    y = np.pad(samples / peak, N_FFT // 2, mode="reflect").astype(np.float32)
    windows = np.lib.stride_tricks.sliding_window_view(y, N_FFT)[::HOP]
    window, matrix = np.hanning(N_FFT).astype(np.float32), _band_matrix()
    bands = np.empty((len(windows), BANDS), dtype=np.float32)
    for i in range(0, len(windows), 4096):  # in blocks, so long files do not need much memory
        magnitude = np.abs(np.fft.rfft(windows[i : i + 4096] * window, axis=1))
        bands[i : i + 4096] = np.log1p(30.0 * magnitude @ matrix)
    return bands


def flux_of(levels: np.ndarray) -> np.ndarray:
    """(steps, BANDS): how much each band got louder than one step before (never negative)."""
    return np.maximum(0.0, np.diff(levels, axis=0, prepend=levels[:1]))


def band_flux(samples: np.ndarray) -> np.ndarray:
    return flux_of(band_levels(samples))


def _normalized(flux: np.ndarray) -> np.ndarray:
    """A flux curve with its local average taken away, in units of its own spread."""
    local = np.convolve(flux, np.ones(87) / 87, mode="same")  # about half a second
    curve = np.maximum(0.0, flux - local)
    return curve / (curve.std() + 1e-9)


def onset_curve(samples: np.ndarray) -> np.ndarray:
    """How strongly something starts at each step of HOP samples (spectral flux over all bands, always >= 0)."""
    return _normalized(band_flux(samples).mean(axis=1))


# --- 2. tempo --------------------------------------------------------------------------------------------------------


def estimate_period(curve: np.ndarray) -> float:
    """The most likely beat spacing in curve steps."""
    n = len(curve)
    spectrum = np.fft.rfft(curve - curve.mean(), 2 * n)
    ac = np.fft.irfft(np.abs(spectrum) ** 2)[:n]
    ac /= ac[0] + 1e-9
    steps_per_second = SR / HOP
    bpms = np.arange(MIN_BPM, MAX_BPM, 0.25)
    lags = steps_per_second * 60.0 / bpms

    def at(lag: np.ndarray) -> np.ndarray:
        return np.interp(lag, np.arange(n), ac, right=0.0)

    score = at(lags) + 0.5 * at(2 * lags) + 0.25 * at(4 * lags)  # also counts the repeats at 2 and 4 beats
    score *= np.exp(-0.5 * (np.log2(bpms / REF_BPM) / 0.9) ** 2)  # a mild preference for 100-170 bpm
    return float(lags[int(np.argmax(score))])


# --- 3. beats --------------------------------------------------------------------------------------------------------


def track_beats(curve: np.ndarray, period: float, tightness: float = 100.0) -> np.ndarray:
    """Dynamic programming: the beat sequence that sits on strong onsets and keeps the tempo. Returns curve steps."""
    n = len(curve)
    local = np.convolve(curve, np.hanning(max(3, int(period / 8) | 1)), mode="same")
    window = np.arange(-int(round(2 * period)), -int(round(period / 2)) + 1)
    weights = -tightness * np.log(-window / period) ** 2
    score = np.zeros(n)
    link = np.full(n, -1, dtype=np.int64)
    for i in range(n):
        previous = i + window
        usable = previous >= 0
        score[i], link[i] = local[i], -1  # a chain may also start here
        if usable.any():
            candidates = weights[usable] + score[previous[usable]]
            best = int(np.argmax(candidates))
            if candidates[best] > 0:
                score[i], link[i] = candidates[best] + local[i], previous[usable][best]
    maxima = np.flatnonzero((score[1:-1] > score[:-2]) & (score[1:-1] >= score[2:])) + 1
    if not len(maxima):
        return np.empty(0)
    threshold = 0.5 * np.median(score[maxima])
    last = int(maxima[np.flatnonzero(score[maxima] >= threshold)[-1]])
    beats = [last]
    while link[beats[-1]] >= 0:
        beats.append(int(link[beats[-1]]))
    return np.array(beats[::-1])


def refine(curve: np.ndarray, steps: np.ndarray, radius: int = 2) -> np.ndarray:
    """Moves every beat to the strongest onset within a few steps."""
    out = []
    for s in steps:
        lo, hi = max(0, s - radius), min(len(curve), s + radius + 1)
        out.append(lo + int(np.argmax(curve[lo:hi])))
    return np.array(out)


def fit_grid(times: np.ndarray, duration: float) -> np.ndarray | None:
    """If the beats follow a steady tempo, a perfectly even grid through them (covering the whole file)."""
    if len(times) < 8:
        return None
    period = float(np.median(np.diff(times)))
    index = np.round((times - times[0]) / period)
    keep = np.ones(len(times), dtype=bool)
    for _ in range(3):  # a line through (beat number, time); beats far from it are ignored
        slope, offset = np.polyfit(index[keep], times[keep], 1)
        residual = times - (offset + slope * index)
        keep = np.abs(residual) < max(0.02, 0.06 * slope)
        if keep.sum() < 8:
            return None
    if np.sqrt(np.mean(residual[keep] ** 2)) > 0.015 or keep.mean() < 0.8:
        return None  # the tempo is not steady enough
    first = int(np.ceil(-offset / slope - 1e-9))
    last = int(np.floor((duration - offset) / slope + 1e-9))
    return offset + slope * np.arange(first, last + 1)


# --- 4. drums --------------------------------------------------------------------------------------------------------

# The 40 bands run from 40 Hz to about 10 kHz on a log scale: bands 0-9 are 40-160 Hz, 10-25 are 160-1500 Hz, 26-39 above.
LOW, MID, HIGH = slice(0, 10), slice(10, 26), slice(26, 40)
ONSET_LEVEL = 1.2  # how strong a start must be (in the units of the onset curve) to be looked at
# Measured on drum loops: how much louder each group of bands gets when the drum is hit (log units, for a loud hit).
REFERENCE = 6.5
KICK_LOW, KICK_OVER_MID = 0.38, 0.23   # a kick: the low bands jump, and clearly more than the middle ones
SNARE_MID, SNARE_HIGH, SNARE_OVER_LOW = 0.30, 0.27, 0.30  # a snare: middle and high bands jump together, the low ones do not lead
SNARE_MID_OF_HIGH = 0.55  # ... the middle ones at least about half as much as the high ones (a hi-hat is mostly high)


def _peaks(curve: np.ndarray, level: float, min_gap: float = 0.08) -> np.ndarray:
    """Steps of the local peaks above `level`; of two peaks closer than `min_gap` seconds only the stronger stays."""
    found = np.flatnonzero((curve[1:-1] > curve[:-2]) & (curve[1:-1] >= curve[2:]) & (curve[1:-1] > level)) + 1
    chosen: list[int] = []
    gap = int(min_gap * SR / HOP)
    for p in found[np.argsort(-curve[found])]:
        if all(abs(p - c) >= gap for c in chosen):
            chosen.append(int(p))
    return np.array(sorted(chosen), dtype=np.int64)


def find_drums(levels: np.ndarray, flux: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(kicks, snares) as steps. Every strong start is looked at: how much louder did the low, middle and high bands get?

    * a kick is a thump: the low bands jump, much more than the middle ones;
    * a snare (or clap) is a burst: middle and high bands jump together and the low bands do not lead;
    * a hi-hat only ticks in the high bands, the middle ones hardly move: it is neither and is left out.

    Where a kick and a snare fall on the same step they show up as a snare (they are one hit for cutting anyway).
    """
    curve = _normalized(flux.mean(axis=1))
    candidates = _peaks(curve, ONSET_LEVEL, 0.05)
    if not len(candidates):
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
    n = len(levels)

    def rise(p: int, bands: slice) -> float:
        before = levels[max(0, p - 10):max(1, p - 2), bands].mean()
        after = levels[min(n - 1, p + 1):min(n, p + 6), bands].mean()
        return float(after - before)

    rises = np.array([[rise(int(p), g) for g in (LOW, MID, HIGH)] for p in candidates])
    # a quiet track has smaller jumps all over, but never so small that a hi-hat looks like a drum
    unit = min(1.2, max(0.5, float(np.percentile(rises.max(axis=1), 90)) / REFERENCE))
    low, mid, high = (rises[:, k] / unit / REFERENCE for k in range(3))
    snare = (mid >= SNARE_MID) & (high >= SNARE_HIGH) & (mid >= SNARE_MID_OF_HIGH * high) & (low - mid < SNARE_OVER_LOW)
    kick = (low >= KICK_LOW) & (low - mid >= KICK_OVER_MID) & ~snare
    return candidates[kick], candidates[snare]


def merge_hits(*lists: np.ndarray, min_gap: float = 0.04) -> np.ndarray:
    """Several lists of times as one sorted list; two times closer than `min_gap` count as one."""
    times = np.sort(np.concatenate([np.asarray(x, dtype=float) for x in lists])) if lists else np.empty(0)
    out: list[float] = []
    for t in times:
        if not out or t - out[-1] >= min_gap:
            out.append(float(t))
    return np.array(out)


# --- everything together ---------------------------------------------------------------------------------------------


def analyze_samples(samples: np.ndarray) -> BeatInfo:
    levels = band_levels(samples)
    flux = flux_of(levels)
    curve = _normalized(flux.mean(axis=1))
    if len(curve) < 4 * SR // HOP:
        raise ValueError("The sound is too short to find a beat in.")
    seconds_per_step = HOP / SR
    duration = len(samples) / SR
    steps = track_beats(curve, estimate_period(curve))
    if len(steps) < 4:
        raise ValueError("No steady beat was found in this sound.")
    times = refine(curve, steps) * seconds_per_step - LATENCY
    grid = fit_grid(times, duration)
    regular = grid is not None
    beats = grid if regular else times
    beats = np.maximum(beats[(beats >= -0.02) & (beats <= duration)], 0.0)
    kick_steps, snare_steps = find_drums(levels, flux)
    kicks = np.maximum(0.0, kick_steps * seconds_per_step - LATENCY)
    snares = np.maximum(0.0, snare_steps * seconds_per_step - LATENCY)
    hits = merge_hits(kicks, snares)
    bpm = 60.0 / float(np.median(np.diff(beats)))

    def rounded(values) -> list[float]:
        return [round(float(v), 4) for v in values]

    return BeatInfo(round(bpm, 2), rounded(beats), rounded(hits), regular, rounded(kicks), rounded(snares))


def analyze(path: str, progress: Callable[[str], None] | None = None) -> BeatInfo:
    """Analyzes the sound of a file."""
    if progress:
        progress("Decoding the sound…")
    samples = ffmpeg.decode_mono(path, SR, 0.0, MAX_SECONDS)
    if len(samples) < SR:
        raise ValueError("The file has no sound to analyze.")
    if progress:
        progress("Looking for the beat…")
    return analyze_samples(samples)


# --- changing the result ----------------------------------------------------------------------------------------------


def apply(asset: Asset, info: BeatInfo) -> None:
    asset.bpm, asset.beats, asset.hits, asset.beat_offset = info.bpm, info.beats, info.hits, 0.0
    asset.kicks, asset.snares = list(info.kicks), list(info.snares)


def double_time(asset: Asset) -> None:
    """Twice as many beats: a beat is added halfway between every two beats."""
    beats = asset.beats
    if len(beats) < 2:
        return
    mid = [(a + b) / 2 for a, b in zip(beats, beats[1:])]
    merged = sorted(beats + mid)
    if beats[0] - (beats[1] - beats[0]) / 2 >= 0:
        merged.insert(0, beats[0] - (beats[1] - beats[0]) / 2)
    asset.beats = [round(b, 4) for b in merged]
    asset.bpm = round(asset.bpm * 2, 2)


def half_time(asset: Asset, phase: int = 0) -> None:
    """Half as many beats: every second beat is kept (`phase` 0 or 1 decides which ones)."""
    if len(asset.beats) < 2:
        return
    asset.beats = asset.beats[phase % 2 :: 2]
    asset.bpm = round(asset.bpm / 2, 2)


def lock_to_frames(asset: Asset, fps: int) -> float | None:
    """The speed (percent) at which a clip of this file has a beat spacing of a whole number of frames.
    Every beat then falls exactly on a frame boundary. None if the file has no beats."""
    if len(asset.beats) < 2:
        return None
    period = float(np.median(np.diff(asset.beats)))
    frames = max(1, round(period * fps))
    return period * fps / frames * 100.0
