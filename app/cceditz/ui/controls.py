"""More building blocks that give the panels the look of the design: wrapping chips, segmented controls,
text look swatches, stat boxes and bar strips."""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme


class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps them into new lines, like chips in a web page."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list = []
        self._space = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect: QRect, apply: bool) -> int:
        x, y, line_h = rect.x(), rect.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_h > 0:
                x = rect.x()
                y += line_h + self._space
                line_h = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._space
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


def flow(widgets: list[QWidget], spacing: int = 6) -> QWidget:
    holder = QWidget()
    layout = FlowLayout(holder, spacing)
    for w in widgets:
        layout.addWidget(w)
    return holder


class ChipGroup(QWidget):
    """A wrapping set of chips. Exactly one is lit (`exclusive`) or each toggles on its own; clicking reports the name."""

    picked = Signal(str)

    def __init__(self, names: list[str], current: str | None = None, spacing: int = 6) -> None:
        super().__init__()
        self._layout = FlowLayout(self, spacing)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.chips: dict[str, QPushButton] = {}
        for name in names:
            chip = QPushButton(name.replace("&", "&&"))  # (a single & would underline the next letter)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.clicked.connect(lambda _=False, n=name: self.picked.emit(n))
            self.group.addButton(chip)
            self._layout.addWidget(chip)
            self.chips[name] = chip
        if current in self.chips:
            self.chips[current].setChecked(True)

    def set_current(self, name: str | None) -> None:
        if name in self.chips:
            self.chips[name].setChecked(True)
        else:  # nothing is lit
            self.group.setExclusive(False)
            for chip in self.chips.values():
                chip.setChecked(False)
            self.group.setExclusive(True)

    def current(self) -> str | None:
        return next((n for n, c in self.chips.items() if c.isChecked()), None)


