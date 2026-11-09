"""A visual editor for easing curves: drag the two handles of a cubic bezier (the speed graph of After Effects, reduced to what
matters for one move between two keyframes) and watch a dot move with it. Gives back a "bezier:x1,y1,x2,y2" ease for the keys."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import animation as an
from . import theme
from .widgets import button, muted

PRESETS = {
    "Linear": (0.25, 0.25, 0.75, 0.75), "Ease": (0.42, 0.0, 0.58, 1.0), "Ease in": (0.42, 0.0, 1.0, 1.0), "Ease out": (0.0, 0.0, 0.58, 1.0),
    "Snap": (0.16, 1.0, 0.3, 1.0), "Whip": (0.9, 0.0, 0.1, 1.0), "Punch": (0.1, 0.9, 0.2, 1.0), "Overshoot": (0.3, 1.6, 0.5, 1.0),
    "Anticipate": (0.5, -0.6, 0.7, 0.0), "Slow start": (0.7, 0.0, 1.0, 1.0),
}
Y_MIN, Y_MAX = -0.6, 1.7   # the graph shows a little more than 0..1 so overshoot has room


def parse(spec: str) -> tuple[float, float, float, float]:
    """The four numbers of a bezier ease (any other ease name gives the nearest preset)."""
    if spec.startswith("bezier:"):
        try:
            x1, y1, x2, y2 = (float(v) for v in spec.split(":", 1)[1].split(","))
            return x1, y1, x2, y2
        except ValueError:
            pass
    return {"ease": PRESETS["Ease"], "ease_in": PRESETS["Ease in"], "ease_out": PRESETS["Ease out"]}.get(spec, PRESETS["Linear"])


class CurveCanvas(QWidget):
    changed = Signal()

    def __init__(self, points: tuple[float, float, float, float]) -> None:
        super().__init__()
        self.points = list(points)  # x1, y1, x2, y2
        self._grab: int | None = None
        self.setMinimumSize(300, 300)
        self.setMouseTracking(True)

    # graph coordinates <-> widget coordinates
    def _area(self) -> QRectF:
        return QRectF(self.rect()).adjusted(28, 14, -14, -24)

    def to_widget(self, x: float, y: float) -> QPointF:
        a = self._area()
        return QPointF(a.left() + x * a.width(), a.bottom() - (y - Y_MIN) / (Y_MAX - Y_MIN) * a.height())

    def to_graph(self, p: QPointF) -> tuple[float, float]:
        a = self._area()
        return (p.x() - a.left()) / a.width(), Y_MIN + (a.bottom() - p.y()) / a.height() * (Y_MAX - Y_MIN)

    def set_points(self, points) -> None:
        self.points = list(points)
        self.changed.emit()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.SURFACE))
        a = self._area()
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        for i in range(0, 11):
            x = a.left() + a.width() * i / 10
            p.drawLine(QPointF(x, a.top()), QPointF(x, a.bottom()))
        for v in (-0.5, 0.0, 0.5, 1.0, 1.5):
            y = self.to_widget(0, v).y()
            p.setPen(QPen(QColor(255, 255, 255, 60 if v in (0.0, 1.0) else 18), 1))
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QPointF(4, y + 4), f"{v:g}")
        x1, y1, x2, y2 = self.points
        start, end = self.to_widget(0, 0), self.to_widget(1, 1)
        h1, h2 = self.to_widget(x1, y1), self.to_widget(x2, y2)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.drawLine(start, h1)
        p.drawLine(end, h2)
        path = QPainterPath(start)
        path.cubicTo(h1, h2, end)
        p.setPen(QPen(QColor(theme.ACCENT), 2.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor(theme.ACCENT), 1.5))
        for h in (h1, h2):
            p.drawEllipse(h, 6, 6)
        p.setBrush(QColor(theme.MUTED))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(start, 3, 3)
        p.drawEllipse(end, 3, 3)

    def _nearest(self, pos: QPointF) -> int | None:
        for i in (0, 1):
            h = self.to_widget(self.points[2 * i], self.points[2 * i + 1])
            if math.hypot(h.x() - pos.x(), h.y() - pos.y()) <= 12:
                return i
        return None

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._grab = self._nearest(e.position())

    def mouseMoveEvent(self, e) -> None:
        if self._grab is None:
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._nearest(e.position()) is not None else Qt.CursorShape.ArrowCursor)
            return
        x, y = self.to_graph(e.position())
        self.points[2 * self._grab] = round(min(1.0, max(0.0, x)), 3)
        self.points[2 * self._grab + 1] = round(min(Y_MAX, max(Y_MIN, y)), 3)
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        self._grab = None


class MotionPreview(QWidget):
    """A dot that moves along a line with the curve, over and over, so the feel of the ease can be judged."""

    def __init__(self, canvas: CurveCanvas) -> None:
        super().__init__()
        self.canvas = canvas
        self.t = 0.0
        self.setFixedHeight(34)
        timer = QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(33)

    def _tick(self) -> None:
        self.t = (self.t + 0.033 / 1.6) % 1.4  # a move of 1.1 s, then a short pause
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, right, y = 18.0, self.width() - 18.0, self.height() / 2
        p.setPen(QPen(QColor(255, 255, 255, 40), 2))
        p.drawLine(QPointF(left, y), QPointF(right, y))
        f = min(1.0, self.t / 1.0)
        progress = an.ease_curve(an.bezier_spec(*self.canvas.points), f)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(QPointF(left + (right - left) * progress, y), 7, 7)


class CurveEditor(QDialog):
    def __init__(self, parent, spec: str = "ease") -> None:
        super().__init__(parent)
        self.setWindowTitle("Easing curve")
        self.canvas = CurveCanvas(parse(spec))
        self.canvas.changed.connect(self._update_numbers)
        self.numbers = QLabel()
        self.numbers.setObjectName("muted")
        column = QVBoxLayout(self)
        column.addWidget(muted("Drag the two handles. The curve is progress over time between two keyframes: steep = fast, flat = slow, "
                               "above 1 or below 0 = overshoot.", wrap=True))
        column.addWidget(self.canvas, 1)
        column.addWidget(MotionPreview(self.canvas))
        column.addWidget(self.numbers)
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, (name, points) in enumerate(PRESETS.items()):
            b = button(name, lambda _=False, pts=points: self.canvas.set_points(pts))
            grid.addWidget(b, i // 5, i % 5)
        column.addLayout(grid)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)
        self.resize(460, 600)
        self._update_numbers()

    def _update_numbers(self) -> None:
        self.numbers.setText("cubic-bezier(" + ", ".join(f"{v:g}" for v in self.canvas.points) + ")")

    def spec(self) -> str:
        return an.bezier_spec(*self.canvas.points)

    @staticmethod
    def ask(parent, spec: str = "ease") -> str | None:
        dialog = CurveEditor(parent, spec)
        return dialog.spec() if dialog.exec() == QDialog.DialogCode.Accepted else None
