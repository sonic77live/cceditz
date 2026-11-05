"""Numbers you drag sideways to change, as in After Effects."""

from __future__ import annotations

import ast
import operator
import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QLineEdit, QWidget

from . import theme

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _calc(expression: str) -> float | None:
    """Evaluates a plain sum like 960/2+10 (numbers, + - * / and a minus sign only)."""

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = walk(node.operand)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError

    try:
        return walk(ast.parse(expression.strip(), mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, RecursionError, OverflowError):
        return None


def evaluate(text: str, current: float) -> float | None:
    """What was typed into a number field.

    A plain number sets the value. A leading + * / (or +=  -=  *=  /=) works on the value that is there: `+50` adds 50, `*2`
    doubles it. `-50` is minus fifty. Simple sums like `960/2+10` work too. None if it cannot be understood.
    """
    t = text.strip().replace(",", ".").replace("×", "*").replace("−", "-")
    t = re.sub(r"(px|%|°|s|x)\s*$", "", t, flags=re.IGNORECASE).strip()
    if not t:
        return None
    relative = re.match(r"^([+\-*/])=?\s*(.+)$", t)
    if relative and (relative.group(1) != "-" or t.startswith("-=")):
        op, rhs = relative.group(1), _calc(relative.group(2))
        if rhs is None:
            return None
        if op == "/":
            return current / rhs if rhs else None
        return {"+": current + rhs, "-": current - rhs, "*": current * rhs}[op]
    return _calc(t)


class _NumberEdit(QLineEdit):
    """The text box that opens when a field is clicked: Enter keeps, Esc cancels, Up / Down nudge."""

    committed = Signal(str)
    cancelled = Signal()
    nudged = Signal(float)

    def keyPressEvent(self, e) -> None:
        key = e.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self.committed.emit(self.text())
        elif key == Qt.Key.Key_Escape:
            self.cancelled.emit()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            m = e.modifiers()
            size = 10.0 if m & Qt.KeyboardModifier.ShiftModifier else 0.1 if m & Qt.KeyboardModifier.ControlModifier else 1.0
            self.nudged.emit(size if key == Qt.Key.Key_Up else -size)
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e) -> None:
        if self.isVisible():
            self.committed.emit(self.text())
        super().focusOutEvent(e)


