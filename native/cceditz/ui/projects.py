"""The start window: your projects."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from .. import ffmpeg, storage
from . import theme
from .editor import LogoTile

CARD_H = 104


def _ago(stamp: float) -> str:
    seconds = max(0.0, datetime.now().timestamp() - stamp)
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} minutes ago"
    if seconds < 86400:
        hours = int(seconds // 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = int(seconds // 86400)
    if days == 1:
        return "yesterday"
    return f"{days} days ago" if days < 14 else datetime.fromtimestamp(stamp).strftime("%d %b %Y")


class _Thumb(QWidget):
    """The colored strip on the left of a project card."""

    def __init__(self, seed: str, duration: str) -> None:
        super().__init__()
        self.setFixedWidth(96)
        self._hue = sum(ord(c) for c in seed) * 37 % 360
        self._duration = duration

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, self.width() * 0.4, self.height())
        g.setColorAt(0, QColor.fromHsl(self._hue, 140, 70))
        g.setColorAt(1, QColor.fromHsl((self._hue + 30) % 360, 150, 28))
        p.fillRect(self.rect(), g)
        p.setPen(QColor(255, 255, 255, 13))
        for x in range(-self.height(), self.width(), 16):
            p.drawLine(x + self.height() // 4, self.height(), x + self.height(), 0)
        p.setFont(QFont(theme.MONO_FONT, 8))
        w = p.fontMetrics().horizontalAdvance(self._duration) + 12
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 166))
        p.drawRoundedRect(8, self.height() - 26, w, 18, 5, 5)
        p.setPen(QColor("white"))
        p.drawText(8, self.height() - 26, w, 18, Qt.AlignmentFlag.AlignCenter, self._duration)


def _card(project) -> QFrame:
    card = QFrame()
    card.setObjectName("projectCard")
    card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    card.setStyleSheet(f"QFrame#projectCard {{ background: {theme.SURFACE}; border: 1px solid {theme.LINE}; border-radius: 14px; }}"
                       f"QFrame#projectCard QLabel {{ background: transparent; }}")
    seconds = round(project.duration())
    row = QHBoxLayout(card)
    row.setContentsMargins(1, 1, 0, 1)
    row.setSpacing(0)
    row.addWidget(_Thumb(project.id + project.name, f"{seconds // 60}:{seconds % 60:02d}"))
    text = QVBoxLayout()
    text.setContentsMargins(16, 14, 12, 12)
    name = QLabel(project.name)
    name.setStyleSheet("font-weight: 700; font-size: 14px;")
    size = QLabel(f"{project.width}×{project.height} · {project.fps} fps")
    size.setObjectName("muted")
    size.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 11.5px;")
    edited = QLabel(f"Edited {_ago(project.updated_at)}")
    edited.setObjectName("muted")
    edited.setStyleSheet("font-size: 12px;")
    text.addWidget(name)
    text.addSpacing(2)
    text.addWidget(size)
    text.addSpacing(6)
    text.addWidget(edited)
    text.addStretch(1)
    row.addLayout(text, 1)
    return card


STARTS = [("Phonk drift", "Zoom, shake, RGB split on every beat", 265, 300),
          ("Ronaldo / sports", "Punchy colour, glow, sharp hits", 215, 190),
          ("Movie trailer", "Letterbox, cool grade, grain", 200, 230),
          ("Auto montage", "Drop clips, cut on the beat", 150, 180)]


class _StartCard(QAbstractButton):
    """A way to begin: a colored card with a name and one line about it."""

    def __init__(self, name: str, sub: str, hue_a: int, hue_b: int) -> None:
        super().__init__()
        self.name, self.sub, self.hues = name, sub, (hue_a, hue_b)
        self.setFixedHeight(96)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(r, 12, 12)
        p.setClipPath(clip)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor.fromHsl(self.hues[0] % 360, 140, 62))
        g.setColorAt(1, QColor.fromHsl(self.hues[1] % 360, 150, 26))
        p.fillRect(r, g)
        shade = QLinearGradient(r.bottomLeft(), r.topLeft())
        shade.setColorAt(0, QColor(0, 0, 0, 166))
        shade.setColorAt(0.7, QColor(0, 0, 0, 0))
        p.fillRect(r, shade)
        p.setClipping(False)
        p.setPen(QPen(QColor(theme.ACCENT_HOVER if self.underMouse() else theme.LINE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 12, 12)
        title = QFont("Inter", 10)
        title.setBold(True)
        p.setFont(title)
        p.setPen(QColor("white"))
        p.drawText(QRectF(r.left() + 14, r.bottom() - 46, r.width() - 28, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.name)
        p.setFont(QFont("Inter", 9))
        p.setPen(QColor("#d6d6e6"))
        p.drawText(QRectF(r.left() + 14, r.bottom() - 28, r.width() - 28, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(self.sub, Qt.TextElideMode.ElideRight, int(r.width() - 28)))

    def enterEvent(self, e) -> None:
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.update()
        super().leaveEvent(e)


class _CardList(QListWidget):
    """Projects as cards in a grid, three to a row."""

    def __init__(self) -> None:
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setSpacing(0)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(f"QListWidget {{ background: transparent; border: none; padding: 0; }} "
                           f"QListWidget::item {{ background: transparent; border: 2px solid transparent; border-radius: 16px; padding: 3px; }} "
                           f"QListWidget::item:selected {{ background: {theme.ACCENT_SOFT}; border: 2px solid {theme.ACCENT}; }} "
                           f"QListWidget::item:hover:!selected {{ background: transparent; }}")

    def card_width(self, total: int | None = None) -> int:
        return max(240, ((total or self.width()) - 24) // 3)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self.card_width(event.size().width())
        self.setGridSize(QSize(width, CARD_H + 16))
        for i in range(self.count()):
            self.item(i).setSizeHint(QSize(width - 14, CARD_H + 2))


class ProjectsWindow(QWidget):
    open_project = Signal(object)  # Project

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CCEditz")
        self.resize(1120, 700)

        brand = QLabel("CCEditz")
        brand.setStyleSheet("font-weight: 800; font-size: 17px;")
        ffmpeg_chip = QLabel("ffmpeg detected ✓" if ffmpeg.ffmpeg_available() else "ffmpeg not found")
        ffmpeg_chip.setObjectName("chipLabel")
        ffmpeg_chip.setFixedHeight(26)
        ffmpeg_chip.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 12px; color: {theme.MUTED};")
        top = QFrame()
        top.setObjectName("header")
        top.setFixedHeight(60)
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(40, 0, 40, 0)
        top_row.setSpacing(12)
        top_row.addWidget(LogoTile(30))
        top_row.addWidget(brand)
        top_row.addStretch(1)
        top_row.addWidget(ffmpeg_chip)

        kicker = QLabel("VIDEO EDITOR")
        kicker.setObjectName("kicker")
        title = QLabel("Projects")
        title.setObjectName("title")
        subtitle = QLabel("Built for viral movie and soccer edits. Cut to the beat, add the look, export.")
        subtitle.setObjectName("muted")
        subtitle.setStyleSheet("font-size: 14px;")
        new = QPushButton("+ New project")
        new.setObjectName("primary")
        new.setFixedHeight(40)
        new.setStyleSheet("padding: 0 20px; font-size: 14px;")
        new.clicked.connect(self.new_project)

        head = QHBoxLayout()
        column = QVBoxLayout()
        column.setSpacing(0)
        column.addWidget(kicker)
        column.addSpacing(4)
        column.addWidget(title)
        column.addSpacing(4)
        column.addWidget(subtitle)
        head.addLayout(column, 1)
        head.addWidget(new, 0, Qt.AlignmentFlag.AlignBottom)

        starts = QHBoxLayout()
        starts.setSpacing(14)
        for name, sub, a, b in STARTS:
            card = _StartCard(name, sub, a, b)
            card.setToolTip(f"Start a new project called “{name}”")
            card.clicked.connect(lambda _=False, n=name: self._start(n))
            starts.addWidget(card, 1)

        section = QLabel("YOUR PROJECTS")
        section.setObjectName("heading")
        section.setStyleSheet("font-size: 12px; letter-spacing: 1.4px;")

        self.list = _CardList()
        self.list.itemDoubleClicked.connect(lambda _: self.open_selected())
        self.empty = QLabel("No projects yet. Create one to get started.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.open_button = QPushButton("Open")
        self.rename_button = QPushButton("Rename")
        self.delete_button = QPushButton("Delete")
        self.delete_button.setObjectName("danger")
        self.open_button.clicked.connect(self.open_selected)
        self.rename_button.clicked.connect(self.rename)
        self.delete_button.clicked.connect(self.delete)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(section, 1)
        for b in (self.open_button, self.rename_button, self.delete_button):
            b.setFixedHeight(32)
            buttons.addWidget(b)
        self.list.itemSelectionChanged.connect(self._selection)

        footer = QFrame()
        footer.setStyleSheet(f"QFrame {{ background: transparent; border-top: 1px solid {theme.LINE}; }}")
        footer.setFixedHeight(44)
        footer_row = QHBoxLayout(footer)
        footer_row.setContentsMargins(40, 0, 40, 0)
        note = QLabel("Projects save automatically. Your media stays where it is; nothing is copied.")
        note.setObjectName("muted")
        note.setStyleSheet("font-size: 12px; border: none;")
        footer_row.addWidget(note)

        body = QVBoxLayout()
        body.setContentsMargins(40, 32, 40, 12)
        body.setSpacing(28)
        body.addLayout(head)
        body.addLayout(starts)
        body.addLayout(buttons)
        body.addWidget(self.list, 1)
        body.addWidget(self.empty, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addLayout(body, 1)
        layout.addWidget(footer)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for project in storage.list_projects():
            item = QListWidgetItem(project.name)
            item.setData(Qt.ItemDataRole.UserRole, project.id)
            item.setSizeHint(QSize(self.list.card_width() - 14, CARD_H + 2))
            self.list.addItem(item)
            self.list.setItemWidget(item, _card(project))
        self.list.setVisible(self.list.count() > 0)
        self.empty.setVisible(self.list.count() == 0)
        self._selection()

    def _selection(self) -> None:
        has = bool(self.list.selectedItems())
        for b in (self.open_button, self.rename_button, self.delete_button):
            b.setEnabled(has)

    def _selected_id(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def _start(self, name: str) -> None:
        self.open_project.emit(storage.create_project(name))

    def new_project(self) -> None:
        name, ok = QInputDialog.getText(self, "New project", "Project name:")
        if ok and name.strip():
            self.open_project.emit(storage.create_project(name.strip()))

    def open_selected(self) -> None:
        project_id = self._selected_id()
        if project_id:
            self.open_project.emit(storage.load_project(project_id))

    def rename(self) -> None:
        project_id = self._selected_id()
        if not project_id:
            return
        project = storage.load_project(project_id)
        name, ok = QInputDialog.getText(self, "Rename project", "Project name:", text=project.name)
        if ok and name.strip():
            project.name = name.strip()
            storage.save_project(project)
            self.refresh()

    def delete(self) -> None:
        project_id = self._selected_id()
        if not project_id:
            return
        project = storage.load_project(project_id)
        answer = QMessageBox.question(self, "Delete project", f"Delete \"{project.name}\"? Your media files are not touched.")
        if answer == QMessageBox.StandardButton.Yes:
            storage.delete_project(project_id)
            self.refresh()
