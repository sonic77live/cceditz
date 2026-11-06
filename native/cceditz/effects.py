"""Visual effects: what you would otherwise need After Effects plugins for.

An `Effect` (see model.py) sits on a clip, or on an *adjustment layer*, which applies its effects to everything
below it. Every effect has an `amount` and a *window* that decides when it is active:

* ``always``  the whole time,
* ``start`` / ``end``  a burst when the clip begins / ends (transitions),
* ``beats`` / ``hits``  a burst on every beat / strong hit of the analyzed music (perfectly on the frame).

A burst is strongest at the moment itself and fades out over `length` seconds. No keyframes are needed, so one
effect can react to a whole song.

Everything here is deterministic: the picture only depends on the project and the time, so the preview, scrubbing
and the export all show exactly the same thing.

Two kinds of effects:
* *camera* effects (`geo`) move, scale or rotate the layer (shake, twitch, zoom punch, spin, slide, sway),
* *picture* effects change the pixels (RGB split, glitch, glow, blur, color, ...).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient

from .model import Clip, Effect, Project

PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied
WINDOWS = [("always", "All the time"), ("start", "At the start of the clip"), ("end", "At the end of the clip"),
           ("beats", "On every beat"), ("hits", "On every hit")]


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    minimum: float = 0.0
    maximum: float = 100.0
    default: float | str = 50.0
    kind: str = "num"  # num | color | choice
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Spec:
    type: str
    group: str
    info: str
    geo: bool = False
    amount: float = 50.0
    window: str = "always"
    length: float = 0.25
    params: tuple[Param, ...] = ()

    def default(self, name: str):
        return next(p.default for p in self.params if p.name == name)


SPECS: dict[str, Spec] = {}
PIXEL: dict[str, callable] = {}
GEO: dict[str, callable] = {}


def _spec(spec: Spec, fn) -> None:
    SPECS[spec.type] = spec
    (GEO if spec.geo else PIXEL)[spec.type] = fn


def new_effect(type_: str, **changes) -> Effect:
    spec = SPECS[type_]
    effect = Effect(type_, spec.amount, spec.window, spec.length, {})
    for key, value in changes.items():
        if key in ("amount", "window", "length", "enabled"):
            setattr(effect, key, value)
        else:
            effect.params[key] = value
    return effect


def value(effect: Effect, name: str):
    """A parameter of an effect (or its default)."""
    spec = SPECS[effect.type]
    return effect.params.get(name, spec.default(name))


# --- context: the time, the size and the beats of the music ---------------------------------------------------------------------


class Context:
    def __init__(self, project: Project, time: float, width: int, height: int) -> None:
        self.project, self.time, self.width, self.height = project, time, width, height
        self.fps = project.fps
        self.frame = round(time * project.fps)
        self.opaque = True  # False while a see-through layer is being processed
        self._marks: dict[str, np.ndarray] = {}

    def at(self, time: float) -> "Context":
        """The same context at another moment (for the in-between positions of motion blur)."""
        other = Context(self.project, time, self.width, self.height)
        other._marks = self._marks
        other.opaque = self.opaque
        return other

    def marks(self, kind: str) -> np.ndarray:
        """Frame numbers of the beats (or hits) of the music on the timeline."""
        if kind not in self._marks:
            from . import edit_ops as ops

            times = ops.project_beats(self.project, kind)
            self._marks[kind] = np.round(times * self.fps).astype(np.int64)
        return self._marks[kind]


def _hash(*values) -> float:
    """A repeatable pseudo-random number in [0, 1) for the given integers."""
    mask = (1 << 64) - 1
    x = 0x243F6A8885A308D3
    for v in values:
        x ^= (int(v) & 0xFFFFFFFFFFFF) + 0x9E3779B97F4A7C15 + ((x << 6) & mask) + (x >> 2)
        x &= mask
    x ^= x >> 30
    x = (x * 0xBF58476D1CE4E5B9) & mask
    x ^= x >> 27
    x = (x * 0x94D049BB133111EB) & mask
    x ^= x >> 31
    return (x >> 11) / float(1 << 53)


def seed_of(effect: Effect) -> int:
    return int(effect.id.replace("-", "")[:12], 16)


def envelope(effect: Effect, ctx: Context, clip: Clip, local: float) -> float:
    """How strong the effect is right now: 0..1."""
    window, length = effect.window, max(1e-3, effect.length)
    if window == "always":
        return 1.0
    if window == "start":
        return (1 - local / length) ** 2 if local < length else 0.0
    if window == "end":
        remaining = clip.duration - local
        return (1 - remaining / length) ** 2 if remaining < length else 0.0
    marks = ctx.marks("beats" if window == "beats" else "hits")
    if not len(marks):
        return 0.0
    i = int(np.searchsorted(marks, ctx.frame, side="right")) - 1
    if i < 0:
        return 0.0
    since = (ctx.frame - int(marks[i])) / ctx.fps
    return (1 - since / length) ** 2 if since < length else 0.0


# --- helpers for pixels ------------------------------------------------------------------------------------------------------------------
#
# All picture effects work on one numpy array: (height, width, 4) uint8, premultiplied, in the order B, G, R, A.
# The array is copied once when the effects start and converted back once at the end. Effects change it in place
# where they can and use integer math and lookup tables, which are several times faster than floating point.


def to_premultiplied(img: QImage) -> QImage:
    return img if img.format() == PREMULTIPLIED else img.convertToFormat(PREMULTIPLIED)


def view(img: QImage) -> np.ndarray:
    """The pixels of a premultiplied ARGB image as an (h, w, 4) array (shares memory: keep `img` alive while using it)."""
    return np.frombuffer(img.bits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, : img.width()]


def to_image(a: np.ndarray) -> QImage:
    a = np.ascontiguousarray(a, dtype=np.uint8)
    h, w = a.shape[:2]
    return QImage(a.data, w, h, w * 4, PREMULTIPLIED).copy()


def qimg(a: np.ndarray) -> QImage:
    """A QImage looking at the array's memory (no copy). The array must stay alive and contiguous."""
    h, w = a.shape[:2]
    return QImage(a.data, w, h, w * 4, PREMULTIPLIED)


