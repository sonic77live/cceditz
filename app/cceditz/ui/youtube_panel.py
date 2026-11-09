"""The YouTube tab: search for videos and download them straight into the project."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QProgressBar, QPushButton, QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import youtube
from . import theme
from .job import Job

THUMB = QSize(112, 63)
LENGTH_ROLE = Qt.ItemDataRole.UserRole + 1


class _ResultDelegate(QStyledItemDelegate):
    """One search result: a rounded thumbnail with its length, a two-line title and the channel."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), THUMB.height() + 16)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(option.rect).adjusted(0.5, 1, -0.5, -1)
        from PySide6.QtWidgets import QStyle
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        p.setBrush(QColor(124, 108, 255, 46) if selected else Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(theme.ACCENT), 1) if selected else Qt.PenStyle.NoPen)
        p.drawRoundedRect(box, 10, 10)
        thumb = QRectF(box.left() + 8, box.top() + 8, THUMB.width(), THUMB.height())
        clip = QPainterPath()
        clip.addRoundedRect(thumb, 7, 7)
        p.setClipPath(clip)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        pixmap = icon.pixmap(THUMB) if isinstance(icon, QIcon) else None
        if pixmap is not None and not pixmap.isNull():
            p.drawPixmap(thumb.toRect(), pixmap.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                                       Qt.TransformationMode.SmoothTransformation))
        else:
            g = QLinearGradient(thumb.topLeft(), thumb.bottomRight())
            g.setColorAt(0, QColor("#3a2d78"))
            g.setColorAt(1, QColor("#10102a"))
            p.fillRect(thumb, g)
        p.setClipping(False)
        length = index.data(LENGTH_ROLE) or ""
        if length:
            p.setFont(QFont(theme.MONO_FONT, 7))
            w = QFontMetrics(p.font()).horizontalAdvance(length) + 10
            tag = QRectF(thumb.right() - w - 5, thumb.bottom() - 19, w, 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 190))
            p.drawRoundedRect(tag, 4, 4)
            p.setPen(QColor("white"))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, length)
        title, _, channel = str(index.data(Qt.ItemDataRole.DisplayRole)).partition("\n")
        left = thumb.right() + 12
        text = QRectF(left, thumb.top(), box.right() - left - 8, THUMB.height())
        bold = QFont("Inter", 9)
        bold.setWeight(QFont.Weight.DemiBold)
        p.setFont(bold)
        p.setPen(QColor(theme.FG))
        metrics = QFontMetrics(bold)
        lines, current = [], ""
        for word in title.split():
            trial = f"{current} {word}".strip()
            if metrics.horizontalAdvance(trial) > text.width() and current:
                lines.append(current)
                current = word
            else:
                current = trial
        lines.append(current)
        if len(lines) > 2:
            lines = [lines[0], metrics.elidedText(" ".join(lines[1:]), Qt.TextElideMode.ElideRight, int(text.width()))]
        y = text.top() + 2
        for line in lines:
            p.drawText(QRectF(text.left(), y, text.width(), metrics.height()), Qt.AlignmentFlag.AlignLeft, line)
            y += metrics.height() + 2
        p.setFont(QFont("Inter", 8))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(text.left(), y + 2, text.width(), 16), Qt.AlignmentFlag.AlignLeft, channel)
        p.restore()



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
        self.query.setFixedHeight(36)
        self.query.returnPressed.connect(self.search)
        self.search_button = QPushButton("Search")
        self.search_button.setObjectName("primary")
        self.search_button.setFixedHeight(36)
        self.search_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search_button.clicked.connect(self.search)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.query, 1)
        top.addWidget(self.search_button)
        hint = QLabel("Type a search or paste a link, then press Enter.")
        hint.setObjectName("muted")
        hint.setStyleSheet("font-size: 12px;")

        self.list = QListWidget()
        self.list.setItemDelegate(_ResultDelegate(self.list))
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; padding: 0; } "
                                "QListWidget::item { background: transparent; border: none; }")
        self.list.setSpacing(2)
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
        for b in (self.video_button, self.audio_button):
            b.setFixedHeight(34)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.video_button, 1)
        buttons.addWidget(self.audio_button, 1)

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(f"QProgressBar {{ background: {theme.LINE_STRONG}; border: none; border-radius: 3px; }} "
                               f"QProgressBar::chunk {{ background: {theme.ACCENT}; border-radius: 3px; }}")
        self.bar.hide()
        self.status = QLabel("Double-click a result to download it and add it to your media.")
        self.status.setObjectName("muted")
        self.status.setStyleSheet("font-size: 12px;")
        self.status.setWordWrap(True)
        self.percent = QLabel("")
        self.percent.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 12px;")
        progress = QHBoxLayout()
        progress.addWidget(self.status, 1)
        progress.addWidget(self.percent)
        note = QLabel("Double-click a result to download it and add it to your media. Downloads (up to 1080p) are saved on "
                      "this computer. Only download videos you have the right to use.")
        note.setObjectName("muted")
        note.setStyleSheet(f"font-size: 11.5px; border-top: 1px solid {theme.LINE}; padding-top: 12px;")
        note.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(heading)
        layout.addLayout(top)
        layout.addWidget(hint)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)
        layout.addLayout(progress)
        layout.addWidget(self.bar)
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
            item = QListWidgetItem(f"{result.title}\n{result.channel or ''}")
            item.setData(LENGTH_ROLE, result.length_text or "")
            item.setSizeHint(QSize(100, THUMB.height() + 16))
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
        job.progress.connect(self._progress)
        job.done.connect(self._downloaded)
        job.failed.connect(self._download_failed)
        job.finished.connect(self._download_finished)
        self._update()
        job.start()

    def _progress(self, fraction) -> None:
        self.bar.setValue(int(float(fraction) * 1000))
        self.percent.setText(f"{round(float(fraction) * 100)} %")

    def _download_finished(self) -> None:
        self.percent.setText("")
        self.bar.hide()
        self._update()

    def _downloaded(self, path: str) -> None:
        self.status.setText("Done: added to your media. Drag it onto the timeline.")
        self._import([path])

    def _download_failed(self, message: str) -> None:
        self.status.setText("The download failed.")
        QMessageBox.warning(self, "YouTube", f"The download failed:\n\n{message}")
