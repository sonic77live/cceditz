"""The Clip tab: position, scale, rotation, 3D, opacity and speed of the selected clip (all with keyframes), how it
blends and fits, its sound, and one-click keyframe presets."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QMessageBox, QSlider, QToolButton, QVBoxLayout, QWidget

from .controls import ChipGroup, Segmented
from .cutout_panel import CutoutSection
from .scrub import ScrubField

from .. import animation as an
from .. import edit_ops as ops
from .. import fx, remap
from ..compositor import BLEND_MODES, FIT_MODES
from ..session import Session
from . import theme
from .widgets import ColorButton, NumberField, Section, button, muted, panel_layout, scroll_area, set_dot


SLIDER_RANGE = {"x": (-2000, 2000), "y": (-2000, 2000), "scale": (0, 200), "rotation": (-180, 180), "opacity": (0, 100),
                "rot_x": (-180, 180), "rot_y": (-180, 180), "speed": (0, 200)}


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


class EffectControls(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._loading = False

        outer = panel_layout(self, "Clip")
        self.empty = muted("Select a clip on the timeline to edit its properties.", wrap=True)
        outer.addWidget(self.empty)

        self.content = QWidget()
        column = QVBoxLayout(self.content)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(10)

        self.rows = {name: _PropRow(name, label, unit, lo, hi, self) for name, label, unit, lo, hi in an.PROPS}

        transform = Section("Transform")
        for name in ("x", "y", "scale", "rotation", "opacity"):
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
        self.layer_note = muted("Use Add or Screen to lay light leaks and overlays over footage. “Blurred background” "
                                "fills a vertical video with a blurred copy of a wide clip.", wrap=True)
        self.layer_section.body.addWidget(self.layer_note)
        column.addWidget(self.layer_section)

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

        for signal in (session.changed, session.live_changed, session.selection_changed):
            signal.connect(self.refresh)
        session.player.time_changed.connect(self.refresh)
        self.refresh()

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
        visual = clip.type != "adjust" and not (asset is not None and asset.kind == "audio")
        sounds = asset is not None and (asset.kind == "audio" or (asset.kind == "video" and asset.has_audio))
        return timed, visual, sounds

    def _can(self, attr: str, clip) -> bool:
        """Does this clip have that property? (Several selected clips share only what they all have.)"""
        timed, visual, sounds = self._kinds(clip)
        if attr in ("blend",):
            return visual
        if attr == "fit":
            return visual and clip.type == "media"
        if attr == "color":
            return clip.type == "solid"
        if attr in ("volume", "fade_in", "fade_out"):
            return sounds
        if attr in ("speed", "time_map"):
            return timed
        return True

    def _targets(self, attr: str = "") -> list:
        return [c for c in self.session.selected_clips if self._can(attr, c)]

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
        names = {"text": "Text", "solid": "Solid", "adjust": "Adjustment layer"}
        if len(clips) > 1:
            self.header_name.setText(f"{len(clips)} clips selected")
            self.header_extra.setText("common properties")
            set_dot(self, theme.ACCENT)
        else:
            self.header_name.setText(names.get(clip.type) or (asset.name[:30] if asset else "Clip"))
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
        self.color_row.setVisible(all(c.type == "solid" for c in clips))
        self.audio_section.setVisible(sounds)
        self.cutout.setVisible(self.cutout.applies())
        if self.cutout.isVisibleTo(self):
            self.cutout.refresh()
        self.ramp_host.setVisible(timed)
        self.preset_section.setVisible(all(c.type != "adjust" for c in clips))
        self.blend_box.setCurrentIndex(self.blend_box.findData(clip.blend))
        self.fit_box.setCurrentIndex(self.fit_box.findData(clip.fit))
        self.color_button.setColor(clip.color)
        self.volume.setValue(clip.volume * 100)
        self.fade_in.setValue(clip.fade_in)
        self.fade_out.setValue(clip.fade_out)
        self._loading = False

        local = self._local()
        for name, row in self.rows.items():
            prop = getattr(clip.transform, name)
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
            change(getattr(target.transform, name), self._local(target))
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
        key = an.neighbour_key(getattr(clip.transform, name), self._local(), direction)
        if key is not None:
            self.session.player.seek(clip.start + key.time)

    def _set_attr(self, attr: str, value, merge: str | None = None) -> None:
        clip = self.session.selected_clip
        if clip is None or self._loading:
            return
        changed = False
        for target in self._targets(attr):
            if getattr(target, attr) != value:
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
