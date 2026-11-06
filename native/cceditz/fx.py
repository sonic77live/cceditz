"""Animation presets. They only write keyframes (see animation.py), so the result can be edited like any
animation the user made by hand: move the keys, change the easing, delete them.

Three kinds:
* intro animations: something happens during the first moments of a clip (pop-in captions, ...),
* beat effects: something happens on every beat of the music (zoom punches, shakes, ...),
* speed ramps: the speed of a media clip changes (slow-motion on a hit, freeze frames, ...).

A preset replaces the keys of the properties it uses. The *rest value* the property returns to is
`prop.value`, the value shown when the property is not animated.
"""

from __future__ import annotations

import math
import random
from typing import Iterable

from . import edit_ops as ops
from . import remap
from .frames import snap_to_frame
from .model import Clip, Key, Project, Prop

INTROS = ["Pop in", "Bounce in", "Zoom in", "Slide up", "Spin in", "Shake in", "Glitch in"]
BEAT_EFFECTS = ["Zoom punch", "Pulse", "Shake", "Wobble", "Bounce"]
SPEED_RAMPS = ["Slow-mo dip at playhead", "Fast - slow - fast at playhead", "Freeze frame at playhead",
               "Slow-mo dip on every beat", "Reset speed"]

Item = tuple[float, float, str]  # (time, value, easing)


def _frames(project: Project, seconds: float) -> int:
    return max(1, math.ceil(seconds * project.fps - 1e-9))


def _set(project: Project, clip: Clip, prop: Prop, items: Iterable[Item]) -> None:
    """Puts keys on a property: sorted, on the frame grid, inside the clip, one per frame."""
    fps = project.fps
    keys: dict[int, Item] = {}
    for time, value, ease in sorted(items, key=lambda i: i[0]):
        frame = round(time * fps)
        if 0 <= frame <= round(clip.duration * fps):
            keys[frame] = (frame / fps, value, ease)
    prop.keys = [Key(t, v, e) for t, v, e in (keys[f] for f in sorted(keys))]


def _clear(prop: Prop) -> None:
    prop.keys = []


# --- intro animations ---------------------------------------------------------------------------------------------------------


def apply_intro(project: Project, clip: Clip, name: str) -> None:
    t, fps = clip.transform, project.fps
    step = 1 / fps
    d = min(0.30, clip.duration / 2)  # how long the intro takes
    rng = random.Random(clip.id)
    sc, op, x, y, rot = t.scale, t.opacity, t.x, t.y, t.rotation
    for prop in (sc, op, x, y, rot):
        _clear(prop)
    s0, o0, x0, y0, r0 = sc.value, op.value, x.value, y.value, rot.value

    if name == "Pop in":
        _set(project, clip, sc, [(0, 0, "ease"), (d * 0.6, s0 * 1.18, "ease"), (d, s0, "linear")])
        _set(project, clip, op, [(0, 0, "linear"), (step, o0, "linear")])
    elif name == "Bounce in":
        _set(project, clip, sc, [(0, s0 * 0.5, "ease"), (d * 0.4, s0 * 1.3, "ease"), (d * 0.7, s0 * 0.92, "ease"), (d, s0, "linear")])
        _set(project, clip, op, [(0, 0, "linear"), (step, o0, "linear")])
    elif name == "Zoom in":
        _set(project, clip, sc, [(0, s0 * 1.7, "ease"), (d, s0, "linear")])
        _set(project, clip, op, [(0, 0, "linear"), (d * 0.5, o0, "linear")])
    elif name == "Slide up":
        _set(project, clip, y, [(0, y0 + project.height * 0.08, "ease"), (d, y0, "linear")])
        _set(project, clip, op, [(0, 0, "linear"), (d, o0, "linear")])
    elif name == "Spin in":
        _set(project, clip, rot, [(0, r0 - 40, "ease"), (d, r0, "linear")])
        _set(project, clip, sc, [(0, s0 * 0.4, "ease"), (d, s0, "linear")])
        _set(project, clip, op, [(0, 0, "linear"), (d * 0.5, o0, "linear")])
    elif name == "Shake in":
        amount = project.width * 0.02
        frames = _frames(project, d)
        _set(project, clip, x, [(i * step, x0 + rng.uniform(-1, 1) * amount * (1 - i / frames), "linear") for i in range(frames)] + [(frames * step, x0, "linear")])
        _set(project, clip, y, [(i * step, y0 + rng.uniform(-1, 1) * amount * (1 - i / frames), "linear") for i in range(frames)] + [(frames * step, y0, "linear")])
        _set(project, clip, sc, [(0, s0 * 1.25, "ease"), (d, s0, "linear")])
    elif name == "Glitch in":
        amount = project.width * 0.035
        frames = _frames(project, d)
        _set(project, clip, x, [(i * step, x0 + (rng.choice((-1, 1)) * amount * rng.random() if i % 2 == 0 else 0), "hold") for i in range(frames)] + [(frames * step, x0, "linear")])
        _set(project, clip, op, [(i * step, o0 * rng.choice((0.2, 1.0, 1.0)), "hold") for i in range(frames)] + [(frames * step, o0, "linear")])
    else:
        raise ValueError(f"Unknown animation: {name}")


# --- beat effects --------------------------------------------------------------------------------------------------------------