def tidy(a: np.ndarray, ctx: "Context") -> np.ndarray:
    """Premultiplied colors can never be larger than the alpha (only matters for see-through layers)."""
    if not ctx.opaque:
        np.minimum(a[..., :3], a[..., 3:4], out=a[..., :3])
    return a


def blur_image(img: QImage, radius: float) -> QImage:
    """A soft blur of a picture (see blur_array)."""
    if radius < 1.0:
        return img
    return to_image(blur_array(view(to_premultiplied(img)).copy(), radius))


def resized(a: np.ndarray, width: int, height: int, smooth: bool = True) -> np.ndarray:
    """The picture scaled to another size, as a new array."""
    mode = Qt.TransformationMode.SmoothTransformation if smooth else Qt.TransformationMode.FastTransformation
    source = qimg(a)
    scaled = source.scaled(max(1, width), max(1, height), Qt.AspectRatioMode.IgnoreAspectRatio, mode)  # (kept alive until copied)
    return view(scaled).copy()


def blur_array(a: np.ndarray, radius: float) -> np.ndarray:
    """A smooth Gaussian-like blur of a picture array. Big blurs are done on a smaller copy (fast), which is blurred properly
    before it is enlarged, so no blocky steps show; `radius` is about the width of the blur in pixels."""
    if radius < 1.0:
        return a
    from .effects_more import gaussian

    sigma = radius * 0.5
    h, w = a.shape[:2]
    f = max(1, int(sigma / 3))  # the small copy keeps a blur of about 3 pixels, enough to hide its pixels
    small = resized(a, max(1, w // f), max(1, h // f)) if f > 1 else a
    blurred = np.clip(gaussian(small, sigma / f), 0, 255).astype(np.uint8)
    return resized(blurred, w, h) if f > 1 else np.ascontiguousarray(blurred)


_grids: dict[tuple, tuple] = {}


def grid(w: int, h: int):
    """x and y coordinates of every pixel, from -1 to 1 around the center (cached)."""
    key = (w, h)
    if key not in _grids:
        if len(_grids) > 4:
            _grids.clear()
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        _grids[key] = ((xs - w / 2) / (w / 2), (ys - h / 2) / (h / 2))
    return _grids[key]


def gather(a: np.ndarray, src_x: np.ndarray, src_y: np.ndarray) -> np.ndarray:
    """A picture made of the pixels at the given normalized coordinates (-1..1) of `a`."""
    h, w = a.shape[:2]
    ix = np.clip(((src_x + 1) * 0.5 * w).astype(np.int32), 0, w - 1)
    iy = np.clip(((src_y + 1) * 0.5 * h).astype(np.int32), 0, h - 1)
    return a[iy, ix]


def row_shift(a: np.ndarray, shifts: np.ndarray) -> np.ndarray:
    """Every row moved sideways by its own amount (pixels, wraps around)."""
    h, w = a.shape[:2]
    index = (np.arange(w)[None, :] - np.round(shifts).astype(np.int64)[:, None]) % w
    return a[np.arange(h)[:, None], index]


_noise_banks: dict[tuple, list[np.ndarray]] = {}


def noise_tile(w: int, h: int, frame: int, seed: int) -> np.ndarray:
    """Film-grain noise (int8, around 0) for a frame. A few tiles are made once and mixed and flipped per frame."""
    key = (w, h)
    if key not in _noise_banks:
        if len(_noise_banks) > 3:
            _noise_banks.clear()
        rng = np.random.default_rng(12345)
        _noise_banks[key] = [np.clip(rng.normal(0, 45, (h, w)), -127, 127).astype(np.int8) for _ in range(6)]
    bank = _noise_banks[key]
    pick = int(_hash(seed, frame) * 24)
    tile = bank[pick % len(bank)]
    if (pick // len(bank)) % 2:
        tile = tile[::-1]
    if pick % 3 == 0:
        tile = tile[:, ::-1]
    return tile


def _qcolor(text) -> QColor:
    c = QColor(str(text))
    return c if c.isValid() else QColor("white")


def _amount(e: Effect, env: float) -> float:
    return e.amount / 100.0 * env


def _luma(a: np.ndarray) -> np.ndarray:
    """Brightness of every pixel, uint16 0..255."""
    return (a[..., 0].astype(np.uint16) * 29 + a[..., 1].astype(np.uint16) * 150 + a[..., 2].astype(np.uint16) * 77) >> 8


def _blend_toward(a: np.ndarray, target: np.ndarray, amount: float, ctx: "Context") -> np.ndarray:
    """Moves the colors of `a` toward `target` (int16, same shape as the colors, or broadcastable) by `amount` (0..1)."""
    q = int(round(min(1.0, max(0.0, amount)) * 256))
    rgb = a[..., :3].astype(np.int32)  # (32 bit: the products below do not fit in 16)
    rgb += ((target.astype(np.int32) - rgb) * q) >> 8
    a[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return tidy(a, ctx)


def _lut_apply(a: np.ndarray, lut: np.ndarray) -> np.ndarray:
    a[..., :3] = lut[a[..., :3]]
    return a


# --- camera effects: return (dx, dy, scale, rotation); dx, dy as a fraction of the picture width -----------------------------------------


def _noise(seed: int, axis: int, t: float, speed: float) -> float:
    """Smooth random movement between -1 and 1."""
    phase = 2 * math.pi
    return (math.sin(phase * (speed * t * (1 + 0.31 * axis) + _hash(seed, axis, 1))) +
            0.5 * math.sin(phase * (2.3 * speed * t + _hash(seed, axis, 2)))) / 1.5


def geo_shake(e, env, ctx):
    amt, seed, speed = _amount(e, env), seed_of(e), value(e, "speed")
    amp = 0.03 * amt
    rot = _noise(seed, 2, ctx.time, speed) * amt * 5 * value(e, "rotate") / 100
    return (_noise(seed, 0, ctx.time, speed) * amp, _noise(seed, 1, ctx.time, speed) * amp,
            1 + amp * 2.4 + abs(rot) * 0.032, rot)  # zoomed in a little so the edges never show


def geo_twitch(e, env, ctx):
    amt, seed = _amount(e, env), seed_of(e)
    step = int(ctx.time * value(e, "rate"))
    if _hash(seed, step, 0) > 0.65:
        return 0.0, 0.0, 1.0, 0.0
    r = lambda i: _hash(seed, step, i) * 2 - 1
    return r(1) * 0.05 * amt, r(2) * 0.05 * amt, 1 + (0.06 + 0.1 * abs(r(3))) * amt, r(4) * 5 * amt


def geo_zoom(e, env, ctx):
    amt = _amount(e, env)
    return 0.0, 0.0, (1 + 0.6 * amt) if value(e, "mode") == "In" else 1 / (1 + 0.6 * amt), 0.0


def geo_spin(e, env, ctx):
    sign = 1 if value(e, "direction") == "Clockwise" else -1
    return 0.0, 0.0, 1.0, sign * 3.6 * e.amount * env


def geo_slide(e, env, ctx):
    a, amt = math.radians(value(e, "angle")), _amount(e, env)
    return math.cos(a) * amt, math.sin(a) * amt, 1.0, 0.0


def geo_sway(e, env, ctx):
    rot = math.sin(2 * math.pi * value(e, "speed") * ctx.time) * _amount(e, env) * 8
    return 0.0, 0.0, 1 + 0.03 * _amount(e, env) + abs(rot) * 0.032, rot


# --- picture effects ----------------------------------------------------------------------------------------------------------------------
# Each takes the picture array `a`, the effect, its current strength `env` (0..1) and the context, and returns the picture.


def fx_rgb_split(a, e, env, ctx):
    amt = _amount(e, env) * 0.025 * a.shape[1]
    if amt < 0.4:
        return a
    angle = math.radians(value(e, "angle"))
    dx, dy = round(math.cos(angle) * amt), round(math.sin(angle) * amt)
    red = np.roll(a[..., 2], (dy, dx), axis=(0, 1))
    blue = np.roll(a[..., 0], (-dy, -dx), axis=(0, 1))
    if not ctx.opaque:
        a[..., 3] = np.maximum(a[..., 3], np.maximum(np.roll(a[..., 3], (dy, dx), axis=(0, 1)), np.roll(a[..., 3], (-dy, -dx), axis=(0, 1))))
    a[..., 2], a[..., 0] = red, blue
    return tidy(a, ctx)


def fx_glitch(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.02:
        return a
    step, seed = int(ctx.time * 12), seed_of(e)
    h, w = a.shape[:2]
    for i in range(int(2 + amt * 10)):
        y = int(_hash(seed, step, i, 0) * h)
        band = int(h * (0.01 + 0.07 * _hash(seed, step, i, 1))) + 2
        a[y : y + band] = np.roll(a[y : y + band], int((_hash(seed, step, i, 2) - 0.5) * 2 * w * 0.18 * amt), axis=1)
        if _hash(seed, step, i, 3) < 0.4:  # split the colors in this band
            shift = int(w * 0.02 * amt) + 1
            a[y : y + band, :, 2] = np.roll(a[y : y + band, :, 2], shift, axis=1)
            a[y : y + band, :, 0] = np.roll(a[y : y + band, :, 0], -shift, axis=1)
    return a


def _add_noise(a: np.ndarray, noise: np.ndarray, strength: float, ctx: "Context") -> np.ndarray:
    """Adds the noise (int8) to the colors: `strength` 0..1."""
    k = int(strength * 256)
    delta = (noise.astype(np.int16) * k) >> 8
    rgb = a[..., :3].astype(np.int16) + delta[..., None]
    a[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return tidy(a, ctx)


def fx_vhs(a, e, env, ctx):
    amt = _amount(e, env)
    h, w = a.shape[:2]
    shifts = np.sin(np.arange(h) * 0.07 + ctx.time * 9) * w * 0.004 * amt
    shifts += (np.arange(h) % 97 < 3) * np.sin(ctx.time * 13) * w * 0.02 * amt  # a band that tears now and then
    out = row_shift(a, shifts)
    bleed = int(round(w * 0.004 * amt)) + 1
    out[..., 2] = np.roll(out[..., 2], bleed, axis=1)
    out[..., 0] = np.roll(out[..., 0], -bleed, axis=1)
    keep = 256 - int(0.28 * amt * 256)
    out[::2, :, :3] = (out[::2, :, :3].astype(np.uint16) * keep >> 8).astype(np.uint8)  # scan lines
    return _add_noise(out, noise_tile(w, h, ctx.frame, seed_of(e)), 0.3 * amt, ctx)


_overlays: dict[tuple, QImage] = {}


def _overlay(key: tuple, make) -> QImage:
    """A cached full-size image that effects paint over the picture (vignette, grain)."""
    if key not in _overlays:
        if len(_overlays) > 24:
            _overlays.clear()
        _overlays[key] = make()
    return _overlays[key]


def _paint_over(a: np.ndarray, image: QImage, opacity: float, ctx: "Context", offset: tuple[int, int] = (0, 0)) -> np.ndarray:
    """Draws `image` onto the picture (only where the picture is not transparent) with Qt: fast."""
    target = qimg(a)
    p = QPainter(target)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
    p.setOpacity(min(1.0, max(0.0, opacity)))
    p.drawImage(-offset[0], -offset[1], image)
    p.end()
    return a


GRAIN_MARGIN = 96


def fx_grain(a, e, env, ctx):
    h, w = a.shape[:2]
    amt = _amount(e, env)
    seed = seed_of(e)
    pick = int(_hash(seed, ctx.frame) * 3)
    offset = (int(_hash(seed, ctx.frame, 1) * GRAIN_MARGIN), int(_hash(seed, ctx.frame, 2) * GRAIN_MARGIN))

    def tile(sign: int) -> QImage:  # bigger than the picture: a different part of it is used every frame
        tw, th = w + GRAIN_MARGIN, h + GRAIN_MARGIN
        noise = noise_tile(tw, th, pick, 7).astype(np.int16)
        alpha = np.clip(noise * sign, 0, 127).astype(np.uint8) * 2
        out = np.zeros((th, tw, 4), dtype=np.uint8)
        out[..., :3] = (255 * alpha[..., None] // 255).astype(np.uint8) if sign > 0 else 0  # premultiplied white or black
        out[..., 3] = alpha
        return QImage(out.data, tw, th, tw * 4, PREMULTIPLIED).copy()

    _paint_over(a, _overlay(("grain+", w, h, pick), lambda: tile(1)), amt * 0.9, ctx, offset)
    return _paint_over(a, _overlay(("grain-", w, h, pick), lambda: tile(-1)), amt * 0.9, ctx, offset)


def fx_vignette(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    soft = float(value(e, "softness"))

    def make() -> QImage:
        gx, gy = grid(w, h)
        r = np.sqrt(gx * gx + gy * gy) / math.sqrt(2)
        alpha = (np.clip((r - 0.25) / (0.75 * (soft / 100 + 0.2)), 0, 1) ** 2 * 255).astype(np.uint8)
        out = np.zeros((h, w, 4), dtype=np.uint8)  # black with the mask as alpha (premultiplied: the colors stay 0)
        out[..., 3] = alpha
        return QImage(out.data, w, h, w * 4, PREMULTIPLIED).copy()

    return _paint_over(a, _overlay(("vignette", w, h, soft), make), amt, ctx)


def fx_glow(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    h, w = a.shape[:2]
    # work on a quarter-size copy: the glow is soft anyway
    small = resized(a, w // 4, h // 4)
    threshold = int(value(e, "threshold") / 100 * 255)
    lum = small[..., :3].max(axis=2).astype(np.int16)
    bright = np.clip((lum - threshold) * 255 // max(1, 255 - threshold), 0, 255).astype(np.uint16)
    small[..., :] = (small.astype(np.uint16) * bright[..., None] >> 8).astype(np.uint8)
    soft = blur_array(small, value(e, "radius") / 100 * w * 0.25 / 4)
    big = resized(soft, w, h)
    k = min(512, int(amt * 2.2 * 256))
    a[...] = np.minimum(a.astype(np.uint16) + (big.astype(np.uint32) * k >> 8), 255).astype(np.uint8)
    return a


def fx_blur(a, e, env, ctx):
    return blur_array(a, _amount(e, env) * 0.05 * a.shape[1])


def _accumulate(a: np.ndarray, copies: list[tuple[float, float, float]], center: QPointF) -> np.ndarray:
    """Averages several copies of the picture, each drawn with (scale, dx, dy)."""
    source = qimg(a)
    out = source.copy()
    p = QPainter(out)
    for i, (scale, dx, dy) in enumerate(copies, start=1):
        p.setOpacity(1 / (i + 1))
        p.save()
        p.translate(center.x() + dx, center.y() + dy)
        p.scale(scale, scale)
        p.translate(-center.x(), -center.y())
        p.drawImage(0, 0, source)
        p.restore()
    p.end()
    return view(out).copy()


def fx_zoom_blur(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.02:
        return a
    steps, top = 10, 1 + 0.3 * amt
    return _accumulate(a, [(1 + (top - 1) * i / steps, 0, 0) for i in range(1, steps + 1)], QPointF(a.shape[1] / 2, a.shape[0] / 2))


def fx_motion_blur(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.02:
        return a
    angle, reach, steps = math.radians(value(e, "angle")), 0.12 * amt * a.shape[1], 10
    return _accumulate(a, [(1.0, math.cos(angle) * reach * (i / steps - 0.5), math.sin(angle) * reach * (i / steps - 0.5))
                           for i in range(1, steps + 1)], QPointF(0, 0))


def fx_pixelate(a, e, env, ctx):
    block = int(_amount(e, env) * 0.08 * a.shape[1])
    if block < 2:
        return a
    h, w = a.shape[:2]
    return resized(resized(a, w // block, h // block, smooth=False), w, h, smooth=False)


def fx_color(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    x = np.arange(256, dtype=np.float32)
    contrast = 1 + value(e, "contrast") / 100
    bright = value(e, "brightness") * 2.55

    def lut(offset: float) -> np.ndarray:
        graded = np.clip((x + bright + offset - 128) * contrast + 128, 0, 255)
        return np.clip(x + (graded - x) * amt, 0, 255).astype(np.uint8)

    temperature, tint = value(e, "temperature") * 0.6, value(e, "tint") * 0.5
    # one contiguous plane per color is much faster to work on than the interleaved picture
    planes = [lut(-temperature)[np.ascontiguousarray(a[..., 0])], lut(tint)[np.ascontiguousarray(a[..., 1])],
              lut(temperature)[np.ascontiguousarray(a[..., 2])]]
    sat = value(e, "saturation") / 100 * amt
    if abs(sat) > 0.005:
        s = int(round((1 + sat) * 256))
        if s <= 256:  # less color: blend each plane with the gray (all products fit in 16 bits)
            gray = (planes[0].astype(np.uint16) * 29 + planes[1].astype(np.uint16) * 150 + planes[2].astype(np.uint16) * 77) >> 8
            planes = [((gray * (256 - s) + p.astype(np.uint16) * s) >> 8).astype(np.uint8) for p in planes]
        else:  # more color: push each plane away from the gray
            gray = ((planes[0].astype(np.int32) * 29 + planes[1].astype(np.int32) * 150 + planes[2].astype(np.int32) * 77) >> 8)
            planes = [np.clip(gray + (((p.astype(np.int32) - gray) * s) >> 8), 0, 255).astype(np.uint8) for p in planes]
    for i, plane in enumerate(planes):
        a[..., i] = plane
    return tidy(a, ctx)


def fx_bw(a, e, env, ctx):
    return _blend_toward(a, np.repeat(_luma(a)[..., None], 3, axis=2), _amount(e, env), ctx)


def fx_invert(a, e, env, ctx):
    return _blend_toward(a, a[..., 3:4].astype(np.int16) - a[..., :3].astype(np.int16), _amount(e, env), ctx)


def fx_hue(a, e, env, ctx):
    angle = math.radians(value(e, "hue"))
    c, s = math.cos(angle), math.sin(angle)
    # rotation of the color plane in YIQ space (the matrix works on R, G, B; the array order is B, G, R)
    m = np.array([[0.299 + 0.701 * c + 0.168 * s, 0.587 - 0.587 * c + 0.330 * s, 0.114 - 0.114 * c - 0.497 * s],
                  [0.299 - 0.299 * c - 0.328 * s, 0.587 + 0.413 * c + 0.035 * s, 0.114 - 0.114 * c + 0.292 * s],
                  [0.299 - 0.300 * c + 1.250 * s, 0.587 - 0.588 * c - 1.050 * s, 0.114 + 0.886 * c - 0.203 * s]], dtype=np.float32)
    rgb = a[..., 2::-1].astype(np.float32) @ m.T
    return _blend_toward(a, rgb[..., ::-1], _amount(e, env), ctx)


def fx_duotone(a, e, env, ctx):
    dark, light = _qcolor(value(e, "shadows")), _qcolor(value(e, "highlights"))
    lo = np.array([dark.blue(), dark.green(), dark.red()], dtype=np.float32)
    hi = np.array([light.blue(), light.green(), light.red()], dtype=np.float32)
    palette = (lo + (hi - lo) * (np.arange(256, dtype=np.float32)[:, None] / 255)).astype(np.int16)
    target = palette[_luma(a)]
    if not ctx.opaque:
        target = target.astype(np.int32) * a[..., 3:4] // 255
    return _blend_toward(a, target, _amount(e, env), ctx)


def fx_posterize(a, e, env, ctx):
    step = 255.0 / max(2, int(value(e, "levels")) - 1)
    lut = (np.round(np.arange(256) / step) * step).clip(0, 255).astype(np.int16)
    return _blend_toward(a, lut[a[..., :3]], _amount(e, env), ctx)


def fx_sharpen(a, e, env, ctx):
    soft = blur_array(a, 4)
    sharp = a[..., :3].astype(np.int16) * 2 - soft[..., :3].astype(np.int16)  # original + (original - blurred)
    return _blend_toward(a, sharp, min(1.0, _amount(e, env) * 2.0), ctx)


def fx_flash(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    if amt < 0.01:
        return a
    target = qimg(a)
    p = QPainter(target)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)  # only where the layer is not transparent
    color = _qcolor(value(e, "color"))
    color.setAlphaF(amt)
    p.fillRect(target.rect(), color)
    p.end()
    return a


def fx_strobe(a, e, env, ctx):
    on = int(ctx.time * value(e, "rate") * 2) % 2 == 0
    return fx_flash(a, e, env if on else 0.0, ctx)


def fx_flicker(a, e, env, ctx):
    gain = int((1 - 0.6 * _amount(e, env) * _hash(seed_of(e), ctx.frame)) * 256)
    a[..., :3] = (a[..., :3].astype(np.uint16) * gain >> 8).astype(np.uint8)
    return a


def fx_letterbox(a, e, env, ctx):
    bar = int(a.shape[0] * 0.14 * min(1.0, _amount(e, env)))
    if bar < 1:
        return a
    a[:bar] = (0, 0, 0, 255)
    a[-bar:] = (0, 0, 0, 255)
    return a


def fx_wave(a, e, env, ctx):
    h, w = a.shape[:2]
    phase = np.arange(h) / h * value(e, "frequency") * 2 * math.pi + ctx.time * value(e, "speed") * 2 * math.pi
    return row_shift(a, np.sin(phase) * _amount(e, env) * 0.03 * w)


def fx_bulge(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.02:
        return a
    gx, gy = grid(a.shape[1], a.shape[0])
    r2 = (gx * gx + gy * gy) / 2
    factor = 1 - 0.7 * amt * (1 - r2)
    return gather(a, gx * factor, gy * factor)


def fx_shockwave(a, e, env, ctx):
    amt = e.amount / 100
    if e.window == "always":
        progress = (ctx.time * 0.6) % 1.0
    else:
        if env <= 0.001:
            return a
        progress = 1 - math.sqrt(env)
    gx, gy = grid(a.shape[1], a.shape[0])
    r = np.sqrt(gx * gx + gy * gy) + 1e-6
    d = (r - progress * 1.6) / 0.18
    push = np.exp(-d * d) * np.sin(d * math.pi) * amt * 0.22 * (1 - progress)
    return gather(a, gx * (1 + push / r), gy * (1 + push / r))


def fx_light_leak(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    if amt < 0.01:
        return a
    out = qimg(a).copy()
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    h, w = a.shape[:2]
    base = _qcolor(value(e, "color"))
    for i in range(3):
        cx = (0.5 + 0.55 * math.sin(ctx.time * 0.7 + i * 2.1)) * w
        cy = (0.5 + 0.45 * math.cos(ctx.time * 0.5 + i * 1.3)) * h
        gradient = QRadialGradient(QPointF(cx, cy), w * (0.45 + 0.15 * i))
        c = QColor(base)
        c.setHsv((c.hue() + i * 25) % 360, c.saturation(), c.value())
        c.setAlphaF(0.75 * amt)
        gradient.setColorAt(0, c)
        c.setAlpha(0)
        gradient.setColorAt(1, c)
        p.fillRect(0, 0, w, h, gradient)
    p.end()
    return view(out).copy()


def fx_mirror(a, e, env, ctx):
    if env < 0.01:
        return a
    h, w = a.shape[:2]
    mode = value(e, "mode")
    if mode == "Left to right":
        a[:, w - w // 2 :] = a[:, : w // 2][:, ::-1]
    elif mode == "Right to left":
        a[:, : w // 2] = a[:, w - w // 2 :][:, ::-1]
    elif mode == "Top to bottom":
        a[h - h // 2 :] = a[: h // 2][::-1]
    elif mode == "Bottom to top":
        a[: h // 2] = a[h - h // 2 :][::-1]
    else:  # four-way
        a[:, w - w // 2 :] = a[:, : w // 2][:, ::-1]
        a[h - h // 2 :] = a[: h // 2][::-1]
    return a


# --- the catalog ------------------------------------------------------------------------------------------------------------------------

_ANGLE = Param("angle", "Angle", 0, 360, 0)
_SPEED = Param("speed", "Speed", 0.2, 40, 14)
_COLOR_WHITE = Param("color", "Color", kind="color", default="#ffffff")

_spec(Spec("Shake", "Camera", "Handheld camera shake. Put it on the beat for a hit.", True, 40, "beats", 0.3,
           (_SPEED, Param("rotate", "Tilt", 0, 100, 40))), geo_shake)
_spec(Spec("Twitch", "Camera", "Jumps to random positions, sizes and angles.", True, 50, "hits", 0.2,
           (Param("rate", "Jumps per second", 2, 30, 12),)), geo_twitch)
_spec(Spec("Zoom", "Camera", "Zoom punch. On the beat, it hits and settles.", True, 45, "beats", 0.22,
           (Param("mode", "Direction", kind="choice", default="In", choices=("In", "Out")),)), geo_zoom)
_spec(Spec("Spin", "Camera", "Rotates the picture (100 = one turn).", True, 50, "start", 0.3,
           (Param("direction", "Direction", kind="choice", default="Clockwise", choices=("Clockwise", "Counter-clockwise")),)), geo_spin)
_spec(Spec("Slide", "Camera", "Pushes the picture sideways: a whip pan.", True, 60, "start", 0.25, (_ANGLE,)), geo_slide)
_spec(Spec("Sway", "Camera", "A slow rocking.", True, 40, "always", 0.25, (Param("speed", "Speed", 0.1, 8, 0.8),)), geo_sway)

_spec(Spec("Mirror", "Distort", "Mirrors one half onto the other.", False, 100, "always", 0.25,
           (Param("mode", "Mode", kind="choice", default="Left to right",
                  choices=("Left to right", "Right to left", "Top to bottom", "Bottom to top", "Four-way")),)), fx_mirror)
_spec(Spec("Wave", "Distort", "Wobbles the picture like water.", False, 40, "always", 0.25,
           (Param("frequency", "Waves", 1, 40, 8), Param("speed", "Speed", 0, 8, 1.5))), fx_wave)
_spec(Spec("Bulge", "Distort", "A fisheye lens.", False, 50, "beats", 0.25), fx_bulge)
_spec(Spec("Shockwave", "Distort", "A ring that ripples out from the center.", False, 60, "beats", 0.5), fx_shockwave)
_spec(Spec("Pixelate", "Distort", "Big square pixels.", False, 40, "hits", 0.2), fx_pixelate)

_spec(Spec("Blur", "Blur", "Softens the picture.", False, 40, "always", 0.25), fx_blur)
_spec(Spec("Zoom blur", "Blur", "Radial blur: speed lines from the center.", False, 60, "start", 0.3), fx_zoom_blur)
_spec(Spec("Motion blur", "Blur", "Blur in one direction.", False, 60, "start", 0.3, (_ANGLE,)), fx_motion_blur)

_spec(Spec("RGB split", "Glitch", "Red and blue drift apart (chromatic aberration).", False, 50, "hits", 0.2, (_ANGLE,)), fx_rgb_split)
_spec(Spec("Glitch", "Glitch", "Torn slices and shifted colors.", False, 50, "hits", 0.25), fx_glitch)
_spec(Spec("VHS", "Glitch", "Old tape: scan lines, color bleed, noise.", False, 55, "always", 0.25), fx_vhs)
_spec(Spec("Film grain", "Glitch", "Grainy film noise.", False, 35, "always", 0.25), fx_grain)
_spec(Spec("Flicker", "Glitch", "Random brightness flicker.", False, 40, "always", 0.25), fx_flicker)

_spec(Spec("Glow", "Light", "Bright parts bloom.", False, 50, "always", 0.25,
           (Param("threshold", "Threshold", 0, 95, 55), Param("radius", "Radius", 1, 30, 10))), fx_glow)
_spec(Spec("Flash", "Light", "A flash of color over the picture.", False, 60, "beats", 0.12, (_COLOR_WHITE,)), fx_flash)
_spec(Spec("Strobe", "Light", "Blinking color.", False, 40, "always", 0.25,
           (_COLOR_WHITE, Param("rate", "Blinks per second", 1, 30, 8))), fx_strobe)
_spec(Spec("Light leak", "Light", "Warm light washing over the picture.", False, 55, "always", 0.25,
           (Param("color", "Color", kind="color", default="#ff7a1a"),)), fx_light_leak)
_spec(Spec("Vignette", "Light", "Darkens the corners.", False, 55, "always", 0.25,
           (Param("softness", "Softness", 0, 100, 50),)), fx_vignette)
_spec(Spec("Letterbox", "Light", "Black cinema bars.", False, 100, "always", 0.25), fx_letterbox)

_spec(Spec("Color grade", "Color", "Brightness, contrast, saturation and a color cast.", False, 100, "always", 0.25,
           (Param("brightness", "Brightness", -100, 100, 0), Param("contrast", "Contrast", -100, 100, 20),
            Param("saturation", "Saturation", -100, 100, 15), Param("temperature", "Warm / cool", -100, 100, 0),
            Param("tint", "Green / magenta", -100, 100, 0))), fx_color)
_spec(Spec("Black & white", "Color", "Removes the color.", False, 100, "always", 0.25), fx_bw)
_spec(Spec("Invert", "Color", "Negative colors.", False, 100, "hits", 0.12), fx_invert)
_spec(Spec("Hue shift", "Color", "Rotates all colors.", False, 100, "always", 0.25, (Param("hue", "Hue", 0, 360, 180),)), fx_hue)
_spec(Spec("Duotone", "Color", "Two-color look.", False, 100, "always", 0.25,
           (Param("shadows", "Shadows", kind="color", default="#12002e"), Param("highlights", "Highlights", kind="color", default="#ff3ea5"))), fx_duotone)
_spec(Spec("Posterize", "Color", "Fewer colors.", False, 100, "always", 0.25, (Param("levels", "Levels", 2, 16, 5),)), fx_posterize)
_spec(Spec("Sharpen", "Color", "Crisper edges.", False, 40, "always", 0.25), fx_sharpen)

GROUPS = ["Camera", "Glitch", "Light", "Blur", "Distort", "Color"]


# --- applying effects ------------------------------------------------------------------------------------------------------------------


def active(effects: list[Effect]) -> list[Effect]:
    return [e for e in effects if e.enabled and e.type in SPECS]


def at_time(effect: Effect, local: float) -> Effect:
    """The effect with its amount and parameters as animated at `local` seconds into the clip."""
    if not effect.keys and not effect.pkeys:
        return effect
    from .animation import color_at, value_at
    from .model import Prop

    changes = {}
    if effect.keys:
        changes["amount"] = value_at(Prop(effect.amount, effect.keys), local)
    animated = {n: ks for n, ks in effect.pkeys.items() if ks}
    if animated:
        params = dict(effect.params)
        kinds = {p.name: p.kind for p in SPECS[effect.type].params}
        for name, keys in animated.items():
            if kinds.get(name) == "color":
                params[name] = color_at(keys, local, str(params.get(name, "#ffffff")))
            else:
                params[name] = value_at(Prop(float(params.get(name, 0.0)), keys), local)
        changes["params"] = params
    return replace(effect, **changes)


def geometry(effects: list[Effect], ctx: Context, clip: Clip, local: float) -> tuple[float, float, float, float]:
    """The combined camera effects: (dx, dy, scale, rotation)."""
    dx = dy = rot = 0.0
    scale = 1.0
    for e in active(effects):
        if not SPECS[e.type].geo:
            continue
        env = envelope(e, ctx, clip, local)
        if env > 0.001:
            a, b, s, r = GEO[e.type](at_time(e, local), env, ctx)
            dx, dy, scale, rot = dx + a, dy + b, scale * s, rot + r
    return dx, dy, scale, rot


def pixel_load(project: Project, time: float) -> int:
    """How many picture effects are on the layers visible at `time` (a measure of how heavy a frame is)."""
    return sum(len([e for e in active(c.effects) if not SPECS[e.type].geo]) for c in project.clips() if c.start <= time < c.end)


def has_pixel_effects(effects: list[Effect]) -> bool:
    return any(not SPECS[e.type].geo for e in active(effects))


def apply_pixel(img: QImage, effects: list[Effect], ctx: Context, clip: Clip, local: float) -> QImage:
    """Runs all picture effects in order. The picture is premultiplied ARGB."""
    img = to_premultiplied(img)
    todo = []
    for e in active(effects):
        if SPECS[e.type].geo:
            continue
        env = envelope(e, ctx, clip, local)
        if env > 0.001 or e.window == "always":
            todo.append((at_time(e, local), env))
    if not todo:
        return img
    a = view(img).copy()  # the one copy: the effects change it in place
    ctx.opaque = bool((a[..., 3] == 255).all())
    for e, env in todo:
        a = np.ascontiguousarray(PIXEL[e.type](a, e, env, ctx))
    return to_image(a)


# the second half of the catalog (registers itself)
from . import effects_more  # noqa: E402,F401
