"""The Text tab: what the text says and how it looks and moves."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QCheckBox, QComboBox, QFontComboBox, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from .. import textfx, textstyles
from ..session import Session
from .widgets import ColorButton, NumberField, Section, button, muted, panel_layout, scroll_area


class TextPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._loading = False
        self._fields: dict[str, tuple[str, QWidget]] = {}  # style attribute -> (kind, widget)

        outer = panel_layout(self, "Text")
        self.empty = muted("Select a text clip, or add one with + Text on the timeline.", wrap=True)
        outer.addWidget(self.empty)

        self.body = QWidget()
        column = QVBoxLayout(self.body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(10)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(70)
        self.text_edit.setPlaceholderText("Type your text…")
        self.text_edit.textChanged.connect(self._text_edited)
        column.addWidget(self.text_edit)

        self.group_box = QCheckBox("Change all captions of this group together")
        self.group_box.setChecked(True)
        self.group_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        column.addWidget(self.group_box)

        # --- looks
        looks = Section("Look")
        self.look_box = QComboBox()
        self.look_box.addItems(textstyles.looks(session.project))
        apply_row = QHBoxLayout()
        apply_row.addWidget(self.look_box, 1)
        apply_row.addWidget(button("Apply", self._apply_look, "Replaces the style and effects of the text"))
        holder = QWidget()
        holder.setLayout(apply_row)
        apply_row.setContentsMargins(0, 0, 0, 0)
        looks.body.addWidget(holder)
        looks.body.addWidget(muted("Looks set the font, colors, 3D, glow, letter animation and effects in one go. "
                                   "Everything below can be changed afterwards.", wrap=True))
        column.addWidget(looks)

        # --- font
        font = Section("Font")
        self.font_box = QFontComboBox()
        self.font_box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.font_box.currentFontChanged.connect(lambda f: self._style("font", f.family()))
        self._fields["font"] = ("font", self.font_box)
        font.body.addWidget(self.font_box)
        font.row("Size", self._num("size", 4, 1500, 0, " px"))
        flags = QHBoxLayout()
        flags_widget = QWidget()
        flags_widget.setLayout(flags)
        flags.setContentsMargins(0, 0, 0, 0)
        for attr, label in (("uppercase", "CAPS"), ("bold", "Bold"), ("italic", "Italic")):
            flags.addWidget(self._check(attr, label))
        flags.addStretch(1)
        font.body.addWidget(flags_widget)
        font.row("Letter space", self._num("letter_spacing", -20, 200, 0, " px"))
        font.row("Line height", self._num("line_height", 0.5, 2.5, 2, "×", 0.05))
        font.row("Slant", self._num("skew", -45, 45, 0, " °"))
        column.addWidget(font)

        # --- fill
        fill = Section("Fill")
        fill.row("Type", self._choice("fill_mode", textfx.GRADIENTS))
        fill.row("Color", self._color("color", "Text color"), False)
        fill.row("Second color", self._color("color2", "Second color"), False)
        fill.row("Angle", self._num("gradient_angle", 0, 360, 0, " °"))
        column.addWidget(fill)

        # --- outline
        outline = Section("Outline & shadow")
        outline.row("Width", self._num("stroke_width", 0, 200, 0, " px"))
        outline.row("Color", self._color("stroke_color", "Outline color"), False)
        outline.row("2nd width", self._num("outline2_width", 0, 100, 0, " px"))
        outline.row("2nd color", self._color("outline2_color", "Second outline color"), False)
        outline.body.addWidget(self._check("shadow", "Drop shadow"))
        column.addWidget(outline)

        # --- glow and 3D
        glow = Section("Glow")
        glow.row("Radius", self._num("glow_radius", 0, 300, 0, " px"))
        glow.row("Strength", self._num("glow_strength", 0, 100, 0, " %"))
        glow.row("Color", self._color("glow_color", "Glow color"), False)
        column.addWidget(glow)
        depth = Section("3D")
        depth.row("Depth", self._num("depth", 0, 200, 0, " px"))
        depth.row("Direction", self._num("extrude_angle", 0, 360, 0, " °"))
        depth.row("Side color", self._color("depth_color", "Side color", allow_empty=True), False)
        depth.body.addWidget(muted("Tilt or turn the whole text in 3D with “3D tilt” / “3D turn” in the Clip tab.", wrap=True))
        column.addWidget(depth)

        # --- animation
        animation = Section("Letter animation")
        animation.row("Appear", self._choice("anim", textfx.INTROS))
        animation.row("Per", self._choice("anim_by", ["char", "word", "line"]))
        animation.row("Takes", self._num("anim_time", 0.05, 3, 2, " s", 0.05))
        animation.row("Delay", self._num("anim_stagger", 0, 0.5, 2, " s", 0.01))
        animation.body.addWidget(self._check("anim_out", "Play backwards at the end of the clip"))
        animation.row("Motion", self._choice("loop", textfx.LOOPS))
        animation.row("Amount", self._num("loop_amount", 0, 100, 0, " %"))
        animation.row("Kick", self._choice("beat", ["off", "beats", "hits"]))
        animation.row("Kick size", self._num("beat_amount", 0, 100, 0, " %"))
        animation.body.addWidget(muted("“Kick” makes the text pop on every beat or hit of the music (Beats tab).", wrap=True))
        column.addWidget(animation)
        column.addStretch(1)

        self.scroll = scroll_area(self.body)
        outer.addWidget(self.scroll, 1)
        for signal in (session.changed, session.selection_changed):
            signal.connect(self.refresh)
        self.refresh()

    # --- field factories -------------------------------------------------------------------------------------------

    def _num(self, attr: str, minimum: float, maximum: float, decimals: int, suffix: str, step: float = 1.0) -> NumberField:
        field = NumberField(minimum, maximum, 0, decimals, suffix, step)
        field.valueChanged.connect(lambda v: self._style(attr, v))
        self._fields[attr] = ("num", field)
        return field

    def _color(self, attr: str, title: str, allow_empty: bool = False) -> ColorButton:
        field = ColorButton("#ffffff", title, allow_empty)
        field.colorChanged.connect(lambda c: self._style(attr, c))
        self._fields[attr] = ("color", field)
        return field

    def _choice(self, attr: str, items: list[str]) -> QComboBox:
        box = QComboBox()
        box.addItems(items)
        box.activated.connect(lambda _=0: self._style(attr, box.currentText()))
        self._fields[attr] = ("choice", box)
        return box

    def _check(self, attr: str, label: str) -> QCheckBox:
        box = QCheckBox(label)
        box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box.toggled.connect(lambda on: self._style(attr, on))
        self._fields[attr] = ("check", box)
        return box

    # --- showing -----------------------------------------------------------------------------------------------------

    def refresh(self, *_args) -> None:
        clip = self.session.selected_clip
        shown = clip is not None and clip.type == "text"
        self.empty.setVisible(not shown)
        self.scroll.setVisible(shown)
        if not shown or self._loading:
            return
        self._loading = True
        try:
            if self.text_edit.toPlainText() != clip.text:
                self.text_edit.setPlainText(clip.text)
            self.group_box.setVisible(bool(clip.group))
            for attr, (kind, widget) in self._fields.items():
                value = getattr(clip.style, attr)
                widget.blockSignals(True)
                if kind == "num":
                    widget.setValue(float(value))
                elif kind == "color":
                    widget.setColor(value)
                elif kind == "choice":
                    widget.setCurrentText(str(value))
                elif kind == "check":
                    widget.setChecked(bool(value))
                elif kind == "font" and widget.currentFont().family() != value:
                    widget.setCurrentFont(QFont(value))
                widget.blockSignals(False)
        finally:
            self._loading = False

    # --- editing ---------------------------------------------------------------------------------------------------------

    def _targets(self) -> list:
        clip = self.session.selected_clip
        if clip is None:
            return []
        if clip.group and self.group_box.isChecked():
            return [c for c in self.session.project.clips() if c.group == clip.group and c.type == "text"]
        return [clip]

    def _text_edited(self) -> None:
        clip = self.session.selected_clip
        if self._loading or clip is None or clip.type != "text":
            return
        if clip.text != self.text_edit.toPlainText():
            clip.text = self.text_edit.toPlainText()
            self.session.commit(f"{clip.id}:text")

    def _style(self, attr: str, value) -> None:
        clip = self.session.selected_clip
        if self._loading or clip is None or clip.type != "text" or getattr(clip.style, attr) == value:
            return
        for target in self._targets():
            setattr(target.style, attr, value)
        self.session.commit(f"{clip.id}:style:{attr}")

    def _apply_look(self) -> None:
        clip = self.session.selected_clip
        if clip is None or clip.type != "text":
            return
        look = textstyles.looks(self.session.project)[self.look_box.currentText()]
        for target in self._targets():
            textstyles.apply(target, look)
        self.session.commit()
