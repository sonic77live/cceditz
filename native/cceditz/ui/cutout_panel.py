"""The Cutout section of the Clip tab: remove the background of a picture (a still frame or a photo)."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QProgressBar, QWidget

from .. import cutout
from ..model import Clip
from ..session import Session
from . import theme
from .controls import Segmented
from .job import Job
from .widgets import ColorButton, NumberField, Section, button, muted


class CutoutSection(Section):
    def __init__(self, session: Session) -> None:
        super().__init__("Cutout")
        self.session = session
        self._job: Job | None = None
        self._loading = False
        self._loaded_for: tuple | None = None

        self.method = Segmented()
        self.method.addItem("AI", "ai")
        self.method.addItem("Color key", "key")
        self.method.activated.connect(lambda _=0: self._changed(rerun=True))
        self.row("Method", self.method)

        self.model = QComboBox()
        self.model.activated.connect(lambda _=0: self._changed(rerun=True))
        self.model_row = self.row("Model", self.model)
        self.model_note = muted("", wrap=True)
        self.model_note.setStyleSheet("font-size: 11.5px;")
        self.body.addWidget(self.model_note)

        self.key_color = ColorButton("", "Key color", allow_empty=True)
        self.key_color.colorChanged.connect(lambda _c: self._changed(rerun=True))
        self.key_row = self.row("Key color", self.key_color, False)
        self.key_hint = muted("Empty = the color around the edge of the picture.", wrap=True)
        self.key_hint.setStyleSheet("font-size: 11.5px;")
        self.body.addWidget(self.key_hint)
        self.tolerance = NumberField(0.0, 1.0, 0.28, 2, "", 0.01)
        self.tolerance.valueChanged.connect(lambda _v: self._changed(rerun=True))
        self.tolerance_row = self.row("Tolerance", self.tolerance)

        self.cutoff = NumberField(0.05, 0.95, 0.5, 2, "", 0.01)
        self.cutoff_row = self.row("Cut-off", self.cutoff)
        self.softness = NumberField(0.01, 0.5, 0.15, 2, "", 0.01)
        self.row("Softness", self.softness)
        self.shift = NumberField(-30, 30, 0, 0, " px")
        self.row("Edge", self.shift)
        self.feather = NumberField(0, 20, 1.0, 1, " px", 0.5)
        self.row("Feather", self.feather)
        for field in (self.cutoff, self.softness, self.shift, self.feather):
            field.valueChanged.connect(lambda _v: self._changed(rerun=False))

        self.go = button("Remove background", self.run, primary=True)
        self.restore_button = button("Restore original", self.restore)
        for b in (self.go, self.restore_button):
            b.setFixedHeight(32)
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.go, 1)
        row.addWidget(self.restore_button, 1)
        self.body.addWidget(line)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(f"QProgressBar {{ background: {theme.LINE_STRONG}; border: none; border-radius: 3px; }} "
                               f"QProgressBar::chunk {{ background: {theme.ACCENT}; border-radius: 3px; }}")
        self.bar.hide()
        self.body.addWidget(self.bar)
        self.status = muted("", wrap=True)
        self.status.setStyleSheet("font-size: 11.5px;")
        self.body.addWidget(self.status)
        self.body.addWidget(muted("Tip: freeze a frame (Still in the timeline bar), remove its background, and put the "
                                  "cut-out over the moving video for a clean pop-in transition.", wrap=True))

        # moving a slider after a cut-out exists updates it (a moment after the last change)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._update_cutouts)
        self._fill_models()
        self._show_method()

    # --- what is selected ------------------------------------------------------------------------------------------

    def targets(self) -> list[Clip]:
        """The selected clips that show a picture (an image file)."""
        project = self.session.project
        found = []
        for clip in self.session.selected_clips:
            asset = project.asset(clip.asset_id) if clip.type == "media" else None
            if asset is not None and asset.kind == "image":
                found.append(clip)
        return found

    def applies(self) -> bool:
        clips = self.session.selected_clips
        return bool(clips) and len(self.targets()) == len(clips)

    def settings(self) -> dict:
        return {"method": self.method.currentData(), "model": self.model.currentData() or cutout.DEFAULTS["model"],
                "cutoff": self.cutoff.value(), "softness": self.softness.value(), "shift": int(self.shift.value()),
                "feather": self.feather.value(), "key": self.key_color.color(), "tolerance": self.tolerance.value()}

    def refresh(self) -> None:
        """Called when the selection or the project changed."""
        main = self.session.selected_clip
        asset = self.session.project.asset(main.asset_id) if main is not None and main.type == "media" else None
        busy = self._job is not None and self._job.isRunning()
        cut = [c for c in self.targets() if self.session.project.asset(c.asset_id).origin]
        self.go.setText("Update cutout" if cut else "Remove background")
        self.go.setEnabled(not busy)
        self.restore_button.setEnabled(bool(cut) and not busy)
        self._fill_models()
        key = (main.id if main else None, asset.id if asset else None)
        if asset is not None and asset.origin and key != self._loaded_for:
            self._load(asset.matte)
        self._loaded_for = key

    def _load(self, settings: dict) -> None:
        s = {**cutout.DEFAULTS, **settings}
        self._loading = True
        try:
            self.method.setCurrentIndex(max(0, self.method.findData(s["method"])))
            self.model.setCurrentIndex(max(0, self.model.findData(s["model"])))
            self.cutoff.setValue(s["cutoff"])
            self.softness.setValue(s["softness"])
            self.shift.setValue(s["shift"])
            self.feather.setValue(s["feather"])
            self.key_color.setColor(s["key"])
            self.tolerance.setValue(s["tolerance"])
        finally:
            self._loading = False
        self._show_method()

    def _fill_models(self) -> None:
        current = self.model.currentData() or cutout.DEFAULTS["model"]
        entries = [(f"{label}  ·  {megabytes} MB" + ("  ✓" if cutout.model_ready(label) else ""), label)
                   for label, (_, megabytes, _note) in cutout.MODELS.items()]
        if entries != [(self.model.itemText(i), self.model.itemData(i)) for i in range(self.model.count())]:
            self.model.blockSignals(True)
            self.model.clear()
            for text, label in entries:
                self.model.addItem(text, label)
            self.model.setCurrentIndex(max(0, self.model.findData(current)))
            self.model.blockSignals(False)
        label = self.model.currentData()
        note = cutout.MODELS[label][2]
        self.model_note.setText(f"{note.capitalize()}." + ("" if cutout.model_ready(label) else " Downloaded once, when you first use it."))

    def _show_method(self) -> None:
        ai = self.method.currentData() == "ai"
        for w in (self.model_row, self.model_note, self.cutoff_row):
            w.setVisible(ai)
        for w in (self.key_row, self.key_hint, self.tolerance_row):
            w.setVisible(not ai)

    def _changed(self, rerun: bool) -> None:
        if self._loading:
            return
        self._show_method()
        self._fill_models()
        if any(self.session.project.asset(c.asset_id).origin for c in self.targets()):
            self._timer.start()

    # --- doing it ----------------------------------------------------------------------------------------------------

    def run(self) -> None:
        if self._job is not None and self._job.isRunning():
            return
        clips = self.targets()
        if not clips:
            return
        project, settings = self.session.project, self.settings()
        pairs = [(c.id, project.asset(c.asset_id)) for c in clips]
        self.go.setEnabled(False)
        self.bar.setValue(0)
        self.bar.show()
        self.status.setText("Starting…")

        def work(report):
            done = []
            for i, (clip_id, asset) in enumerate(pairs):
                def sub(update, i=i):
                    fraction, text = update
                    report((None if fraction is None else (i + fraction) / len(pairs), text))
                done.append((clip_id, cutout.remove_background(project, asset, settings, sub)))
            return done

        job = self._job = Job(work)
        job.progress.connect(self._progress)
        job.done.connect(self._done)
        job.failed.connect(self._failed)
        job.finished.connect(self._finished)
        job.start()

    def _progress(self, update) -> None:
        fraction, text = update
        self.status.setText(str(text))
        if fraction is not None:
            self.bar.setValue(int(fraction * 1000))

    def _done(self, results) -> None:
        project = self.session.project
        for clip_id, new in results:
            clip = project.find_clip(clip_id)
            if clip is None:
                continue
            clip.asset_id = new.id
            project.assets.append(new)
        self._drop_unused_cutouts()
        self.status.setText("Done. The original stays in your media; “Restore original” puts it back.")
        self._loaded_for = None
        self.session.commit("cutout")

    def _failed(self, message: str) -> None:
        self.status.setText("")
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(self, "Cutout", message)

    def _finished(self) -> None:
        self.bar.hide()
        self.refresh()
        if self._timer.isActive():  # a slider was moved while it worked
            self._timer.stop()
            self._update_cutouts()

    def _update_cutouts(self) -> None:
        if self._job is not None and self._job.isRunning():
            self._timer.start()
            return
        if any(self.session.project.asset(c.asset_id).origin for c in self.targets()):
            self.run()

    def restore(self) -> None:
        project = self.session.project
        changed = False
        for clip in self.targets():
            asset = project.asset(clip.asset_id)
            if asset is not None and asset.origin and project.asset(asset.origin) is not None:
                clip.asset_id = asset.origin
                changed = True
        if changed:
            self._drop_unused_cutouts()
            self._loaded_for = None
            self.status.setText("Original restored.")
            self.session.commit()

    def _drop_unused_cutouts(self) -> None:
        """A cut-out that no clip shows any more is taken out of the media (its file stays, so undo still works)."""
        project = self.session.project
        used = {c.asset_id for c in project.clips()}
        project.assets = [a for a in project.assets if not (a.origin and a.id not in used)]
