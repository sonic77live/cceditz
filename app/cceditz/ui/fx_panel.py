"""The FX tab: the effects of the selected clip, with one-click looks and transitions."""

from __future__ import annotations

import copy
from time import perf_counter as _clock

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QToolButton, QVBoxLayout, QWidget)

from .. import animation as an
from .. import effects as fx
from .. import fxlooks, overlays
from ..model import Clip, Effect, Prop, new_id
from ..session import Session
from . import theme
from PySide6.QtWidgets import QPushButton

from .controls import ChipGroup, FlowLayout, Segmented
from .widgets import ColorButton, NumberField, Section, button, icon_button, muted, panel_layout, scroll_area, set_dot

WINDOW_SHORT = {"always": "always", "start": "at start", "end": "at end", "beats": "on beats", "hits": "on hits"}


class FXPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._building = False
        self._keep_editor = False
        self._jobs: list = []  # background downloads (kept alive until they finish)
        self._param_rows: dict = {}  # number parameter -> (field, stopwatch, key button, prev, next) of the effect being edited
        self._selected_effect: str | None = None

        outer = panel_layout(self, "Effects")
        self.header_extra.setStyleSheet(f"font-size: 11px; padding: 2px 7px; border-radius: 5px; background: {theme.RAISED};")

        self.empty = muted("Select a clip on the timeline to give it effects. An adjustment layer (+ Adjust) applies "
                           "its effects to everything below it.", wrap=True)
        self.body = QWidget()
        column = QVBoxLayout(self.body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(4)

        # --- add buttons
        add = QToolButton()
        add.setText("+ Effect")
        add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add.setMenu(self._effect_menu())
        looks = QToolButton()
        looks.setText("Looks")
        looks.setToolTip("Replace the effects by a ready-made look")
        looks.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        looks.setMenu(self._looks_menu())
        transitions = QToolButton()
        transitions.setText("Transitions")
        transitions.setToolTip("An effect burst when this clip starts or ends")
        transitions.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        transitions.setMenu(self._transition_menu())
        for b in (add, looks, transitions):
            b.setObjectName("menuButton")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.setObjectName("menuButtonPrimary")
        bar = QHBoxLayout()
        bar.setSpacing(6)
        for b in (add, looks, transitions):
            bar.addWidget(b)
        bar.addStretch(1)
        column.addLayout(bar)

        # --- looks and transitions as chips
        looks_section = Section("Looks · replaces the stack")
        self.look_chips = ChipGroup(list(fxlooks.LOOKS))
        self.look_chips.picked.connect(self._look_chip)
        looks_section.body.addWidget(self.look_chips)
        column.addWidget(looks_section)
        transitions_section = Section("Transitions · start or end of a clip")
        self.transition_chips = ChipGroup(list(fxlooks.TRANSITIONS))
        self.transition_chips.picked.connect(lambda n: self._transition_chip(n))
        transitions_section.body.addWidget(self.transition_chips)
        column.addWidget(transitions_section)
        overlays_section = Section("Overlays · on the cut at the playhead")
        self.overlay_chips = ChipGroup(list(overlays.NAMES))
        self.overlay_chips.set_current(None)
        self.overlay_chips.picked.connect(self._overlay_chip)
        overlays_section.body.addWidget(self.overlay_chips)
        overlays_section.body.addWidget(muted("Adds a short animated adjustment layer on the cut nearest to the playhead (or at the "
                                              "playhead). Its keyframes and effects can be edited like any other. To lay your own light "
                                              "leak footage over a cut, select it and use the button below.", wrap=True))
        self.screen_button = button("Use the selected clip as an overlay (Screen)", self._screen_overlay,
                                    "Blends the clip over everything below it and drops its black")
        overlays_section.body.addWidget(self.screen_button)
        column.addWidget(overlays_section)

        stack_title = Section("Effect stack")
        self.stack_section = stack_title
        stack_title._title = "EFFECT STACK"
        column.addWidget(stack_title)

        # --- the stack
        self.list = QListWidget()
        self.list.setObjectName("effectList")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMinimumHeight(120)
        self.list.setMaximumHeight(190)
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemChanged.connect(self._item_toggled)
        stack_title.body.addWidget(self.list)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.up = icon_button("▲", lambda: self._move(-1), "Move up (applied earlier)")
        self.down = icon_button("▼", lambda: self._move(1), "Move down (applied later)")
        self.duplicate = icon_button("⧉", self._duplicate, "Duplicate")
        self.remove = icon_button("✕", self._remove, "Remove")
        for b in (self.up, self.down, self.duplicate, self.remove):
            tools.addWidget(b)
        tools.addStretch(1)
        self.stack_hint = muted("", wrap=False)
        tools.addWidget(self.stack_hint)
        tools_box = QWidget()
        tools_box.setLayout(tools)
        tools.setContentsMargins(0, 0, 0, 0)
        stack_title.body.addWidget(tools_box)

        # --- the selected effect
        self.editor = Section("Effect")
        self.name_label = QLabel()
        self.name_label.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.info_label = muted("", wrap=True)
        self.editor.body.addWidget(self.name_label)
        self.editor.body.addWidget(self.info_label)
        self.amount = NumberField(0, 100, 50, 0, " %")
        self.amount.valueChanged.connect(lambda v: self._set("amount", v))
        self.editor.row("Amount", self.amount)
        # the amount can be keyframed over the clip, like any property
        animate = QWidget()
        animate_row = QHBoxLayout(animate)
        animate_row.setContentsMargins(0, 0, 0, 0)
        animate_row.setSpacing(6)
        self.amount_stopwatch = icon_button("\u25c7", self._toggle_amount_animation, "Animate the amount: keyframes over the clip", 24)
        self.amount_key = icon_button("\u25c7", self._toggle_amount_key, "Add or remove an amount keyframe at the playhead", 24)
        self.amount_prev = icon_button("\u25c0", lambda: self._jump_amount_key(-1), "Previous amount keyframe", 24)
        self.amount_next = icon_button("\u25b6", lambda: self._jump_amount_key(1), "Next amount keyframe", 24)
        for b in (self.amount_stopwatch, self.amount_prev, self.amount_key, self.amount_next):
            animate_row.addWidget(b)
        self.amount_note = muted("")
        animate_row.addWidget(self.amount_note, 1)
        self.editor.row("Animate", animate, False)
        self.window_box = Segmented()
        for key, label in (("always", "Always"), ("start", "Start"), ("end", "End"), ("beats", "Beat"), ("hits", "Hit")):
            self.window_box.addItem(label, key)
        self.window_box.activated.connect(lambda _: self._set("window", self.window_box.currentData()))
        self.editor.row("When", self.window_box)
        self.length = NumberField(0.05, 3, 0.25, 2, " s", 0.05, slider=False)
        self.length.valueChanged.connect(lambda v: self._set("length", v))
        self.length_row = self.editor.row("Lasts", self.length, False)
        self.window_note = muted("", wrap=True)
        self.editor.body.addWidget(self.window_note)
        self.params_host = QWidget()
        self.params_layout = QVBoxLayout(self.params_host)
        self.params_layout.setContentsMargins(0, 0, 0, 0)
        self.params_layout.setSpacing(8)
        self.editor.body.addWidget(self.params_host)
        column.addWidget(self.editor)

        library = Section("Effect library · ~30")
        for group in fx.GROUPS:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(10)
            name = muted(group)
            name.setFixedWidth(52)
            name.setAlignment(Qt.AlignmentFlag.AlignTop)
            name.setStyleSheet("font-size: 11.5px; padding-top: 4px;")
            row.addWidget(name)
            holder = QWidget()
            flow = FlowLayout(holder, 0)
            names = [n for n, spec in fx.SPECS.items() if spec.group == group]
            for i, effect_name in enumerate(names):
                item = QPushButton(effect_name + ("   ·" if i < len(names) - 1 else ""))
                item.setObjectName("flat")
                item.setCursor(Qt.CursorShape.PointingHandCursor)
                item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                item.setStyleSheet(f"QPushButton {{ color: {theme.MUTED}; padding: 4px 3px; font-size: 12px; }} "
                                   f"QPushButton:hover {{ color: {theme.FG}; }}")
                item.setToolTip(fx.SPECS[effect_name].info)
                item.clicked.connect(lambda _=False, n=effect_name: self._add(n))
                flow.addWidget(item)
            row.addWidget(holder, 1)
            library.body.addWidget(line)
        column.addWidget(library)
        column.addStretch(1)

        outer.addWidget(self.empty)
        self.scroll = scroll_area(self.body)
        outer.addWidget(self.scroll, 1)

        for signal in (session.changed, session.selection_changed):
            signal.connect(self.refresh)
        self._time_synced = 0.0
        self._late = QTimer(self, singleShot=True, interval=60)  # the last sync after a burst of playhead moves
        self._late.timeout.connect(self._on_time)
        session.player.time_changed.connect(self._on_time)
        self.refresh()

    # --- menus --------------------------------------------------------------------------------------------------------

    def _effect_menu(self) -> QMenu:
        menu = QMenu(self)
        for group in fx.GROUPS:
            sub = menu.addMenu(group)
            for name, spec in fx.SPECS.items():
                if spec.group == group:
                    action = sub.addAction(name)
                    action.setToolTip(spec.info)
                    action.triggered.connect(lambda _=False, n=name: self._add(n))
        return menu

    def _looks_menu(self) -> QMenu:
        menu = QMenu(self)
        for name in fxlooks.LOOKS:
            menu.addAction(name).triggered.connect(lambda _=False, n=name: self._look(n))
        menu.addSeparator()
        menu.addAction("Remove all effects").triggered.connect(self._clear)
        return menu

    def _transition_menu(self) -> QMenu:
        menu = QMenu(self)
        for where, title in (("start", "At the start of the clip"), ("end", "At the end of the clip")):
            sub = menu.addMenu(title)
            for name in fxlooks.TRANSITIONS:
                sub.addAction(name).triggered.connect(lambda _=False, n=name, w=where: self._transition(n, w))
        menu.addSeparator()
        menu.addAction("Remove transitions").triggered.connect(self._clear_transitions)
        return menu

    # --- showing --------------------------------------------------------------------------------------------------------

    def _clip(self) -> Clip | None:
        return self.session.selected_clip

    def refresh(self, *_args) -> None:
        if self._keep_editor:
            return
        clip = self._clip()
        self.empty.setVisible(clip is None)
        self.scroll.setVisible(clip is not None)
        if clip is None:
            self.header_name.setText("Effects")
            self.header_extra.setText("")
            self.header_extra.hide()
            set_dot(self, None)
            return
        kinds = {"adjust": "Adjustment layer", "text": "Text", "solid": "Solid", "null": "Null object"}
        asset = self.session.project.asset(clip.asset_id) if clip.type == "media" else None
        many = len(self._clips())
        self.header_name.setText(f"{many} clips selected" if many > 1 else clip.name[:28] or kinds.get(clip.type) or (asset.name[:28] if asset else "Clip"))
        self.header_extra.setText("affects everything below")
        self.header_extra.setVisible(clip.type == "adjust")
        set_dot(self, theme.CLIP_COLORS.get(clip.type if clip.type != "media" else (asset.kind if asset else "video")))
        self.stack_section.header.setText(f"⌄ EFFECT STACK · {len(clip.effects)}")
        self._building = True
        previous = self._selected_effect
        self.list.clear()
        for effect in clip.effects:
            if effect.type not in fx.SPECS:
                continue
            item = QListWidgetItem(f"{effect.type}   ·   {WINDOW_SHORT.get(effect.window, effect.window)}")
            item.setData(Qt.ItemDataRole.UserRole, effect.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if effect.enabled else Qt.CheckState.Unchecked)
            if effect.params.get("_transition"):
                item.setToolTip(f"Transition: {effect.params['_transition']}")
            self.list.addItem(item)
        row = next((i for i in range(self.list.count()) if self.list.item(i).data(Qt.ItemDataRole.UserRole) == previous),
                   0 if self.list.count() else -1)
        self.list.setCurrentRow(row)
        self._building = False
        self._show_editor()
        has = self.list.count() > 0
        for b in (self.up, self.down, self.duplicate, self.remove):
            b.setEnabled(has)
        self.stack_hint.setText("" if has else "No effects yet")

    # --- keyframes of the amount -----------------------------------------------------------------------------------

    def _local(self) -> float:
        clip = self._clip()
        return min(max(self.session.player.time - clip.start, 0.0), clip.duration) if clip else 0.0

    def _show_amount(self, effect: Effect) -> None:
        local = self._local()
        prop = Prop(effect.amount, effect.keys)
        animated = bool(effect.keys)
        was, self._building = self._building, True
        self.amount.setValue(an.value_at(prop, local))
        self._building = was
        self.amount_stopwatch.setText("\u25c6" if animated else "\u25c7")
        self.amount_key.setText("\u25c6" if an.key_at(prop, local) else "\u25c7")
        for b in (self.amount_prev, self.amount_key, self.amount_next):
            b.setVisible(animated)
        self.amount_prev.setEnabled(an.neighbour_key(prop, local, -1) is not None)
        self.amount_next.setEnabled(an.neighbour_key(prop, local, 1) is not None)
        self.amount_note.setText(f"{len(effect.keys)} keyframe{'s' if len(effect.keys) != 1 else ''}" if animated else "")

    def _on_time(self, *_args) -> None:
        now = _clock()
        if self.session.player.playing:  # (a few times a second while playing, and not at all when hidden)
            if not self.isVisible() or now - self._time_synced < 0.12:
                return
        elif self.session.player.scrubbing and now - self._time_synced < 0.05:  # scrubbing: at most ~20 times a second, and once more when it stops
            self._late.start()
            return
        self._time_synced = now
        self._sync_amount()

    def _sync_amount(self, *_args) -> None:
        effect = self._current()
        if effect is not None and not self._keep_editor:
            if effect.keys:
                self._show_amount(effect)
            for name in list(effect.pkeys):
                self._show_param(effect, name)

    def _edit_amount(self, change) -> None:
        effect = self._current()
        if effect is None:
            return
        prop = Prop(effect.amount, effect.keys)
        change(prop, self._local())
        effect.keys, effect.amount = prop.keys, prop.value
        self._commit()

    def _toggle_amount_animation(self) -> None:
        self._edit_amount(an.toggle_animated)

    def _toggle_amount_key(self) -> None:
        self._edit_amount(an.toggle_key)

    def _jump_amount_key(self, direction: int) -> None:
        effect, clip = self._current(), self._clip()
        if effect is None or clip is None:
            return
        key = an.neighbour_key(Prop(effect.amount, effect.keys), self._local(), direction)
        if key is not None:
            self.session.player.seek(clip.start + key.time)

    def _current(self) -> Effect | None:
        clip, item = self._clip(), self.list.currentItem()
        if clip is None or item is None:
            return None
        return next((e for e in clip.effects if e.id == item.data(Qt.ItemDataRole.UserRole)), None)

    def _show_editor(self) -> None:
        effect = self._current()
        self.editor.setVisible(effect is not None)
        if effect is None:
            self._selected_effect = None
            return
        self._selected_effect = effect.id
        spec = fx.SPECS[effect.type]
        self._building = True
        self.name_label.setText(effect.type)
        self.info_label.setText(spec.info)
        self._show_amount(effect)
        self.window_box.setCurrentIndex(self.window_box.findData(effect.window))
        self.length.setValue(effect.length)
        self.length_row.setVisible(effect.window != "always")
        self.window_note.setVisible(effect.window in ("beats", "hits"))
        self.window_note.setText("Analyze music in the Beats tab and put it on the timeline: the effect then fires exactly "
                                 "on the frame of every " + ("beat." if effect.window == "beats" else "hit."))
        self._param_rows = {}
        while self.params_layout.count():
            widget = self.params_layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        for param in spec.params:
            self.params_layout.addWidget(self._param_row(effect, param))
        if effect.type == "Remove background":
            self.params_layout.addWidget(self._model_row(effect))
        self._building = False

    def _model_row(self, effect: Effect) -> QWidget:
        """Shows whether the AI model is on this computer, and downloads it (once) when it is not."""
        from .. import cutout
        from .job import Job

        label = str(fx.value(effect, "model"))
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 4, 0, 0)
        column.setSpacing(6)
        note = muted("", wrap=True)
        column.addWidget(note)
        megabytes = cutout.MODELS[label][1]
        if cutout.model_ready(label):
            note.setText(f"The {label.lower()} model is on this computer. Every frame of the clip is cut out when it is drawn "
                         f"(the preview may be slower; the export is exact).")
            return box
        note.setText(f"The {label.lower()} model ({megabytes} MB) is not on this computer yet. It is downloaded once and runs locally.")
        download = button(f"Download the {label.lower()} model", None, primary=True)
        column.addWidget(download)

        def go() -> None:
            download.setEnabled(False)
            job = Job(lambda report: cutout.download_model(label, report))
            self._jobs.append(job)
            job.progress.connect(lambda info: note.setText(f"{info[1]}  {int(info[0] * 100)} %") if isinstance(info, tuple) else None)
            job.failed.connect(lambda message: (note.setText(message), download.setEnabled(True)))

            def finished(_result) -> None:
                from .. import effects_more

                effects_more._ai_cache.clear()
                self.session.player.invalidate()
                self._show_editor()

            job.done.connect(finished)
            job.start()

        download.clicked.connect(go)
        return box

    def _param_row(self, effect: Effect, param: fx.Param) -> QWidget:
        current = fx.value(effect, param.name)
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        label = muted(param.label)
        label.setFixedWidth(86)
        layout.addWidget(label)
        if param.kind == "color":
            widget = ColorButton(str(current), param.label)
            widget.colorChanged.connect(lambda c, n=param.name: self._set_param(n, c))
            layout.addWidget(widget)
            layout.addStretch(1)
            self._add_key_buttons(layout, param.name, widget)
        elif param.kind == "choice":
            widget = QComboBox()
            widget.addItems(param.choices)
            widget.setCurrentText(str(current))
            widget.activated.connect(lambda _=0, w=widget, n=param.name: self._set_param(n, w.currentText()))
            layout.addWidget(widget, 1)
        else:
            decimals = 1 if (param.maximum - param.minimum) <= 10 else 0
            widget = NumberField(param.minimum, param.maximum, float(current), decimals)
            widget.valueChanged.connect(lambda v, n=param.name: self._set_param(n, v))
            layout.addWidget(widget, 1)
            self._add_key_buttons(layout, param.name, widget)  # every number can be keyframed
        self._show_param(effect, param.name)
        return row

    def _add_key_buttons(self, layout, name: str, widget) -> None:
        """Stopwatch, then (while animated) previous / key / next, for a number or a color."""
        watch = icon_button("\u25c7", lambda _=False, n=name: self._edit_param_keys(n, an.toggle_animated),
                            "Animate this value: keyframes over the clip", 24)
        prev = icon_button("\u25c0", lambda _=False, n=name: self._jump_param_key(n, -1), "Previous keyframe", 24)
        key = icon_button("\u25c7", lambda _=False, n=name: self._edit_param_keys(n, an.toggle_key), "Keyframe at the playhead", 24)
        nxt = icon_button("\u25b6", lambda _=False, n=name: self._jump_param_key(n, 1), "Next keyframe", 24)
        for b in (watch, prev, key, nxt):
            layout.addWidget(b)
        self._param_rows[name] = (widget, watch, key, prev, nxt)

    @staticmethod
    def _is_color(effect: Effect, name: str) -> bool:
        return any(p.name == name and p.kind == "color" for p in fx.SPECS[effect.type].params)

    def _param_prop(self, effect: Effect, name: str) -> Prop:
        current = fx.value(effect, name)
        value = float(an.pack_color(str(current))) if self._is_color(effect, name) else float(current)
        return Prop(value, effect.pkeys.get(name, []))

    def _store_param(self, effect: Effect, name: str, prop: Prop) -> None:
        effect.params[name] = an.unpack_color(prop.value) if self._is_color(effect, name) else prop.value
        if prop.keys:
            effect.pkeys[name] = prop.keys
        else:
            effect.pkeys.pop(name, None)

    def _show_param(self, effect: Effect, name: str) -> None:
        row = self._param_rows.get(name)
        if row is None:
            return
        widget, watch, key, prev, nxt = row
        prop, local = self._param_prop(effect, name), self._local()
        animated = bool(prop.keys)
        was, self._building = self._building, True
        if self._is_color(effect, name):
            widget.setColor(an.color_at(prop.keys, local, str(fx.value(effect, name))))
        else:
            widget.setValue(an.value_at(prop, local))
        self._building = was
        watch.setText("\u25c6" if animated else "\u25c7")
        key.setText("\u25c6" if an.key_at(prop, local) else "\u25c7")
        for b in (prev, key, nxt):
            b.setVisible(animated)
        prev.setEnabled(an.neighbour_key(prop, local, -1) is not None)
        nxt.setEnabled(an.neighbour_key(prop, local, 1) is not None)

    def _edit_param_keys(self, name: str, change) -> None:
        effect = self._current()
        if effect is None:
            return
        prop = self._param_prop(effect, name)
        if self._is_color(effect, name) and prop.keys and change is an.toggle_animated:  # switching off keeps the color shown now
            prop.value = float(an.pack_color(an.color_at(prop.keys, self._local(), "#ffffff")))
            prop.keys = []
        elif self._is_color(effect, name) and prop.keys and change is an.toggle_key and an.key_at(prop, self._local()) is None:
            an.set_value(prop, self._local(), float(an.pack_color(an.color_at(prop.keys, self._local(), "#ffffff"))))
        else:
            change(prop, self._local())
        self._store_param(effect, name, prop)
        self._commit()

    def _jump_param_key(self, name: str, direction: int) -> None:
        effect, clip = self._current(), self._clip()
        if effect is None or clip is None:
            return
        key = an.neighbour_key(self._param_prop(effect, name), self._local(), direction)
        if key is not None:
            self.session.player.seek(clip.start + key.time)

    # --- editing --------------------------------------------------------------------------------------------------------

    def _commit(self, merge: str | None = None, rebuild: bool = True) -> None:
        """Saves the change. While a slider is dragged the editor must stay as it is (`rebuild=False`)."""
        self._keep_editor = not rebuild
        try:
            self.session.commit(merge)
        finally:
            self._keep_editor = False

    def _set(self, attr: str, value) -> None:
        effect = self._current()
        if effect is None or self._building:
            return
        if attr == "amount" and effect.keys:  # an animated amount: the change becomes a keyframe at the playhead
            prop = Prop(effect.amount, effect.keys)
            an.set_value(prop, self._local(), value)
            effect.keys, effect.amount = prop.keys, prop.value
        else:
            setattr(effect, attr, value)
        self._commit(f"{effect.id}:{attr}", rebuild=attr == "window")

    def _set_param(self, name: str, value) -> None:
        effect = self._current()
        if effect is None or self._building:
            return
        if name in effect.pkeys and effect.pkeys[name]:  # an animated value: the change becomes a keyframe at the playhead
            prop = self._param_prop(effect, name)
            an.set_value(prop, self._local(), float(an.pack_color(str(value))) if self._is_color(effect, name) else float(value))
            self._store_param(effect, name, prop)
        else:
            effect.params[name] = value
        self._commit(f"{effect.id}:{name}", rebuild=effect.type == "Remove background" and name == "model")

    def _row_changed(self, _row: int) -> None:
        if not self._building:
            self._show_editor()

    def _item_toggled(self, item: QListWidgetItem) -> None:
        clip = self._clip()
        if clip is None or self._building:
            return
        effect = next((e for e in clip.effects if e.id == item.data(Qt.ItemDataRole.UserRole)), None)
        if effect is not None:
            effect.enabled = item.checkState() == Qt.CheckState.Checked
            self._commit()

    def _clips(self) -> list[Clip]:
        return self.session.selected_clips

    def _add(self, type_: str) -> None:
        clip = self._clip()
        if clip is None:
            return
        for target in self._clips():
            effect = fx.new_effect(type_)
            target.effects.append(effect)
            if target is clip:
                self._selected_effect = effect.id
        self._commit()

    def _look(self, name: str) -> None:
        clip = self._clip()
        if clip is None:
            return
        for target in self._clips():
            fxlooks.apply_look(target, name)
        self._selected_effect = clip.effects[0].id if clip.effects else None
        self._commit()

    def _look_chip(self, name: str) -> None:
        self._look(name)
        self.look_chips.set_current(name)

    def _transition_chip(self, name: str) -> None:
        self._transition(name, "start")
        self.transition_chips.set_current(name)

    def _overlay_chip(self, name: str) -> None:
        project = self.session.project
        clip = overlays.place(project, name, self.session.player.time)
        self.overlay_chips.set_current(None)
        if clip is None:
            QMessageBox.information(self, "Overlays", "There is no free place for this overlay at the playhead. Move the playhead or free a lane.")
            return
        self.session.select(clip.id)
        self.session.commit()

    def _screen_overlay(self) -> None:
        if self._clip() is not None:
            for target in self._clips():
                overlays.blend_as_overlay(target)
            self._commit()

    def _transition(self, name: str, where: str) -> None:
        if self._clip() is not None:
            for target in self._clips():
                fxlooks.apply_transition(target, name, where)
            self._commit()

    def _clear_transitions(self) -> None:
        if self._clip() is not None:
            for target in self._clips():
                fxlooks.clear_transitions(target)
            self._commit()

    def _clear(self) -> None:
        if self._clip() is not None and any(c.effects for c in self._clips()):
            for target in self._clips():
                target.effects = []
            self._commit()

    def _remove(self) -> None:
        clip, effect = self._clip(), self._current()
        if clip is not None and effect is not None:
            clip.effects = [e for e in clip.effects if e.id != effect.id]
            self._selected_effect = None
            self._commit()

    def _duplicate(self) -> None:
        clip, effect = self._clip(), self._current()
        if clip is not None and effect is not None:
            copied = copy.deepcopy(effect)
            copied.id = new_id()
            clip.effects.insert(clip.effects.index(effect) + 1, copied)
            self._selected_effect = copied.id
            self._commit()

    def _move(self, direction: int) -> None:
        clip, effect = self._clip(), self._current()
        if clip is None or effect is None:
            return
        i = clip.effects.index(effect)
        j = i + direction
        if 0 <= j < len(clip.effects):
            clip.effects[i], clip.effects[j] = clip.effects[j], clip.effects[i]
            self._commit()
