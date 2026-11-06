"""Keyframe helpers. `t` is always the time from the start of the clip, in seconds."""

from __future__ import annotations

import math
from functools import lru_cache

from .model import PROP_NAMES, Key, Prop, Transform, new_id

# Two keys closer than this count as the same key.
SAME_KEY = 0.02

# The properties shown in the effect controls: (name, label, unit, minimum, maximum).
PROPS: list[tuple[str, str, str, float, float]] = [
    ("x", "Position X", "px", -100000, 100000),
    ("y", "Position Y", "px", -100000, 100000),
    ("scale", "Scale", "%", -10000, 10000),
    ("rotation", "Rotation", "°", -36000, 36000),
    ("opacity", "Opacity", "%", 0, 100),
    ("rot_x", "3D tilt", "°", -360, 360),
    ("rot_y", "3D turn", "°", -360, 360),
    ("anchor_x", "Anchor X", "px", -100000, 100000),
    ("anchor_y", "Anchor Y", "px", -100000, 100000),
    ("trim_start", "Trim start", "%", 0, 100),
    ("trim_end", "Trim end", "%", 0, 100),
    ("gain", "Level", "%", 0, 400),
    ("speed", "Speed", "%", 0, 1600),
    ("time_map", "Time remap", "s", 0, 36000),
]


# How a value moves from one key to the next. "bezier:x1,y1,x2,y2" is a custom curve like CSS cubic-bezier (the graph editor of
# After Effects): the curve of progress over time, so y may go past 0..1 for overshoot.
EASES: dict[str, str] = {
    "linear": "Linear", "ease": "Easy ease", "ease_in": "Ease in", "ease_out": "Ease out",
    "expo_out": "Snap (expo out)", "expo_in": "Expo in", "back_out": "Overshoot", "back_in": "Anticipate",
    "bounce_out": "Bounce", "elastic_out": "Elastic", "hold": "Hold",
}
# Curves that are good for edits, as ready-made cubic beziers.
BEZIER_PRESETS: dict[str, str] = {
    "Whip (fast out, slow in)": "bezier:0.9,0,0.1,1",
    "Punch (hit and settle)": "bezier:0.1,0.9,0.2,1",
    "Slow start": "bezier:0.7,0,1,1",
}


@lru_cache(maxsize=256)
def _bezier_points(spec: str) -> tuple[float, float, float, float]:
    try:
        x1, y1, x2, y2 = (float(v) for v in spec.split(":", 1)[1].split(","))
    except (ValueError, IndexError):
        return 0.25, 0.1, 0.25, 1.0
    return min(1.0, max(0.0, x1)), y1, min(1.0, max(0.0, x2)), y2


def bezier_spec(x1: float, y1: float, x2: float, y2: float) -> str:
    return f"bezier:{x1:g},{y1:g},{x2:g},{y2:g}"


def _bezier(spec: str, f: float) -> float:
    x1, y1, x2, y2 = _bezier_points(spec)

    def coord(a: float, b: float, u: float) -> float:
        return 3 * a * u * (1 - u) ** 2 + 3 * b * u * u * (1 - u) + u ** 3

    lo, hi = 0.0, 1.0
    for _ in range(28):  # find the curve parameter whose x is f
        mid = (lo + hi) / 2
        if coord(x1, x2, mid) < f:
            lo = mid
        else:
            hi = mid
    return coord(y1, y2, (lo + hi) / 2)


def _bounce_out(f: float) -> float:
    n, d = 7.5625, 2.75
    if f < 1 / d:
        return n * f * f
    if f < 2 / d:
        f -= 1.5 / d
        return n * f * f + 0.75
    if f < 2.5 / d:
        f -= 2.25 / d
        return n * f * f + 0.9375
    f -= 2.625 / d
    return n * f * f + 0.984375


