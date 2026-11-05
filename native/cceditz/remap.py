"""Time remapping: which moment of the file is shown (and heard) at a moment of the clip.

A clip's `transform.speed` is a percentage that can be animated with keyframes (a speed ramp). The position
in the file is the integral of the speed over the clip's time. The integral is computed exactly:

* between two keys the speed is linear, "ease" (smoothstep) or "hold",
* before the first and after the last key it stays constant.

`local` is always seconds from the start of the clip; "source time" is seconds from `clip.source_in`.
"""

from __future__ import annotations

import numpy as np

from .model import Clip, Prop

MIN_SPEED = 0.0     # percent; 0 freezes the picture
MAX_SPEED = 1600.0


def is_plain(clip: Clip) -> bool:
    """True if the clip simply plays at normal speed."""
    speed = clip.transform.speed
    return not speed.keys and abs(speed.value - 100.0) < 1e-9


def integral(prop: Prop, t):
    """∫ speed/100 from 0 to t. `t` may be a number or a numpy array (and negative: the speed is held)."""
    arr = np.asarray(t, dtype=float)
    scalar = arr.ndim == 0
    t = np.atleast_1d(arr)
    keys = prop.keys
    if not keys:
        out = prop.value / 100.0 * t
    else:
        times = np.array([k.time for k in keys])
        values = np.array([k.value for k in keys]) / 100.0
        n = len(keys)
        out = np.empty_like(t)
        if n > 1:
            dt = np.diff(times)
            a, b = values[:-1], values[1:]
            hold = np.array([k.ease == "hold" for k in keys[:-1]])
            segment = np.where(hold, a * dt, (a + b) / 2 * dt)  # linear and smoothstep both average (a+b)/2
            cumulative = np.concatenate([[values[0] * times[0]], values[0] * times[0] + np.cumsum(segment)])
        else:
            cumulative = np.array([values[0] * times[0]])
        index = np.searchsorted(times, t, side="right") - 1
        before = index < 0
        after = index >= n - 1
        out[before] = values[0] * t[before]
        out[after] = cumulative[-1] + values[-1] * (t[after] - times[-1])
        mid = ~(before | after)
        if mid.any():
            i = index[mid]
            tau = t[mid] - times[i]
            span = dt[i]
            a_, b_ = values[i], values[i + 1]
            f = tau / span
            linear = a_ * tau + (b_ - a_) * tau * tau / (2 * span)
            smooth = a_ * tau + (b_ - a_) * span * (f ** 3 - f ** 4 / 2)
            held = a_ * tau
            ease = np.array([keys[j].ease for j in i])
            out[mid] = cumulative[i] + np.where(ease == "hold", held, np.where(ease == "ease", smooth, linear))
    return float(out[0]) if scalar else out


def source_offset(clip: Clip, local):
    """Seconds of the file (from `clip.source_in`) that have played `local` seconds into the clip."""
    return integral(clip.transform.speed, local)


def source_span(clip: Clip) -> float:
    """How many seconds of the file the whole clip uses."""
    return float(source_offset(clip, clip.duration))


def source_time(clip: Clip, local):
    return clip.source_in + source_offset(clip, local)


def local_times(clip: Clip, source_rel):
    """The inverse of `source_offset` for an array of file times (seconds from `clip.source_in`).
    Values the clip never reaches come back as NaN."""
    rel = np.atleast_1d(np.asarray(source_rel, dtype=float))
    if is_plain(clip):
        out = rel.copy()
    elif not clip.transform.speed.keys:
        speed = clip.transform.speed.value / 100.0
        out = rel / speed if speed > 1e-9 else np.full_like(rel, np.nan)
    else:
        steps = int(min(200_000, max(2, clip.duration * 480)))
        grid = np.linspace(0.0, clip.duration, steps)
        covered = integral(clip.transform.speed, grid)
        out = np.interp(rel, covered, grid, left=np.nan, right=np.nan)
    out[(out < -1e-9) | (out > clip.duration + 1e-9)] = np.nan
    return out


def trimmed_speed(prop: Prop, delta: float) -> Prop:
    """The speed animation of a clip whose start was moved `delta` seconds later (earlier if negative)."""
    from .animation import value_at
    from .model import Key, new_id

    if not prop.keys:
        return Prop(prop.value)
    keys = [Key(k.time - delta, k.value, k.ease, new_id()) for k in prop.keys]
    if delta > 0:
        value = value_at(prop, delta)
        ease = next((k.ease for k in reversed(prop.keys) if k.time <= delta), "linear")
        keys = [Key(0.0, value, ease, new_id())] + [k for k in keys if k.time > 1e-6]
    return Prop(prop.value, keys)
