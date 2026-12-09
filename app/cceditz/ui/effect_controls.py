"""The Clip tab: position, scale, rotation, 3D, opacity and speed of the selected clip (all with keyframes), how it
blends and fits, its sound, and one-click keyframe presets."""

from __future__ import annotations

from time import perf_counter as _clock

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QSlider, QToolButton,
                               QVBoxLayout, QWidget)

from .controls import ChipGroup, Segmented
from .cutout_panel import CutoutSection
from .scrub import ScrubField

from .. import animation as an
from .. import edit_ops as ops
from .. import fx, masks, remap
from ..model import MASK_PROPS
from ..compositor import BLEND_MODES, FIT_MODES, would_loop
from ..session import Session
from . import theme
from .widgets import ColorButton, NumberField, Section, button, muted, panel_layout, scroll_area, set_dot


SLIDER_RANGE = {"x": (-2000, 2000), "y": (-2000, 2000), "anchor_x": (-1000, 1000), "anchor_y": (-1000, 1000), "scale": (0, 200), "rotation": (-180, 180), "opacity": (0, 100),
                "rot_x": (-180, 180), "rot_y": (-180, 180), "speed": (0, 200), "sh_w": (0, 2000), "sh_h": (0, 2000), "sh_radius": (0, 500),
                "sh_inner": (5, 95), "sh_stroke_w": (0, 100), "motion_blur": (0, 720), "text_size": (10, 400), "text_spacing": (-50, 200),
                "text_stroke": (0, 60), "text_skew": (-45, 45), "text_glow": (0, 120)}


SPEED_CHIPS = {"Slow-mo dip": "Slow-mo dip at playhead", "Fast-slow-fast": "Fast - slow - fast at playhead",
               "Freeze frame": "Freeze frame at playhead", "Dip on every beat": "Slow-mo dip on every beat"}


REMAP_CHIPS = {"Reverse": "reverse", "Freeze frame": "freeze", "Ease": "ease", "Linear": "linear"}


