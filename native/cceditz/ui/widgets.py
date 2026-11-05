"""Small building blocks shared by the panels, so everything looks and behaves the same."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from . import theme


def muted(text: str, wrap: bool = False) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(wrap)
    return label


def chip(text: str, handler=None, checked: bool = False, tip: str = "") -> QPushButton:
    """A small pill that is lit when `checked`; with a handler it toggles."""
    b = QPushButton(text)
    b.setObjectName("chip")
    b.setCheckable(True)
    b.setChecked(checked)
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    if handler is not None:
        b.toggled.connect(handler)
    return b


def heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("heading")
    return label


def button(text: str, handler=None, tip: str = "", primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys keep going to the timeline
    if primary:
        b.setObjectName("primary")
    if handler is not None:
        b.clicked.connect(handler)
    return b


def icon_button(text: str, handler=None, tip: str = "", size: int = 28) -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setObjectName("iconButton")
    b.setFixedSize(size, size)
    if handler is not None:
        b.clicked.connect(handler)
    return b


class ColorButton(QPushButton):
    """A swatch that opens the color dialog."""

    colorChanged = Signal(str)

    def __init__(self, color: str = "#ffffff", title: str = "Color", allow_empty: bool = False) -> None:
        super().__init__()
        self._title, self._color, self._allow_empty = title, color, allow_empty
        self.setObjectName("swatch")
        self.setFixedSize(52, 24)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clicked.connect(self._pick)
        self._paint()

    def color(self) -> str:
        return self._color

    def setColor(self, color: str) -> None:
        if color != self._color:
            self._color = color
            self._paint()

    def _paint(self) -> None:
        if self._color:
            self.setStyleSheet(f"QPushButton#swatch {{ background: {self._color}; border: 1px solid {theme.LINE_STRONG}; "
                               f"border-radius: 6px; padding: 0; }}")
            self.setText("")
        else:
            self.setStyleSheet(f"QPushButton#swatch {{ background: {theme.BG}; border: 1px dashed {theme.LINE_STRONG}; "
                               f"border-radius: 6px; padding: 0; color: {theme.MUTED}; font-size: 11px; }}")
            self.setText("auto")

    def _pick(self) -> None:
        color = QColorDialog.getColor(QColor(self._color or "#ffffff"), self, self._title)
        if color.isValid():
            self._color = color.name()
            self._paint()
            self.colorChanged.emit(self._color)


class NumberField(QWidget):
    """A slider with a number box next to it."""

    valueChanged = Signal(float)

    def __init__(self, minimum: float, maximum: float, value: float = 0.0, decimals: int = 0, suffix: str = "",
                 step: float = 1.0, slider: bool = True) -> None:
        super().__init__()
        self._scale = 10 ** decimals
        self.spin = QDoubleSpinBox()
        self.spin.setRange(minimum, maximum)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(76)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.slider = QSlider(Qt.Orientation.Horizontal) if slider else None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        if self.slider is not None:
            self.slider.setRange(round(minimum * self._scale), round(maximum * self._scale))
            self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(self.slider, 1)
            self.slider.valueChanged.connect(self._from_slider)
        else:
            row.addStretch(1)
        row.addWidget(self.spin)
        self.spin.valueChanged.connect(self._from_spin)
        self.setValue(value)

    def value(self) -> float:
        return self.spin.value()

    def setValue(self, value: float) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(value)
        self.spin.blockSignals(False)
        if self.slider is not None:
            self.slider.blockSignals(True)
            self.slider.setValue(round(value * self._scale))
            self.slider.blockSignals(False)

    def _from_slider(self, raw: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(raw / self._scale)
        self.spin.blockSignals(False)
        self.valueChanged.emit(raw / self._scale)

    def _from_spin(self, value: float) -> None:
        if self.slider is not None:
            self.slider.blockSignals(True)
            self.slider.setValue(round(value * self._scale))
            self.slider.blockSignals(False)
        self.valueChanged.emit(value)


class Section(QFrame):
    """A titled block that can be folded away. Put widgets into `body`."""

    def __init__(self, title: str, expanded: bool = True) -> None:
        super().__init__()
        self.setObjectName("section")
        self._title = title.upper()
        self.header = QToolButton()
        self.header.setObjectName("sectionHeader")
        self.header.setText(("⌄ " if expanded else "› ") + self._title)
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.header.setSizePolicy(self.header.sizePolicy().horizontalPolicy(), self.header.sizePolicy().verticalPolicy())
        self.header.toggled.connect(self._toggle)
        self.body_widget = QWidget()
        self.body = QVBoxLayout(self.body_widget)
        self.body.setContentsMargins(0, 2, 0, 2)
        self.body.setSpacing(6)
        self.body_widget.setVisible(expanded)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 2)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body_widget)

    def _toggle(self, on: bool) -> None:
        self.header.setText(("⌄ " if on else "› ") + self._title)
        self.body_widget.setVisible(on)

    def row(self, label: str, widget: QWidget, stretch_widget: bool = True) -> QWidget:
        """A line with a label on the left and a control on the right."""
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        name = muted(label)
        name.setFixedWidth(88)
        layout.addWidget(name)
        layout.addWidget(widget, 1 if stretch_widget else 0)
        if not stretch_widget:
            layout.addStretch(1)
        self.body.addWidget(line)
        return line


def scroll_area(inner: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(inner)
    return area


def panel_layout(widget: QWidget, title: str, subtitle: str = "") -> QVBoxLayout:
    """The standard frame of a side panel: margins and a heading."""
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(18, 10, 8, 12)
    layout.setSpacing(8)
    top = QHBoxLayout()
    name = QLabel(title)
    name.setStyleSheet("font-weight: 600; font-size: 13px;")
    top.addWidget(name)
    top.addStretch(1)
    if subtitle:
        top.addWidget(muted(subtitle))
    layout.addLayout(top)
    return layout
