"""Layer masks, as in After Effects: rectangles, ellipses and polygons with feather, expansion, opacity, invert and a mode that
decides how several masks combine (add, subtract, intersect, difference). Every number can be keyframed or wiggled like any other
property, and masks move with their layer (they live in the layer's own coordinates).

`mask_alpha` returns the combined mask of a layer as a float array (0..1) the size of the composition, or None if the layer has
no active mask.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF, QTransform

from . import effects_more as more
from .animation import value_at
from .model import Clip, Mask

MODES = [("add", "Add"), ("subtract", "Subtract"), ("intersect", "Intersect"), ("difference", "Difference")]
SHAPES = [("rect", "Rectangle"), ("ellipse", "Ellipse"), ("polygon", "Polygon")]


def star_points(n: int = 5, inner: float = 0.45) -> list[list[float]]:
    """Vertices (-1..1) of a star: the default polygon is a hexagon, a star is one click away."""
    out = []
    for i in range(2 * n):
        r = 1.0 if i % 2 == 0 else inner
        a = -math.pi / 2 + i * math.pi / n
        out.append([round(math.cos(a) * r, 4), round(math.sin(a) * r, 4)])
    return out


def regular_points(n: int) -> list[list[float]]:
    return [[round(math.cos(-math.pi / 2 + i * 2 * math.pi / n), 4), round(math.sin(-math.pi / 2 + i * 2 * math.pi / n), 4)] for i in range(n)]


def new_mask(shape: str = "rect", width: float = 600.0, height: float = 400.0) -> Mask:
    mask = Mask(shape=shape)
    mask.width.value, mask.height.value = width, height
    if shape == "polygon":
        mask.points = regular_points(6)
        mask.height.value = width
    return mask


def values(mask: Mask, local: float) -> dict:
    """The numbers of a mask at one moment of its layer."""
    return {name: value_at(getattr(mask, name), local) for name in ("x", "y", "width", "height", "rotation", "feather", "expansion", "opacity")}


def shape_path(mask: Mask, v: dict, k: float) -> QPainterPath:
    """The mask's outline in layer coordinates (canvas pixels, centered on the layer), already rotated and moved."""
    grow = v["expansion"] * k
    w, h = max(0.0, v["width"] * k + 2 * grow), max(0.0, v["height"] * k + 2 * grow)
    path = QPainterPath()
    if mask.shape == "ellipse":
        path.addEllipse(QRectF(-w / 2, -h / 2, w, h))
    elif mask.shape == "polygon" and len(mask.points) >= 3:
        # the vertices are fractions of half the box, so width and height stretch the shape
        poly = QPolygonF([QPointF(px * w / 2, py * h / 2) for px, py in mask.points])
        path.addPolygon(poly)
        path.closeSubpath()
    else:
        radius = min(mask.roundness * k, w / 2, h / 2)
        if radius > 0.5:
            path.addRoundedRect(QRectF(-w / 2, -h / 2, w, h), radius, radius)
        else:
            path.addRect(QRectF(-w / 2, -h / 2, w, h))
    tr = QTransform()
    tr.translate(v["x"] * k, v["y"] * k)
    tr.rotate(v["rotation"])
    return tr.map(path)


def _one(mask: Mask, local: float, transform: QTransform, width: int, height: int, k: float) -> np.ndarray:
    v = values(mask, local)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setTransform(transform)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("white"))
    p.drawPath(shape_path(mask, v, k))
    p.end()
    alpha = more.view(image)[..., 3].astype(np.float32) / 255.0
    if v["feather"] > 0.05:
        scale = math.sqrt(abs(transform.determinant()))  # the feather is in layer pixels: it grows with the layer
        alpha = np.clip(more.gaussian(alpha, v["feather"] * k * scale / 2), 0, 1)
    if mask.invert:
        alpha = 1.0 - alpha
    return alpha * float(min(1.0, max(0.0, v["opacity"] / 100)))


def active(clip: Clip) -> list[Mask]:
    return [m for m in clip.masks if m.enabled]


def mask_alpha(clip: Clip, local: float, transform: QTransform, width: int, height: int, k: float) -> np.ndarray | None:
    masks = active(clip)
    if not masks:
        return None
    result: np.ndarray | None = None
    for mask in masks:
        m = _one(mask, local, transform, width, height, k)
        if result is None:
            result = 1.0 - m if mask.mode == "subtract" else m
        elif mask.mode == "subtract":
            result = result * (1.0 - m)
        elif mask.mode == "intersect":
            result = result * m
        elif mask.mode == "difference":
            result = np.abs(result - m)
        else:  # add
            result = result + m - result * m
    return result
