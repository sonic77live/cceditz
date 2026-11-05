"""The composition settings and export dialogs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ..export import QUALITY, Exporter
from ..frames import align_project
from ..session import Session
from . import theme

PRESETS = [("HD 1080p (16:9)", 1920, 1080), ("HD 720p (16:9)", 1280, 720), ("4K UHD (16:9)", 3840, 2160),
           ("Vertical (9:16)", 1080, 1920), ("Square (1:1)", 1080, 1080)]
FPS_CHOICES = [24, 25, 30, 50, 60]


class CompositionDialog(QDialog):
    """Size, frame rate and background of the composition. Changes apply immediately."""

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.setWindowTitle("Composition settings")
        self.setMinimumWidth(380)
        project = session.project

        self.preset = QComboBox()
        for label, *_ in PRESETS:
            self.preset.addItem(label)
        self.preset.addItem("Custom")
        self.width_spin = self._spin(project.width)
        self.height_spin = self._spin(project.height)
        self.fps = QComboBox()
        for value in sorted({*FPS_CHOICES, project.fps}):
            self.fps.addItem(f"{value} fps", value)
        self.fps.setCurrentIndex(self.fps.findData(project.fps))
        self.background = QPushButton()
        self.background.setFixedSize(70, 28)
        self.background.clicked.connect(self._pick_background)

        form = QFormLayout()
        form.addRow("Preset", self.preset)
        form.addRow("Width (px)", self.width_spin)
        form.addRow("Height (px)", self.height_spin)
        form.addRow("Frame rate", self.fps)
        form.addRow("Background", self.background)

        note = QLabel("Changing the frame rate moves clips to the nearest frame of the new rate. Clip positions are "
                      "measured in pixels, so they stay put when the size changes.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        done = QPushButton("Done")
        done.setObjectName("primary")
        done.clicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(done)
        layout.addLayout(row)

        self._sync()
        self.preset.activated.connect(self._preset_chosen)
        self.width_spin.editingFinished.connect(self._size_typed)
        self.height_spin.editingFinished.connect(self._size_typed)
        self.fps.activated.connect(self._fps_chosen)

    @staticmethod
    def _spin(value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(16, 8192)
        spin.setValue(value)
        return spin

    def _sync(self) -> None:
        project = self.session.project
        index = next((i for i, (_, w, h) in enumerate(PRESETS) if (w, h) == (project.width, project.height)), len(PRESETS))
        self.preset.setCurrentIndex(index)
        self.background.setStyleSheet(f"background: {project.background}; border: 1px solid {theme.LINE};")

    def _preset_chosen(self, index: int) -> None:
        if index < len(PRESETS):
            _, w, h = PRESETS[index]
            self.width_spin.setValue(w)
            self.height_spin.setValue(h)
            self._size_typed()

    def _size_typed(self) -> None:
        project = self.session.project
        project.width, project.height = self.width_spin.value(), self.height_spin.value()
        self._sync()
        self.session.commit()

    def _fps_chosen(self) -> None:
        project = self.session.project
        project.fps = int(self.fps.currentData())
        align_project(project)  # clips snap to the new frame grid
        self.session.player.seek(round(self.session.player.time * project.fps) / project.fps)
        self.session.commit()

    def _pick_background(self) -> None:
        color = QColorDialog.getColor(QColor(self.session.project.background), self, "Background color")
        if color.isValid():
            self.session.project.background = color.name()
            self._sync()
            self.session.commit("background")


class ExportDialog(QDialog):
    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.exporter: Exporter | None = None
        self.setWindowTitle("Export video")
        self.setMinimumWidth(420)
        project = session.project

        self.resolution = QComboBox()
        for height in sorted({360, 480, 720, 1080, 1440, 2160, project.height}):
            width = round(height * project.width / project.height / 2) * 2
            self.resolution.addItem(f"{height}p  ({width} × {height})", height)
        self.resolution.setCurrentIndex(self.resolution.findData(project.height))
        self.quality = QComboBox()
        self.quality.addItems(QUALITY)
        self.quality.setCurrentText("Balanced")

        form = QFormLayout()
        form.addRow("Resolution", self.resolution)
        form.addRow("Quality", self.quality)

        self.status = QLabel("Rendered with ffmpeg (H.264 + AAC) as an MP4 file.")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()

        self.start_button = QPushButton("Export…")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self._start)
        self.cancel_button = QPushButton("Cancel export")
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.hide()
        self.show_button = QPushButton("Show in folder")
        self.show_button.clicked.connect(self._show)
        self.show_button.hide()
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for b in (self.show_button, self.cancel_button, self.close_button, self.start_button):
            buttons.addWidget(b)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addLayout(buttons)
        self._path = ""

    def _start(self) -> None:
        project = self.session.project
        if project.duration() <= 0:
            QMessageBox.information(self, "Export", "The timeline is empty.")
            return
        default = Path.home() / "Videos" / f"{project.name}.mp4"
        path, _ = QFileDialog.getSaveFileName(self, "Save video", str(default), "MP4 video (*.mp4)")
        if not path:
            return
        self._path = path
        self.exporter = Exporter(project, path, int(self.resolution.currentData()), self.quality.currentText())
        self.exporter.progress.connect(lambda f: self.bar.setValue(int(f * 1000)))
        self.exporter.finished_ok.connect(self._finished)
        self.exporter.failed.connect(self._failed)
        self.exporter.cancelled.connect(lambda: self._idle("Export cancelled."))
        self._busy(True)
        self.status.setText("Rendering…")
        self.exporter.start()

    def _busy(self, busy: bool) -> None:
        self.bar.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.start_button.setVisible(not busy)
        self.close_button.setEnabled(not busy)
        self.resolution.setEnabled(not busy)
        self.quality.setEnabled(not busy)
        self.show_button.hide()

    def _idle(self, text: str) -> None:
        self._busy(False)
        self.status.setText(text)

    def _cancel(self) -> None:
        if self.exporter:
            self.exporter.cancel()
            self.status.setText("Cancelling…")

    def _finished(self, path: str) -> None:
        self._idle(f"Saved to {path}")
        self.show_button.show()

    def _failed(self, message: str) -> None:
        self._idle("The export failed.")
        QMessageBox.critical(self, "Export", message)

    def _show(self) -> None:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self._path)])

    def reject(self) -> None:
        if self.exporter and self.exporter.isRunning():
            return  # cancel first
        super().reject()
