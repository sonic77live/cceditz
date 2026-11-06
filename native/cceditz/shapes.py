"""Shape layers: rectangles, ellipses, lines, polygons and stars with a fill, a stroke and trim paths (animate Trim start / Trim end
to make an outline draw itself on). They are vector shapes, so they stay sharp at any size and any export resolution."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from .animation import value_at
from .model import Clip

KINDS = [("rect", "Rectangle"), ("ellipse", "Ellipse"), ("line", "Line"), ("polygon", "Polygon"), ("star", "Star")]


def polygon_points(sides: int, inner: float | None, rx: float, ry: float) -> list[QPointF]:
    """Vertices of a regular polygon, or of a star when `inner` (0..1) is given."""
    n = max(3, int(sides))
    points = []
    for i in range(2 * n if inner is not None else n):
        r = 1.0 if (inner is None or i % 2 == 0) else inner
        a = -math.pi / 2 + i * (math.pi / n if inner is not None else 2 * math.pi / n)
        points.append(QPointF(math.cos(a) * rx * r, math.sin(a) * ry * r))
    return points


def path_of(clip: Clip, k: float = 1.0) -> QPainterPath:
    """The outline in layer coordinates (centered on 0, 0), scaled by k (canvas pixels per project pixel)."""
    w, h = max(0.0, clip.sh_w * k), max(0.0, clip.sh_h * k)
    path = QPainterPath()
    if clip.sh_kind == "ellipse":
        path.addEllipse(QRectF(-w / 2, -h / 2, w, h))
    elif clip.sh_kind == "line":
        path.moveTo(-w / 2, 0)
        path.lineTo(w / 2, 0)
    elif clip.sh_kind in ("polygon", "star"):
        pts = polygon_points(clip.sh_sides, clip.sh_inner / 100 if clip.sh_kind == "star" else None, w / 2, h / 2)
        path.moveTo(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        path.closeSubpath()
    else:
        radius = min(clip.sh_radius * k, w / 2, h / 2)
        if radius > 0.5:
            path.addRoundedRect(QRectF(-w / 2, -h / 2, w, h), radius, radius)
        else:
            path.addRect(QRectF(-w / 2, -h / 2, w, h))
    return path


def bounds(clip: Clip) -> QRectF:
    """The box of the shape in project pixels (a line gets a little height so it can be grabbed)."""
    h = max(clip.sh_stroke_w, 24.0) if clip.sh_kind == "line" else clip.sh_h
    return QRectF(-clip.sh_w / 2, -h / 2, clip.sh_w, h)


def draw(p: QPainter, clip: Clip, local: float, k: float) -> None:
    path = path_of(clip, k)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if clip.sh_fill and clip.sh_kind != "line":
        p.fillPath(path, QColor(clip.color))
    width = clip.sh_stroke_w * k
    if width > 0:
        start = min(100.0, max(0.0, value_at(clip.transform.trim_start, local)))
        end = min(100.0, max(0.0, value_at(clip.transform.trim_end, local)))
        pen = QPen(QColor(clip.sh_stroke), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap if clip.sh_cap == "round" else Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin if clip.sh_cap == "round" else Qt.PenJoinStyle.MiterJoin)
        if start > 0.01 or end < 99.99:  # trim paths: only the part from start to end of the outline is drawn
            length = path.length()
            if end > start + 1e-6 and length > 0:
                visible, offset = (end - start) / 100 * length, start / 100 * length
                pen.setDashPattern([max(1e-4, visible) / width, (length * 2 + 10) / width])
                pen.setDashOffset(-offset / width)
                p.strokePath(path, pen)
        else:
            p.strokePath(path, pen)
    p.restore()