def beats_in_clip(project: Project, clip: Clip, kind: str = "beats") -> list[float]:
    """Beat times of the music on the timeline, relative to the start of `clip`, for the time the clip is visible."""
    return [float(b - clip.start) for b in ops.project_beats(project, kind) if clip.start <= b < clip.end]


def _pulse(project: Project, times: list[float], rest: float, peak: float, decay: float) -> list[Item]:
    """Jump from `rest` to `peak` at every time, then fall back (with easing) before the next one."""
    ramp = _frames(project, 0.025) / project.fps  # the rise takes at least a few hundredths of a second
    items: list[Item] = []
    for i, t in enumerate(times):
        room = (times[i + 1] - t - ramp) if i + 1 < len(times) else decay
        fall = max(ramp, min(decay, room))
        items += [(t - ramp, rest, "linear"), (t, peak, "ease"), (t + fall, rest, "linear")]
    return items


def apply_beat_effect(project: Project, clip: Clip, name: str, times: list[float], strength: float = 50.0) -> None:
    """`times`: beat times relative to the clip. `strength`: 1..100."""
    if not times:
        raise ValueError("There are no beats under this clip. Analyze music and put it on the timeline first.")
    t, fps = clip.transform, project.fps
    k = strength / 50.0
    rng = random.Random(clip.id)
    step = 1 / fps
    if name == "Zoom punch":
        _set(project, clip, t.scale, _pulse(project, times, t.scale.value, t.scale.value * (1 + 0.12 * k), 0.22))
    elif name == "Pulse":
        period = (times[-1] - times[0]) / max(1, len(times) - 1) if len(times) > 1 else 0.5
        _set(project, clip, t.scale, _pulse(project, times, t.scale.value, t.scale.value * (1 + 0.06 * k), period))
    elif name == "Shake":
        amount, frames = project.width * 0.012 * k, 6
        for prop in (t.x, t.y, t.rotation):
            _clear(prop)
        xs: list[Item] = []
        ys: list[Item] = []
        rs: list[Item] = []
        for i, b in enumerate(times):
            limit = min(frames, int(((times[i + 1] - b) if i + 1 < len(times) else 1.0) * fps) - 1)
            for f in range(max(0, limit)):
                fade = 1 - f / frames
                xs.append((b + f * step, t.x.value + rng.uniform(-1, 1) * amount * fade, "linear"))
                ys.append((b + f * step, t.y.value + rng.uniform(-1, 1) * amount * fade, "linear"))
                rs.append((b + f * step, t.rotation.value + rng.uniform(-1, 1) * 1.5 * k * fade, "linear"))
            xs.append((b + max(0, limit) * step, t.x.value, "linear"))
            ys.append((b + max(0, limit) * step, t.y.value, "linear"))
            rs.append((b + max(0, limit) * step, t.rotation.value, "linear"))
        _set(project, clip, t.x, xs)
        _set(project, clip, t.y, ys)
        _set(project, clip, t.rotation, rs)
    elif name == "Wobble":
        tilt = 3.0 * k
        _set(project, clip, t.rotation, [(b, t.rotation.value + (tilt if i % 2 == 0 else -tilt), "ease") for i, b in enumerate(times)])
    elif name == "Bounce":
        jump = project.height * 0.03 * k
        _set(project, clip, t.y, _pulse(project, times, t.y.value, t.y.value - jump, 0.25))
    else:
        raise ValueError(f"Unknown effect: {name}")


# --- speed ramps ------------------------------------------------------------------------------------------------------------------


def apply_speed_ramp(project: Project, clip: Clip, name: str, at: float, slow: float = 25.0, fast: float = 300.0) -> None:
    """`at`: the time (seconds from the start of the clip) the ramp is built around. `slow`, `fast`: percent."""
    if clip.type != "media":
        raise ValueError("Only video and audio clips have a speed.")
    if remap.has_map(clip):
        raise ValueError("This clip uses Time remap, which replaces its speed. Turn Time remap off first.")
    speed = clip.transform.speed
    lead, trail = (0.5, 0.6) if name.startswith("Fast") else (0.4, 0.6)
    at = min(max(at, lead), max(lead, clip.duration - trail))  # keep the whole ramp inside the clip if it fits
    step = 1 / project.fps
    if name == "Reset speed":
        speed.keys, speed.value = [], 100.0
    elif name == "Slow-mo dip at playhead":
        _set(project, clip, speed, [(at - 0.40, 100, "ease"), (at - 0.10, slow, "linear"), (at + 0.30, slow, "ease"), (at + 0.60, 100, "linear")])
    elif name == "Fast - slow - fast at playhead":
        _set(project, clip, speed, [(at - 0.50, fast, "ease"), (at, slow, "linear"), (at + 0.25, slow, "ease"), (at + 0.55, fast, "linear")])
    elif name == "Freeze frame at playhead":
        _set(project, clip, speed, [(at - step, 100, "linear"), (at, 0, "linear"), (at + 0.5, 0, "linear"), (at + 0.5 + step, 100, "linear")])
    elif name == "Slow-mo dip on every beat":
        times = beats_in_clip(project, clip)
        if not times:
            raise ValueError("There are no beats under this clip. Analyze music and put it on the timeline first.")
        _set(project, clip, speed, _pulse(project, times, 100.0, slow, 0.22))
    else:
        raise ValueError(f"Unknown speed ramp: {name}")
    if not speed.keys and name != "Reset speed":
        raise ValueError("The ramp does not fit into this clip.")
    ops.clamp_to_source(project, clip)
