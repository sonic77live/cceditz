"""The Captions tab: speech to text, shown as animated text clips on the timeline."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QSlider,
                               QVBoxLayout, QWidget)

from .. import captions as cap
from .. import textstyles
from .. import fx, remap
from ..frames import timecode
from ..model import Clip
from ..session import Session
from . import theme
from .controls import FlowLayout, LookGrid, labelled
from .widgets import NumberField, Section, button, muted, panel_layout, scroll_area


class CaptionsPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._worker: cap.TranscribeWorker | None = None
        self._words: dict[str, list[cap.Word]] = {}  # the recognized words per source clip, to rebuild without listening again

        outer = panel_layout(self, None)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(2)
        intro = muted("Speech to text runs on this computer. Words become normal text clips you can restyle or edit.", wrap=True)
        intro.setStyleSheet("font-size: 12.5px; padding-top: 10px;")
        column.addWidget(intro)

        # --- 1: listening
        listen = Section("1 · Listen", label_width=96)
        self.source = QComboBox()
        listen.row("Clip", self.source)
        self.model = QComboBox()
        for name, note in (("tiny", "~75 MB"), ("base", "~150 MB"), ("small", "~480 MB"), ("medium", "~1.5 GB")):
            self.model.addItem(f"{name}  ({note})", name)
        self.model.setCurrentIndex(1)
        listen.row("Speech model", self.model)
        self.language = QComboBox()
        for label, code in cap.LANGUAGES:
            self.language.addItem(label, code)
        listen.row("Language", self.language)
        self.voice_filter = QCheckBox("Skip parts without speech")
        self.voice_filter.setChecked(True)
        self.voice_filter.setToolTip("Ignores music and silence. Switch it off for rap or singing if words are missing.")
        listen.body.addWidget(self.voice_filter)
        hint = muted("Switch off for rap and sung vocals.")
        hint.setStyleSheet("font-size: 11.5px; margin-left: 24px;")
        listen.body.addWidget(hint)
        self.cancel = button("Cancel", lambda: self._worker and self._worker.cancel())
        self.cancel.hide()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.status = muted("", wrap=True)
        self.status.setStyleSheet("font-size: 11.5px;")
        column.addWidget(listen)

        # --- 2: look
        look = Section("2 · Look", label_width=96)
        self.presets = textstyles.looks(session.project)
        shown = {n: self.presets[n] for n in ("Subtitle", "Minimal", "Editorial", "Phonk", "Neon glow") if n in self.presets}
        self.look = QComboBox()  # the chosen look; the pictures below set it
        self.look.addItems(self.presets)
        self.look.setCurrentText("Subtitle")
        self.look.hide()
        self.look_grid = LookGrid(shown, "WORD", 5, 50, names=False)
        self.look_grid.picked.connect(self._look_picked)
        self.look_name = muted("Subtitle")
        self.look_name.setStyleSheet("font-size: 11.5px;")
        look.body.addWidget(self.look_grid)
        look.body.addWidget(self.look_name)
        self.look_grid.set_current("Subtitle")
        self.words = NumberField(1, 10, 1, 0)
        look.row("Words at once", self.words)
        self.punctuation = QCheckBox("Remove punctuation")
        self.punctuation.setChecked(True)
        look.body.addWidget(self.punctuation)
        self.intro = QComboBox()
        self.intro.addItem("None")
        self.intro.addItems(fx.INTROS)
        self.intro.setCurrentText("None")  # the look already animates the letters
        look.row("Intro", self.intro)
        self.beat = QComboBox()
        self.beat.addItem("None")
        self.beat.addItems(fx.BEAT_EFFECTS)
        row = look.row("On every beat", self.beat)
        row.layout().itemAt(0).widget().setStyleSheet(f"color: {theme.BEAT};")
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(5, 100)
        self.strength.setValue(50)
        self.strength.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        look.row("Strength", self.strength)
        column.addWidget(look)

        self.generate = button("Generate captions", self._generate, primary=True)
        self.rebuild = button("Rebuild with these settings", self._rebuild,
                              "Uses the words that were already recognized: no waiting. Replaces the captions made before.")
        for b in (self.generate, self.rebuild):
            b.setFixedHeight(34)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.generate, 1)
        actions.addWidget(self.rebuild, 1)
        box = QWidget()
        box.setLayout(actions)
        actions.setContentsMargins(0, 12, 0, 0)
        column.addWidget(box)
        note = muted("Rebuilding re-uses the recognized words, so trying other looks needs no waiting.", wrap=True)
        note.setStyleSheet("font-size: 11.5px;")
        column.addWidget(note)
        column.addWidget(self.cancel)
        column.addWidget(self.bar)
        column.addWidget(self.status)

        # --- result
        self.result = Section("Result")
        self.result_title = "RESULT"
        self.words_box = QFrame()
        self.words_box.setObjectName("box")
        self.words_flow = FlowLayout(self.words_box, 6)
        self.words_flow.setContentsMargins(12, 12, 12, 12)
        self.result.body.addWidget(self.words_box)
        self.remove = button("Remove captions", self._remove)
        self.result.body.addWidget(self.remove)
        column.addWidget(self.result)
        column.addStretch(1)
        outer.addWidget(scroll_area(body), 1)

        session.changed.connect(self._rebuild_sources)
        session.selection_changed.connect(self._select_from_clip)
        self._rebuild_sources()

    def _look_picked(self, name: str) -> None:
        self.look.setCurrentText(name)
        self.look_name.setText(name)
        self.look_grid.set_current(name)

    def _show_result(self, clips) -> None:
        while self.words_flow.count():
            item = self.words_flow.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for clip in clips[:60]:
            word = QLabel(clip.text.replace("\n", " "))
            word.setStyleSheet("background: #d12f80; color: white; font-size: 12px; font-weight: 700; padding: 4px 8px; border-radius: 6px;")
            self.words_flow.addWidget(word)
        self.result.header.setText(f"\u2308 RESULT \u00b7 {len(clips)} CAPTION CLIPS".replace("\u2308", "⌄"))
        self.result.setVisible(bool(clips))

    # --- choosing the clip ------------------------------------------------------------------------------------

    def _candidates(self) -> list[Clip]:
        project = self.session.project
        found = []
        for clip in sorted(project.clips(), key=lambda c: c.start):
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is not None and (asset.kind == "audio" or (asset.kind == "video" and asset.has_audio)):
                found.append(clip)
        return found

    def _rebuild_sources(self) -> None:
        project = self.session.project
        clips = self._candidates()
        wanted = [(c.id, c.start, c.asset_id) for c in clips]
        if wanted != getattr(self, "_listed", None):
            self._listed = wanted
            current = self.source.currentData()
            self.source.blockSignals(True)
            self.source.clear()
            for clip in clips:
                self.source.addItem(f"{project.asset(clip.asset_id).name}  @ {timecode(clip.start, project.fps)}", clip.id)
            self.source.setCurrentIndex(max(0, self.source.findData(current)))
            self.source.blockSignals(False)
        self._update()
        if not hasattr(self, "_shown_once"):
            self._shown_once = True
            self.result.hide()

    def _select_from_clip(self) -> None:
        clip = self.session.selected_clip
        if clip is not None:
            index = self.source.findData(clip.id)
            if index >= 0:
                self.source.setCurrentIndex(index)

    def _clip(self) -> Clip | None:
        return self.session.project.find_clip(self.source.currentData())

    def _update(self) -> None:
        busy = self._worker is not None and self._worker.isRunning()
        clip = self._clip()
        self.generate.setEnabled(clip is not None and not busy)
        self.rebuild.setEnabled(clip is not None and clip.id in self._words and not busy)
        self.remove.setEnabled(clip is not None and any(c.group == f"captions:{clip.id}" for c in self.session.project.clips()))
        if not busy and clip is None:
            self.status.setText("Put a clip with speech on the timeline first.")

    # --- listening ----------------------------------------------------------------------------------------------

    def _generate(self) -> None:
        clip = self._clip()
        if clip is None or (self._worker and self._worker.isRunning()):
            return
        asset = self.session.project.asset(clip.asset_id)
        worker = self._worker = cap.TranscribeWorker(
            asset.path, clip.source_in, remap.source_span(clip), self.model.currentData(), self.language.currentData(),
            self.voice_filter.isChecked())
        worker.status.connect(self.status.setText)
        worker.progress.connect(lambda f: self.bar.setValue(int(f * 1000)))
        worker.finished_ok.connect(lambda words: self._heard(clip.id, words))
        worker.failed.connect(self._failed)
        worker.finished.connect(self._finished)
        self.bar.setValue(0)
        self.bar.show()
        self.cancel.show()
        self.generate.setEnabled(False)
        worker.start()

    def _finished(self) -> None:
        self.bar.hide()
        self.cancel.hide()
        self._update()

    def _failed(self, message: str) -> None:
        self.status.setText("")
        if message:
            QMessageBox.warning(self, "Captions", message)

    def _heard(self, clip_id: str, words: list[cap.Word]) -> None:
        if not words:
            self.status.setText("No speech was found. Try another model, or switch off “Skip parts without speech”.")
            return
        self._words[clip_id] = words
        self._build(clip_id)

    # --- building the text clips -----------------------------------------------------------------------------------------

    def _rebuild(self) -> None:
        clip = self._clip()
        if clip is not None and clip.id in self._words:
            self._build(clip.id)

    def _build(self, clip_id: str) -> None:
        project = self.session.project
        parent = project.find_clip(clip_id)
        if parent is None:
            return
        captions = cap.group_words(self._words[clip_id], int(self.words.value()), self.punctuation.isChecked())
        intro = None if self.intro.currentIndex() == 0 else self.intro.currentText()
        beat = None if self.beat.currentIndex() == 0 else self.beat.currentText()
        try:
            clips = cap.add_captions(project, parent, captions, self.presets[self.look.currentText()], intro, beat,
                                     float(self.strength.value()))
        except ValueError as error:
            QMessageBox.information(self, "Captions", str(error))
            return
        note = ""
        if beat and not fx.beats_in_clip(project, clips[0]) and not any(fx.beats_in_clip(project, c) for c in clips):
            note = " No beats found under the captions, so the beat effect was skipped (analyze music in the Beats tab, then Rebuild)."
        self.session.select(clips[0].id)
        self.session.commit()
        self.status.setText(f"{len(clips)} captions on the timeline.{note}")
        self._show_result(clips)

    def _remove(self) -> None:
        clip = self._clip()
        if clip is not None and cap.remove_group(self.session.project, f"captions:{clip.id}"):
            self.session.select(None)
            self.session.commit()
            self._show_result([])
