"""The Text tab: what the text says and how it looks and moves."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QCheckBox, QComboBox, QFontComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from .. import textfx, textstyles
from ..session import Session
from . import theme
from .controls import ChipGroup, LookGrid, Segmented, labelled
from .widgets import ColorButton, NumberField, Section, muted, panel_layout, scroll_area, set_dot


class TextPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._loading = False
        self._fields: dict[str, tuple[str, QWidget]] = {}  # style attribute -> (kind, widget)

        outer = panel_layout(self, "Text")
        set_dot(self, theme.CLIP_COLORS["text"])
        self.empty = muted("Select a text clip, or add one with + Text on the timeline.", wrap=True)
        outer.addWidget(self.empty)

        self.body = QWidget()
        column = QVBoxLayout(self.body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(2)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(48)
        self.text_edit.setStyleSheet("font-weight: 700;")
        self.text_edit.setPlaceholderText("Type your text…")
        self.text_edit.textChanged.connect(self._text_edited)
        column.addSpacing(6)
        column.addWidget(self.text_edit)

        self.group_box = QCheckBox("Edit all captions together")
        self.group_box.setChecked(True)
        self.group_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        column.addWidget(self.group_box)

        # --- looks: one click applies the whole look
        looks = Section("Look")
        self.looks = textstyles.looks(session.project)
        self.look_grid = LookGrid(self.looks, "Aa", 5, 46)
        self.look_grid.picked.connect(self._apply_look)
        looks.body.addWidget(self.look_grid)
        column.addWidget(looks)

        # --- font
        font = Section("Font")
        self.font_box = QFontComboBox()
        self.font_box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.font_box.currentFontChanged.connect(lambda f: self._style("font", f.family()))
        self._fields["font"] = ("font", self.font_box)
        size = self._num("size", 4, 1500, 0, " px", slider=False)
        pair = QHBoxLayout()
        pair.setSpacing(8)
        pair.addWidget(self.font_box, 1)
        pair.addWidget(size)
        holder = QWidget()
        holder.setLayout(pair)
        pair.setContentsMargins(0, 0, 0, 0)
        font.body.addWidget(holder)
        # clean fonts at hand (only the ones this computer has), and a weight
        installed = set(QFontDatabase.families())
        quick = [f for f in ("Segoe UI", "Bahnschrift", "Arial", "Helvetica", "Georgia", "Times New Roman", "Cambria", "Consolas",
                             "Trebuchet MS", "Century Gothic", "Franklin Gothic Medium", "Calibri", "Verdana", "Impact") if f in installed]
        self.quick_font = QComboBox()
        self.quick_font.addItem("Clean fonts…", "")
        for family in quick:
            self.quick_font.addItem(family, family)
        self.quick_font.activated.connect(lambda _: self._style("font", self.quick_font.currentData()) if self.quick_font.currentData() else None)
        self.weight_box = QComboBox()
        for value, label in ((0, "Regular"), (100, "Thin"), (200, "Extra light"), (300, "Light"), (400, "Normal"), (500, "Medium"),
                             (600, "Semibold"), (700, "Bold"), (800, "Extra bold"), (900, "Black")):
            self.weight_box.addItem(label, value)
        self.weight_box.activated.connect(lambda _: self._style("weight", int(self.weight_box.currentData())))
        self._fields["weight"] = ("combo", self.weight_box)
        font.row("Quick font", self.quick_font)
        font.row("Weight", self.weight_box)
        font.row("Align", self._seg("align", ["left", "center", "right"]))
        flags = QHBoxLayout()
        flags_widget = QWidget()
        flags_widget.setLayout(flags)
        flags.setContentsMargins(0, 0, 0, 0)
        for attr, label in (("uppercase", "CAPS"), ("bold", "Bold"), ("italic", "Italic")):
            flags.addWidget(self._check(attr, label))
        flags.addStretch(1)
        font.row("Letter space", self._num("letter_spacing", -20, 200, 0, ""))
        font.row("Slant", self._num("skew", -45, 45, 0, "°"))
        column.addWidget(font)

        # --- fill
        fill = Section("Fill")
        self.fill_mode = Segmented()
        for name in textfx.GRADIENTS:
            self.fill_mode.addItem(name.capitalize(), name)
        self.fill_mode.activated.connect(lambda _=0: self._style("fill_mode", self.fill_mode.currentData()))
        self._fields["fill_mode"] = ("seg", self.fill_mode)
        fill.body.addWidget(self.fill_mode)
        swatches = QHBoxLayout()
        swatches.setSpacing(8)
        for attr, title in (("color", "Text color"), ("color2", "Second color")):
            button = self._color(attr, title)
            button.setFixedSize(24, 24)
            swatches.addWidget(button)
        hint = muted("Top → bottom")
        hint.setStyleSheet("font-size: 12px; margin-left: 6px;")
        swatches.addWidget(hint)
        swatches.addStretch(1)
        swatch_box = QWidget()
        swatch_box.setLayout(swatches)
        swatches.setContentsMargins(0, 0, 0, 0)
        fill.body.addWidget(swatch_box)
        fill.row("Fill opacity", self._num("fill_opacity", 0, 100, 0, " %"))
        column.addWidget(fill)

        # --- outline, glow, 3D
        outline = Section("Outline & shadow")
        outline.body.addWidget(self._slider_swatch("Outline 1", "stroke_width", 0, 200, 0, "", "stroke_color", "Outline color"))
        outline.body.addWidget(self._slider_swatch("Outline 2", "outline2_width", 0, 100, 0, "", "outline2_color", "Second outline color"))
        outline.body.addWidget(self._slider_swatch("Glow", "glow_radius", 0, 300, 0, "", "glow_color", "Glow color"))
        outline.body.addWidget(self._slider_swatch("3D depth", "depth", 0, 200, 0, "", "depth_color", "Side color", True))
        outline.row("3D direction", self._num("extrude_angle", 0, 360, 0, "°"))
        column.addWidget(outline)

        # --- animation
        animation = Section("Letter animation")
        self.anim_chips = ChipGroup([n for n in textfx.INTROS if n != "None"])
        self.anim_chips.picked.connect(lambda n: self._chip("anim", self.anim_chips, n))
        self._fields["anim"] = ("chips", self.anim_chips)
        animation.body.addWidget(self.anim_chips)
        self.per = Segmented()
        for name, label in (("char", "Per letter"), ("word", "Per word"), ("line", "Per line")):
            self.per.addItem(label, name)
        self.per.activated.connect(lambda _=0: self._style("anim_by", self.per.currentData()))
        self._fields["anim_by"] = ("seg", self.per)
        animation.body.addSpacing(4)
        animation.body.addWidget(self.per)
        animation.body.addWidget(self._check("anim_out", "Play backwards at the end"))
        motion = QLabel("MOTION")
        motion.setObjectName("heading")
        animation.body.addWidget(motion)
        self.loop_chips = ChipGroup([n for n in textfx.LOOPS if n != "None"])
        self.loop_chips.picked.connect(lambda n: self._chip("loop", self.loop_chips, n))
        self._fields["loop"] = ("chips", self.loop_chips)
        animation.body.addWidget(self.loop_chips)
        kick = self._num("beat_amount", 0, 100, 0, " %")
        animation.body.addWidget(labelled("Kick on beat", kick, 88, theme.BEAT))
        column.addWidget(animation)

        more = Section("More", expanded=False)
        more.body.addWidget(flags_widget)
        more.row("Line height", self._num("line_height", 0.5, 2.5, 2, "×", 0.05))
        more.row("Gradient angle", self._num("gradient_angle", 0, 360, 0, "°"))
        more.row("Glow strength", self._num("glow_strength", 0, 100, 0, " %"))
        more.body.addWidget(self._check("shadow", "Drop shadow"))
        more.row("Word space", self._num("word_spacing", -20, 300, 0, ""))
        more.row("Box width", self._num("box_width", 0, 8000, 0, " px", slider=False))
        more.row("Rules", self._seg("rule", ["none", "above", "below", "both"]))
        rule_color = self._color("rule_color", "Rule color (empty = the text color)", True)
        rule_color.setFixedSize(22, 22)
        more.row("Rule color", rule_color, False)
        plate = self._color("bg_color", "Box color behind the text (empty = none)", True)
        plate.setFixedSize(22, 22)
        more.row("Box behind", plate, False)
        more.row("Box opacity", self._num("bg_opacity", 0, 100, 0, " %"))
        more.row("Box padding", self._num("bg_pad", 0, 400, 0, ""))
        more.row("Box corners", self._num("bg_radius", 0, 200, 0, ""))
        more.row("Takes", self._num("anim_time", 0.05, 3, 2, " s", 0.05))
        more.row("Delay", self._num("anim_stagger", 0, 0.5, 2, " s", 0.01))
        more.row("Motion amount", self._num("loop_amount", 0, 100, 0, " %"))
        more.row("Kick on", self._seg("beat", ["off", "beats", "hits"]))
        column.addWidget(more)
        column.addStretch(1)

        self.scroll = scroll_area(self.body)
        outer.addWidget(self.scroll, 1)
        for signal in (session.changed, session.selection_changed):
            signal.connect(self.refresh)
        self.refresh()

    # --- field factories -------------------------------------------------------------------------------------------

    def _num(self, attr: str, minimum: float, maximum: float, decimals: int, suffix: str, step: float = 1.0,
             slider: bool = True) -> NumberField:
        field = NumberField(minimum, maximum, 0, decimals, suffix, step, slider)
        field.valueChanged.connect(lambda v: self._style(attr, v))
        self._fields[attr] = ("num", field)
        return field

    def _color(self, attr: str, title: str, allow_empty: bool = False) -> ColorButton:
        field = ColorButton("#ffffff", title, allow_empty)
        field.colorChanged.connect(lambda c: self._style(attr, c))
        self._fields[attr] = ("color", field)
        return field

    def _slider_swatch(self, label: str, attr: str, lo: float, hi: float, decimals: int, suffix: str, color_attr: str,
                       color_title: str, allow_empty: bool = False) -> QWidget:
        """label | slider | value | color square, like the rows of the design."""
        number = self._num(attr, lo, hi, decimals, suffix)
        swatch = self._color(color_attr, color_title, allow_empty)
        swatch.setFixedSize(22, 22)
        line = labelled(label, number, 88)
        line.layout().addWidget(swatch)
        return line

    def _seg(self, attr: str, items: list[str]) -> Segmented:
        box = Segmented([i.capitalize() for i in items])
        box._data = list(items)
        box.activated.connect(lambda _=0: self._style(attr, box.currentData()))
        self._fields[attr] = ("seg", box)
        return box

    def _check(self, attr: str, label: str) -> QCheckBox:
        box = QCheckBox(label)
        box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box.toggled.connect(lambda on: self._style(attr, on))
        self._fields[attr] = ("check", box)
        return box

    def _chip(self, attr: str, group: ChipGroup, name: str) -> None:
        clip = self.session.selected_clip
        if clip is not None and getattr(clip.style, attr) == name:  # clicking the lit chip turns it off
            name = "None"
            group.set_current(None)
        self._style(attr, name)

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
            self.header_name.setText("Text · “" + clip.text.replace("\n", " ")[:28] + "”")
            self.group_box.setVisible(bool(clip.group))
            for attr, (kind, widget) in self._fields.items():
                value = getattr(clip.style, attr)
                widget.blockSignals(True)
                if kind == "num":
                    widget.setValue(float(value))
                elif kind == "color":
                    widget.setColor(value)
                elif kind == "seg":
                    widget.setCurrentIndex(max(0, widget.findData(value)))
                elif kind == "check":
                    widget.setChecked(bool(value))
                elif kind == "chips":
                    widget.set_current(None if value == "None" else str(value))
                elif kind == "combo":
                    widget.setCurrentIndex(max(0, widget.findData(int(value))))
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
        chosen = [c for c in self.session.selected_clips if c.type == "text"]
        if len(chosen) > 1:
            return chosen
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

    def _apply_look(self, name: str) -> None:
        clip = self.session.selected_clip
        if clip is None or clip.type != "text":
            return
        for target in self._targets():
            textstyles.apply(target, self.looks[name])
        self.session.commit()
