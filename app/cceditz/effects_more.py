"""The second half of the effect catalog: the things you would otherwise buy plugins for.

Color (Levels, Curves, Color balance, Vibrance, Fill), true Gaussian blur, Stylize (drop shadow, outline, long shadow, halftone,
scanlines, bloom, lens aberration), Transition (linear / radial / iris wipes: animate the Amount), Keying (color key and AI
background removal for video) and clean Overlays (lens flare, anamorphic streaks, dust and scratches, film burn, bokeh, fractal noise,
gradient ramp, border, camcorder viewfinder).

Same rules as effects.py: a picture effect gets the layer as a premultiplied BGRA numpy array and returns it, and everything is
deterministic (it only depends on the project and the time), so preview and export agree.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient

from . import effects as E
from .effects import Param, Spec, _amount, _hash, _qcolor, qimg, resized, seed_of, to_image, value, view

# --- helpers --------------------------------------------------------------------------------------------------------------


def bgr(color) -> np.ndarray:
    c = _qcolor(color)
    return np.array([c.blue(), c.green(), c.red()], dtype=np.float32)


def _blend_in(a: np.ndarray, rgb: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Moves the colors toward `rgb` (float, B G R) by `weight` (h, w, 0..1)."""
    cur = a[..., :3].astype(np.float32)
    a[..., :3] = np.clip(cur + (rgb - cur) * weight[..., None], 0, 255).astype(np.uint8)
    return a


def _plane_lut(a: np.ndarray, luts, ctx=None) -> np.ndarray:
    """Applies one lookup table (or one per channel, B G R) to the colors. On a see-through picture the table is applied to the real
    (not premultiplied) colors, so lifting the blacks cannot make a color brighter than its own alpha."""
    if isinstance(luts, np.ndarray) and luts.ndim == 1:
        luts = [luts, luts, luts]
    if ctx is not None and not ctx.opaque:
        rgb = np.clip(_unpremultiplied(a, ctx), 0, 255).astype(np.uint8)
        out = np.stack([luts[i][rgb[..., i]] for i in range(3)], axis=2).astype(np.float32)
        a[..., :3] = _premultiply(out, a[..., 3])
        return a
    for i in range(3):
        a[..., i] = luts[i][np.ascontiguousarray(a[..., i])]
    return a


def _unpremultiplied(a: np.ndarray, ctx=None) -> np.ndarray:
    """B G R of the picture as if it were not premultiplied (float, 0..255). Opaque pictures need no division."""
    if ctx is not None and ctx.opaque:
        return a[..., :3].astype(np.float32)
    alpha = np.maximum(a[..., 3:4].astype(np.float32), 1.0)
    return np.minimum(a[..., :3].astype(np.float32) * 255.0 / alpha, 255.0)


def _premultiply(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    return np.clip(rgb * (alpha[..., None].astype(np.float32) / 255.0), 0, 255).astype(np.uint8)


def box_blur(a: np.ndarray, radius: int, axis: int) -> np.ndarray:
    """A box blur of a float array along one axis (cumulative sums: fast for any radius)."""
    if radius < 1:
        return a
    n = a.shape[axis]
    pad = [(0, 0)] * a.ndim
    pad[axis] = (radius + 1, radius)
    padded = np.pad(a, pad, mode="edge")
    sums = np.cumsum(padded, axis=axis, dtype=np.float64)
    hi = np.take(sums, np.arange(2 * radius + 1, 2 * radius + 1 + n), axis=axis)
    lo = np.take(sums, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * radius + 1)).astype(np.float32)


def gaussian(a: np.ndarray, sigma: float, horizontal: bool = True, vertical: bool = True) -> np.ndarray:
    """A Gaussian-like blur (three box passes) of a float array (h, w) or (h, w, c)."""
    if sigma < 0.4:
        return a
    width = max(1, int(round(math.sqrt(4 * sigma * sigma + 1))))
    r = (width - 1) // 2
    out = a.astype(np.float32)
    if r < 1:
        return out
    for _ in range(3):
        if horizontal:
            out = box_blur(out, r, 1)
        if vertical:
            out = box_blur(out, r, 0)
    return out