def ease_curve(kind: str, f: float) -> float:
    """Progress (0..1, may overshoot) of a move at fraction `f` (0..1) of the time between two keys."""
    if kind == "linear" or f <= 0.0:
        return max(f, 0.0) if kind == "linear" else 0.0
    if f >= 1.0:
        return 1.0
    if kind == "ease":
        return f * f * (3 - 2 * f)  # smoothstep: slow in, slow out
    if kind == "ease_in":
        return f * f * f
    if kind == "ease_out":
        return 1 - (1 - f) ** 3
    if kind == "expo_out":
        return 1 - 2 ** (-10 * f)
    if kind == "expo_in":
        return 2 ** (10 * f - 10)
    if kind == "back_out":
        c = 1.70158
        return 1 + (c + 1) * (f - 1) ** 3 + c * (f - 1) ** 2
    if kind == "back_in":
        c = 1.70158
        return (c + 1) * f ** 3 - c * f * f
    if kind == "bounce_out":
        return _bounce_out(f)
    if kind == "elastic_out":
        return 2 ** (-10 * f) * math.sin((f * 10 - 0.75) * (2 * math.pi / 3)) + 1
    if kind.startswith("bezier:"):
        return _bezier(kind, f)
    return f


def _keyed(keys: list[Key], t: float) -> float:
    if t <= keys[0].time:
        return keys[0].value
    if t >= keys[-1].time:
        return keys[-1].value
    nxt = next(i for i, k in enumerate(keys) if k.time > t)
    a, b = keys[nxt - 1], keys[nxt]
    if a.ease == "hold":
        return a.value
    f = ease_curve(a.ease, (t - a.time) / (b.time - a.time))
    return a.value + (b.value - a.value) * f


def _looped(keys: list[Key], mode: str, t: float) -> float:
    """The animation repeated after its last key."""
    first, last = keys[0].time, keys[-1].time
    span = last - first
    if t <= last or span <= 1e-9 or len(keys) < 2:
        return _keyed(keys, t)
    cycles, rest = divmod(t - first, span)
    if mode == "pingpong":
        return _keyed(keys, first + (rest if int(cycles) % 2 == 0 else span - rest))
    value = _keyed(keys, first + rest)
    if mode == "offset":  # every round continues from where the last one ended
        value += (keys[-1].value - keys[0].value) * cycles
    return value


def wiggle_noise(seed: int, t: float) -> float:
    """Smooth, repeatable random movement between -1 and 1 (t is already multiplied by the frequency)."""
    s = (seed * 0.6180339887) % 1.0
    tau = 2 * math.pi
    return (math.sin(tau * (t + s)) + 0.55 * math.sin(tau * (2.31 * t + s * 3.7)) + 0.3 * math.sin(tau * (5.17 * t + s * 7.3))) / 1.85


def value_at(prop: Prop, t: float) -> float:
    keys = prop.keys
    if keys:
        value = _looped(keys, prop.loop, t) if prop.loop in ("cycle", "pingpong", "offset") else _keyed(keys, t)
    else:
        value = prop.value
    if prop.wiggle_amp and prop.wiggle_freq:
        value += prop.wiggle_amp * wiggle_noise(prop.seed, t * prop.wiggle_freq)
    return value


def sampled_points(prop: Prop, duration: float) -> list[tuple[float, float]]:
    """(time, value) points that follow the property closely when joined by straight lines: the keys, extra points inside eased
    moves, and, for a wiggle, a dense sampling. Used where only straight segments can be handed on (the sound export)."""
    times = {0.0, max(0.0, duration)}
    times.update(k.time for k in prop.keys if 0 <= k.time <= duration)
    ordered = sorted(times)
    extra = set()
    for a, b in zip(ordered, ordered[1:]):
        steps = 24 if (prop.wiggle_amp and prop.wiggle_freq) else (8 if prop.keys else 1)
        steps = max(steps, int((b - a) * 20) if (prop.wiggle_amp and prop.wiggle_freq) else steps)
        extra.update(a + (b - a) * i / steps for i in range(1, steps))
    return [(t, value_at(prop, t)) for t in sorted(times | extra)]


