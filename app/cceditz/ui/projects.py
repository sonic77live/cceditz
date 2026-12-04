"""The start window: start a new edit, pick a style, or open a recent project."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import ffmpeg, storage
from . import icons, theme
from .editor import LogoTile

CARD_H = 96   # a project card: a tall thumbnail with the name beside it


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
    if days < 7:
        return f"{days} days ago"
    if days < 14:
        return "last week"
    return datetime.fromtimestamp(stamp).strftime("%d %b %Y")


def _length(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min" + (f" {seconds % 60} s" if seconds % 60 else "")


def _font(px: int, weight: QFont.Weight = QFont.Weight.Normal, family: str = theme.UI_FONT) -> QFont:
    f = QFont(family)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


class _ProjectCard(QWidget):
    """A recent project: a small portrait thumbnail, the name and how long ago it was edited."""

    def __init__(self, project) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.name = project.name
        self.meta = f"{_length(project.duration())} · {_ago(project.updated_at)}"
        self.hue = sum(ord(c) for c in project.id + project.name) * 37 % 360
        self.hovered = False
        self.selected = False

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.ACCENT if self.selected else theme.LINE_STRONG if self.hovered else theme.LINE), 1.5 if self.selected else 1))
        p.setBrush(QColor(theme.RAISED if self.hovered else theme.SURFACE))
        p.drawRoundedRect(r, 12, 12)
        thumb = QRectF(r.left() + 12, r.center().y() - 36, 44, 72)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor.fromHsl(self.hue, 90, 52))
        p.drawRoundedRect(thumb, 6, 6)
        text_left = thumb.right() + 12
        width = r.right() - 12 - text_left
        p.setFont(_font(13, QFont.Weight.Bold))
        p.setPen(QColor(theme.FG))
        p.drawText(QRectF(text_left, r.center().y() - 20, width, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, int(width)))
        p.setFont(_font(11))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(text_left, r.center().y() + 2, width, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.meta, Qt.TextElideMode.ElideRight, int(width)))


class _CardList(QListWidget):
    """Projects as cards in a grid, `columns` to a row. A click opens one; right-click for rename and delete."""

    def __init__(self, columns: int = 4, rows: int | None = None) -> None:
        super().__init__()
        self.columns = columns
        self.rows = rows
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QListWidget { background: transparent; border: none; padding: 0; } "
                           "QListWidget::item, QListWidget::item:selected, QListWidget::item:hover { background: transparent; border: none; padding: 0; }")
        self.itemSelectionChanged.connect(self._restyle)
        self._hover_row = -1
        if rows:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setFixedHeight(rows * (CARD_H + 14))

    def card_width(self, total: int | None = None) -> int:
        return max(200, (total or self.viewport().width()) // self.columns)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self.card_width(event.size().width())
        self.setGridSize(QSize(width, CARD_H + 14))
        for i in range(self.count()):
            self.item(i).setSizeHint(QSize(width - 14, CARD_H))

    def mouseMoveEvent(self, e) -> None:
        super().mouseMoveEvent(e)
        item = self.itemAt(e.position().toPoint())
        row = self.row(item) if item else -1
        if row != self._hover_row:
            self._hover_row = row
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if item else Qt.CursorShape.ArrowCursor)
            self._restyle()

    def leaveEvent(self, e) -> None:
        self._hover_row = -1
        self._restyle()
        super().leaveEvent(e)

    def _restyle(self) -> None:
        for i in range(self.count()):
            card = self.itemWidget(self.item(i))
            if isinstance(card, _ProjectCard):
                card.hovered = i == self._hover_row
                card.selected = self.item(i).isSelected()
                card.update()


class _StartTile(QAbstractButton):
    """A big way to begin: an icon, a name and one line about it."""

    def __init__(self, icon: str, color: str, title: str, text: str, highlight: bool = False) -> None:
        super().__init__()
        self.icon, self.color, self.title, self.text, self.highlight = icon, color, title, text, highlight
        self.setMinimumHeight(150)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hover = self.underMouse()
        if self.highlight:
            border, fill, sub = ("#8a7414" if hover else "#6b5a10"), "#1c1806", "#c9c3a0"
        else:
            border, fill, sub = (theme.LINE_STRONG if hover else theme.LINE), (theme.RAISED if hover else theme.SURFACE), theme.MUTED
        p.setPen(QPen(QColor(border), 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, 16, 16)
        icons.paint(p, self.icon, QRectF(r.left() + 22, r.top() + 22, 26, 26), self.color)
        p.setFont(_font(17, QFont.Weight.ExtraBold))
        p.setPen(QColor(theme.FG))
        p.drawText(QRectF(r.left() + 22, r.top() + 58, r.width() - 44, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.setFont(_font(13))
        p.setPen(QColor(sub))
        p.drawText(QRectF(r.left() + 22, r.top() + 88, r.width() - 44, r.height() - 100),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, self.text)


STYLES = [  # (name, what it does, the word on the card, card color, word color)
    ("Phonk drift", "Shake + zoom on kicks", "PHONK", "#2a0f1f", "#ff2d55"),
    ("Sports edit", "Flash cuts, speed ramps", "SIUUU", "#0f2a1a", "#ffffff"),
    ("Movie trailer", "Letterbox, bass hits", "COMING", "#16161c", "#e8d7a8"),
    ("VHS tape", "Grain, scanlines, RGB", "REC", "#1d1a2e", "#7fe3ff"),
    ("Talking + captions", "AI captions, word pop", "SAY IT", "#241a06", "#fcd34d"),
    ("Clean cinematic", "Teal & orange grade", "FILM", "#10232b", "#ffb27a"),
]


class _StyleCard(QAbstractButton):
    """An edit style: a colored picture with a big word, the name and one line under it."""

    def __init__(self, name: str, sub: str, word: str, bg: str, fg: str) -> None:
        super().__init__()
        self.name, self.sub, self.word, self.bg, self.fg = name, sub, word, bg, fg
        self.setFixedHeight(170 + 54)
        self.setMinimumWidth(120)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(r, 14, 14)
        p.fillPath(shape, QColor(theme.SURFACE))
        p.save()
        p.setClipPath(shape)
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 170), QColor(self.bg))
        p.restore()
        p.setFont(_font(20, QFont.Weight.Black))
        p.setPen(QColor(self.fg))
        word = QFont(p.font())
        word.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1)
        p.setFont(word)
        p.drawText(QRectF(r.left() + 12, r.top() + 120, r.width() - 24, 38), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.word)
        p.setFont(_font(13, QFont.Weight.Bold))
        p.setPen(QColor(theme.FG))
        p.drawText(QRectF(r.left() + 12, r.top() + 178, r.width() - 24, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, int(r.width() - 24)))
        p.setFont(_font(11))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(r.left() + 12, r.top() + 197, r.width() - 24, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.sub, Qt.TextElideMode.ElideRight, int(r.width() - 24)))
        p.setPen(QPen(QColor(theme.LINE_STRONG if self.underMouse() else theme.LINE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 14, 14)


NAV_STYLE = f"""
QPushButton#nav {{ background: transparent; border: none; border-radius: 9px; padding: 9px 12px; text-align: left;
    color: {theme.MUTED}; font-size: 13px; font-weight: 500; }}
