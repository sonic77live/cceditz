"""The YouTube tab: search for videos and download them straight into the project."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from .. import youtube
from . import theme
from .job import Job

THUMB = QSize(128, 72)


class YouTubePanel(QWidget):
    _thumbnail = Signal(int, object)  # row, bytes

    def __init__(self, import_files: Callable[[list[str]], None]) -> None:
        super().__init__()
        self._import = import_files
        self._results: list[youtube.Result] = []
        self._search_job: Job | None = None
        self._download_job: Job | None = None
        self._thumb_jobs: list[Job] = []
        self._generation = 0  # a newer search makes the thumbnails of an older one obsolete

        heading = QLabel("YOUTUBE")
        heading.setObjectName("heading")
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search videos, or paste a link…")
        self.query.returnPressed.connect(self.search)
        self.search_button = QPushButton("Search")
        self.search_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search_button.clicked.connect(self.search)
        top = QHBoxLayout()
        top.addWidget(self.query, 1)
        top.addWidget(self.search_button)

        self.list = QListWidget()
        self.list.setIconSize(THUMB)
        self.list.setSpacing(2)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _item: self.download(False))
        self.list.itemSelectionChanged.connect(self._update)

        self.video_button = QPushButton("Download video")
        self.video_button.setObjectName("primary")
        self.video_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.video_button.clicked.connect(lambda: self.download(False))
        self.audio_button = QPushButton("Download audio only")
        self.audio_button.setToolTip("Just the sound: good for music")
        self.audio_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.audio_button.clicked.connect(lambda: self.download(True))
        buttons = QHBoxLayout()
        buttons.addWidget(self.video_button, 1)
        buttons.addWidget(self.audio_button)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.status = QLabel("Double-click a result to download it and add it to your media.")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        note = QLabel("Downloads (up to 1080p) are saved in %APPDATA%\\CCEditz\\downloads. Only download videos you "
                      "have the right to use.")
        note.setObjectName("muted")
        note.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(heading)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)
        layout.addWidget(self.bar)
        layout.addWidget(self.status)
        layout.addWidget(note)

        self._thumbnail.connect(self._thumbnail_ready)
        self._update()

    # --- searching -----------------------------------------------------------------------------------------------

    def search(self) -> None:
        text = self.query.text().strip()
        if not text or (self._search_job and self._search_job.isRunning()):
            return
        self.search_button.setEnabled(False)
        self.status.setText("Searching…")
        job = self._search_job = Job(lambda _report: youtube.search(text))
        job.done.connect(self._found)
        job.failed.connect(self._search_failed)
        job.finished.connect(lambda: self.search_button.setEnabled(True))
        job.start()

    def _found(self, results: list[youtube.Result]) -> None:
        self._generation += 1
        generation = self._generation
        self._results = results
        self.list.clear()
        for result in results:
            subtitle = " · ".join(part for part in (result.channel, result.length_text) if part)
            item = QListWidgetItem(f"{result.title}\n{subtitle}")
            item.setSizeHint(QSize(100, THUMB.height() + 10))
            self.list.addItem(item)
        self.status.setText(f"{len(results)} results. Double-click one to download it." if results else "Nothing found.")
        for row, result in enumerate(results):  # thumbnails load in the background, one after the other
            job = Job(lambda _report, r=result, i=row: (generation, i, youtube.fetch_thumbnail(r)))
            job.done.connect(lambda out: self._thumbnail.emit(out[1], out[2]) if out[0] == self._generation else None)
            job.finished.connect(lambda j=job: self._thumb_jobs.remove(j) if j in self._thumb_jobs else None)
            self._thumb_jobs.append(job)
            job.start()
        self._update()

    def _thumbnail_ready(self, row: int, data) -> None:
        if data is None or row >= self.list.count():
            return
        image = QImage.fromData(data)
        if not image.isNull():
            self.list.item(row).setIcon(QIcon(QPixmap.fromImage(image).scaled(
                THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))

    def _search_failed(self, message: str) -> None:
        self.status.setText("The search failed.")
        QMessageBox.warning(self, "YouTube", f"The search failed:\n\n{message}")

    # --- downloading ----------------------------------------------------------------------------------------------------

    def _selected(self) -> youtube.Result | None:
        row = self.list.currentRow()
        return self._results[row] if 0 <= row < len(self._results) else None

    def _update(self) -> None:
        busy = self._download_job is not None and self._download_job.isRunning()
        for b in (self.video_button, self.audio_button):
            b.setEnabled(self._selected() is not None and not busy)

    def download(self, audio_only: bool) -> None:
        result = self._selected()
        if result is None or (self._download_job and self._download_job.isRunning()):
            return
        self.bar.setValue(0)
        self.bar.show()
        self.status.setText(f"Downloading “{result.title}”…")
        job = self._download_job = Job(lambda report: youtube.download(result, audio_only, report))
        job.progress.connect(lambda f: self.bar.setValue(int(float(f) * 1000)))
        job.done.connect(self._downloaded)
        job.failed.connect(self._download_failed)
        job.finished.connect(self._download_finished)
        self._update()
        job.start()

    def _download_finished(self) -> None:
        self.bar.hide()
        self._update()

    def _downloaded(self, path: str) -> None:
        self.status.setText("Done: added to your media. Drag it onto the timeline.")
        self._import([path])

    def _download_failed(self, message: str) -> None:
        self.status.setText("The download failed.")
        QMessageBox.warning(self, "YouTube", f"The download failed:\n\n{message}")