class _PropRow(QWidget):
    """label | slider | value | diamond (lit when animated); keyframe navigation appears while animated."""

    def __init__(self, name: str, label: str, unit: str, minimum: float, maximum: float, controls: "EffectControls") -> None:
        super().__init__()
        self.name = name
        self.controls = controls
        self.setFixedHeight(30)

        self.label = QLabel(label)
        self.label.setObjectName("muted")
        self.label.setFixedWidth(88)
        lo, hi = SLIDER_RANGE.get(name, (minimum, maximum))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(int(lo * 10), int(hi * 10))
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # a value to drag sideways (Shift: faster, Ctrl: finer) or to click and type, as in After Effects
        timed = name == "time_map"  # seconds of the file: finer steps and more digits
        self.spin = ScrubField(minimum, maximum, 3 if timed else 1, f" {unit}" if unit else "", 0.04 if timed else 1.0)
        self.spin.setObjectName("value")
        self.spin.setFixedWidth(78)
        self.prev = self._tool("\u25c0", "Previous keyframe")
        self.key = self._tool("\u25c7", "Add or remove a keyframe at the playhead")
        self.next = self._tool("\u25b6", "Next keyframe")
        self.stopwatch = self._tool("\u25c7", "Animate: add a keyframe at the playhead")
        self.stopwatch.setFixedSize(22, 22)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(self.label)
        row.addWidget(self.slider, 1)
        row.addWidget(self.spin)
        row.addWidget(self.stopwatch)
        for b in (self.prev, self.key, self.next):
            row.addWidget(b)

        self.stopwatch.clicked.connect(lambda: controls.edit(lambda prop, t: an.toggle_animated(prop, t), name))
        self.key.clicked.connect(lambda: controls.edit(lambda prop, t: an.toggle_key(prop, t), name))
        self.prev.clicked.connect(lambda: controls.jump(name, -1))
        self.next.clicked.connect(lambda: controls.jump(name, 1))
        self.spin.valueChanged.connect(self._spin_changed)
        self.spin.scrubbing.connect(self._spin_scrubbing)
        self.slider.valueChanged.connect(lambda v: self.spin.setValue(v / 10))

    def _spin_changed(self, v: float) -> None:
        self.set_slider(v)
        self.controls.edit(lambda prop, t: an.set_value(prop, t, v), self.name, merge=True)

    def _spin_scrubbing(self, v: float) -> None:
        """While dragging: show the change in the preview, save it when the mouse is released."""
        self.set_slider(v)
        self.controls.edit(lambda prop, t: an.set_value(prop, t, v), self.name, live=True)

    def set_slider(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(v * 10)))
        self.slider.blockSignals(False)

    @staticmethod
    def _tool(text: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setFixedSize(22, 22)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setObjectName("keyButton")
        return b


MASK_ROWS = [("x", "Position X", "px", -100000, 100000), ("y", "Position Y", "px", -100000, 100000),
             ("width", "Width", "px", 0, 100000), ("height", "Height", "px", 0, 100000), ("rotation", "Rotation", "\u00b0", -36000, 36000),
             ("feather", "Feather", "px", 0, 5000), ("expansion", "Expansion", "px", -5000, 5000), ("opacity", "Opacity", "%", 0, 100)]


class _MaskRow(QWidget):
    """One animatable number of the selected mask: label, value (drag or type), stopwatch and keyframe button."""

    def __init__(self, name: str, label: str, unit: str, lo: float, hi: float, controls: "EffectControls") -> None:
        super().__init__()
        self.name, self.controls = name, controls
        self.setFixedHeight(28)
        text = QLabel(label)
        text.setObjectName("muted")
        text.setFixedWidth(88)
        self.spin = ScrubField(lo, hi, 1, f" {unit}" if unit else "", 1.0)
        self.spin.setObjectName("value")
        self.stopwatch = _PropRow._tool("\u25c7", "Animate: add a keyframe at the playhead")
        self.key = _PropRow._tool("\u25c7", "Add or remove a keyframe at the playhead")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(text)
        row.addWidget(self.spin, 1)
        row.addWidget(self.stopwatch)
        row.addWidget(self.key)
        self.spin.valueChanged.connect(lambda v: controls.mask_edit(name, lambda prop, t: an.set_value(prop, t, v), merge=True))
        self.spin.scrubbing.connect(lambda v: controls.mask_edit(name, lambda prop, t: an.set_value(prop, t, v), live=True))
        self.stopwatch.clicked.connect(lambda: controls.mask_edit(name, an.toggle_animated))
        self.key.clicked.connect(lambda: controls.mask_edit(name, an.toggle_key))


class EffectControls(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._loading = False
        self._layer_key = None
        self._mask_key = None

        outer = panel_layout(self, "Clip")
        self.empty = muted("Select a clip on the timeline to edit its properties.", wrap=True)
        outer.addWidget(self.empty)

        self.content = QWidget()
        column = QVBoxLayout(self.content)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(10)

        self.rows = {name: _PropRow(name, label, unit, lo, hi, self) for name, label, unit, lo, hi in an.PROPS}
        self.keying: dict = {}  # name -> (stopwatch, previous, key, next) beside the plain number fields of shapes and layers

        transform = Section("Transform")
        for name in ("anchor_x", "anchor_y", "x", "y", "scale", "rotation", "opacity"):
            transform.body.addWidget(self.rows[name])
        column.addWidget(transform)
        self.speed_section = Section("Speed")
        self.speed_section.body.addWidget(self.rows["speed"])
        self.speed_chips = ChipGroup(["Ease", *SPEED_CHIPS])
        self.speed_chips.set_current(None)
        self.speed_chips.picked.connect(self._speed_chip)
        self.speed_section.body.addWidget(self.speed_chips)
        column.addWidget(self.speed_section)

        # Time remap (as in After Effects): a curve of which second of the file is shown, with keyframes.
        self.remap_section = Section("Time remap")
        self.remap_button = button("Enable time remapping", self._remap_toggle)
        self.remap_button.setToolTip("Replaces the speed with a curve: set the time of the file at keyframes. "
                                     "Keys that go down play backwards; a hold key freezes the picture.")
        self.remap_section.body.addWidget(self.remap_button)
        self.remap_section.body.addWidget(self.rows["time_map"])
        self.rows["time_map"].stopwatch.setVisible(False)  # (the button above turns it on and off)
        self.remap_chips = ChipGroup(list(REMAP_CHIPS))
        self.remap_chips.set_current(None)
        self.remap_chips.picked.connect(self._remap_chip)
        self.remap_section.body.addWidget(self.remap_chips)
        self.remap_note = muted("“Time remap” is the second of the file shown at the playhead. Move the playhead, change the "
                                "value, and a keyframe is set. Lower values than before play backwards.", wrap=True)
        self.remap_section.body.addWidget(self.remap_note)
        column.addWidget(self.remap_section)

        self.layer_section = Section("Layer")
        self.blend_box = QComboBox()
        for name in BLEND_MODES:
            self.blend_box.addItem(name.capitalize(), name)
        self.blend_box.activated.connect(lambda _: self._set_attr("blend", self.blend_box.currentData()))
        self.layer_section.row("Blend", self.blend_box)
        self.fit_box = Segmented()
        for name, label in (("fill", "Fill"), ("blur", "Blur fill"), ("fit", "Contain"), ("stretch", "Stretch")):
            self.fit_box.addItem(label, name)
        self.fit_box.activated.connect(lambda _: self._set_attr("fit", self.fit_box.currentData()))
        self.fit_row = self.layer_section.row("Fit", self.fit_box)
        self.color_button = ColorButton("#7c6cff", "Solid color")
        self.color_button.colorChanged.connect(lambda c: self._set_attr("color", c))
        self.color_row = self.layer_section.row("Color", self.color_button, False)
        self.gradient_box = QComboBox()
        for key, label in (("none", "Flat color"), ("linear", "Linear gradient"), ("radial", "Radial gradient")):
            self.gradient_box.addItem(label, key)
        self.gradient_box.activated.connect(lambda _: self._set_attr("gradient", self.gradient_box.currentData()))
        self.gradient_row = self.layer_section.row("Gradient", self.gradient_box)
        self.color2_button = ColorButton("#000000", "Second color")
        self.color2_button.colorChanged.connect(lambda c: self._set_attr("color2", c))
        self.color2_row = self.layer_section.row("Color 2", self.color2_button, False)
        self.angle_field = NumberField(0, 360, 90, 0, " \u00b0")
        self.angle_field.valueChanged.connect(lambda v: self._set_attr("gradient_angle", float(v), "gradient_angle"))
        self.angle_row = self.layer_section.row("Direction", self.angle_field)
        self.layer_note = muted("Use Add or Screen to lay light leaks and overlays over footage. “Blurred background” "
                                "fills a vertical video with a blurred copy of a wide clip.", wrap=True)
        self.layer_section.body.addWidget(self.layer_note)
        column.addWidget(self.layer_section)

        self._build_shape(column)
        self._build_text(column)
        self._build_masks(column)
        self._build_layer_controls(column)
        self._build_expressions(column)

        self.cutout = CutoutSection(session)
        column.addWidget(self.cutout)

        self.transform_3d = Section("3D tilt & turn", expanded=False)
        for name in ("rot_x", "rot_y"):
            self.transform_3d.body.addWidget(self.rows[name])
        self.transform_3d.body.addWidget(muted("Tilt and turn with perspective. Keyframe them for flips and card spins.", wrap=True))
        column.addWidget(self.transform_3d)

        self.audio_section = Section("Sound", expanded=False)
        self.volume = NumberField(0, 300, 100, 0, " %")
        self.volume.valueChanged.connect(lambda v: self._set_attr("volume", v / 100, f"volume"))
        self.audio_section.row("Volume", self.volume)
        self.audio_section.body.addWidget(self.rows["gain"])
        self.fade_in = NumberField(0, 5, 0, 2, " s", 0.05, slider=False)
        self.fade_in.valueChanged.connect(lambda v: self._set_attr("fade_in", v, "fade_in"))
        self.audio_section.row("Fade in", self.fade_in, False)
        self.fade_out = NumberField(0, 5, 0, 2, " s", 0.05, slider=False)
        self.fade_out.valueChanged.connect(lambda v: self._set_attr("fade_out", v, "fade_out"))
        self.audio_section.row("Fade out", self.fade_out, False)
        column.addWidget(self.audio_section)

        self._build_presets(column)
        column.addStretch(1)
        self.scroll = scroll_area(self.content)
        outer.addWidget(self.scroll, 1)

        session.mask_changed.connect(self.refresh)
        for signal in (session.changed, session.live_changed, session.selection_changed):
            signal.connect(self.refresh)
        self._time_refreshed = 0.0
        self._late = QTimer(self, singleShot=True, interval=60)  # the last refresh after a burst of playhead moves
        self._late.timeout.connect(self._on_time)
        session.player.time_changed.connect(self._on_time)
        self.refresh()

    # --- animating the settings of shapes, text and layers ---------------------------------------------------------

    def _add_keying(self, name: str, line: QWidget) -> None:
        """Stopwatch, previous / next keyframe and a key button at the end of a row that has a plain number field."""
        watch = _PropRow._tool("\u25c7", "Animate: add a keyframe at the playhead")
        prev = _PropRow._tool("\u25c0", "Previous keyframe")
        key = _PropRow._tool("\u25c7", "Add or remove a keyframe at the playhead")
        nxt = _PropRow._tool("\u25b6", "Next keyframe")
        for b in (watch, prev, key, nxt):
            line.layout().addWidget(b)
        watch.clicked.connect(lambda: self.edit(lambda prop, t: an.toggle_animated(prop, t), name))
        key.clicked.connect(lambda: self.edit(lambda prop, t: an.toggle_key(prop, t), name))
        prev.clicked.connect(lambda: self.jump(name, -1))
        nxt.clicked.connect(lambda: self.jump(name, 1))
        self.keying[name] = (watch, prev, key, nxt)

    def _refresh_keying(self, clip) -> None:
        local = self._local()
        for name, (watch, prev, key, nxt) in self.keying.items():
            prop = an.get_prop(clip, name)
            animated = bool(prop.keys)
            watch.setText("\u25c6" if animated else "\u25c7")
            key.setText("\u25c6" if an.key_at(prop, local) else "\u25c7")
            for b in (prev, key, nxt):
                b.setVisible(animated)
            prev.setEnabled(an.neighbour_key(prop, local, -1) is not None)
            nxt.setEnabled(an.neighbour_key(prop, local, 1) is not None)

    def _animated(self, clip, name: str) -> float:
        """The setting `name` of the clip at the playhead (animated or not)."""
        return float(an.value_at(an.get_prop(clip, name), self._local(clip)))

    def _build_text(self, column: QVBoxLayout) -> None:
        self.text_section = Section("Text look \u00b7 animate")
        for name in ("text_size", "text_spacing", "text_stroke", "text_skew", "text_glow"):
            self.text_section.body.addWidget(self.rows[name])
        self.text_section.body.addWidget(muted("Size, spacing, outline, skew and glow of the letters can be keyframed. "
                                               "Colors and the rest are in the Text tab.", wrap=True))
        column.addWidget(self.text_section)

    # --- shape layers ------------------------------------------------------------------------------------------

    def _build_shape(self, column: QVBoxLayout) -> None:
        from ..shapes import KINDS

        self.shape_section = Section("Shape")
        self.shape_kind = QComboBox()
        for key, label in KINDS:
            self.shape_kind.addItem(label, key)
        self.shape_kind.activated.connect(lambda _: self._set_attr("sh_kind", self.shape_kind.currentData()))
        self.shape_section.row("Shape", self.shape_kind)
        self.shape_w = NumberField(1, 8000, 400, 0, " px", slider=False)
        self.shape_w.valueChanged.connect(lambda v: self._set_attr("sh_w", float(v), "sh_w"))
        self._add_keying("sh_w", self.shape_section.row("Width", self.shape_w, False))
        self.shape_h = NumberField(0, 8000, 300, 0, " px", slider=False)
        self.shape_h.valueChanged.connect(lambda v: self._set_attr("sh_h", float(v), "sh_h"))
        self.shape_h_row = self.shape_section.row("Height", self.shape_h, False)
        self._add_keying("sh_h", self.shape_h_row)
        self.shape_radius = NumberField(0, 2000, 0, 0, " px", slider=False)
        self.shape_radius.valueChanged.connect(lambda v: self._set_attr("sh_radius", float(v), "sh_radius"))
        self.shape_radius_row = self.shape_section.row("Corner radius", self.shape_radius, False)
        self._add_keying("sh_radius", self.shape_radius_row)
        self.shape_sides = NumberField(3, 24, 5, 0, "", slider=False)
        self.shape_sides.valueChanged.connect(lambda v: self._set_attr("sh_sides", int(v), "sh_sides"))
        self.shape_sides_row = self.shape_section.row("Points", self.shape_sides, False)
        self.shape_inner = NumberField(5, 95, 45, 0, " %")
        self.shape_inner.valueChanged.connect(lambda v: self._set_attr("sh_inner", float(v), "sh_inner"))
        self.shape_inner_row = self.shape_section.row("Inner radius", self.shape_inner)
        self._add_keying("sh_inner", self.shape_inner_row)
        self.shape_fill = QCheckBox("Fill")
        self.shape_fill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.shape_fill.toggled.connect(lambda on: self._set_attr("sh_fill", bool(on)))
        self.shape_fill_row = self.shape_section.row("Fill", self.shape_fill, False)
        self.stroke_button = ColorButton("#ffffff", "Stroke color")
        self.stroke_button.colorChanged.connect(lambda c: self._set_attr("sh_stroke", c))
        self.shape_section.row("Stroke color", self.stroke_button, False)
        self.stroke_width = NumberField(0, 400, 0, 1, " px")
        self.stroke_width.valueChanged.connect(lambda v: self._set_attr("sh_stroke_w", float(v), "sh_stroke_w"))
        self._add_keying("sh_stroke_w", self.shape_section.row("Stroke width", self.stroke_width))
        self.shape_cap = QComboBox()
        self.shape_cap.addItem("Flat ends", "flat")
        self.shape_cap.addItem("Round ends", "round")
        self.shape_cap.activated.connect(lambda _: self._set_attr("sh_cap", self.shape_cap.currentData()))
        self.shape_section.row("Ends", self.shape_cap)
        for name in ("trim_start", "trim_end"):
            self.shape_section.body.addWidget(self.rows[name])
        self.shape_section.body.addWidget(muted("Trim start / end animate the outline drawing itself on (stroke width above 0).", wrap=True))
        column.addWidget(self.shape_section)

    def _refresh_shape(self, clip, clips) -> None:
        shapes_only = all(c.type == "shape" for c in clips)
        self.shape_section.setVisible(shapes_only)
        if not shapes_only:
            return
        kind = clip.sh_kind
        self.shape_kind.setCurrentIndex(max(0, self.shape_kind.findData(kind)))
        self.shape_w.setValue(self._animated(clip, "sh_w"))
        self.shape_h.setValue(self._animated(clip, "sh_h"))
        self.shape_h_row.setVisible(kind != "line")
        self.shape_radius.setValue(self._animated(clip, "sh_radius"))
        self.shape_radius_row.setVisible(kind == "rect")
        self.shape_sides.setValue(clip.sh_sides)
        self.shape_sides_row.setVisible(kind in ("polygon", "star"))
        self.shape_inner.setValue(self._animated(clip, "sh_inner"))
        self.shape_inner_row.setVisible(kind == "star")
        self.shape_fill.setChecked(clip.sh_fill)
        self.shape_fill_row.setVisible(kind != "line")
        self.stroke_button.setColor(clip.sh_stroke)
        self.stroke_width.setValue(self._animated(clip, "sh_stroke_w"))
        self.shape_cap.setCurrentIndex(max(0, self.shape_cap.findData(clip.sh_cap)))

    # --- masks ----------------------------------------------------------------------------------------------------------

    def _build_masks(self, column: QVBoxLayout) -> None:
        self.mask_section = Section("Masks")
        add_line = QWidget()
        add_row = QHBoxLayout(add_line)
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(6)
        for label, shape in (("Rectangle", "rect"), ("Ellipse", "ellipse"), ("Polygon", "polygon"), ("Star", "star")):
            add_row.addWidget(button(label, lambda _=False, s=shape: self._add_mask(s), f"Add a {label.lower()} mask to this layer"))
        self.mask_section.body.addWidget(add_line)
        self.mask_box = QComboBox()
        self.mask_box.setToolTip("Choose a mask to edit it here and with handles in the preview")
        self.mask_box.activated.connect(lambda _: self.session.select_mask(self.mask_box.currentData() or None))
        self.mask_section.row("Mask", self.mask_box)
        self.mask_body = QWidget()
        body = QVBoxLayout(self.mask_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        self.mask_mode = QComboBox()
        for key, label in masks.MODES:
            self.mask_mode.addItem(label, key)
        self.mask_mode.activated.connect(lambda _: self._set_mask_attr("mode", self.mask_mode.currentData()))
        mode_line = QWidget()
        mode_row = QHBoxLayout(mode_line)
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.addWidget(self.mask_mode, 1)
        self.mask_invert = QCheckBox("Invert")
        self.mask_invert.toggled.connect(lambda on: self._set_mask_attr("invert", bool(on)))
        self.mask_enabled = QCheckBox("On")
        self.mask_enabled.toggled.connect(lambda on: self._set_mask_attr("enabled", bool(on)))
        for box in (self.mask_invert, self.mask_enabled):
            box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            mode_row.addWidget(box)
        body.addWidget(mode_line)
        self.mask_rows = {name: _MaskRow(name, label, unit, lo, hi, self) for name, label, unit, lo, hi in MASK_ROWS}
        for row in self.mask_rows.values():
            body.addWidget(row)
        self.mask_round = NumberField(0, 2000, 0, 0, " px", slider=False)
        self.mask_round.valueChanged.connect(lambda v: self._set_mask_attr("roundness", float(v)))
        self.mask_round_row = QWidget()
        round_row = QHBoxLayout(self.mask_round_row)
        round_row.setContentsMargins(0, 0, 0, 0)
        round_label = muted("Rounded")
        round_label.setFixedWidth(88)
        round_row.addWidget(round_label)
        round_row.addWidget(self.mask_round, 1)
        body.addWidget(self.mask_round_row)
        tools = QWidget()
        tool_row = QHBoxLayout(tools)
        tool_row.setContentsMargins(0, 0, 0, 0)
        tool_row.addWidget(button("Duplicate", self._duplicate_mask))
        tool_row.addWidget(button("Delete mask", self._delete_mask))
        tool_row.addStretch(1)
        body.addWidget(tools)
        self.mask_note = muted("Drag the mask in the preview (orange), its corners to resize, double-click a polygon edge to add a "
                               "point, Shift + click a point to remove it. Masks come before effects and follow the layer.", wrap=True)
        body.addWidget(self.mask_note)
        self.mask_section.body.addWidget(self.mask_body)
        column.addWidget(self.mask_section)

    def _current_mask(self):
        return self.session.selected_mask

    def _refresh_masks(self, clip, clips, asset) -> None:
        shown = len(clips) == 1 and clip.type != "null" and not (asset is not None and asset.kind == "audio")
        self.mask_section.setVisible(shown)
        if not shown:
            return
        current = self.session.selected_mask
        key = (clip.id, tuple((m.id, m.name, m.shape) for m in clip.masks), current.id if current else "")
        if key != self._mask_key:
            self._mask_key = key
            self.mask_box.blockSignals(True)
            self.mask_box.clear()
            self.mask_box.addItem("None selected" if clip.masks else "No masks yet", "")
            names = dict(masks.SHAPES)
            for i, m in enumerate(clip.masks):
                self.mask_box.addItem(m.name or f"Mask {i + 1} \u00b7 {names.get(m.shape, m.shape)}", m.id)
            self.mask_box.setCurrentIndex(max(0, self.mask_box.findData(current.id)) if current else 0)
            self.mask_box.blockSignals(False)
        self.mask_body.setVisible(current is not None)
        if current is None:
            return
        was, self._loading = self._loading, True
        self.mask_mode.setCurrentIndex(max(0, self.mask_mode.findData(current.mode)))
        self.mask_invert.setChecked(current.invert)
        self.mask_enabled.setChecked(current.enabled)
        self.mask_round_row.setVisible(current.shape == "rect")
        self.mask_round.setValue(current.roundness)
        self._loading = was
        local = self._local()
        for name, row in self.mask_rows.items():
            prop = getattr(current, name)
            animated = bool(prop.keys)
            value = an.value_at(prop, local)
            if abs(row.spin.value() - value) > 1e-9:
                row.spin.blockSignals(True)
                row.spin.setValue(value)
                row.spin.blockSignals(False)
            row.stopwatch.setText("\u25c6" if animated else "\u25c7")
            row.key.setVisible(animated)
            row.key.setText("\u25c6" if an.key_at(prop, local) else "\u25c7")

    def _add_mask(self, shape: str) -> None:
        from . import gizmo

        clip = self.session.selected_clip
        if clip is None:
            return
        box = gizmo.content_rect(self.session.project, clip)
        w, h = (box.width(), box.height()) if box is not None else (self.session.project.width, self.session.project.height)
        size = min(w, h) * 0.6
        if shape == "star":
            mask = masks.new_mask("polygon", size, size)
            mask.points = masks.star_points(5)
        elif shape == "polygon":
            mask = masks.new_mask("polygon", size, size)
        else:
            mask = masks.new_mask(shape, w * 0.6, h * 0.6)
        clip.masks.append(mask)
        self._mask_key = None
        self.session.select_mask(mask.id)
        self.session.commit()

    def _set_mask_attr(self, attr: str, value) -> None:
        mask = self._current_mask()
        if mask is None or self._loading:
            return
        if getattr(mask, attr) != value:
            setattr(mask, attr, value)
            self.session.commit(f"{mask.id}:{attr}" if attr == "roundness" else None)

    def _delete_mask(self) -> None:
        clip, mask = self.session.selected_clip, self._current_mask()
        if clip is None or mask is None:
            return
        clip.masks = [m for m in clip.masks if m.id != mask.id]
        self._mask_key = None
        self.session.select_mask(None)
        self.session.commit()

    def _duplicate_mask(self) -> None:
        import copy

        from ..model import new_id

        clip, mask = self.session.selected_clip, self._current_mask()
        if clip is None or mask is None:
            return
        twin = copy.deepcopy(mask)
        twin.id = new_id()
        twin.name = ""
        for prop in (getattr(twin, n) for n in MASK_PROPS):
            for k in prop.keys:
                k.id = new_id()
        clip.masks.insert(clip.masks.index(mask) + 1, twin)
        self._mask_key = None
        self.session.select_mask(twin.id)
        self.session.commit()

    def mask_edit(self, name: str, change, merge: bool = False, live: bool = False) -> None:
        mask, clip = self._current_mask(), self.session.selected_clip
        if mask is None or clip is None or self._loading:
            return
        change(getattr(mask, name), self._local(clip))
        if live:
            self.session.touch()
        else:
            self.session.commit(f"{mask.id}:{name}" if merge else None)

    # --- layer controls: name, eye, solo, parent, motion blur, track matte --------------------------------------

    def _build_layer_controls(self, column: QVBoxLayout) -> None:
        self.controls_section = Section("Layer controls")
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Name")
        self.name_edit.editingFinished.connect(lambda: self._set_attr("name", self.name_edit.text().strip()))
        self.controls_section.row("Name", self.name_edit)
        switches = QWidget()
        line = QHBoxLayout(switches)
        line.setContentsMargins(0, 0, 0, 0)
        self.visible_box = QCheckBox("Visible")
        self.visible_box.setToolTip("The eye: a hidden layer is not drawn (and not exported)")
        self.visible_box.toggled.connect(lambda on: self._set_attr("visible", bool(on)))
        self.solo_box = QCheckBox("Solo")
        self.solo_box.setToolTip("While any layer is soloed, only soloed layers are drawn")
        self.solo_box.toggled.connect(lambda on: self._set_attr("solo", bool(on)))
        self.lock_box = QCheckBox("Lock")
        self.lock_box.setToolTip("A locked layer cannot be moved, trimmed, split or deleted by accident")
        self.lock_box.toggled.connect(lambda on: self._set_attr("locked", bool(on)))
        self.mute_box = QCheckBox("Mute")
        self.mute_box.setToolTip("The speaker: no sound from this layer")
        self.mute_box.toggled.connect(lambda on: self._set_attr("muted", bool(on)))
        for box in (self.visible_box, self.solo_box, self.lock_box, self.mute_box):
            box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            line.addWidget(box)
        line.addStretch(1)
        self.controls_section.row("Switches", switches)
        self.parent_box = QComboBox()
        self.parent_box.setToolTip("This layer follows the position, rotation and scale of its parent (use a Null for rigs)")
        self.parent_box.activated.connect(lambda _: self._set_parent(self.parent_box.currentData() or ""))
        self.controls_section.row("Parent", self.parent_box)
        self.blur_field = NumberField(0, 720, 0, 0, " °")
        self.blur_field.setToolTip("Motion blur: the shutter angle. 0 = off, 180 = the usual film look, 360 = a full frame")
        self.blur_field.valueChanged.connect(lambda v: self._set_attr("motion_blur", float(v), "motion_blur"))
        self.blur_row = self.controls_section.row("Motion blur", self.blur_field)
        self._add_keying("motion_blur", self.blur_row)
        self.matte_box = QComboBox()
        for key, label in (("none", "No matte"), ("alpha", "Alpha matte"), ("alpha_inv", "Inverted alpha matte"),
                           ("luma", "Luma matte"), ("luma_inv", "Inverted luma matte")):
            self.matte_box.addItem(label, key)
        self.matte_box.activated.connect(lambda _: self._set_matte())
        self.matte_layer_box = QComboBox()
        self.matte_layer_box.activated.connect(lambda _: self._set_matte())
        self.matte_row = self.controls_section.row("Track matte", self.matte_box)
        self.matte_layer_row = self.controls_section.row("Matte layer", self.matte_layer_box)
        self.matte_note = muted("The matte layer is hidden and cuts this layer out by its shape (alpha) or brightness (luma): "
                                "text or a shape as the matte shows video only inside the letters.", wrap=True)
        self.controls_section.body.addWidget(self.matte_note)
        column.addWidget(self.controls_section)

    def _refresh_layer_controls(self, clip, clips, visual: bool) -> None:
        project = self.session.project
        many = len(clips) > 1
        self.name_edit.setEnabled(not many)
        if not self.name_edit.hasFocus():
            self.name_edit.setText(clip.name if not many else "")
        self.visible_box.setChecked(all(c.visible for c in clips))
        self.solo_box.setChecked(any(c.solo for c in clips))
        self.lock_box.setChecked(all(c.locked for c in clips))
        self.mute_box.setChecked(all(c.muted for c in clips))
        self.mute_box.setVisible(all(self._kinds(c)[2] for c in clips))
        choices = ops.layer_choices(project, clip.id)
        key = (clip.id, clip.parent, clip.matte_id, tuple(choices), tuple(c.id for c in clips))
        if key != self._layer_key:  # (the lists are rebuilt only when something they show has changed)
            self._layer_key = key
            for combo, current, none in ((self.parent_box, clip.parent, "None"), (self.matte_layer_box, clip.matte_id, "Choose a layer…")):
                combo.blockSignals(True)
                combo.clear()
                combo.addItem(none, "")
                for cid, label in choices:
                    if combo is self.parent_box and any(would_loop(project, c, cid) for c in clips):
                        continue
                    combo.addItem(label, cid)
                combo.setCurrentIndex(max(0, combo.findData(current)))
                combo.blockSignals(False)
        self.matte_box.setCurrentIndex(max(0, self.matte_box.findData(clip.matte)))
        self.blur_field.setValue(self._animated(clip, "motion_blur"))
        drawn = visual and clip.type != "adjust"
        self.blur_row.setVisible(drawn)
        self.matte_row.setVisible(drawn)
        self.matte_layer_row.setVisible(drawn and clip.matte != "none")
        self.matte_note.setVisible(drawn and clip.matte != "none")

    def _set_parent(self, parent_id: str) -> None:
        if self._loading:
            return
        project = self.session.project
        changed = False
        for clip in self.session.selected_clips:
            if parent_id and would_loop(project, clip, parent_id):
                continue
            if clip.parent != parent_id:
                clip.parent = parent_id
                changed = True
        if changed:
            self.session.commit()

    def _set_matte(self) -> None:
        if self._loading:
            return
        mode, layer = self.matte_box.currentData(), self.matte_layer_box.currentData() or ""
        changed = False
        for clip in self.session.selected_clips:
            if clip.type in ("adjust", "null") or layer == clip.id:
                continue
            if mode == "none":
                new = ("none", "")
            else:
                new = (mode, layer or clip.matte_id)
            if (clip.matte, clip.matte_id) != new:
                clip.matte, clip.matte_id = new
                changed = True
        if changed:
            self.session.commit()
        else:
            self.refresh()

    # --- expressions: wiggle and loop --------------------------------------------------------------------------

    EXPRESSION_PROPS = [p for p in an.PROPS if p[0] not in ("speed", "time_map")]

    def _build_expressions(self, column: QVBoxLayout) -> None:
        self.expr_section = Section("Expressions (wiggle & loop)", expanded=False)
        self.expr_prop = QComboBox()
        for name, label, unit, *_ in self.EXPRESSION_PROPS:
            self.expr_prop.addItem(f"{label} ({unit})" if unit else label, name)
        self.expr_prop.activated.connect(lambda _: self._refresh_expressions(self.session.selected_clip))
        self.expr_section.row("Property", self.expr_prop)
        self.wiggle_amp = NumberField(0, 5000, 0, 1, "", 1.0, slider=False)
        self.wiggle_amp.setToolTip("How far the value wanders, in the unit of the property")
        self.wiggle_amp.valueChanged.connect(lambda v: self._set_expression("amp", float(v)))
        self.expr_section.row("Wiggle size", self.wiggle_amp, False)
        self.wiggle_freq = NumberField(0, 30, 0, 2, " /s", 0.1)
        self.wiggle_freq.setToolTip("Wiggles per second. Both numbers above 0 turn the wiggle on")
        self.wiggle_freq.valueChanged.connect(lambda v: self._set_expression("freq", float(v)))
        self.expr_section.row("Wiggle speed", self.wiggle_freq)
        self.loop_box = QComboBox()
        for key, label in (("none", "No loop"), ("cycle", "Cycle (repeat)"), ("pingpong", "Ping-pong (back and forth)"),
                           ("offset", "Offset (keep going)")):
            self.loop_box.addItem(label, key)
        self.loop_box.activated.connect(lambda _: self._set_expression("loop", self.loop_box.currentData()))
        self.expr_section.row("Loop keys", self.loop_box)
        self.expr_section.body.addWidget(muted("Wiggle adds smooth random movement to a property. Loop repeats its "
                                               "keyframes after the last one. Both work with or without keyframes.", wrap=True))
        column.addWidget(self.expr_section)

    def _refresh_expressions(self, clip) -> None:
        if clip is None:
            return
        prop = getattr(clip.transform, self.expr_prop.currentData())
        was, self._loading = self._loading, True
        self.wiggle_amp.setValue(prop.wiggle_amp)
        self.wiggle_freq.setValue(prop.wiggle_freq)
        self.loop_box.setCurrentIndex(max(0, self.loop_box.findData(prop.loop)))
        self._loading = was

    def _set_expression(self, what: str, value) -> None:
        if self._loading or self.session.selected_clip is None:
            return
        name = self.expr_prop.currentData()
        for clip in self.session.selected_clips:
            prop = getattr(clip.transform, name)
            if what == "loop":
                prop.loop = value
            elif what == "amp":
                an.set_wiggle(prop, amp=value)
            else:
                an.set_wiggle(prop, freq=value)
        self.session.commit(f"{self.session.selected_id}:{name}:{what}")

    # --- presets section -----------------------------------------------------------------------------------------

    def _build_presets(self, column: QVBoxLayout) -> None:
        self.preset_section = Section("Keyframe presets", expanded=False)

        def block(parent: Section | QVBoxLayout, title: str, items: list[str], handler) -> QComboBox:
            combo = QComboBox()
            combo.addItems(items)
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(combo, 1)
            row.addWidget(button("Apply", handler))
            holder = parent.body if isinstance(parent, Section) else parent
            holder.addWidget(muted(title))
            holder.addWidget(line)
            return combo

        self.intro_combo = block(self.preset_section, "Intro (first moments of the clip)", fx.INTROS, self._apply_intro)
        self.beat_combo = block(self.preset_section, "On every beat of the music", fx.BEAT_EFFECTS, self._apply_beat_effect)
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(5, 100)
        self.strength.setValue(50)
        self.strength.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preset_section.row("Strength", self.strength)
        self.ramp_host = QWidget()
        host = QVBoxLayout(self.ramp_host)
        host.setContentsMargins(0, 0, 0, 0)
        host.setSpacing(6)
        self.ramp_combo = block(host, "Speed ramp (around the playhead)", fx.SPEED_RAMPS, self._apply_ramp)
        self.preset_section.body.addWidget(self.ramp_host)
        self.preset_section.body.addWidget(muted("Presets are ordinary keyframes: edit them on the timeline afterwards. "
                                                 "For effects that react to the music without keyframes, use the FX tab.", wrap=True))
        column.addWidget(self.preset_section)

    # --- showing the selected clip ---------------------------------------------------------------------

    def _local(self, clip=None) -> float:
        clip = clip or self.session.selected_clip
        return min(max(self.session.player.time - clip.start, 0.0), clip.duration) if clip else 0.0

    def _kinds(self, clip) -> tuple[bool, bool, bool]:
        """(runs in time, has a picture, has sound) for a clip."""
        asset = self.session.project.asset(clip.asset_id) if clip.type == "media" else None
        timed = asset is not None and asset.kind in ("video", "audio")
        visual = clip.type not in ("adjust", "null") and not (asset is not None and asset.kind == "audio")
        sounds = asset is not None and (asset.kind == "audio" or (asset.kind == "video" and asset.has_audio))
        return timed, visual, sounds

    def _can(self, attr: str, clip) -> bool:
        """Does this clip have that property? (Several selected clips share only what they all have.)"""
        timed, visual, sounds = self._kinds(clip)
        if attr in ("blend",):
            return visual
        if attr == "fit":
            return visual and clip.type == "media"
        if attr in ("color", "color2", "gradient", "gradient_angle"):
            return clip.type == "solid" or (clip.type == "shape" and attr == "color")
        if attr.startswith("sh_"):
            return clip.type == "shape"
        if attr.startswith("text_"):
            return clip.type == "text"
        if attr == "motion_blur":
            return visual
        if attr in ("volume", "fade_in", "fade_out", "gain"):
            return sounds
        if attr in ("speed", "time_map"):
            return timed
        return True

    def _targets(self, attr: str = "") -> list:
        return [c for c in self.session.selected_clips if self._can(attr, c)]

    def _on_time(self, *_args) -> None:
        """The playhead moved: show the values at the new time. While playing this is limited to a few times a second
        (and skipped when the panel is hidden), so the panel does not take time from the sound and the picture."""
        now = _clock()
        if self.session.player.playing:
            if not self.isVisible() or now - self._time_refreshed < 0.12:
                return
        elif self.session.player.scrubbing and now - self._time_refreshed < 0.05:  # scrubbing: rebuilding the rows on every mouse move makes it lag
            self._late.start()
            return
        self._time_refreshed = now
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self, *_args) -> None:
        clip = self.session.selected_clip
        self.empty.setVisible(clip is None)
        self.scroll.setVisible(clip is not None)
        if clip is None:
            self.header_name.setText("Clip")
            self.header_extra.setText("")
            set_dot(self, None)
            return
        project = self.session.project
        clips = self.session.selected_clips
        asset = project.asset(clip.asset_id) if clip.type == "media" else None
        kinds = [self._kinds(c) for c in clips]
        timed, visual, sounds = (all(k[i] for k in kinds) for i in range(3))  # several clips: only what they all have
        names = {"text": "Text", "solid": "Solid", "adjust": "Adjustment layer", "null": "Null object", "shape": "Shape"}
        if len(clips) > 1:
            self.header_name.setText(f"{len(clips)} clips selected")
            self.header_extra.setText("common properties")
            set_dot(self, theme.ACCENT)
        else:
            self.header_name.setText(clip.name[:30] if clip.name else names.get(clip.type) or (asset.name[:30] if asset else "Clip"))
            self.header_extra.setText(f"{clip.start:.1f}s \u2192 {clip.end:.1f}s")
            set_dot(self, theme.CLIP_COLORS.get(clip.type if clip.type != "media" else (asset.kind if asset else "video")))

        self._loading = True
        mapped = timed and all(remap.has_map(c) for c in clips)
        self.speed_section.setVisible(timed and not mapped)  # (a time-remap curve replaces the speed)
        self.remap_section.setVisible(timed)
        self.remap_button.setText("Turn time remapping off" if mapped else "Enable time remapping")
        for widget in (self.rows["time_map"], self.remap_chips):
            widget.setVisible(mapped)
        self.remap_note.setVisible(mapped)
        if mapped and asset is not None and asset.duration:  # the slider spans the whole file
            slider = self.rows["time_map"].slider
            slider.blockSignals(True)
            slider.setRange(0, int(asset.duration * 10))
            slider.blockSignals(False)
        self.transform_3d.setVisible(visual)
        self.layer_section.setVisible(visual)
        self.fit_row.setVisible(all(c.type == "media" for c in clips))
        self.layer_note.setVisible(all(c.type == "media" for c in clips))
        self.color_row.setVisible(all(c.type in ("solid", "shape") for c in clips))
        solids = all(c.type == "solid" for c in clips)
        for widget in (self.gradient_row, self.color2_row):
            widget.setVisible(solids)
        self.angle_row.setVisible(solids and clip.gradient == "linear")
        self.color2_row.setVisible(solids and clip.gradient != "none")
        self._refresh_shape(clip, clips)
        self.text_section.setVisible(all(c.type == "text" for c in clips))
        self.audio_section.setVisible(sounds)
        self.cutout.setVisible(self.cutout.applies())
        if self.cutout.isVisibleTo(self):
            self.cutout.refresh()
        self.ramp_host.setVisible(timed)
        self.preset_section.setVisible(all(c.type != "adjust" for c in clips))
        self.blend_box.setCurrentIndex(self.blend_box.findData(clip.blend))
        self.fit_box.setCurrentIndex(self.fit_box.findData(clip.fit))
        self.color_button.setColor(clip.color)
        self.color2_button.setColor(clip.color2)
        self.gradient_box.setCurrentIndex(max(0, self.gradient_box.findData(clip.gradient)))
        self.angle_field.setValue(clip.gradient_angle)
        self.volume.setValue(clip.volume * 100)
        self.fade_in.setValue(clip.fade_in)
        self.fade_out.setValue(clip.fade_out)
        self._refresh_layer_controls(clip, clips, visual)
        self._refresh_expressions(clip)
        self._refresh_masks(clip, clips, asset)
        self._loading = False

        local = self._local()
        self._refresh_keying(clip)
        for name, row in self.rows.items():
            prop = an.get_prop(clip, name)
            animated = bool(prop.keys)
            if abs(row.spin.value() - an.value_at(prop, local)) > 1e-9:  # (an unchanged value must not reformat the text being typed)
                row.spin.blockSignals(True)
                row.spin.setValue(an.value_at(prop, local))
                row.spin.blockSignals(False)
            if name == "time_map" and not animated:
                continue  # (switched off: nothing to show)
            row.stopwatch.setText("\u25c6" if animated else "\u25c7")
            row.set_slider(an.value_at(prop, local))
            row.stopwatch.setProperty("animated", animated)
            row.stopwatch.style().unpolish(row.stopwatch)
            row.stopwatch.style().polish(row.stopwatch)
            for b in (row.prev, row.key, row.next):
                b.setVisible(animated)
            row.prev.setEnabled(an.neighbour_key(prop, local, -1) is not None)
            row.next.setEnabled(an.neighbour_key(prop, local, 1) is not None)
            row.key.setText("◆" if an.key_at(prop, local) else "◇")

    # --- editing ----------------------------------------------------------------------------------------------

    def edit(self, change, name: str, merge: bool = False, live: bool = False) -> None:
        clip = self.session.selected_clip
        if clip is None:
            return
        for target in self._targets(name):
            an.edit_prop(target, name, change, self._local(target))
            if name == "speed":
                ops.clamp_to_source(self.session.project, target)  # a faster clip must not run past the end of its file
            elif name == "time_map":
                ops.clamp_map(self.session.project, target)  # a key cannot point outside the file
        if live:
            self.session.touch()  # preview only; the end of the drag saves it as one undo step
        else:
            self.session.commit(f"{clip.id}:{name}" if merge else None)

    def jump(self, name: str, direction: int) -> None:
        clip = self.session.selected_clip
        if clip is None:
            return
        key = an.neighbour_key(an.get_prop(clip, name), self._local(), direction)
        if key is not None:
            self.session.player.seek(clip.start + key.time)

    def _set_attr(self, attr: str, value, merge: str | None = None) -> None:
        clip = self.session.selected_clip
        if clip is None or self._loading:
            return
        changed = False
        for target in self._targets(attr):
            if attr in an.CLIP_ATTRS and getattr(target.transform, attr).keys:  # animated: the change becomes a keyframe
                an.edit_prop(target, attr, lambda prop, t: an.set_value(prop, t, float(value)), self._local(target))
                changed = True
            elif getattr(target, attr) != value:
                setattr(target, attr, value)
                changed = True
        if changed:
            self.session.commit(f"{clip.id}:{merge}" if merge else None)

    # presets -------------------------------------------------------------------------------------------------

    def _apply_to(self, change) -> None:
        clips = self.session.selected_clips
        if not clips:
            return
        for clip in clips:
            try:
                change(clip)
            except ValueError as error:
                QMessageBox.information(self, "Animation", str(error))
                return
        self.session.commit()

    def _apply_intro(self) -> None:
        name, project = self.intro_combo.currentText(), self.session.project
        self._apply_to(lambda c: fx.apply_intro(project, c, name))

    def _apply_beat_effect(self) -> None:
        name, project, strength = self.beat_combo.currentText(), self.session.project, float(self.strength.value())
        self._apply_to(lambda c: fx.apply_beat_effect(project, c, name, fx.beats_in_clip(project, c), strength))

    def _speed_chip(self, name: str) -> None:
        clips = self.session.selected_clips
        if not clips:
            return
        if name == "Ease":
            for clip in clips:
                for key in clip.transform.speed.keys:
                    key.ease = "ease"
            self.session.commit()
        else:
            self.ramp_combo.setCurrentText(SPEED_CHIPS[name])
            self._apply_ramp()
        self.speed_chips.set_current(None)

    # time remap ----------------------------------------------------------------------------------------------------

    def _remap_clips(self) -> list:
        return self._targets("time_map")

    def _remap_toggle(self) -> None:
        clips = self._remap_clips()
        if not clips:
            return
        if all(remap.has_map(c) for c in clips):
            for clip in clips:
                remap.disable_map(clip)
                ops.clamp_to_source(self.session.project, clip)
        else:
            for clip in clips:
                remap.enable_map(clip)
        self.session.commit()

    def _remap_chip(self, name: str) -> None:
        action = REMAP_CHIPS[name]
        for clip in self._remap_clips():
            if action == "reverse":
                remap.reverse_map(clip)
            elif action == "freeze":
                remap.toggle_hold(clip, self._local(clip))
            else:
                for key in clip.transform.time_map.keys:
                    key.ease = action
        self.remap_chips.set_current(None)
        self.session.commit()

    def _apply_ramp(self) -> None:
        project = self.session.project
        if self.session.selected_clip is None:
            return
        name = self.ramp_combo.currentText()
        self._apply_to(lambda c: fx.apply_speed_ramp(project, c, name, self.session.player.time - c.start))
