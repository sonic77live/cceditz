"""Time remapping: which moment of the file is shown (and heard) at a moment of the clip.

A clip's `transform.speed` is a percentage that can be animated with keyframes (a speed ramp). The position
in the file is the integral of the speed over the clip's time. The integral is computed exactly:

* between two keys the speed is linear, "ease" (smoothstep) or "hold",
* before the first and after the last key it stays constant.

`local` is always seconds from the start of the clip; "source time" is seconds from `clip.source_in`.

Besides the speed there is a real time-remap curve, as in After Effects (`transform.time_map`): its keys directly say
which second of the FILE is shown at which second of the clip. It can run backwards (reverse) or stand still (freeze,
hold keys). As soon as it has keys it replaces the speed. Everything else (picture, sound, beats, splitting) asks
`source_offset` / `source_range` and so does not care which of the two is used.
"""

from __future__ import annotations

import numpy as np

from .model import Clip, Prop

MIN_SPEED = 0.0     # percent; 0 freezes the picture
MAX_SPEED = 1600.0


def has_map(clip: Clip) -> bool:
    """True if the clip uses a time-remap curve (`transform.time_map`), which then replaces its speed."""
    return bool(clip.transform.time_map.keys)


def is_plain(clip: Clip) -> bool:
    """True if the clip simply plays at normal speed."""
    if has_map(clip):
        return False
    speed = clip.transform.speed
    return not speed.keys and abs(speed.value - 100.0) < 1e-9


def is_forward(clip: Clip) -> bool:
    """True if the clip never plays backwards (so one decoder can stream it in order)."""
    if not has_map(clip):
        return True
    values = [k.value for k in clip.transform.time_map.keys]
    return all(b >= a - 1e-9 for a, b in zip(values, values[1:]))


def curve(prop: Prop, t):
    """The value of a keyframed property at time(s) `t` (a number or a numpy array); same rules as `animation.value_at`:
    linear, "ease" (smoothstep) or "hold" between keys, constant before the first and after the last."""
    arr = np.asarray(t, dtype=float)
    scalar = arr.ndim == 0
    t = np.atleast_1d(arr)
    keys = prop.keys
    if not keys:
        out = np.full_like(t, prop.value)
    elif len(keys) == 1:
        out = np.full_like(t, keys[0].value)
    else:
        times = np.array([k.time for k in keys])
        values = np.array([k.value for k in keys])
        eases = np.array([k.ease for k in keys])
        i = np.clip(np.searchsorted(times, t, side="right") - 1, 0, len(keys) - 2)
        f = np.clip((t - times[i]) / np.maximum(times[i + 1] - times[i], 1e-12), 0.0, 1.0)
        f = np.where(eases[i] == "ease", f * f * (3 - 2 * f), f)
        out = np.where(eases[i] == "hold", values[i], values[i] + (values[i + 1] - values[i]) * f)
        out = np.where(t < times[0], values[0], np.where(t >= times[-1], values[-1], out))
    return float(out[0]) if scalar else out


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
    """Seconds of the file (from `clip.source_in`) that have played `local` seconds into the clip.
    Can be negative or go back down when a time-remap curve plays the clip backwards."""
    if has_map(clip):
        return curve(clip.transform.time_map, local) - clip.source_in
    return integral(clip.transform.speed, local)


def source_range(clip: Clip) -> tuple[float, float]:
    """(first, last) second of the FILE that the clip ever shows or plays (the file is decoded between them)."""
    if has_map(clip):
        keys = clip.transform.time_map.keys
        probe = np.array([0.0, clip.duration] + [k.time for k in keys if 0 <= k.time <= clip.duration])
        values = curve(clip.transform.time_map, probe)
        return max(0.0, float(values.min())), max(0.0, float(values.max()))
    return clip.source_in, clip.source_in + float(integral(clip.transform.speed, clip.duration))


def source_span(clip: Clip) -> float:
    """How many seconds of the file (from `clip.source_in` on) the whole clip uses."""
    if has_map(clip):
        return max(0.0, source_range(clip)[1] - clip.source_in)
    return float(source_offset(clip, clip.duration))


def source_time(clip: Clip, local):
    return clip.source_in + source_offset(clip, local)