class ScrubField(QWidget):
    """A value you drag sideways to change, like After Effects.

    * Drag left / right: the value changes live and without limit (the pointer is held in place, so it never runs into
      the screen edge, which in After Effects it does). Shift is ten times faster, Ctrl ten times finer.
    * Click without dragging: type a value. Enter keeps it, Esc cancels. Sums and `+50`, `*2`, `/2` work on the value that is
      there. Up / Down nudge by one step (Shift ten steps, Ctrl a tenth).
    * Ctrl + mouse wheel changes it by one step.

    It has the calls of a QDoubleSpinBox, so the rest of the app does not care. `scrubbing(value)` is sent while dragging
    (show it, do not save it yet); `valueChanged(value)` when a change is final (end of a drag, typed value, setValue).
    """

    valueChanged = Signal(float)
    scrubbing = Signal(float)

    DRAG_START = 3  # pixels before a press becomes a drag

    def __init__(self, minimum: float = 0.0, maximum: float = 100.0, decimals: int = 0, suffix: str = "", step: float = 1.0) -> None:
        super().__init__()
        self._min, self._max, self._decimals, self._suffix, self._step = minimum, maximum, decimals, suffix, step
        self._value = max(minimum, min(maximum, 0.0))
        self._exact = self._value
        self._align = Qt.AlignmentFlag.AlignRight
        self._press = None
        self._last = None
        self._start_value = 0.0
        self._dragging = False
        self._hover = False
        self._edit: _NumberEdit | None = None
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(24)
        self.setMinimumWidth(48)

    # --- the calls of a QDoubleSpinBox ----------------------------------------------------------------------------

    def setRange(self, minimum: float, maximum: float) -> None:
        self._min, self._max = minimum, maximum
        self._set(self._value, emit=False)

    def setDecimals(self, decimals: int) -> None:
        self._decimals = decimals
        self.update()

    def setSingleStep(self, step: float) -> None:
        self._step = step

    def setSuffix(self, suffix: str) -> None:
        self._suffix = suffix
        self.update()

    def setAlignment(self, alignment) -> None:
        self._align = alignment
        self.update()

    def minimum(self) -> float:
        return self._min

    def maximum(self) -> float:
        return self._max

    def value(self) -> float:
        return self._value

    def setValue(self, value: float) -> None:
        self._set(value, emit=True)

    def text(self) -> str:
        return f"{self._value:.{self._decimals}f}{self._suffix}"

    def sizeHint(self) -> QSize:
        return QSize(max(64, self.fontMetrics().horizontalAdvance(self.text()) + 12), 24)

    def _round(self, value: float) -> float:
        return round(max(self._min, min(self._max, value)), self._decimals)

    def _set(self, value: float, emit: bool) -> bool:
        value = self._round(value)
        self._exact = value
        if abs(value - self._value) < 10 ** -(self._decimals + 3):
            return False
        self._value = value
        self.update()
        if emit:
            self.valueChanged.emit(value)
        return True

    def _pixel_step(self) -> float:
        return max(self._step, 10 ** -self._decimals)

    # --- drawing --------------------------------------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        if self._edit is not None and self._edit.isVisible():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 2.5, -0.5, -2.5)
        if self._hover or self._dragging:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.HOVER))
            p.drawRoundedRect(r, 5, 5)
        font = QFont(theme.MONO_FONT)
        font.setPixelSize(12)
        p.setFont(font)
        colour = QColor("white" if self._dragging else theme.ACCENT_HOVER)
        p.setPen(colour)
        text_rect = r.adjusted(6, 0, -6, 0)
        p.drawText(text_rect, int(self._align | Qt.AlignmentFlag.AlignVCenter), self.text())
        width = p.fontMetrics().horizontalAdvance(self.text())
        x = text_rect.right() - width if self._align & Qt.AlignmentFlag.AlignRight else text_rect.left()
        y = r.center().y() + 8
        p.setPen(QPen(colour, 1, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(x, y), QPointF(x + width, y))

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(e)

    # --- dragging -------------------------------------------------------------------------------------------------

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._press = e.globalPosition().toPoint()
        self._last = self._press
        self._start_value = self._value
        self._dragging = False

    def mouseMoveEvent(self, e) -> None:
        if self._press is None or not (e.buttons() & Qt.MouseButton.LeftButton):
            return
        here = e.globalPosition().toPoint()
        if not self._dragging:
            if abs(here.x() - self._press.x()) < self.DRAG_START:
                return
            self._dragging = True
            self._last = self._press
            self.setCursor(Qt.CursorShape.BlankCursor)
        m = e.modifiers()
        speed = 10.0 if m & Qt.KeyboardModifier.ShiftModifier else 0.1 if m & Qt.KeyboardModifier.ControlModifier else 1.0
        exact = max(self._min, min(self._max, self._exact + (here.x() - self._last.x()) * self._pixel_step() * speed))
        shown = self._round(exact)
        if abs(shown - self._value) > 1e-12:
            self._value = shown
            self.scrubbing.emit(shown)
        self._exact = exact  # (sub-pixel amounts add up: a slow drag still moves)
        self._last = here
        if QGuiApplication.platformName() != "offscreen":  # hold the pointer where it is: no screen edge to run into
            QCursor.setPos(self._press)
            self._last = self._press
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        was_dragging = self._dragging
        self._press = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.update()
        if was_dragging:
            if abs(self._value - self._start_value) > 1e-12:
                self.valueChanged.emit(self._value)
        else:
            self.open_editor()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.setValue(self._value + (self._step if e.angleDelta().y() > 0 else -self._step))
            e.accept()
        else:
            e.ignore()  # the panel scrolls

    # --- typing ----------------------------------------------------------------------------------------------------

    def open_editor(self) -> None:
        if self._edit is None:
            self._edit = _NumberEdit(self)
            self._edit.setStyleSheet(f"QLineEdit {{ background: {theme.BG}; border: 1px solid {theme.ACCENT}; border-radius: 5px; "
                                     f"padding: 0 5px; font-family: '{theme.MONO_FONT}', Consolas; font-size: 12px; }}")
            self._edit.setAlignment(self._align | Qt.AlignmentFlag.AlignVCenter)
            self._edit.committed.connect(self._finish_edit)
            self._edit.cancelled.connect(self._cancel_edit)
            self._edit.nudged.connect(self._nudge_edit)
        self._edit.setGeometry(self.rect().adjusted(0, 1, 0, -1))
        self._edit.setText(f"{self._value:.{self._decimals}f}")
        self._edit.show()
        self._edit.setFocus()
        self._edit.selectAll()
        self.update()

    def _nudge_edit(self, amount: float) -> None:
        typed = evaluate(self._edit.text(), self._value)
        value = self._round((self._value if typed is None else typed) + amount * self._pixel_step())
        self._edit.setText(f"{value:.{self._decimals}f}")
        self._edit.selectAll()
        self._set(value, emit=True)

    def _finish_edit(self, text: str) -> None:
        if self._edit is None or not self._edit.isVisible():
            return
        value = evaluate(text, self._value)
        self._edit.hide()
        if value is not None:
            self._set(value, emit=True)
        self.update()

    def _cancel_edit(self) -> None:
        if self._edit is not None:
            self._edit.hide()
        self.update()
