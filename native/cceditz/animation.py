"""Keyframe helpers. `t` is always the time from the start of the clip, in seconds."""

from __future__ import annotations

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
    ("speed", "Speed", "%", 0, 1600),
    ("time_map", "Time remap", "s", 0, 36000),
]


def value_at(prop: Prop, t: float) -> float:
    keys = prop.keys
    if not keys:
        return prop.value
    if t <= keys[0].time:
        return keys[0].value
    if t >= keys[-1].time:
        return keys[-1].value
    nxt = next(i for i, k in enumerate(keys) if k.time > t)
    a, b = keys[nxt - 1], keys[nxt]
    if a.ease == "hold":
        return a.value
    f = (t - a.time) / (b.time - a.time)
    if a.ease == "ease":
        f = f * f * (3 - 2 * f)  # smoothstep: slow in, slow out
    return a.value + (b.value - a.value) * f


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
