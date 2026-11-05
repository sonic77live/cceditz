"""The Captions tab: speech to text, shown as animated text clips on the timeline."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QMessageBox, QProgressBar, QSlider, QSpinBox, QVBoxLayout, QWidget

from .. import captions as cap
from .. import textstyles
from .. import fx, remap
from ..frames import timecode
from ..model import Clip
from ..session import Session
from .widgets import Section, button, muted, panel_layout, scroll_area


class CaptionsPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._worker: cap.TranscribeWorker | None = None
        self._words: dict[str, list[cap.Word]] = {}  # the recognized words per source clip, to rebuild without listening again

        outer = panel_layout(self, "Auto captions")
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(10)

        # --- 1: listening
        listen = Section("1 · Listen")
        self.source = QComboBox()
        listen.row("Speech from", self.source)
        self.model = QComboBox()
        for name, note in (("tiny", "fastest"), ("base", "good"), ("small", "better"), ("medium", "best, slow")):
            self.model.addItem(f"{name}  ({note})", name)
        self.model.setCurrentIndex(1)
        listen.row("Model", self.model)
        self.language = QComboBox()
        for label, code in cap.LANGUAGES:
            self.language.addItem(label, code)
        listen.row("Language", self.language)
        self.voice_filter = QCheckBox("Skip parts without speech")
        self.voice_filter.setChecked(True)
        self.voice_filter.setToolTip("Ignores music and silence. Switch it off for rap or singing if words are missing.")
        listen.body.addWidget(self.voice_filter)
        self.generate = button("Generate captions", self._generate, primary=True)
        listen.body.addWidget(self.generate)
        self.cancel = button("Cancel", lambda: self._worker and self._worker.cancel())
        self.cancel.hide()
        listen.body.addWidget(self.cancel)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        listen.body.addWidget(self.bar)
        self.status = muted("", wrap=True)
        listen.body.addWidget(self.status)
        column.addWidget(listen)

        # --- 2: look
        look = Section("2 · Look")
        self.words = QSpinBox()
        self.words.setRange(1, 10)
        self.words.setValue(1)
        self.words.setSuffix(" word(s) at a time")
        look.row("Show", self.words)
        self.punctuation = QCheckBox("Remove punctuation")
        self.punctuation.setChecked(True)
        look.body.addWidget(self.punctuation)
        self.presets = textstyles.looks(session.project)
        self.look = QComboBox()
        self.look.addItems(self.presets)
        look.row("Look", self.look)
        self.intro = QComboBox()
        self.intro.addItem("None")
        self.intro.addItems(fx.INTROS)
        self.intro.setCurrentText("None")  # the look already animates the letters
        look.row("Extra intro", self.intro)
        self.beat = QComboBox()
        self.beat.addItem("None")
        self.beat.addItems(fx.BEAT_EFFECTS)
        look.row("On the beat", self.beat)
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(5, 100)
        self.strength.setValue(50)
        self.strength.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        look.row("Strength", self.strength)
        self.rebuild = button("Rebuild with these settings", self._rebuild,
                              "Uses the words that were already recognized: no waiting. Replaces the captions made before.")
        self.remove = button("Remove captions", self._remove)
        look.body.addWidget(self.rebuild)
        look.body.addWidget(self.remove)
        column.addWidget(look)

        column.addWidget(muted(
            "Captions become normal text clips: click one to fix a word, or use the Text tab to restyle them all together. "
            "Phonk look: one word at a time, with “Kick” on the beat. "
            "The speech model is downloaded once (75 MB for tiny, about 150 MB for base) and runs on this computer.", wrap=True))
        column.addStretch(1)
        outer.addWidget(scroll_area(body), 1)

        session.changed.connect(self._rebuild_sources)
        session.selection_changed.connect(self._select_from_clip)
        self._rebuild_sources()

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
        captions = cap.group_words(self._words[clip_id], self.words.value(), self.punctuation.isChecked())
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

    def _remove(self) -> None:
        clip = self._clip()
        if clip is not None and cap.remove_group(self.session.project, f"captions:{clip.id}"):
            self.session.select(None)
            self.session.commit()