def has_expression(prop: Prop) -> bool:
    return bool(prop.wiggle_amp and prop.wiggle_freq) or prop.loop != "none"


def set_wiggle(prop: Prop, amp: float | None = None, freq: float | None = None) -> None:
    if amp is not None:
        prop.wiggle_amp = amp
    if freq is not None:
        prop.wiggle_freq = freq
    if not prop.seed:
        prop.seed = int(new_id().replace("-", "")[:8], 16)


def key_at(prop: Prop, t: float) -> Key | None:
    return next((k for k in prop.keys if abs(k.time - t) < SAME_KEY), None)


def _set_key(prop: Prop, t: float, value: float) -> None:
    key = key_at(prop, t)
    if key:
        key.value = value
    else:
        prop.keys.append(Key(t, value))
        prop.keys.sort(key=lambda k: k.time)


def set_value(prop: Prop, t: float, value: float) -> None:
    """Changes a value. If the property is animated this sets a key at `t` (like other editors do)."""
    if prop.keys:
        _set_key(prop, t, value)
    else:
        prop.value = value


def toggle_animated(prop: Prop, t: float) -> None:
    """Turns animation on (one key at `t`) or off (keeps the value at `t`)."""
    if prop.keys:
        prop.value = value_at(prop, t)
        prop.keys = []
    else:
        prop.keys = [Key(t, prop.value)]


def toggle_key(prop: Prop, t: float) -> None:
    """Adds a key at `t`, or removes the one that is there."""
    key = key_at(prop, t)
    if key is None:
        _set_key(prop, t, value_at(prop, t))
    elif len(prop.keys) == 1:
        toggle_animated(prop, t)
    else:
        prop.keys = [k for k in prop.keys if k is not key]


def neighbour_key(prop: Prop, t: float, direction: int) -> Key | None:
    """The key before (-1) or after (+1) time `t`."""
    eps = SAME_KEY / 2
    if direction < 0:
        return next((k for k in reversed(prop.keys) if k.time < t - eps), None)
    return next((k for k in prop.keys if k.time > t + eps), None)


def key_times(transform: Transform) -> list[float]:
    return sorted({k.time for p in transform.props() for k in p.keys})


def all_keys(transform: Transform) -> list[tuple[Prop, Key]]:
    return [(p, k) for p in transform.props() for k in p.keys]


def remove_keys(transform: Transform, ids: set[str], t: float) -> None:
    """Deletes keys. A property that loses its last key stops being animated and keeps its value at `t`."""
    for prop in transform.props():
        if not any(k.id in ids for k in prop.keys):
            continue
        rest = [k for k in prop.keys if k.id not in ids]
        if not rest:
            prop.value = value_at(prop, t)
        prop.keys = rest


def set_ease(transform: Transform, ids: set[str], ease: str) -> None:
    for _, key in all_keys(transform):
        if key.id in ids:
            key.ease = ease


def shift_keys(transform: Transform, delta: float) -> None:
    """Moves all keys by `delta` seconds (used when the start of a clip is trimmed).
    The speed and time-map keys are left alone: they change the position in the file and are handled by remap.trimmed_speed."""
    for name in PROP_NAMES:
        if name in ("speed", "time_map"):
            continue
        for key in getattr(transform, name).keys:
            key.time += delta


def split_keys(left: Transform, right: Transform, cut: float) -> None:
    """Cuts the animation at `cut`: `left` keeps what happens before it, `right` what happens after,
    starting at 0. Both get a key at the cut so values do not jump."""
    for name in PROP_NAMES:
        l: Prop = getattr(left, name)
        r: Prop = getattr(right, name)
        if not l.keys:
            continue
        value = value_at(l, cut)
        l.keys = [k for k in l.keys if k.time < cut - SAME_KEY] + [Key(cut, value)]
        r.keys = [Key(0.0, value)] + [
            Key(k.time - cut, k.value, k.ease, new_id()) for k in r.keys if k.time > cut + SAME_KEY
        ]
