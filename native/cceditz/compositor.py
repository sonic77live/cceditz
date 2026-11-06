"""Draws the composition at a point in time onto an image. Used by the preview and by the export,
so both look the same.

Layers are drawn from the bottom lane up. A layer is a media picture, a solid, or text, positioned by its
transform (position, scale, rotation, 3D tilt and turn with perspective, opacity). Layers with picture effects or a
blend mode are drawn on their own transparent image first. An *adjustment layer* applies its effects to
everything that has been drawn below it.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from . import effects, masks, shapes, textfx
from .animation import resolve, value_at
from .model import Clip, Project

# Returns the picture of a media clip at `local` seconds from the clip's start (or None).
FrameFor = Callable[[Clip, float], "QImage | None"]

CM = QPainter.CompositionMode
BLEND_MODES = {"normal": None, "add": CM.CompositionMode_Plus, "screen": CM.CompositionMode_Screen,
               "multiply": CM.CompositionMode_Multiply, "overlay": CM.CompositionMode_Overlay,
               "lighten": CM.CompositionMode_Lighten, "darken": CM.CompositionMode_Darken,
               "difference": CM.CompositionMode_Difference, "soft light": CM.CompositionMode_SoftLight,
               "hard light": CM.CompositionMode_HardLight, "color dodge": CM.CompositionMode_ColorDodge,
               "color burn": CM.CompositionMode_ColorBurn, "exclusion": CM.CompositionMode_Exclusion}
FIT_MODES = ["fit", "fill", "stretch", "blur"]


def compose(project: Project, time: float, width: int, height: int, frame_for: FrameFor) -> QImage:
    canvas = QImage(width, height, QImage.Format.Format_RGB32)
    canvas.fill(QColor(project.background))
    ctx = effects.Context(project, time, width, height)
    k = width / project.width  # canvas pixels per project pixel
    layers = project.layers_bottom_up()
    by_id = {c.id: c for c in layers}
    soloing = any(c.solo for c in layers)
    # A layer that serves as a track matte is not drawn itself (it only cuts out the layer it belongs to).
    mattes = {c.matte_id for c in layers if c.matte != "none" and c.matte_id in by_id}
    for clip in layers:
        if not (clip.start <= time < clip.end) or clip.type == "null" or not clip.visible or clip.id in mattes:
            continue
        if soloing and not clip.solo:
            continue
        local = time - clip.start
        clip = resolve(clip, local)  # animated shape size / text look / motion blur
        if clip.type == "adjust":
            canvas = _adjust(canvas, clip, local, ctx, k)
            continue
        matte = by_id.get(clip.matte_id) if clip.matte != "none" else None
        _layer(canvas, clip, local, ctx, k, frame_for, matte, time)
    return canvas


def parent_chain(project: Project | None, clip: Clip) -> list[Clip]:
    """The layers `clip` follows, the topmost parent first (cycles are cut)."""
    chain: list[Clip] = []
    if project is None:
        return chain
    seen = {clip.id}
    current = clip
    while current.parent:
        parent = project.find_clip(current.parent)
        if parent is None or parent.id in seen:
            break
        chain.append(parent)
        seen.add(parent.id)
        current = parent
    chain.reverse()
    return chain


def would_loop(project: Project, clip: Clip, parent_id: str) -> bool:
    """True if making `parent_id` the parent of `clip` would make a layer follow itself."""
    if parent_id == clip.id:
        return True
    start = project.find_clip(parent_id)
    seen = set()
    while start is not None and start.id not in seen:
        if start.id == clip.id:
            return True
        seen.add(start.id)
        start = project.find_clip(start.parent)
    return False


def _apply(tr: QTransform, clip: Clip, local: float, width: int, height: int, k: float, dx: float, dy: float,
           scale: float, rotation: float) -> None:
    """Adds one layer's own transform (position, rotation, 3D, scale, anchor) to `tr`."""
    t = clip.transform
    tr.translate(value_at(t.x, local) * k + dx * width, value_at(t.y, local) * k + dy * width)
    tr.rotate(value_at(t.rotation, local) + rotation)
    tilt, turn = value_at(t.rot_x, local), value_at(t.rot_y, local)
    distance = max(width, height) * 1.4  # the farther away the viewer, the weaker the perspective
    if tilt:
        tr.rotate(tilt, Qt.Axis.XAxis, distance)
    if turn:
        tr.rotate(turn, Qt.Axis.YAxis, distance)
    s = value_at(t.scale, local) / 100 * scale
    tr.scale(s, s)
    ax, ay = value_at(t.anchor_x, local), value_at(t.anchor_y, local)
    if ax or ay:
        tr.translate(-ax * k, -ay * k)