class Segmented(QFrame):
    """A row of buttons of which one is on: a combo box in the shape of the design. Same calls as a QComboBox."""

    activated = Signal(int)
    currentIndexChanged = Signal(int)

    def __init__(self, items: list[str] | None = None) -> None:
        super().__init__()
        self.setObjectName("segmented")
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(2, 2, 2, 2)
        self._row.setSpacing(2)
        self._group = QButtonGroup(self)
        self._buttons: list[QPushButton] = []
        self._data: list[Any] = []
        self._index = -1
        for text in items or []:
            self.addItem(text)

    def addItem(self, text: str, data: Any = None) -> None:
        b = QPushButton(text)
        b.setObjectName("seg")
        b.setMinimumWidth(0)
        b.setCheckable(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        index = len(self._buttons)
        b.clicked.connect(lambda _=False, i=index: self._clicked(i))
        self._group.addButton(b)
        self._row.addWidget(b, 1)
        self._buttons.append(b)
        self._data.append(data if data is not None else text)
        if self._index < 0:
            self.setCurrentIndex(0)

    def addItems(self, items: list[str]) -> None:
        for text in items:
            self.addItem(text)

    def _clicked(self, index: int) -> None:
        self.setCurrentIndex(index)
        self.activated.emit(index)

    def setCurrentIndex(self, index: int) -> None:
        if not 0 <= index < len(self._buttons):
            return
        self._buttons[index].setChecked(True)
        if index != self._index:
            self._index = index
            self.currentIndexChanged.emit(index)

    def currentIndex(self) -> int:
        return self._index

    def currentText(self) -> str:
        return self._buttons[self._index].text() if self._index >= 0 else ""

    def currentData(self) -> Any:
        return self._data[self._index] if self._index >= 0 else None

    def setCurrentText(self, text: str) -> None:
        for i, b in enumerate(self._buttons):
            if b.text() == text:
                self.setCurrentIndex(i)
                return

    def findData(self, data: Any) -> int:
        return self._data.index(data) if data in self._data else -1


# --- look swatches ------------------------------------------------------------------------------------------------------

def paint_look(p: QPainter, rect: QRectF, style, text: str, size: float = 0.46) -> None:
    """Draws `text` the way a text style would show it, small: fill or gradient, outline and glow."""
    font = QFont(style.font or "Impact")
    font.setPixelSize(max(8, int(rect.height() * size)))
    font.setBold(bool(style.bold))
    font.setItalic(bool(style.italic) or style.skew < -2)
    path = QPainterPath()
    path.addText(0, 0, font, text.upper() if style.uppercase else text)
    box = path.boundingRect()
    if box.width() > rect.width() * 0.86:
        k = rect.width() * 0.86 / box.width()
        path = QPainterPath()
        font.setPixelSize(max(6, int(font.pixelSize() * k)))
        path.addText(0, 0, font, text.upper() if style.uppercase else text)
        box = path.boundingRect()
    path.translate(rect.center().x() - box.center().x(), rect.center().y() - box.center().y())
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if style.glow_radius > 0:
        glow = QColor(style.glow_color)
        for width, alpha in ((9, 28), (6, 44), (3, 70)):
            glow.setAlpha(alpha)
            p.setPen(QPen(glow, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
    if style.depth > 0:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(style.depth_color or style.stroke_color))
        p.drawPath(path.translated(0, 2))
    if style.stroke_width > 0:
        p.setPen(QPen(QColor(style.stroke_color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
    if style.fill_mode == "solid":
        fill = QColor(style.color)
    else:
        top = path.boundingRect()
        fill = QLinearGradient(top.topLeft(), top.bottomLeft())
        fill.setColorAt(0, QColor(style.color))
        fill.setColorAt(1, QColor(style.color2))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawPath(path)


class _Tile(QAbstractButton):
    def __init__(self, style, text: str, height: int) -> None:
        super().__init__()
        self.style_ = style
        self.text_ = text
        self.setCheckable(True)
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(124, 108, 255, 46))
            p.drawRoundedRect(self.rect().adjusted(-1, -1, 1, 1), 11, 11)
        p.setBrush(QColor("#0d0d14"))
        p.setPen(QPen(QColor(theme.ACCENT if on else theme.LINE), 1))
        p.drawRoundedRect(r, 9, 9)
        paint_look(p, r, self.style_, self.text_)


class LookGrid(QWidget):
    """Text looks as small pictures; clicking one reports its name."""

    picked = Signal(str)

    def __init__(self, looks: dict, text: str = "Aa", columns: int = 5, tile_height: int = 46, names: bool = True,
                 tile_width: int | None = None) -> None:
        super().__init__()
        self.tiles: dict[str, _Tile] = {}
        group = QButtonGroup(self)
        cells: list[QWidget] = []
        for name, look in looks.items():
            style = getattr(look, "style", look)
            tile = _Tile(style, text, tile_height)
            if tile_width:
                tile.setFixedWidth(tile_width)
            tile.clicked.connect(lambda _=False, n=name: self.picked.emit(n))
            group.addButton(tile)
            self.tiles[name] = tile
            cell = QWidget()
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(3)
            column.addWidget(tile)
            if names:
                label = QLabel(name)
                label.setObjectName("muted")
                label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                label.setStyleSheet("font-size: 10.5px;")
                label.setMinimumWidth(0)
                label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                column.addWidget(label)
            cells.append(cell)
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(7)
        grid.setVerticalSpacing(7)
        for i, cell in enumerate(cells):
            grid.addWidget(cell, i // columns, i % columns)
        for c in range(columns):
            grid.setColumnStretch(c, 1)

    def set_current(self, name: str | None) -> None:
        for n, tile in self.tiles.items():
            tile.setChecked(n == name)


# --- stats and bars -------------------------------------------------------------------------------------------------------

class Stat(QFrame):
    """A boxed number with a caption."""

    def __init__(self, caption: str, color: str | None = None) -> None:
        super().__init__()
        self.setObjectName("stat")
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 10, 12, 10)
        column.setSpacing(2)
        self.value = QLabel("–")
        self.value.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 20px; font-weight: 600;"
                                 + (f" color: {color};" if color else ""))
        self.caption = QLabel(caption)
        self.caption.setObjectName("muted")
        self.caption.setStyleSheet("font-size: 11.5px;")
        column.addWidget(self.value)
        column.addWidget(self.caption)

    def set(self, text: str) -> None:
        self.value.setText(text)


class BarStrip(QWidget):
    """The beat strip: tall yellow bars on every fourth beat, short grey ones between."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(44)
        self._levels: list[float] = []

    def set_beats(self, count: int) -> None:
        rng = np.random.default_rng(7)
        n = 48 if count else 0
        self._levels = [float(0.7 + rng.random() * 0.3 if i % 4 == 0 else 0.2 + rng.random() * 0.3) for i in range(n)]
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(theme.BG))
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawRoundedRect(r, 8, 8)
        if not self._levels:
            return
        inner = r.adjusted(8, 6, -8, -6)
        step = inner.width() / len(self._levels)
        p.setPen(Qt.PenStyle.NoPen)
        for i, level in enumerate(self._levels):
            p.setBrush(QColor(theme.BEAT if i % 4 == 0 else "#4a4a66"))
            h = inner.height() * level
            p.drawRoundedRect(QRectF(inner.left() + i * step, inner.bottom() - h, max(1.0, step - 2), h), 1, 1)


def labelled(text: str, widget: QWidget, width: int = 96, color: str | None = None) -> QWidget:
    """A line with a muted label of fixed width on the left and a control on the right."""
    line = QWidget()
    row = QHBoxLayout(line)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    name = QLabel(text)
    name.setObjectName("muted")
    if color:
        name.setStyleSheet(f"color: {color};")
    name.setFixedWidth(width)
    row.addWidget(name)
    row.addWidget(widget, 1)
    return line