def local_times(clip: Clip, source_rel):
    """The inverse of `source_offset` for an array of file times (seconds from `clip.source_in`).
    Values the clip never reaches come back as NaN."""
    rel = np.atleast_1d(np.asarray(source_rel, dtype=float))
    if has_map(clip):
        out = _map_local_times(clip, rel)
    elif is_plain(clip):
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


def _map_local_times(clip: Clip, rel: np.ndarray) -> np.ndarray:
    """Inverse of a time-remap curve. A moment of the file that is shown several times (the curve turns around)
    comes back as its first time. Moments the curve never reaches are NaN."""
    steps = int(min(200_000, max(2, clip.duration * 480)))
    grid = np.linspace(0.0, clip.duration, steps)
    covered = source_offset(clip, grid)
    direction = np.sign(np.diff(covered))
    last = np.maximum.accumulate(np.where(direction != 0, np.arange(len(direction)), 0))
    direction = direction[last]  # a flat stretch continues the direction before it
    turns = np.where(direction[1:] * direction[:-1] < 0)[0] + 1
    bounds = [0, *turns.tolist(), steps - 1]
    out = np.full(rel.shape, np.nan)
    for a, b in zip(bounds, bounds[1:]):
        x, g = covered[a : b + 1], grid[a : b + 1]
        if x[-1] < x[0]:
            x, g = x[::-1], g[::-1]
        hit = np.interp(rel, x, g, left=np.nan, right=np.nan)
        out = np.where(np.isnan(out), hit, out)
    return out


# --- Editing the time-remap curve --------------------------------------------------------------------------------------


def enable_map(clip: Clip, max_gap: float = 0.25) -> None:
    """Turns time remapping on: keys that make the clip play exactly as it does now (a speed ramp is sampled)."""
    if has_map(clip):
        return
    from .model import Key, new_id

    speed = clip.transform.speed
    times = {0.0, clip.duration}
    if speed.keys:
        times |= {k.time for k in speed.keys if 0 < k.time < clip.duration}
        ordered = sorted(times)
        for a, b in zip(ordered, ordered[1:]):
            pieces = int(min(40, max(1, np.ceil((b - a) / max_gap))))
            times |= {a + (b - a) * i / pieces for i in range(1, pieces)}
    ordered = sorted(times)
    values = clip.source_in + integral(speed, np.array(ordered))
    clip.transform.time_map = Prop(0.0, [Key(t, float(v), "linear", new_id()) for t, v in zip(ordered, values)])
    clip.transform.speed = Prop(100.0)


def disable_map(clip: Clip) -> None:
    """Turns time remapping off: the clip plays at normal speed from where the curve starts."""
    if not has_map(clip):
        return
    clip.source_in = max(0.0, float(curve(clip.transform.time_map, 0.0)))
    clip.transform.time_map = Prop(0.0)
    clip.transform.speed = Prop(100.0)


def reverse_map(clip: Clip) -> None:
    """Plays the whole clip backwards (mirrors the curve in time)."""
    from .model import Key, new_id

    enable_map(clip)
    keys = clip.transform.time_map.keys
    n = len(keys)
    # An ease belongs to the segment after a key, so mirrored it sits on the key at the other end of that segment.
    # (A hold cannot be mirrored; it becomes a plain ramp.)
    clip.transform.time_map.keys = [
        Key(clip.duration - keys[n - 1 - j].time, keys[n - 1 - j].value,
            "ease" if j < n - 1 and keys[n - 2 - j].ease == "ease" else "linear", new_id())
        for j in range(n)
    ]


def toggle_hold(clip: Clip, local: float) -> None:
    """Freeze frame: a "hold" key at `local` keeps the picture still until the next key (or turns that back into a ramp)."""
    from .model import Key, new_id

    enable_map(clip)
    prop = clip.transform.time_map
    key = next((k for k in prop.keys if abs(k.time - local) < 0.02), None)
    if key is None:
        key = Key(local, float(curve(prop, local)), "linear", new_id())
        prop.keys.append(key)
        prop.keys.sort(key=lambda k: k.time)
    key.ease = "linear" if key.ease == "hold" else "hold"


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
