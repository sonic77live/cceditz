"""The media browser: import files, see them as thumbnails, scrub through videos by hovering,
and drag them onto the timeline."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .. import ffmpeg
from ..model import Asset
from ..player import to_image
from ..session import Session
from . import theme
from .timeline import ASSET_MIME

THUMB = QSize(160, 90)
MEDIA_FILTER = "Media files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mp3 *.wav *.m4a *.aac *.flac *.ogg *.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff);;All files (*.*)"


class _MediaList(QListWidget):
    files_dropped = Signal(list)
    hovered = Signal(object, float)  # item, 0..1 across the thumbnail
    left = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setIconSize(THUMB)
        self.setGridSize(QSize(176, 138))
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setWordWrap(False)
        self.setSpacing(2)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def mimeTypes(self) -> list[str]:
        return [ASSET_MIME]

    def mimeData(self, items) -> QMimeData:
        data = QMimeData()
        if items:
            data.setData(ASSET_MIME, str(items[0].data(Qt.ItemDataRole.UserRole)).encode())
        return data

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        item = self.itemAt(e.position().toPoint())
        if item is None:
            self.left.emit()
            return
        rect = self.visualItemRect(item)
        icon_left = rect.center().x() - THUMB.width() / 2
        self.hovered.emit(item, min(1.0, max(0.0, (e.position().x() - icon_left) / THUMB.width())))

    def leaveEvent(self, e) -> None:
        self.left.emit()
        super().leaveEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            self.files_dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()


class MediaBrowser(QWidget):
    _thumbnail = Signal(str, object)         # asset id, QImage
    _scrubbed = Signal(str, float, object)   # asset id, fraction, QImage

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._thumbs: dict[str, QPixmap] = {}
        self._wanted_scrub: dict[str, float] = {}
        self._pool = ThreadPoolExecutor(max_workers=2)

        heading = QLabel("LIBRARY")
        heading.setObjectName("heading")
        add = QPushButton("Import…")
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.clicked.connect(self.import_dialog)
        top = QHBoxLayout()
        top.addWidget(heading, 1)
        top.addWidget(add)

        self.list = _MediaList()
        self.list.files_dropped.connect(self.import_files)
        self.list.hovered.connect(self._hover)
        self.list.left.connect(self._unhover)
        hint = QLabel("Drop files here, then drag them onto the timeline.\nHover over a video to scrub through it.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(top)
        layout.addWidget(self.list, 1)
        layout.addWidget(hint)

        self._thumbnail.connect(self._thumbnail_ready)
        self._scrubbed.connect(self._scrub_ready)
        session.changed.connect(self.refresh)
        self.refresh()

    def selected_assets(self) -> list[Asset]:
        """The assets that are selected in the list (Ctrl- or Shift-click for several)."""
        found = (self.session.project.asset(item.data(Qt.ItemDataRole.UserRole)) for item in self.list.selectedItems())
        return [a for a in found if a is not None]

    # --- importing -------------------------------------------------------------------------------------------

    def import_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Import media", str(Path.home() / "Videos"), MEDIA_FILTER)
        self.import_files(files)

    def import_files(self, paths: list[str]) -> None:
        problems = []
        added = False
        for path in paths:
            try:
                self.session.project.assets.append(ffmpeg.probe(path))
                added = True
            except (ValueError, ffmpeg.FFmpegMissing, OSError) as error:
                problems.append(str(error))
        if added:
            self.session.commit()
        if problems:
            QMessageBox.warning(self, "Import", "\n".join(problems))

    # --- showing the assets ------------------------------------------------------------------------------------

    def refresh(self) -> None:
        assets = self.session.project.assets
        if [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())] == [a.id for a in assets]:
            return
        self.list.clear()
        for asset in assets:
            item = QListWidgetItem(asset.name)
            item.setData(Qt.ItemDataRole.UserRole, asset.id)
            item.setToolTip(asset.path if Path(asset.path).exists() else f"{asset.path}\n(file not found)")
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            if not Path(asset.path).exists():
                item.setForeground(QColor(theme.DANGER))
            item.setIcon(self._thumbs.get(asset.id) or self._placeholder(asset))
            self.list.addItem(item)
            if asset.id not in self._thumbs:
                self._pool.submit(self._make_thumbnail, asset)

    @staticmethod
    def _placeholder(asset: Asset) -> QPixmap:
        pixmap = QPixmap(THUMB)
        pixmap.fill(QColor("black"))
        p = QPainter(pixmap)
        p.setPen(QColor(theme.MUTED))
        p.setFont(QFont("Segoe UI", 28))
        p.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "♪" if asset.kind == "audio" else "…")
        p.end()
        return pixmap

    def _make_thumbnail(self, asset: Asset) -> None:
        """Runs in a worker thread: gets one picture of the file."""
        image = None
        if asset.kind == "image":
            loaded = QImage(asset.path)
            image = loaded if not loaded.isNull() else None
        elif asset.kind == "video":
            width, height = ffmpeg.fit_size(asset.width or 16, asset.height or 9, THUMB.width(), THUMB.height())
            data = ffmpeg.grab_frame(asset.path, min((asset.duration or 0) * 0.1, 1.0), width, height)
            image = to_image(data, width, height) if data else None
        if image is not None:
            self._thumbnail.emit(asset.id, image)

    def _thumbnail_ready(self, asset_id: str, image: QImage) -> None:
        self._thumbs[asset_id] = self._framed(image)
        self._set_icon(asset_id, self._thumbs[asset_id])

    @staticmethod
    def _framed(image: QImage, fraction: float | None = None) -> QPixmap:
        """The picture centered on a black thumbnail, with a white line at `fraction` when scrubbing."""
        pixmap = QPixmap(THUMB)
        pixmap.fill(QColor("black"))
        p = QPainter(pixmap)
        scaled = image.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage((THUMB.width() - scaled.width()) // 2, (THUMB.height() - scaled.height()) // 2, scaled)
        if fraction is not None:
            p.setPen(QPen(QColor("white"), 2))
            x = round(fraction * (THUMB.width() - 1))
            p.drawLine(x, 0, x, THUMB.height())
        p.end()
        return pixmap

    def _set_icon(self, asset_id: str, pixmap: QPixmap) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == asset_id:
                item.setIcon(pixmap)

    # --- hovering: scrub through a video ------------------------------------------------------------------------------

    def _hover(self, item: QListWidgetItem, fraction: float) -> None:
        asset = self.session.project.asset(item.data(Qt.ItemDataRole.UserRole))
        if asset is None or asset.kind != "video" or not asset.duration:
            return
        self._wanted_scrub[asset.id] = fraction
        self._pool.submit(self._grab_scrub, asset, fraction)

    def _grab_scrub(self, asset: Asset, fraction: float) -> None:
        if self._wanted_scrub.get(asset.id) != fraction:  # the mouse has moved on: skip this one
            return
        width, height = ffmpeg.fit_size(asset.width or 16, asset.height or 9, THUMB.width(), THUMB.height())
        data = ffmpeg.grab_frame(asset.path, fraction * asset.duration, width, height)
        if data:
            self._scrubbed.emit(asset.id, fraction, to_image(data, width, height))

    def _scrub_ready(self, asset_id: str, fraction: float, image: QImage) -> None:
        if self._wanted_scrub.get(asset_id) == fraction:
            self._set_icon(asset_id, self._framed(image, fraction))

    def _unhover(self) -> None:
        for asset_id in list(self._wanted_scrub):
            self._wanted_scrub.pop(asset_id)
            if asset_id in self._thumbs:
                self._set_icon(asset_id, self._thumbs[asset_id])
