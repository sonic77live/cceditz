"""Line icons (24 px grid, 2 px stroke), drawn with QPainter so they stay crisp at any size and take any color."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

# Each icon is a list of strokes; a stroke is ("path", [points...], closed) / ("circle", cx, cy, r) / ("rect", x, y, w, h, r)
# / ("fill", [points]) for a solid shape.
_ICONS: dict[str, list[tuple]] = {
    "undo": [("path", [(9, 14), (4, 9), (9, 4)], False), ("arc_left", None)],
    "redo": [("path", [(15, 14), (20, 9), (15, 4)], False), ("arc_right", None)],
    "export": [("path", [(12, 3), (12, 15)], False), ("path", [(7, 10), (12, 15), (17, 10)], False), ("path", [(5, 21), (19, 21)], False)],
    "media": [("rect", 3, 5, 18, 14, 2), ("path", [(10, 9), (15, 12), (10, 15)], True)],
    "search": [("circle", 11, 11, 7), ("path", [(20, 20), (16, 16)], False)],
    "stills": [("rect", 3, 3, 18, 18, 2), ("circle", 9, 9, 2), ("path", [(21, 15), (16, 10), (5, 21)], False)],
    "sounds": [("path", [(9, 18), (9, 5), (21, 3), (21, 16)], False), ("circle", 6, 18, 3), ("circle", 18, 16, 3)],
    "prev": [("path", [(15, 18), (9, 12), (15, 6)], False)],
    "next": [("path", [(9, 18), (15, 12), (9, 6)], False)],
    "play": [("fill", [(7, 4), (7, 20), (20, 12)])],
    "pause": [("fillrect", 6, 4, 4, 16), ("fillrect", 14, 4, 4, 16)],
    "plus": [("rect", 3, 5, 18, 14, 2), ("path", [(12, 9), (12, 15)], False), ("path", [(9, 12), (15, 12)], False)],
    "music": [("path", [(9, 18), (9, 5), (21, 3), (21, 16)], False), ("circle", 6, 18, 3), ("circle", 18, 16, 3)],
    "home": [("path", [(3, 11), (12, 3), (21, 11)], False), ("path", [(5, 9), (5, 21), (19, 21), (19, 9)], False)],
    "folder": [("path", [(3, 6), (9, 6), (11, 8), (21, 8), (21, 19), (3, 19)], True)],
    "grid": [("rect", 3, 3, 7, 7, 1), ("rect", 14, 3, 7, 7, 1), ("rect", 3, 14, 7, 7, 1), ("rect", 14, 14, 7, 7, 1)],
    "download": [("path", [(12, 3), (12, 15)], False), ("path", [(7, 10), (12, 15), (17, 10)], False), ("path", [(5, 21), (19, 21)], False)],
}


def paint(p: QPainter, name: str, rect: QRectF, color: QColor | str, width: float = 2.0) -> None:
    """Draws icon `name` into `rect`."""
    color = QColor(color)
    s = min(rect.width(), rect.height()) / 24
    ox, oy = rect.center().x() - 12 * s, rect.center().y() - 12 * s

    def pt(x: float, y: float) -> QPointF:
        return QPointF(ox + x * s, oy + y * s)

    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, width * max(s, 0.6), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    for item in _ICONS[name]:
        kind = item[0]
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "path":
            path = QPainterPath(pt(*item[1][0]))
            for q in item[1][1:]:
                path.lineTo(pt(*q))
            if item[2]:
                path.closeSubpath()
            p.drawPath(path)
        elif kind == "circle":
            _, cx, cy, r = item
            p.drawEllipse(pt(cx, cy), r * s, r * s)
        elif kind == "rect":
            _, x, y, w, h, r = item
            p.drawRoundedRect(QRectF(pt(x, y), pt(x + w, y + h)), r * s, r * s)
        elif kind == "fill":
            path = QPainterPath(pt(*item[1][0]))
            for q in item[1][1:]:
                path.lineTo(pt(*q))
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPath(path)
        elif kind == "fillrect":
            _, x, y, w, h = item
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(pt(x, y), pt(x + w, y + h)), 1 * s, 1 * s)
        elif kind in ("arc_left", "arc_right"):  # the hooked line of undo / redo: a straight part and a half circle
            path = QPainterPath()
            if kind == "arc_left":
                path.moveTo(pt(4, 9))
                path.lineTo(pt(15, 9))
                path.arcTo(QRectF(pt(10, 9), pt(20, 19)), 90, -180)
                path.lineTo(pt(12, 19))
            else:
                path.moveTo(pt(20, 9))
                path.lineTo(pt(9, 9))
                path.arcTo(QRectF(pt(4, 9), pt(14, 19)), 90, 180)
                path.lineTo(pt(12, 19))
            p.drawPath(path)
    p.restore()


def icon(name: str, color: QColor | str, size: int = 16, width: float = 2.0, active: QColor | str | None = None) -> QIcon:
    """A QIcon of `name`; `active` (optional) is the color while the button is hovered / checked."""
    result = QIcon()
    for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Active, active or color), (QIcon.Mode.Selected, active or color),
                    (QIcon.Mode.Disabled, QColor(255, 255, 255, 60))):
        for ratio in (1, 2):
            pm = QPixmap(QSize(size * ratio, size * ratio))
            pm.setDevicePixelRatio(ratio)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            paint(p, name, QRectF(0, 0, size, size), c, width)
            p.end()
            result.addPixmap(pm, mode, QIcon.State.Off)
            if mode == QIcon.Mode.Normal and active is not None:
                pm2 = QPixmap(QSize(size * ratio, size * ratio))
                pm2.setDevicePixelRatio(ratio)
                pm2.fill(Qt.GlobalColor.transparent)
                p = QPainter(pm2)
                paint(p, name, QRectF(0, 0, size, size), active, width)
                p.end()
                result.addPixmap(pm2, QIcon.Mode.Normal, QIcon.State.On)
    return result