def layer_transform(width: int, height: int, k: float, clip: Clip, local: float, dx: float = 0.0, dy: float = 0.0,
                    scale: float = 1.0, rotation: float = 0.0, project: Project | None = None) -> QTransform:
    """Where a layer's own coordinates (centered on 0, 0) go on the canvas. dx, dy: fractions of the width.
    With `project`, the layer follows its parents (their transforms are applied first, as in After Effects)."""
    tr = QTransform()
    tr.translate(width / 2, height / 2)
    for parent in parent_chain(project, clip):
        _apply(tr, parent, min(max(clip.start + local - parent.start, 0.0), parent.duration), width, height, k, 0, 0, 1.0, 0.0)
    _apply(tr, clip, local, width, height, k, dx, dy, scale, rotation)
    return tr


def _pictures(clip: Clip, local: float, frame_for: FrameFor) -> FrameFor:
    """The picture of a media clip is fetched once, so a layer drawn several times (motion blur) does not decode it again."""
    if clip.type != "media":
        return frame_for
    picture = frame_for(clip, local)
    return lambda _clip, _local: picture


def _layer_image(clip: Clip, local: float, ctx: effects.Context, k: float, frame_for: FrameFor, project: Project) -> QImage:
    """The layer drawn on its own transparent image (motion blur and picture effects done), without opacity and blend mode."""
    width, height = ctx.width, ctx.height
    frame_for = _pictures(clip, local, frame_for)
    samples = [(ctx, local)]
    if clip.motion_blur > 0.5:
        shutter = min(clip.motion_blur, 720.0) / 360.0 / project.fps  # seconds the shutter stays open
        count = 9
        samples = []
        for i in range(count):
            offset = (i / (count - 1) - 0.5) * shutter
            samples.append((ctx.at(ctx.time + offset), local + offset))
    transforms = []
    for sctx, slocal in samples:
        dx, dy, scale, rotation = effects.geometry(clip.effects, sctx, clip, slocal)
        transforms.append(layer_transform(width, height, k, clip, slocal, dx, dy, scale, rotation, project))
    if len(transforms) > 1 and all(t == transforms[0] for t in transforms):
        transforms = transforms[:1]  # nothing moves: no blur needed

    def draw(transform: QTransform) -> QImage:
        image = QImage(width, height, effects.PREMULTIPLIED)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setTransform(transform)
        _content(p, clip, local, ctx, k, frame_for)
        p.end()
        return image

    if len(transforms) == 1:
        layer = draw(transforms[0])
    else:  # the average of the in-between positions
        total = None
        for transform in transforms:
            frame = draw(transform)
            part = effects.view(frame).astype(np.uint16)
            total = part if total is None else total + part
        layer = effects.to_image((total // len(transforms)).astype(np.uint8))
    if masks.active(clip):  # masks come before the effects, as in After Effects
        factor = masks.mask_alpha(clip, local, transforms[len(transforms) // 2], width, height, k)
        a = effects.view(layer).copy()
        layer = effects.to_image((a.astype(np.float32) * factor[..., None]).astype(np.uint8))
    if effects.has_pixel_effects(clip.effects):
        layer = effects.apply_pixel(layer, clip.effects, ctx, clip, local)
    return layer


def _matte_factor(matte_image: QImage, mode: str, opacity: float) -> np.ndarray:
    """0..255 per pixel (uint16): how much of the matted layer stays."""
    a = effects.view(effects.to_premultiplied(matte_image))
    if mode.startswith("luma"):
        factor = (a[..., 0].astype(np.uint16) * 29 + a[..., 1].astype(np.uint16) * 150 + a[..., 2].astype(np.uint16) * 77) >> 8
    else:
        factor = a[..., 3].astype(np.uint16)
    if mode.endswith("_inv"):
        factor = 255 - factor
    return (factor * int(round(opacity * 256))) >> 8


def _layer(canvas: QImage, clip: Clip, local: float, ctx: effects.Context, k: float, frame_for: FrameFor,
           matte: Clip | None = None, time: float = 0.0) -> None:
    width, height = canvas.width(), canvas.height()
    project = ctx.project
    opacity = min(1.0, max(0.0, value_at(clip.transform.opacity, local) / 100))
    blend = BLEND_MODES.get(clip.blend)
    pixel_effects = effects.has_pixel_effects(clip.effects)

    matte_image = None
    matte_opacity = 1.0
    if matte is not None and matte.type not in ("adjust", "null"):
        if not (matte.start <= time < matte.end):
            return  # the matte is not there: nothing shows
        mlocal = time - matte.start
        matte = resolve(matte, mlocal)
        matte_image = _layer_image(matte, mlocal, ctx, k, frame_for, project)
        matte_opacity = min(1.0, max(0.0, value_at(matte.transform.opacity, mlocal) / 100))

    if not pixel_effects and blend is None and clip.motion_blur <= 0.5 and matte_image is None and not masks.active(clip):  # the simple case
        dx, dy, scale, rotation = effects.geometry(clip.effects, ctx, clip, local)
        transform = layer_transform(width, height, k, clip, local, dx, dy, scale, rotation, project)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(opacity)
        p.setTransform(transform)
        _content(p, clip, local, ctx, k, frame_for)
        p.end()
        return

    layer = _layer_image(clip, local, ctx, k, frame_for, project)
    if matte_image is not None:
        a = effects.view(layer).copy()
        factor = _matte_factor(matte_image, clip.matte, matte_opacity)
        a = ((a.astype(np.uint16) * factor[..., None]) // 255).astype(np.uint8)
        layer = effects.to_image(a)
    p = QPainter(canvas)
    p.setOpacity(opacity)
    if blend is not None:
        p.setCompositionMode(blend)
    p.drawImage(0, 0, layer)
    p.end()


def _content(p: QPainter, clip: Clip, local: float, ctx: effects.Context, k: float, frame_for: FrameFor) -> None:
    width, height = ctx.width, ctx.height
    if clip.type == "solid":
        p.fillRect(QRectF(-width / 2, -height / 2, width, height), _solid_brush(clip, width, height))
    elif clip.type == "shape":
        shapes.draw(p, clip, local, k)
    elif clip.type == "text":
        textfx.draw_text(p, width, k, clip, local, ctx)
    else:
        picture = frame_for(clip, local)
        if picture is not None and not picture.isNull():
            _draw_picture(p, picture, width, height, clip.fit)


def _solid_brush(clip: Clip, width: int, height: int):
    """The fill of a solid: flat, or a two-color linear / radial gradient across the frame."""
    from PySide6.QtGui import QBrush, QLinearGradient, QRadialGradient

    if clip.gradient == "none" or not clip.color2:
        return QColor(clip.color)
    if clip.gradient == "radial":
        g = QRadialGradient(0, 0, max(width, height) * 0.7)
    else:
        import math

        a = math.radians(clip.gradient_angle)
        d = QPointF(math.cos(a), math.sin(a))
        reach = (abs(width * d.x()) + abs(height * d.y())) / 2
        g = QLinearGradient(-d * reach, d * reach)
    g.setColorAt(0.0, QColor(clip.color))
    g.setColorAt(1.0, QColor(clip.color2))
    return QBrush(g)


def _draw_picture(p: QPainter, picture: QImage, width: int, height: int, fit: str) -> None:
    pw, ph = picture.width(), picture.height()
    inside = min(width / pw, height / ph)
    cover = max(width / pw, height / ph)
    if fit == "stretch":
        p.drawImage(QRectF(-width / 2, -height / 2, width, height), picture)
    elif fit == "fill":
        p.drawImage(QRectF(-pw * cover / 2, -ph * cover / 2, pw * cover, ph * cover), picture)
    else:
        if fit == "blur":  # a dark, blurred, enlarged copy fills the space around the picture
            soft = picture.scaled(max(2, pw // 24), max(2, ph // 24), Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            area = QRectF(-pw * cover / 2, -ph * cover / 2, pw * cover, ph * cover)
            p.drawImage(area, soft)
            p.fillRect(area, QColor(0, 0, 0, 110))
        p.drawImage(QRectF(-pw * inside / 2, -ph * inside / 2, pw * inside, ph * inside), picture)


def _adjust(canvas: QImage, clip: Clip, local: float, ctx: effects.Context, k: float) -> QImage:
    """An adjustment layer: its effects change everything drawn so far."""
    if not effects.active(clip.effects):
        return canvas
    width, height = canvas.width(), canvas.height()
    opacity = min(1.0, max(0.0, value_at(clip.transform.opacity, local) / 100))
    dx, dy, scale, rotation = effects.geometry(clip.effects, ctx, clip, local)
    result = canvas
    if abs(dx) + abs(dy) > 1e-6 or abs(scale - 1) > 1e-6 or abs(rotation) > 1e-6:
        result = QImage(width, height, QImage.Format.Format_RGB32)
        result.fill(QColor(ctx.project.background))
        p = QPainter(result)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setTransform(layer_transform(width, height, k, clip, local, dx, dy, scale, rotation, ctx.project))
        p.drawImage(QRectF(-width / 2, -height / 2, width, height), canvas)
        p.end()
    if effects.has_pixel_effects(clip.effects):
        result = effects.apply_pixel(result, clip.effects, ctx, clip, local).convertToFormat(QImage.Format.Format_RGB32)
    if masks.active(clip):
        factor = masks.mask_alpha(clip, local, layer_transform(width, height, k, clip, local, project=ctx.project), width, height, k)
        before = effects.view(canvas.convertToFormat(effects.PREMULTIPLIED)).astype(np.float32)
        after = effects.view(effects.to_premultiplied(result)).astype(np.float32)
        blended = before + (after - before) * factor[..., None]
        result = effects.to_image(blended.astype(np.uint8))
    if opacity < 0.999:
        mixed = canvas.copy()
        p = QPainter(mixed)
        p.setOpacity(opacity)
        p.drawImage(0, 0, result)
        p.end()
        result = mixed
    return result if result.format() == QImage.Format.Format_RGB32 else result.convertToFormat(QImage.Format.Format_RGB32)