QPushButton#nav:hover {{ color: {theme.FG}; background: {theme.RAISED}; }}
QPushButton#nav:checked {{ background: {theme.ACCENT_SOFT}; color: {theme.FG}; font-weight: 600; }}
QPushButton#link {{ background: transparent; border: none; padding: 0; color: {theme.ACCENT_HOVER}; font-size: 13px; }}
QPushButton#link:hover {{ color: #b3abff; }}
QFrame#sidebar {{ background: {theme.SURFACE}; border-right: 1px solid {theme.LINE}; }}
QWidget#homeBg {{ background: {theme.BG}; }}
"""


class ProjectsWindow(QWidget):
    open_project = Signal(object)  # Project
    pending_start = ""             # what the editor opens with: "", "beats" (auto edit) or "youtube"

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CCEditz")
        self.resize(1440, 900)
        self.setObjectName("homeBg")
        self.setStyleSheet(NAV_STYLE)

        # --- the sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(232)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 20, 14, 20)
        side.setSpacing(4)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 0, 6, 22)
        brand_row.setSpacing(10)
        brand_row.addWidget(LogoTile(32))
        brand = QLabel("CCEditz")
        brand.setStyleSheet("font-weight: 800; font-size: 17px;")
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        side.addLayout(brand_row)
        self.pages = QStackedWidget()
        nav_group = QButtonGroup(self)
        self.nav: list[QPushButton] = []
        for i, label in enumerate(("Home", "All projects")):
            b = QPushButton(label)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=i: self._page(n))
            nav_group.addButton(b)
            side.addWidget(b)
            self.nav.append(b)
        self.nav[0].setChecked(True)
        side.addStretch(1)
        ok = ffmpeg.ffmpeg_available()
        status = QLabel(f'<span style="color:{theme.OK if ok else theme.DANGER}">●</span>&nbsp; '
                        f'{"ffmpeg ready" if ok else "ffmpeg not found"}')
        status.setObjectName("muted")
        status.setStyleSheet("font-size: 11px; padding: 0 6px;")
        status.setToolTip("All pictures and sound come from ffmpeg on this computer")
        side.addWidget(status)
        saved = QLabel("Projects save automatically. Your media stays where it is.")
        saved.setObjectName("muted")
        saved.setWordWrap(True)
        saved.setStyleSheet("font-size: 11px; padding: 4px 6px 0 6px;")
        side.addWidget(saved)

        # --- home
        title = QLabel("What are you editing today?")
        title.setStyleSheet("font-size: 34px; font-weight: 800; letter-spacing: -0.5px;")
        subtitle = QLabel("Start from a style, or let CCEditz build the first cut for you.")
        subtitle.setObjectName("muted")
        subtitle.setStyleSheet("font-size: 15px;")
        head = QVBoxLayout()
        head.setSpacing(8)
        head.addWidget(title)
        head.addWidget(subtitle)

        starts = QGridLayout()
        starts.setSpacing(16)
        tiles = (
            (_StartTile("music", theme.BEAT, "Auto edit on the beat",
                        "Drop clips and a song. We find the beats and hits and cut on every one.", True), self._auto_edit),
            (_StartTile("plus", theme.ACCENT_HOVER, "Blank project", "9:16, 16:9 or 1:1. You build everything yourself."),
             self.new_project),
            (_StartTile("search", "#ff8a96", "Start from a YouTube clip", "Search or paste a link, it lands in your media, ready to cut."),
             self._youtube),
        )
        for i, (tile, handler) in enumerate(tiles):
            tile.clicked.connect(handler)
            starts.addWidget(tile, 0, i)
            starts.setColumnStretch(i, 1)

        styles_head = QHBoxLayout()
        styles_title = QLabel("Edit styles")
        styles_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        styles_head.addWidget(styles_title)
        styles_head.addStretch(1)
        styles = QGridLayout()
        styles.setSpacing(14)
        for i, (name, sub, word, bg, fg) in enumerate(STYLES):
            card = _StyleCard(name, sub, word, bg, fg)
            card.setToolTip(f"Start a new project called “{name}”")
            card.clicked.connect(lambda _=False, n=name: self._start(n))
            styles.addWidget(card, 0, i)
            styles.setColumnStretch(i, 1)

        recent_head = QHBoxLayout()
        recent_title = QLabel("Recent projects")
        recent_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        all_link = QPushButton("All projects")
        all_link.setObjectName("link")
        all_link.setCursor(Qt.CursorShape.PointingHandCursor)
        all_link.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        all_link.clicked.connect(lambda: self._page(1))
        recent_head.addWidget(recent_title)
        recent_head.addStretch(1)
        recent_head.addWidget(all_link)
        self.recent = _CardList(columns=4, rows=1)
        self.recent_empty = QLabel("Your projects show up here.")
        self.recent_empty.setObjectName("muted")

        home = QWidget()
        home.setObjectName("homeBg")
        home_col = QVBoxLayout(home)
        home_col.setContentsMargins(48, 40, 48, 40)
        home_col.setSpacing(32)
        home_col.addLayout(head)
        home_col.addLayout(starts)
        styles_box = QVBoxLayout()
        styles_box.setSpacing(14)
        styles_box.addLayout(styles_head)
        styles_box.addLayout(styles)
        home_col.addLayout(styles_box)
        recent_box = QVBoxLayout()
        recent_box.setSpacing(14)
        recent_box.addLayout(recent_head)
        recent_box.addWidget(self.recent)
        recent_box.addWidget(self.recent_empty)
        home_col.addLayout(recent_box)
        home_col.addStretch(1)
        home_scroll = QScrollArea()
        home_scroll.setWidgetResizable(True)
        home_scroll.setWidget(home)
        home_scroll.setFrameShape(QFrame.Shape.NoFrame)

        # --- all projects
        all_title = QLabel("All projects")
        all_title.setStyleSheet("font-size: 34px; font-weight: 800; letter-spacing: -0.5px;")
        all_sub = QLabel("Click one to open it. Right-click to rename or delete.")
        all_sub.setObjectName("muted")
        all_sub.setStyleSheet("font-size: 15px;")
        new = QPushButton("+ New project")
        new.setObjectName("primary")
        new.setFixedHeight(40)
        new.setCursor(Qt.CursorShape.PointingHandCursor)
        new.setStyleSheet("QPushButton#primary { padding: 0 20px; font-size: 14px; }")
        new.clicked.connect(self.new_project)
        all_head = QHBoxLayout()
        all_text = QVBoxLayout()
        all_text.setSpacing(8)
        all_text.addWidget(all_title)
        all_text.addWidget(all_sub)
        all_head.addLayout(all_text, 1)
        all_head.addWidget(new, 0, Qt.AlignmentFlag.AlignBottom)
        self.list = _CardList(columns=4)
        self.empty = QLabel("No projects yet. Create one to get started.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        all_page = QWidget()
        all_page.setObjectName("homeBg")
        all_col = QVBoxLayout(all_page)
        all_col.setContentsMargins(48, 40, 48, 24)
        all_col.setSpacing(28)
        all_col.addLayout(all_head)
        all_col.addWidget(self.list, 1)
        all_col.addWidget(self.empty, 1)

        for cards in (self.recent, self.list):
            cards.itemClicked.connect(lambda item, c=cards: self._open_item(item))
            cards.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            cards.customContextMenuRequested.connect(lambda pos, c=cards: self._menu(c, pos))

        self.pages.addWidget(home_scroll)
        self.pages.addWidget(all_page)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)
        self.refresh()

    # --- the lists -------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        projects = storage.list_projects()
        for cards, chosen in ((self.list, projects), (self.recent, projects[:4])):
            cards.clear()
            for project in chosen:
                item = QListWidgetItem(project.name)
                item.setData(Qt.ItemDataRole.UserRole, project.id)
                item.setSizeHint(QSize(cards.card_width() - 14, CARD_H))
                cards.addItem(item)
                cards.setItemWidget(item, _ProjectCard(project))
        self.list.setVisible(self.list.count() > 0)
        self.empty.setVisible(self.list.count() == 0)
        self.recent.setVisible(self.recent.count() > 0)
        self.recent_empty.setVisible(self.recent.count() == 0)

    def _page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.nav[index].setChecked(True)

    def _menu(self, cards: _CardList, pos: QPoint) -> None:
        item = cards.itemAt(pos)
        if item is None:
            return
        cards.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("Open").triggered.connect(lambda: self._open_item(item))
        menu.addAction("Rename…").triggered.connect(self.rename)
        menu.addSeparator()
        menu.addAction("Delete…").triggered.connect(self.delete)
        menu.exec(cards.viewport().mapToGlobal(pos))

    def _selected_id(self) -> str | None:
        for cards in (self.list, self.recent):
            items = cards.selectedItems()
            if items:
                return items[0].data(Qt.ItemDataRole.UserRole)
        return None

    # --- starting and opening ----------------------------------------------------------------------------------

    def _open_item(self, item: QListWidgetItem) -> None:
        self.pending_start = ""
        self.open_project.emit(storage.load_project(item.data(Qt.ItemDataRole.UserRole)))

    def _start(self, name: str, start: str = "") -> None:
        self.pending_start = start
        self.open_project.emit(storage.create_project(name))

    def _auto_edit(self) -> None:
        self._start("Beat edit", "beats")

    def _youtube(self) -> None:
        self._start("YouTube edit", "youtube")

    def new_project(self) -> None:
        name, ok = QInputDialog.getText(self, "New project", "Project name:")
        if ok and name.strip():
            self._start(name.strip())

    def open_selected(self) -> None:
        project_id = self._selected_id()
        if project_id:
            self.pending_start = ""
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
