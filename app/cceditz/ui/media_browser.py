"""The media browser: import files, see them as thumbnails, scrub through videos by hovering,
and drag them onto the timeline."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QMimeData, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout)

from .. import ffmpeg
from ..model import Asset
from ..player import to_image
from ..session import Session
from . import theme
from .timeline import ASSET_MIME

THUMB = QSize(108, 62)
NAME_H = 20      # the file name under a thumbnail
CELL = QSize(116, 62 + NAME_H + 8)
MEDIA_FILTER = "Media files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.mp3 *.wav *.m4a *.aac *.flac *.ogg *.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff);;All files (*.*)"

LIST_STYLE = f"""
QListWidget {{ background: transparent; border: none; padding: 0; }}
QListWidget::item {{ border: 2px solid transparent; border-radius: 10px; padding: 2px; }}
QListWidget::item:selected {{ background: transparent; border: 2px solid {theme.ACCENT_HOVER}; color: {theme.FG}; }}
QListWidget::item:hover:!selected {{ background: transparent; }}
"""


class _ThumbDelegate(QStyledItemDelegate):
    """A thumbnail with the file name under it, left aligned; the selection is an accent ring around the picture."""

    def sizeHint(self, _option, _index) -> QSize:
        return QSize(THUMB.width(), THUMB.height() + NAME_H)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        thumb = QRectF(r.left(), r.top(), THUMB.width(), THUMB.height())
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None:
            p.drawPixmap(thumb.toRect(), icon.pixmap(THUMB))
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected or hovered:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.ACCENT_HOVER if selected else theme.LINE_STRONG), 2 if selected else 1))
            p.drawRoundedRect(thumb.adjusted(1, 1, -1, -1) if selected else thumb.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        font = QFont(option.font)
        font.setPixelSize(11)
        p.setFont(font)
        fg = index.data(Qt.ItemDataRole.ForegroundRole)
        p.setPen(fg.color() if fg is not None else QColor(theme.FG if selected else theme.SOFT))
        text = p.fontMetrics().elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, THUMB.width())
        p.drawText(QRectF(r.left(), thumb.bottom() + 4, THUMB.width(), NAME_H - 4),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()


class _MediaList(QListWidget):
    files_dropped = Signal(list)
    hovered = Signal(object, float)  # item, 0..1 across the thumbnail
    left = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setIconSize(THUMB)
        self.setGridSize(CELL)
        self.setItemDelegate(_ThumbDelegate(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setWordWrap(False)
        self.setSpacing(0)
        self.setStyleSheet(LIST_STYLE)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.viewport().setAcceptDrops(True)  # setMovement(Static) switched it off, and the two calls above leave it off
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
        icon_left = rect.left()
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


class MediaBrowser(QFrame):
    montage_requested = Signal()
    _thumbnail = Signal(str, object)         # asset id, QImage
    _scrubbed = Signal(str, float, object)   # asset id, fraction, QImage

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self._thumbs: dict[str, QPixmap] = {}
        self._wanted_scrub: dict[str, float] = {}
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._filter = "all"

        self.setObjectName("panel")
        self.setAcceptDrops(True)  # files can be dropped anywhere on the panel, the dashed box included
        self.heading = QLabel("Media")
        self.heading.setObjectName("panelTitle")
        add = QPushButton("+ Import")
        add.setStyleSheet("font-weight: 600;")
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.clicked.connect(self.import_dialog)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.heading, 1)
        top.addWidget(add)

        self.list = _MediaList()
        self.list.files_dropped.connect(self.import_files)
        self.list.hovered.connect(self._hover)
        self.list.left.connect(self._unhover)

        hint = QLabel("Drop videos, music or images here")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("font-size: 11px;")
        hint.setToolTip("Then drag them onto the timeline. Hover a video to scrub through it.")
        hint_box = QFrame()
        hint_box.setObjectName("dropHint")
        hint_layout = QVBoxLayout(hint_box)
        hint_layout.setContentsMargins(10, 10, 10, 10)
        hint_layout.addWidget(hint)

        promo = QFrame()
        promo.setObjectName("promo")
        promo_col = QVBoxLayout(promo)
        promo_col.setContentsMargins(12, 12, 12, 12)
        promo_col.setSpacing(8)
        promo_title = QLabel("Auto edit on the beat")
        promo_title.setStyleSheet("font-weight: 700; font-size: 13px;")
        promo_text = QLabel("Pick clips and a song. CCEditz cuts them to the drums in one click.")
        promo_text.setWordWrap(True)
        promo_text.setStyleSheet(f"font-size: 11px; color: {theme.MUTED};")
        build = QPushButton("Build montage")
        build.setObjectName("yellow")
        build.setCursor(Qt.CursorShape.PointingHandCursor)
        build.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        build.setToolTip("Select clips here (Ctrl + click for several), with analyzed music on the timeline")
        build.clicked.connect(self.montage_requested.emit)
        promo_col.addWidget(promo_title)
        promo_col.addWidget(promo_text)
        promo_col.addWidget(build)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(hint_box)
        layout.addWidget(self.list, 1)
        layout.addWidget(promo)

        self._thumbnail.connect(self._thumbnail_ready)
        self._scrubbed.connect(self._scrub_ready)
        session.changed.connect(self.refresh)
        self.refresh()

    def set_filter(self, kind: str, title: str = "Media") -> None:
        """Shows only one kind of file (the Stills and Sounds buttons of the rail), or all of them."""
        self.heading.setText(title)
        self._set_filter(kind)

    def _set_filter(self, kind: str) -> None:
        self._filter = kind
        for i in range(self.list.count()):
            item = self.list.item(i)
            asset = self.session.project.asset(item.data(Qt.ItemDataRole.UserRole))
            item.setHidden(kind != "all" and (asset is None or asset.kind != kind))

    def selected_assets(self) -> list[Asset]:
        """The assets that are selected in the list (Ctrl- or Shift-click for several)."""
        found = (self.session.project.asset(item.data(Qt.ItemDataRole.UserRole)) for item in self.list.selectedItems())
        return [a for a in found if a is not None]

    # --- importing -------------------------------------------------------------------------------------------

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.import_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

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
            if not Path(asset.path).exists():
                item.setForeground(QColor(theme.DANGER))
            item.setIcon(self._decorate(self._thumbs.get(asset.id) or self._placeholder(asset), asset))
            item.setHidden(self._filter != "all" and asset.kind != self._filter)
            self.list.addItem(item)
            if asset.id not in self._thumbs:
                self._pool.submit(self._make_thumbnail, asset)

    @staticmethod
    def _placeholder(asset: Asset) -> QPixmap:
        pixmap = QPixmap(THUMB * 2)
        pixmap.fill(QColor("#0b3d30") if asset.kind == "audio" else QColor(theme.BG))
        if asset.kind == "audio":  # a few bars of a waveform
            p = QPainter(pixmap)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(52, 211, 153, 150))
            bars = 22
            for i in range(bars):
                h = 12 + 44 * abs(math.sin(i * 0.9) * math.cos(i * 0.23))
                x = 20 + i * (pixmap.width() - 40) / bars
                p.drawRoundedRect(QRectF(x, pixmap.height() / 2 - h / 2, 4, h), 2, 2)
            p.end()
        return pixmap

    @staticmethod
    def _decorate(base: QPixmap, asset: Asset, fraction: float | None = None) -> QPixmap:
        """Rounded corners, the length (bottom right), a BPM badge on analyzed music, a thin progress bar while scrubbing."""
        ratio = 2
        w, h = THUMB.width(), THUMB.height()
        out = QPixmap(THUMB * ratio)
        out.setDevicePixelRatio(ratio)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(0.5, 0.5, w - 1, h - 1)
        clip = QPainterPath()
        clip.addRoundedRect(box, 8, 8)
        p.setClipPath(clip)
        p.drawPixmap(QRectF(0, 0, w, h), base, QRectF(base.rect()))
        small = QFont(theme.MONO_FONT)
        small.setPixelSize(10)
        small.setWeight(QFont.Weight.Medium)
        p.setFont(small)

        def pill(text: str, x: float, y: float, anchor_right: bool, fill: QColor, fg: QColor) -> None:
            tw = p.fontMetrics().horizontalAdvance(text) + 8
            r = QRectF(x - tw if anchor_right else x, y, tw, 15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, 4, 4)
            p.setPen(fg)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

        black = QColor(0, 0, 0, 153)
        if asset.kind == "audio" and asset.bpm:
            pill(f"{asset.bpm:g} BPM", 5, 4, False, QColor(theme.BEAT), QColor(theme.BEAT_INK))
        if asset.kind == "image":
            pill(Path(asset.path).suffix.lstrip(".").upper()[:4] or "IMG", w - 5, h - 19, True, black, QColor("white"))
        elif asset.duration:
            seconds = round(asset.duration)
            pill(f"{seconds // 60}:{seconds % 60:02d}", w - 5, h - 19, True, black, QColor("white"))
        if fraction is not None:
            p.fillRect(QRectF(0, h - 3, w, 3), QColor(255, 255, 255, 46))
            p.fillRect(QRectF(0, h - 3, w * fraction, 3), QColor(theme.ACCENT_HOVER))
        p.setClipping(False)
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 8, 8)
        p.end()
        return out

    def _make_thumbnail(self, asset: Asset) -> None:
        """Runs in a worker thread: gets one picture of the file."""
        image = None
        if asset.kind == "image":
            loaded = QImage(asset.path)
            image = loaded if not loaded.isNull() else None
        elif asset.kind == "video":
            width, height = ffmpeg.fit_size(asset.width or 16, asset.height or 9, THUMB.width() * 2, THUMB.height() * 2)
            data = ffmpeg.grab_frame(asset.path, min((asset.duration or 0) * 0.1, 1.0), width, height)
            image = to_image(data, width, height) if data else None
        if image is not None:
            self._thumbnail.emit(asset.id, image)

    def _thumbnail_ready(self, asset_id: str, image: QImage) -> None:
        self._thumbs[asset_id] = self._framed(image)
        self._set_icon(asset_id, self._thumbs[asset_id])

    @staticmethod
    def _framed(image: QImage) -> QPixmap:
        """The picture filling the thumbnail (cropped at the edges if its shape differs)."""
        size = THUMB * 2
        pixmap = QPixmap(size)
        pixmap.fill(QColor("black"))
        p = QPainter(pixmap)
        scaled = image.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        p.drawImage((size.width() - scaled.width()) // 2, (size.height() - scaled.height()) // 2, scaled)
        p.end()
        return pixmap

    def _set_icon(self, asset_id: str, pixmap: QPixmap, fraction: float | None = None) -> None:
        asset = self.session.project.asset(asset_id)
        if asset is not None:
            pixmap = self._decorate(pixmap, asset, fraction)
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
        width, height = ffmpeg.fit_size(asset.width or 16, asset.height or 9, THUMB.width() * 2, THUMB.height() * 2)
        data = ffmpeg.grab_frame(asset.path, fraction * asset.duration, width, height)
        if data:
            self._scrubbed.emit(asset.id, fraction, to_image(data, width, height))

    def _scrub_ready(self, asset_id: str, fraction: float, image: QImage) -> None:
        if self._wanted_scrub.get(asset_id) == fraction:
            self._set_icon(asset_id, self._framed(image), fraction)

    def _unhover(self) -> None:
        for asset_id in list(self._wanted_scrub):
            self._wanted_scrub.pop(asset_id)
            if asset_id in self._thumbs:
                self._set_icon(asset_id, self._thumbs[asset_id])
