"""Draws the composition at a point in time onto an image. Used by the preview and by the export,
so both look the same.

Layers are drawn from the bottom lane up. A layer is a media picture, a solid, or text, positioned by its
transform (position, scale, rotation, 3D tilt and turn with perspective, opacity). Layers with picture effects or a
blend mode are drawn on their own transparent image first. An *adjustment layer* applies its effects to
everything that has been drawn below it.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from . import effects, textfx
from .animation import value_at
from .model import Clip, Project

# Returns the picture of a media clip at `local` seconds from the clip's start (or None).
FrameFor = Callable[[Clip, float], "QImage | None"]

CM = QPainter.CompositionMode
BLEND_MODES = {"normal": None, "add": CM.CompositionMode_Plus, "screen": CM.CompositionMode_Screen,
               "multiply": CM.CompositionMode_Multiply, "overlay": CM.CompositionMode_Overlay,
               "lighten": CM.CompositionMode_Lighten, "darken": CM.CompositionMode_Darken,
               "difference": CM.CompositionMode_Difference}
FIT_MODES = ["fit", "fill", "stretch", "blur"]


def compose(project: Project, time: float, width: int, height: int, frame_for: FrameFor) -> QImage:
    canvas = QImage(width, height, QImage.Format.Format_RGB32)
    canvas.fill(QColor(project.background))
    ctx = effects.Context(project, time, width, height)
    k = width / project.width  # canvas pixels per project pixel
    for clip in project.layers_bottom_up():
        if not (clip.start <= time < clip.end):
            continue
        local = time - clip.start
        if clip.type == "adjust":
            canvas = _adjust(canvas, clip, local, ctx, k)
        else:
            _layer(canvas, clip, local, ctx, k, frame_for)
    return canvas


def layer_transform(width: int, height: int, k: float, clip: Clip, local: float, dx: float = 0.0, dy: float = 0.0,
                    scale: float = 1.0, rotation: float = 0.0) -> QTransform:
    """Where a layer's own coordinates (centered on 0, 0) go on the canvas. dx, dy: fractions of the width."""
    t = clip.transform
    tr = QTransform()
    tr.translate(width / 2 + value_at(t.x, local) * k + dx * width, height / 2 + value_at(t.y, local) * k + dy * width)
    tr.rotate(value_at(t.rotation, local) + rotation)
    tilt, turn = value_at(t.rot_x, local), value_at(t.rot_y, local)
    distance = max(width, height) * 1.4  # the farther away the viewer, the weaker the perspective
    if tilt:
        tr.rotate(tilt, Qt.Axis.XAxis, distance)
    if turn:
        tr.rotate(turn, Qt.Axis.YAxis, distance)
    s = value_at(t.scale, local) / 100 * scale
    tr.scale(s, s)
    return tr


def _layer(canvas: QImage, clip: Clip, local: float, ctx: effects.Context, k: float, frame_for: FrameFor) -> None:
    width, height = canvas.width(), canvas.height()
    opacity = min(1.0, max(0.0, value_at(clip.transform.opacity, local) / 100))
    dx, dy, scale, rotation = effects.geometry(clip.effects, ctx, clip, local)
    transform = layer_transform(width, height, k, clip, local, dx, dy, scale, rotation)
    blend = BLEND_MODES.get(clip.blend)
    pixel_effects = effects.has_pixel_effects(clip.effects)

    if not pixel_effects and blend is None:  # the simple case: draw straight onto the canvas
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(opacity)
        p.setTransform(transform)
        _content(p, clip, local, ctx, k, frame_for)
        p.end()
        return

    layer = QImage(width, height, effects.PREMULTIPLIED)
    layer.fill(Qt.GlobalColor.transparent)
    p = QPainter(layer)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setTransform(transform)
    _content(p, clip, local, ctx, k, frame_for)
    p.end()
    if pixel_effects:
        layer = effects.apply_pixel(layer, clip.effects, ctx, clip, local)
    p = QPainter(canvas)
    p.setOpacity(opacity)
    if blend is not None:
        p.setCompositionMode(blend)
    p.drawImage(0, 0, layer)
    p.end()


def _content(p: QPainter, clip: Clip, local: float, ctx: effects.Context, k: float, frame_for: FrameFor) -> None:
    width, height = ctx.width, ctx.height
    if clip.type == "solid":
        p.fillRect(QRectF(-width / 2, -height / 2, width, height), QColor(clip.color))
    elif clip.type == "text":
        textfx.draw_text(p, width, k, clip, local, ctx)
    else:
        picture = frame_for(clip, local)
        if picture is not None and not picture.isNull():
            _draw_picture(p, picture, width, height, clip.fit)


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
        p.setTransform(layer_transform(width, height, k, clip, local, dx, dy, scale, rotation))
        p.drawImage(QRectF(-width / 2, -height / 2, width, height), canvas)
        p.end()
    if effects.has_pixel_effects(clip.effects):
        result = effects.apply_pixel(result, clip.effects, ctx, clip, local).convertToFormat(QImage.Format.Format_RGB32)
    if opacity < 0.999:
        mixed = canvas.copy()
        p = QPainter(mixed)
        p.setOpacity(opacity)
        p.drawImage(0, 0, result)
        p.end()
        result = mixed
    return result if result.format() == QImage.Format.Format_RGB32 else result.convertToFormat(QImage.Format.Format_RGB32)