def _shift(a: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """The array moved by (dx, dy) pixels, the uncovered part filled with zeros."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    if abs(dx) >= w or abs(dy) >= h:
        return out
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def dilate_line(alpha: np.ndarray, dx: float, dy: float, length: int) -> np.ndarray:
    """The maximum over `length` steps of (dx, dy): grows shapes along a line (doubling, so a few passes are enough)."""
    out = alpha
    total, covered = length + 1, 1
    while covered < total:
        step = min(covered, total - covered)
        out = np.maximum(out, _shift(out, int(round(dx * step)), int(round(dy * step))))
        covered += step
    return out


def _under(a: np.ndarray, color: np.ndarray, alpha: np.ndarray, ctx) -> np.ndarray:
    """Paints `color` with the (float 0..1) `alpha` behind the layer."""
    inverse = 1.0 - a[..., 3].astype(np.float32) / 255.0
    cover = alpha * inverse
    a[..., :3] = np.clip(a[..., :3].astype(np.float32) + color * cover[..., None], 0, 255).astype(np.uint8)
    a[..., 3] = np.clip(a[..., 3].astype(np.float32) + cover * 255.0, 0, 255).astype(np.uint8)
    ctx.opaque = False
    return a


def _scale(ctx, a: np.ndarray) -> float:
    """Pixels of the picture per pixel of a 1920-wide frame: sizes in the effects are given for 1920."""
    return a.shape[1] / 1920.0


def _screen(a: np.ndarray, layer: np.ndarray, strength: float, ctx) -> np.ndarray:
    """Adds light (a float B G R array, 0..255) to the picture, like a screen blend. On a see-through layer the light also
    shows outside the shape (the alpha grows with it), so glows and flares are not cut off at the edge of the layer."""
    cur = a[..., :3].astype(np.float32)
    add = layer * strength * (1 - cur / 255.0)
    if not ctx.opaque:
        alpha = a[..., 3].astype(np.float32)
        glow = np.minimum(add.max(axis=2), 255.0)
        new_alpha = np.maximum(alpha, glow)
        a[..., :3] = np.clip(cur + add, 0, 255).astype(np.uint8)
        a[..., 3] = new_alpha.astype(np.uint8)
        return a
    a[..., :3] = np.clip(cur + add, 0, 255).astype(np.uint8)
    return E.tidy(a, ctx)


# --- Color --------------------------------------------------------------------------------------------------------------------


def fx_levels(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    x = np.arange(256, dtype=np.float32)
    lo, hi = float(value(e, "in_black")), max(float(value(e, "in_white")), float(value(e, "in_black")) + 1)
    ob, ow = float(value(e, "out_black")), float(value(e, "out_white"))
    y = np.clip((x - lo) / (hi - lo), 0, 1) ** (1 / max(0.05, float(value(e, "gamma"))))
    graded = ob + y * (ow - ob)
    lut = np.clip(x + (graded - x) * amt, 0, 255).astype(np.uint8)
    return _plane_lut(a, lut, ctx)


def fx_curves(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    knots_x = np.array([0, 64, 128, 192, 255], dtype=np.float32)
    shift = np.array([value(e, n) for n in ("blacks", "shadows", "midtones", "highlights", "whites")], dtype=np.float32) * 0.64
    x = np.arange(256, dtype=np.float32)
    line = np.interp(x, knots_x, knots_x + shift)
    kernel = np.ones(41, dtype=np.float32) / 41  # rounds the corners of the polyline into a smooth curve
    padded = np.concatenate([np.full(20, line[0]), line, np.full(20, line[-1])])
    smooth = np.convolve(padded, kernel, mode="valid")
    smooth = np.maximum.accumulate(np.clip(smooth, 0, 255))
    lut = np.clip(x + (smooth - x) * amt, 0, 255).astype(np.uint8)
    return _plane_lut(a, lut, ctx)


def fx_balance(a, e, env, ctx):
    """Three-way color: tint the shadows, midtones and highlights separately (teal and orange in two clicks)."""
    amt = min(1.0, _amount(e, env))
    rgb = _unpremultiplied(a, ctx)
    lum = (rgb[..., 0] * 0.114 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.299) / 255.0
    weights = ((1 - lum) ** 2, 4 * lum * (1 - lum), lum ** 2)
    out = rgb.copy()
    for name, w in zip(("shadows", "midtones", "highlights"), weights):
        tint = bgr(value(e, name)) - 128.0
        out += tint[None, None, :] * (w[..., None] * 0.9 * amt)
    a[..., :3] = _premultiply(np.clip(out, 0, 255), a[..., 3])
    return E.tidy(a, ctx)


def fx_vibrance(a, e, env, ctx):
    """Saturation that spares colors that are already strong (skin tones stay natural)."""
    amt = _amount(e, env)
    rgb = _unpremultiplied(a, ctx)
    gray = rgb.mean(axis=2, keepdims=True)
    strength = (255 - (rgb.max(axis=2, keepdims=True) - rgb.min(axis=2, keepdims=True))) / 255.0
    out = gray + (rgb - gray) * (1 + amt * strength)
    a[..., :3] = _premultiply(np.clip(out, 0, 255), a[..., 3])
    return E.tidy(a, ctx)


def fx_fill(a, e, env, ctx):
    """Paints the whole shape (everything that is not transparent) in one color: silhouettes and flat logos."""
    amt = min(1.0, _amount(e, env))
    target = bgr(value(e, "color"))[None, None, :] * (a[..., 3:4].astype(np.float32) / 255.0)
    cur = a[..., :3].astype(np.float32)
    a[..., :3] = np.clip(cur + (target - cur) * amt, 0, 255).astype(np.uint8)
    return a


# --- Blur ------------------------------------------------------------------------------------------------------------------------


def fx_gaussian(a, e, env, ctx):
    sigma = _amount(e, env) * 0.3 * a.shape[1] / 100.0 * float(value(e, "size")) / 20.0
    if sigma < 0.4:
        return a
    mode = value(e, "direction")
    out = gaussian(a, sigma, mode != "Vertical", mode != "Horizontal")
    return np.clip(out, 0, 255).astype(np.uint8)


def fx_bloom(a, e, env, ctx):
    """A soft, cinematic haze: the whole picture blurred and screened back over itself."""
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    h, w = a.shape[:2]
    small = resized(a, w // 4, h // 4)
    soft = gaussian(small.astype(np.float32), float(value(e, "radius")) / 100 * w / 4 * 0.12)
    big = resized(np.clip(soft, 0, 255).astype(np.uint8), w, h).astype(np.float32)
    tint = bgr(value(e, "color")) / 255.0
    return _screen(a, big[..., :3] * tint[None, None, :], amt * 0.9, ctx)


def fx_aberration(a, e, env, ctx):
    """Lens chromatic aberration: red and blue are magnified differently, so the edges split more toward the corners."""
    amt = _amount(e, env)
    h, w = a.shape[:2]
    spread = 0.012 * amt
    if spread < 0.0003:
        return a
    out = a.copy()
    for channel, s in ((2, 1 + spread), (0, 1 - spread)):
        big = resized(np.ascontiguousarray(a), int(w * s), int(h * s))
        bh, bw = big.shape[:2]
        if s >= 1:
            y0, x0 = (bh - h) // 2, (bw - w) // 2
            out[..., channel] = big[y0:y0 + h, x0:x0 + w, channel]
        else:
            y0, x0 = (h - bh) // 2, (w - bw) // 2
            plane = out[..., channel].copy()
            plane[y0:y0 + bh, x0:x0 + bw] = big[..., channel]
            out[..., channel] = plane
    return E.tidy(out, ctx)


# --- Stylize ------------------------------------------------------------------------------------------------------------------


def fx_drop_shadow(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    k = _scale(ctx, a)
    angle = math.radians(float(value(e, "direction")))
    dist = float(value(e, "distance")) * k
    alpha = a[..., 3].astype(np.float32) / 255.0
    moved = _shift(alpha, int(round(math.cos(angle) * dist)), int(round(math.sin(angle) * dist)))
    soft = gaussian(moved, float(value(e, "softness")) * k / 2)
    return _under(a, bgr(value(e, "color")), np.clip(soft * float(value(e, "opacity")) / 100 * amt, 0, 1), ctx)


def fx_outline(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    k = _scale(ctx, a)
    r = int(round(float(value(e, "width")) * k))
    if r < 1:
        return a
    alpha = a[..., 3].astype(np.float32) / 255.0
    grown = dilate_line(dilate_line(dilate_line(dilate_line(alpha, 1, 0, r), -1, 0, r), 0, 1, r), 0, -1, r)
    grown = np.clip(gaussian(grown, 0.7), 0, 1)
    return _under(a, bgr(value(e, "color")), grown * amt, ctx)


def fx_long_shadow(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    k = _scale(ctx, a)
    angle = math.radians(float(value(e, "direction")))
    length = int(round(float(value(e, "length")) * k))
    if length < 1:
        return a
    alpha = a[..., 3].astype(np.float32) / 255.0
    shadow = dilate_line(alpha, math.cos(angle), math.sin(angle), length)
    return _under(a, bgr(value(e, "color")), np.clip(shadow * float(value(e, "opacity")) / 100 * amt, 0, 1), ctx)


def fx_halftone(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    cell = max(3, int(float(value(e, "dot_size")) * w / 1920))
    rgb = _unpremultiplied(a, ctx)
    lum = (rgb[..., 0] * 0.114 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.299) / 255.0
    gh, gw = -(-h // cell), -(-w // cell)
    small = np.pad(lum, ((0, gh * cell - h), (0, gw * cell - w)), mode="edge").reshape(gh, cell, gw, cell).mean(axis=(1, 3))
    cells = np.kron(small, np.ones((cell, cell), dtype=np.float32))[:h, :w]
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    fy, fx = (ys % cell) / cell - 0.5, (xs % cell) / cell - 0.5
    dist = np.sqrt(fx * fx + fy * fy) * 2  # 0 at the center of a cell, 1 at its edge midpoints
    dark_ink = value(e, "ink") == "Dark dots"
    radius = np.sqrt(1 - cells if dark_ink else cells) * 1.1
    dots = np.clip((radius - dist) * cell * 0.6, 0, 1)
    ink, paper = bgr(value(e, "dots")), bgr(value(e, "paper"))
    out = paper[None, None, :] + (ink - paper)[None, None, :] * dots[..., None]
    mixed = rgb + (out - rgb) * amt
    a[..., :3] = _premultiply(np.clip(mixed, 0, 255), a[..., 3])
    return E.tidy(a, ctx)


def fx_scanlines(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    period = max(2, int(float(value(e, "spacing")) * h / 1080))
    rows = (np.arange(h) % period) < max(1, period // 2)
    dim = np.where(rows, 1.0 - 0.55 * amt, 1.0).astype(np.float32)
    a[..., :3] = (a[..., :3].astype(np.float32) * dim[:, None, None]).astype(np.uint8)
    if value(e, "curve") == "On":  # a slightly bent screen: dark corners
        gx, gy = E.grid(w, h)
        shade = 1 - np.clip((gx * gx + gy * gy - 0.5) * 0.7 * amt, 0, 0.7)
        a[..., :3] = (a[..., :3].astype(np.float32) * shade[..., None]).astype(np.uint8)
    return a


# --- Transitions: animate the Amount (or use start / end) ---------------------------------------------------------------


def _apply_mask(a: np.ndarray, mask: np.ndarray, ctx) -> np.ndarray:
    """Multiplies the picture (all four premultiplied channels) by a 0..1 mask."""
    a[...] = np.clip(a.astype(np.float32) * mask[..., None], 0, 255).astype(np.uint8)
    ctx.opaque = False
    return a


def fx_wipe_linear(a, e, env, ctx):
    done = min(1.0, max(0.0, _amount(e, env)))  # how much has been wiped away
    if done <= 0.0005:
        return a
    h, w = a.shape[:2]
    gx, gy = E.grid(w, h)
    angle = math.radians(float(value(e, "angle")))
    t = (gx * math.cos(angle) + gy * math.sin(angle)) / (abs(math.cos(angle)) + abs(math.sin(angle)) + 1e-9) * 0.5 + 0.5
    f = max(0.002, float(value(e, "feather")) / 100)
    edge = done * (1 + f) - f
    mask = np.clip((t - edge) / f, 0, 1)
    return _apply_mask(a, mask.astype(np.float32), ctx)


def fx_wipe_radial(a, e, env, ctx):
    done = min(1.0, max(0.0, _amount(e, env)))
    if done <= 0.0005:
        return a
    h, w = a.shape[:2]
    gx, gy = E.grid(w, h)
    start = math.radians(float(value(e, "start_angle")))
    turn = (np.arctan2(gy, gx) - start) % (2 * math.pi) / (2 * math.pi)
    f = max(0.002, float(value(e, "feather")) / 100)
    edge = done * (1 + f) - f
    mask = np.clip((turn - edge) / f, 0, 1)
    return _apply_mask(a, mask.astype(np.float32), ctx)


def fx_wipe_iris(a, e, env, ctx):
    done = min(1.0, max(0.0, _amount(e, env)))
    if done <= 0.0005:
        return a
    h, w = a.shape[:2]
    gx, gy = E.grid(w, h)
    aspect = w / h
    px, py = gx * aspect, gy
    shape = value(e, "shape")
    if shape == "Box":
        d = np.maximum(np.abs(px), np.abs(py) * 1.0)
    elif shape == "Diamond":
        d = np.abs(px) + np.abs(py)
    else:
        d = np.sqrt(px * px + py * py)
    reach = math.sqrt(aspect * aspect + 1) + 0.02
    f = max(0.002, float(value(e, "feather")) / 100) * reach
    radius = (1 - done) * (reach + f)
    inside = np.clip((radius - d) / f, 0, 1)
    return _apply_mask(a, inside.astype(np.float32), ctx)


# --- Keying -------------------------------------------------------------------------------------------------------------------


def fx_color_key(a, e, env, ctx):
    from . import cutout

    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    key = str(value(e, "key"))
    matte = cutout.key_matte(to_image(a), key, float(value(e, "tolerance")) / 100, float(value(e, "softness")) / 100)
    if value(e, "invert") == "On":
        matte = 1.0 - matte
    matte = 1.0 - (1.0 - matte) * amt
    spill = float(value(e, "spill")) / 100
    if spill > 0:  # pull the key color's cast out of the edges that remain
        rgb = a[..., :3].astype(np.float32)
        k = _qcolor(key)
        channel = 1 if k.green() >= max(k.red(), k.blue()) else (0 if k.blue() >= k.red() else 2)
        others = [i for i in range(3) if i != channel]
        limit = np.maximum(rgb[..., others[0]], rgb[..., others[1]])
        over = np.maximum(rgb[..., channel] - limit, 0)
        rgb[..., channel] -= over * spill
        a[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return _apply_mask(a, matte.astype(np.float32), ctx)


_ai_cache: dict[tuple, np.ndarray] = {}


def fx_remove_bg(a, e, env, ctx):
    """AI background removal for every frame of a video (a small model that runs on this computer; first download it in
    Clip → Cutout → AI)."""
    from . import cutout

    label = str(value(e, "model"))
    if not cutout.model_ready(label):
        return a
    h, w = a.shape[:2]
    key = (e.id, ctx.frame, w, h, label)
    matte = _ai_cache.get(key)
    if matte is None:
        matte = cutout.ai_matte(to_image(a), label)
        if len(_ai_cache) > 12:
            _ai_cache.clear()
        _ai_cache[key] = matte
    refined = cutout.refine(matte, float(value(e, "cutoff")) / 100, float(value(e, "softness")) / 100,
                            int(value(e, "edge")), float(value(e, "feather")))
    amt = min(1.0, _amount(e, env))
    mask = 1.0 - (1.0 - refined) * amt
    return _apply_mask(a, mask.astype(np.float32), ctx)


# --- Overlays: light, dust, noise, frames ------------------------------------------------------------------------------------


def _plus(a: np.ndarray, painter_draw, ctx, opacity: float = 1.0) -> np.ndarray:
    """Lets `painter_draw(painter, w, h)` draw light onto a transparent image, then adds it to the picture."""
    h, w = a.shape[:2]
    layer = np.zeros((h, w, 4), dtype=np.uint8)
    image = qimg(layer)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    painter_draw(p, w, h)
    p.end()
    light = view(image).astype(np.float32)[..., :3]
    return _screen(a, light, opacity, ctx)


def fx_lens_flare(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    color = _qcolor(value(e, "color"))
    sx, sy = float(value(e, "x")) / 100, float(value(e, "y")) / 100

    def draw(p: QPainter, w: int, h: int) -> None:
        src = QPointF(sx * w, sy * h)
        mid = QPointF(w / 2, h / 2)
        size = w * float(value(e, "size")) / 100

        def glow(center: QPointF, radius: float, strength: float, tint: QColor) -> None:
            g = QRadialGradient(center, radius)
            c0, c1 = QColor(tint), QColor(tint)
            c0.setAlphaF(min(1.0, strength))
            c1.setAlphaF(0.0)
            g.setColorAt(0.0, c0)
            g.setColorAt(1.0, c1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(center, radius, radius)

        glow(src, size * 0.9, 0.9, color)
        glow(src, size * 0.18, 1.0, QColor(255, 255, 255))
        streak = QLinearGradient(src.x() - size * 2.2, src.y(), src.x() + size * 2.2, src.y())  # the horizontal anamorphic streak
        c = QColor(color)
        c.setAlphaF(0.0)
        streak.setColorAt(0.0, c)
        c2 = QColor(color)
        c2.setAlphaF(0.55)
        streak.setColorAt(0.5, c2)
        streak.setColorAt(1.0, c)
        p.setBrush(streak)
        p.drawRect(QRectF(src.x() - size * 2.2, src.y() - size * 0.012, size * 4.4, size * 0.024))
        for i, (t, r, s) in enumerate(((0.35, 0.14, 0.35), (0.7, 0.09, 0.3), (1.15, 0.2, 0.18), (1.6, 0.11, 0.28), (2.0, 0.07, 0.3))):
            pos = QPointF(src.x() + (mid.x() - src.x()) * t, src.y() + (mid.y() - src.y()) * t)  # ghosts along the line through the center
            tint = QColor.fromHsvF((color.hueF() + 0.08 * i) % 1.0 if color.hueF() >= 0 else 0.1 * i, 0.5, 1.0)
            glow(pos, size * r, s, tint)

    return _plus(a, draw, ctx, min(1.5, amt * 1.1))


def fx_anamorphic(a, e, env, ctx):
    """Horizontal blue streaks from the bright parts, like an anamorphic lens."""
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    h, w = a.shape[:2]
    small = resized(a, w // 4, h // 4)
    lum = small[..., :3].max(axis=2).astype(np.float32)
    cut = float(value(e, "threshold")) / 100 * 255
    bright = np.clip((lum - cut) / max(1.0, 255 - cut), 0, 1)
    streak = gaussian(bright, 1.5, vertical=True, horizontal=False)
    streak = box_blur(box_blur(streak, max(1, int(float(value(e, "length")) / 100 * w / 4 * 0.5)), 1),
                      max(1, int(float(value(e, "length")) / 100 * w / 4 * 0.25)), 1)
    tint = bgr(value(e, "color")) / 255.0
    layer = streak[..., None] * tint[None, None, :] * 255.0 * 3.0
    big = resized(np.ascontiguousarray(np.clip(np.concatenate([layer, np.zeros_like(layer[..., :1])], axis=2), 0, 255).astype(np.uint8)), w, h)
    return _screen(a, big[..., :3].astype(np.float32), amt, ctx)


def fx_dust(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    seed, frame = seed_of(e), ctx.frame
    count = int(float(value(e, "amount_dust")) * amt)

    def draw(p: QPainter, w: int, h: int) -> None:
        k = w / 1920
        for i in range(count):
            x, y = _hash(seed, frame, i, 1) * w, _hash(seed, frame, i, 2) * h
            r = (0.5 + _hash(seed, frame, i, 3) ** 3 * 4) * k * 1.6
            alpha = 0.25 + 0.6 * _hash(seed, frame, i, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, int(255 * alpha)))
            p.drawEllipse(QPointF(x, y), r, r)
        for i in range(int(2 + count * 0.04)):  # fine vertical scratches that flick on for a frame or two
            if _hash(seed, frame // 2, i, 9) > 0.35:
                continue
            x = _hash(seed, frame // 2, i, 5) * w
            y0 = _hash(seed, frame // 2, i, 6) * h * 0.5
            p.setPen(QPen(QColor(255, 255, 255, int(70 + 110 * _hash(seed, frame, i, 7))), max(1.0, k)))
            p.drawLine(QPointF(x, y0), QPointF(x + (_hash(seed, i, 8) - 0.5) * 6 * k, y0 + h * (0.2 + 0.5 * _hash(seed, frame, i, 10))))

    return _plus(a, draw, ctx, 1.0)


def fx_film_burn(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    seed = seed_of(e)
    drift = ctx.time * float(value(e, "speed")) * 0.3

    def draw(p: QPainter, w: int, h: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(5):
            cx = (_hash(seed, i, 1) + math.sin(drift * (1 + i * 0.37) + i) * 0.18) % 1.0 * w
            cy = (_hash(seed, i, 2) * 0.8 - 0.1) * h
            r = w * (0.25 + 0.3 * _hash(seed, i, 3))
            g = QRadialGradient(QPointF(cx, cy), r)
            g.setColorAt(0.0, QColor(255, 235, 170, 255))
            g.setColorAt(0.25, QColor(255, 140, 30, 210))
            g.setColorAt(0.6, QColor(190, 25, 10, 110))
            g.setColorAt(1.0, QColor(120, 0, 0, 0))
            p.setBrush(g)
            p.drawEllipse(QPointF(cx, cy), r, r)

    return _plus(a, draw, ctx, min(1.3, amt * 0.9))


def fx_bokeh(a, e, env, ctx):
    amt = _amount(e, env)
    if amt < 0.01:
        return a
    seed = seed_of(e)
    color = _qcolor(value(e, "color"))
    count = int(value(e, "count"))
    speed = float(value(e, "speed"))

    def draw(p: QPainter, w: int, h: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(count):
            r = w * (0.012 + 0.05 * _hash(seed, i, 1) ** 2)
            x = ((_hash(seed, i, 2) + ctx.time * speed * 0.02 * (0.4 + _hash(seed, i, 3))) % 1.0) * (w + 2 * r) - r
            y = (_hash(seed, i, 4) + math.sin(ctx.time * 0.6 + i) * 0.03) * h
            c = QColor(color)
            c.setAlphaF(0.10 + 0.25 * _hash(seed, i, 5))
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), r, r)
            ring = QColor(255, 255, 255, int(c.alpha() * 0.9))
            p.setPen(QPen(ring, max(1.0, r * 0.06)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), r, r)
            p.setPen(Qt.PenStyle.NoPen)

    return _plus(a, draw, ctx, min(1.4, amt))


def _value_noise(w: int, h: int, scale: float, seed: int, t: float) -> np.ndarray:
    """Smooth cloudy noise 0..1 (several octaves of upscaled random grids that slowly morph over time)."""
    total, norm = np.zeros((h, w), dtype=np.float32), 0.0
    for octave in range(4):
        cells = max(2, int(scale * (2 ** octave)))
        gh, gw = max(2, int(cells * h / max(w, 1))) + 2, cells + 2
        rng = np.random.default_rng(seed + octave * 7919)
        base, other = rng.random((gh, gw), dtype=np.float32), rng.random((gh, gw), dtype=np.float32)
        phase = t * 0.35 * (1 + octave * 0.5)
        grid = base * math.cos(phase) + other * math.sin(phase)
        grid = (grid - grid.min()) / max(1e-6, grid.max() - grid.min())
        layer = resized(np.repeat(np.repeat((grid * 255).astype(np.uint8)[..., None], 4, axis=2), 1, axis=1), w, h)[..., 0].astype(np.float32) / 255
        amp = 0.5 ** octave
        total += layer * amp
        norm += amp
    return total / norm


def fx_fractal_noise(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    noise = _value_noise(w, h, float(value(e, "scale")), seed_of(e) % 100000, ctx.time * float(value(e, "evolution")))
    c = 0.5 + float(value(e, "contrast")) / 100
    noise = np.clip((noise - 0.5) * (1 + c * 2) + 0.5, 0, 1)
    tint = bgr(value(e, "color"))
    layer = noise[..., None] * tint[None, None, :]
    mode = value(e, "mode")
    cur = a[..., :3].astype(np.float32)
    if mode == "Multiply":
        out = cur * (1 - amt + amt * layer / 255.0)
    elif mode == "Overlay":
        base = cur / 255.0
        top = layer / 255.0
        out = np.where(base < 0.5, 2 * base * top, 1 - 2 * (1 - base) * (1 - top)) * 255.0
        out = cur + (out - cur) * amt
    elif mode == "Normal":
        out = cur + (layer - cur) * amt * (a[..., 3:4].astype(np.float32) / 255.0)
    else:  # Screen
        out = 255 - (255 - cur) * (1 - layer / 255.0 * amt)
    a[..., :3] = np.clip(out, 0, 255).astype(np.uint8)
    return E.tidy(a, ctx)


def fx_gradient_ramp(a, e, env, ctx):
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    gx, gy = E.grid(w, h)
    angle = math.radians(float(value(e, "angle")))
    t = np.clip((gx * math.cos(angle) + gy * math.sin(angle)) * 0.5 + 0.5, 0, 1)
    c0, c1 = bgr(value(e, "start")), bgr(value(e, "end"))
    layer = c0[None, None, :] + (c1 - c0)[None, None, :] * t[..., None]
    mode = value(e, "mode")
    cur = a[..., :3].astype(np.float32)
    base, top = cur / 255.0, layer / 255.0
    if mode == "Overlay":
        out = np.where(base < 0.5, 2 * base * top, 1 - 2 * (1 - base) * (1 - top))
    elif mode == "Soft light":
        out = (1 - 2 * top) * base * base + 2 * top * base
    elif mode == "Multiply":
        out = base * top
    elif mode == "Screen":
        out = 1 - (1 - base) * (1 - top)
    elif mode == "Add":
        out = np.minimum(base + top, 1.0)
    else:
        out = top * (a[..., 3:4].astype(np.float32) / 255.0)
    a[..., :3] = np.clip((cur + (out * 255.0 - cur) * amt), 0, 255).astype(np.uint8)
    return E.tidy(a, ctx)


def fx_border(a, e, env, ctx):
    """A clean frame inset from the edges."""
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    inset = float(value(e, "inset")) / 100 * h
    thick = max(1.0, float(value(e, "thickness")) * w / 1920)
    color = _qcolor(value(e, "color"))

    def draw(p: QPainter, pw: int, ph: int) -> None:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setPen(QPen(color, thick))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(inset, inset, pw - 2 * inset, ph - 2 * inset))

    return _plus(a, draw, ctx, amt)


def fx_camcorder(a, e, env, ctx):
    """A viewfinder: corner brackets, a blinking REC dot and a running timecode."""
    amt = min(1.0, _amount(e, env))
    h, w = a.shape[:2]
    fps = max(1, ctx.fps)
    seconds = ctx.frame / fps

    def draw(p: QPainter, pw: int, ph: int) -> None:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        k = pw / 1920
        m, arm, t = 70 * k, 90 * k, max(2.0, 4 * k)
        white = QColor(255, 255, 255, int(235 * amt))
        p.setPen(QPen(white, t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
        for x0, y0, sx, sy in ((m, m, 1, 1), (pw - m, m, -1, 1), (m, ph - m, 1, -1), (pw - m, ph - m, -1, -1)):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + sx * arm, y0))
            p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + sy * arm))
        font = QFont("Consolas")
        font.setPixelSize(max(8, int(40 * k)))
        p.setFont(font)
        p.setPen(white)
        if int(seconds * 1.6) % 2 == 0:
            p.setBrush(QColor(235, 30, 30, int(255 * amt)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(m + 22 * k, m + 56 * k), 13 * k, 13 * k)
            p.setPen(white)
        p.drawText(QPointF(m + 50 * k, m + 70 * k), "REC")
        total = int(seconds)
        stamp = f"{total // 3600:02d}:{total // 60 % 60:02d}:{total % 60:02d}:{ctx.frame % fps:02d}"
        p.drawText(QPointF(pw - m - 260 * k, ph - m - 22 * k), stamp)
        p.drawText(QPointF(m + 10 * k, ph - m - 22 * k), str(value(e, "label")))

    return _plus(a, draw, ctx, 1.0)


# --- the catalog -------------------------------------------------------------------------------------------------------------------

_E = E._spec

_E(Spec("Levels", "Color", "Black point, white point and gamma, like the Levels of Photoshop.", False, 100, "always", 0.25,
        (Param("in_black", "Input black", 0, 254, 0), Param("in_white", "Input white", 1, 255, 255), Param("gamma", "Gamma", 0.2, 3.0, 1.0),
         Param("out_black", "Output black", 0, 255, 0), Param("out_white", "Output white", 0, 255, 255))), fx_levels)
_E(Spec("Curves", "Color", "A smooth tone curve: lift the blacks for a matte look, add an S-curve for punch.", False, 100, "always", 0.25,
        (Param("blacks", "Blacks", -100, 100, 0), Param("shadows", "Shadows", -100, 100, -8), Param("midtones", "Midtones", -100, 100, 0),
         Param("highlights", "Highlights", -100, 100, 8), Param("whites", "Whites", -100, 100, 0))), fx_curves)
_E(Spec("Color balance", "Color", "Tint shadows, midtones and highlights separately (neutral = grey). Teal shadows and orange highlights "
        "make the blockbuster look.", False, 100, "always", 0.25,
        (Param("shadows", "Shadows", kind="color", default="#3a8d9c"), Param("midtones", "Midtones", kind="color", default="#808080"),
         Param("highlights", "Highlights", kind="color", default="#e8a56a"))), fx_balance)
_E(Spec("Vibrance", "Color", "Boosts dull colors and leaves strong ones alone.", False, 50, "always", 0.25), fx_vibrance)
_E(Spec("Fill", "Color", "Paints the whole shape in one color (silhouettes, flat logos, text).", False, 100, "always", 0.25,
        (Param("color", "Color", kind="color", default="#ffffff"),)), fx_fill)

_E(Spec("Gaussian blur", "Blur", "A true, smooth blur (the Blur effect is a quick one).", False, 30, "always", 0.25,
        (Param("size", "Size", 1, 100, 20), Param("direction", "Direction", kind="choice", default="Both",
                                                 choices=("Both", "Horizontal", "Vertical")))), fx_gaussian)
_E(Spec("Bloom", "Light", "A soft cinematic haze over the whole picture.", False, 45, "always", 0.25,
        (Param("radius", "Radius", 1, 100, 40), Param("color", "Color", kind="color", default="#ffffff"))), fx_bloom)
_E(Spec("Lens aberration", "Glitch", "Red and blue edges that grow toward the corners, like a cheap lens.", False, 40, "always", 0.25), fx_aberration)

_E(Spec("Drop shadow", "Stylize", "A soft shadow behind a layer with a transparent background (text, shapes, cut-outs).", False, 100, "always", 0.25,
        (Param("color", "Color", kind="color", default="#000000"), Param("opacity", "Opacity", 0, 100, 60),
         Param("distance", "Distance", 0, 200, 24), Param("direction", "Direction", 0, 360, 90), Param("softness", "Softness", 0, 100, 30))), fx_drop_shadow)
_E(Spec("Outline", "Stylize", "A clean outline around a layer with a transparent background.", False, 100, "always", 0.25,
        (Param("color", "Color", kind="color", default="#ffffff"), Param("width", "Width", 1, 40, 6))), fx_outline)
_E(Spec("Long shadow", "Stylize", "A flat shadow that runs off into the distance (graphic design look).", False, 100, "always", 0.25,
        (Param("color", "Color", kind="color", default="#000000"), Param("opacity", "Opacity", 0, 100, 45),
         Param("length", "Length", 5, 400, 120), Param("direction", "Direction", 0, 360, 45))), fx_long_shadow)
_E(Spec("Halftone", "Stylize", "Print dots instead of a picture.", False, 100, "always", 0.25,
        (Param("dot_size", "Dot size", 4, 60, 14), Param("ink", "Dots", kind="choice", default="Dark dots", choices=("Dark dots", "Light dots")),
         Param("dots", "Dot color", kind="color", default="#111111"), Param("paper", "Paper", kind="color", default="#f3efe6"))), fx_halftone)
_E(Spec("Scanlines", "Stylize", "Screen lines, optionally with a bent-screen shade.", False, 60, "always", 0.25,
        (Param("spacing", "Spacing", 2, 20, 6), Param("curve", "Curved screen", kind="choice", default="Off", choices=("Off", "On")))), fx_scanlines)

_E(Spec("Linear wipe", "Transition", "Wipes the layer away in a direction. Amount = how much is gone: keyframe it, or use start / end.",
        False, 100, "start", 0.5, (Param("angle", "Direction", 0, 360, 0), Param("feather", "Feather", 0, 100, 12))), fx_wipe_linear)
_E(Spec("Radial wipe", "Transition", "A clock wipe around the center.", False, 100, "start", 0.5,
        (Param("start_angle", "Start angle", 0, 360, 270), Param("feather", "Feather", 0, 100, 8))), fx_wipe_radial)
_E(Spec("Iris wipe", "Transition", "A shape that closes (or opens) from the edges to the center.", False, 100, "start", 0.5,
        (Param("shape", "Shape", kind="choice", default="Circle", choices=("Circle", "Box", "Diamond")), Param("feather", "Feather", 0, 100, 6))), fx_wipe_iris)

_E(Spec("Color key", "Keying", "Makes one color transparent (green screens, flat backgrounds). Empty key = the color at the corners.", False, 100,
        "always", 0.25, (Param("key", "Key color", kind="color", default="#00b140"), Param("tolerance", "Tolerance", 0, 100, 35),
                         Param("softness", "Softness", 0, 100, 15), Param("spill", "Spill removal", 0, 100, 60),
                         Param("invert", "Invert", kind="choice", default="Off", choices=("Off", "On")))), fx_color_key)
_E(Spec("Remove background", "Keying", "AI background removal for every frame of a video. Download a model once in Clip → Cutout → AI.",
        False, 100, "always", 0.25,
        (Param("model", "Model", kind="choice", default="Fast", choices=("Fast", "Balanced", "Best")), Param("cutoff", "Cut-off", 5, 95, 50),
         Param("softness", "Softness", 0, 60, 15), Param("edge", "Edge (grow / shrink)", -10, 10, 0), Param("feather", "Feather", 0, 20, 1))), fx_remove_bg)

_E(Spec("Lens flare", "Overlay", "A bright source with a streak and ghosts. Put the source anywhere in the frame.", False, 70, "always", 0.25,
        (Param("x", "Source X", 0, 100, 72), Param("y", "Source Y", 0, 100, 28), Param("size", "Size", 3, 60, 18),
         Param("color", "Color", kind="color", default="#ffc78a"))), fx_lens_flare)
_E(Spec("Anamorphic streaks", "Overlay", "Horizontal blue streaks from bright lights.", False, 60, "always", 0.25,
        (Param("threshold", "Threshold", 30, 95, 78), Param("length", "Length", 5, 100, 55), Param("color", "Color", kind="color", default="#5ab4ff"))), fx_anamorphic)
_E(Spec("Dust & scratches", "Overlay", "Film dust, hairs and scratches over the picture.", False, 60, "always", 0.25,
        (Param("amount_dust", "Amount", 5, 200, 60),)), fx_dust)
_E(Spec("Film burn", "Overlay", "Orange and red light that blooms across the picture (use Add or Screen).", False, 55, "beats", 0.4,
        (Param("speed", "Speed", 0.1, 5, 1),)), fx_film_burn)
_E(Spec("Bokeh", "Overlay", "Soft out-of-focus lights that drift by.", False, 70, "always", 0.25,
        (Param("count", "Count", 3, 60, 18), Param("speed", "Speed", 0, 10, 2), Param("color", "Color", kind="color", default="#ffe2b0"))), fx_bokeh)
_E(Spec("Fractal noise", "Overlay", "Clouds, fog and smoke that morph over time.", False, 50, "always", 0.25,
        (Param("scale", "Scale", 1, 20, 4), Param("contrast", "Contrast", 0, 100, 40), Param("evolution", "Evolution speed", 0, 10, 1),
         Param("color", "Color", kind="color", default="#ffffff"),
         Param("mode", "Mode", kind="choice", default="Screen", choices=("Screen", "Overlay", "Multiply", "Normal")))), fx_fractal_noise)
_E(Spec("Gradient ramp", "Overlay", "A two-color gradient laid over the picture.", False, 50, "always", 0.25,
        (Param("start", "Start color", kind="color", default="#ff7a1a"), Param("end", "End color", kind="color", default="#2a2dff"),
         Param("angle", "Direction", 0, 360, 90),
         Param("mode", "Mode", kind="choice", default="Soft light", choices=("Soft light", "Overlay", "Screen", "Multiply", "Add", "Normal")))), fx_gradient_ramp)
_E(Spec("Border", "Overlay", "A thin clean frame inset from the edges.", False, 100, "always", 0.25,
        (Param("inset", "Inset", 0, 30, 4), Param("thickness", "Thickness", 1, 30, 3), Param("color", "Color", kind="color", default="#ffffff"))), fx_border)
_E(Spec("Camcorder", "Overlay", "A viewfinder: brackets, REC dot and a running timecode.", False, 100, "always", 0.25,
        (Param("label", "Label", kind="choice", default="SP  AUTO", choices=("SP  AUTO", "LP  MANUAL", "PLAY", "STBY")),)), fx_camcorder)

E.GROUPS[:] = ["Camera", "Glitch", "Light", "Blur", "Distort", "Color", "Stylize", "Keying", "Transition", "Overlay"]
