"""The editor window: top bar, sources rail, preview, inspector and timeline."""

from __future__ import annotations

from math import gcd

from PySide6.QtCore import QRectF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QFont, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter, QStackedWidget,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..model import Project
from ..session import Session
from . import icons, theme
from .beats_panel import BeatsPanel
from .captions_panel import CaptionsPanel
from .dialogs import CompositionDialog, ExportDialog
from .effect_controls import EffectControls
from .fx_panel import FXPanel
from .media_browser import MediaBrowser
from .preview import PreviewPanel
from .text_panel import TextPanel
from .timeline import TimelinePanel
from .youtube_panel import YouTubePanel


class LogoTile(QWidget):
    """The app mark: a violet rounded square with "CC" on it."""

    def __init__(self, size: int = 30) -> None:
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(self.rect()), self.width() * 0.27, self.width() * 0.27)
        font = QFont(theme.UI_FONT)
        font.setPixelSize(max(6, round(self.width() * 0.4)))
        font.setWeight(QFont.Weight.ExtraBold)
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, "CC")


class _LogoButton(QToolButton):
    """The mark in the editor's top bar; a click goes back to the projects."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Back to your projects")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("QToolButton { border: none; background: transparent; padding: 0; }")
        tile = LogoTile(30)
        tile.setParent(self)
        tile.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def _aspect(width: int, height: int) -> str:
    g = gcd(width, height) or 1
    w, h = width // g, height // g
    return f"{w}:{h}" if w <= 32 and h <= 32 else f"{width}×{height}"


class EditorWindow(QMainWindow):
    closed = Signal()
    back = Signal()
    pro_changed = Signal(bool)

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.session = Session(project)
        self.setWindowTitle(f"{project.name} – CCEditz")
        self.resize(1440, 900)
        self._settings = QSettings("CCEditz", "Editor")

        logo = _LogoButton()
        logo.clicked.connect(self.back.emit)
        self.title = QLabel(project.name)
        self.title.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.composition = QPushButton()
        self.composition.setObjectName("linkButton")
        self.composition.setCursor(Qt.CursorShape.PointingHandCursor)
        self.composition.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.composition.clicked.connect(lambda: CompositionDialog(self.session, self).exec())
        names = QVBoxLayout()
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(0)
        names.addStretch(1)
        names.addWidget(self.title)
        names.addWidget(self.composition)
        names.addStretch(1)

        # Simple / Pro: the same editor; Pro also shows the After Effects style tools.
        switch = QFrame()
        switch.setObjectName("modeSwitch")
        switch_row = QHBoxLayout(switch)
        switch.setFixedHeight(36)
        switch_row.setContentsMargins(3, 3, 3, 3)
        switch_row.setSpacing(0)
        self.simple_button = QPushButton("Simple")
        self.pro_button = QPushButton("Pro")
        group = QButtonGroup(self)
        for b, tip in ((self.simple_button, "The essentials: clips, text and effects on the beat"),
                       (self.pro_button, "After Effects style control: shapes, solids, nulls, easing, grid, motion path")):
            b.setObjectName("mode")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            group.addButton(b)
            switch_row.addWidget(b)

        def icon_button(name: str, tip: str, handler) -> QToolButton:
            b = QToolButton()
            b.setIcon(icons.icon(name, theme.FG, 16))
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setObjectName("headerIcon")
            b.setFixedSize(34, 34)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(handler)
            return b

        undo = icon_button("undo", "Undo  (Ctrl+Z)", lambda: self.session.undo())
        redo = icon_button("redo", "Redo  (Ctrl+Shift+Z)", lambda: self.session.redo())
        export = QPushButton("Export")
        export.setObjectName("primary")
        export.setIcon(icons.icon("export", "white", 15, 2.2))
        export.setIconSize(QSize(15, 15))
        export.setFixedHeight(36)
        export.setStyleSheet("QPushButton#primary { padding: 0 18px; }")
        export.setCursor(Qt.CursorShape.PointingHandCursor)
        export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        export.clicked.connect(lambda: ExportDialog(self.session, self).exec())
        self.export_button = export

        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(52)
        bar = QHBoxLayout(header)
        bar.setContentsMargins(16, 0, 16, 0)
        bar.setSpacing(14)
        left = QWidget()
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(0, 0, 0, 0)
        left_row.setSpacing(14)
        left_row.addWidget(logo)
        left_row.addLayout(names)
        left_row.addStretch(1)
        right = QWidget()
        right_row = QHBoxLayout(right)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(14)
        right_row.addStretch(1)
        right_row.addWidget(undo)
        right_row.addWidget(redo)
        right_row.addWidget(export)
        bar.addWidget(left, 1)
        bar.addWidget(switch)  # centered: both sides stretch the same
        bar.addWidget(right, 1)

        media = MediaBrowser(self.session)
        preview = self.preview = PreviewPanel(self.session)
        effects = EffectControls(self.session)
        self.timeline = TimelinePanel(self.session)
        self.media = media

        # Left: a rail of sources and the panel it opens.
        self.left_tabs = QStackedWidget()
        self.left_tabs.addWidget(media)
        self.left_tabs.addWidget(YouTubePanel(media.import_files))
        rail = QFrame()
        rail.setObjectName("railFrame")
        rail.setFixedWidth(64)
        rail_col = QVBoxLayout(rail)
        rail_col.setContentsMargins(0, 12, 0, 12)
        rail_col.setSpacing(6)
        rail_group = QButtonGroup(self)
        self.rail_buttons: list[QToolButton] = []
        for label, name, page, kind, tip in (("Media", "media", 0, "all", "Everything you imported"),
                                             ("Search", "search", 1, "", "Search YouTube and download clips"),
                                             ("Stills", "stills", 0, "image", "Your images, stills and cutouts"),
                                             ("Sounds", "sounds", 0, "audio", "Your music and sounds")):
            b = QToolButton()
            b.setObjectName("rail")
            b.setText(label)
            b.setIcon(icons.icon(name, theme.MUTED, 18, active=theme.FG))
            b.setIconSize(QSize(18, 18))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setFixedSize(48, 52)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, pg=page, k=kind, l=label: self._open_source(pg, k, l))
            rail_group.addButton(b)
            rail_col.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.rail_buttons.append(b)
        rail_col.addStretch(1)
        self.rail_buttons[0].setChecked(True)
        source_panel = QFrame()
        source_panel.setObjectName("railFrame")
        source_col = QVBoxLayout(source_panel)
        source_col.setContentsMargins(0, 0, 0, 0)
        source_col.addWidget(self.left_tabs)
        left_side = QWidget()
        side_row = QHBoxLayout(left_side)
        side_row.setContentsMargins(0, 0, 0, 0)
        side_row.setSpacing(0)
        side_row.addWidget(rail)
        side_row.addWidget(source_panel, 1)

        # Right: the inspector.
        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(effects, "Clip")
        self.right_tabs.addTab(TextPanel(self.session), "Text")
        self.right_tabs.addTab(FXPanel(self.session), "FX")
        self.right_tabs.addTab(CaptionsPanel(self.session), "Captions")
        self.beats_panel = BeatsPanel(self.session, media.selected_assets)
        self.right_tabs.addTab(self.beats_panel, "Beats")
        self.right_tabs.setDocumentMode(True)
        bar_tabs = self.right_tabs.tabBar()
        bar_tabs.setExpanding(True)
        bar_tabs.setDrawBase(False)
        bar_tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bar_tabs.setCursor(Qt.CursorShape.PointingHandCursor)
        media.montage_requested.connect(self._montage)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(left_side)
        top.addWidget(preview)
        top.addWidget(self.right_tabs)
        top.setStretchFactor(0, 0)
        top.setStretchFactor(1, 1)
        top.setStretchFactor(2, 0)
        top.setHandleWidth(1)
        left_side.setMinimumWidth(64 + 232)
        self.right_tabs.setMinimumWidth(380)  # (the panels need this much; the design shows 344)
        top.setSizes([64 + 252, 744, 380])
        top.setChildrenCollapsible(False)
        main = QSplitter(Qt.Orientation.Vertical)
        main.addWidget(top)
        main.addWidget(self.timeline)
        main.setStretchFactor(0, 1)
        main.setHandleWidth(1)
        main.setSizes([600, 300])
        main.setChildrenCollapsible(False)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(main, 1)
        self.setCentralWidget(root)

        self.session.changed.connect(self._update_header)
        self._update_header()
        pro = self._settings.value("pro", False, type=bool)
        (self.pro_button if pro else self.simple_button).setChecked(True)
        self.set_pro(pro)
        self.pro_button.toggled.connect(self.set_pro)

        for keys, handler in (("Ctrl+Z", self.session.undo), ("Ctrl+Shift+Z", self.session.redo), ("Ctrl+Y", self.session.redo)):
            QShortcut(QKeySequence(keys), self, activated=handler)
        QShortcut(QKeySequence("Space"), self, activated=self.session.player.toggle)

    def set_pro(self, on: bool) -> None:
        """Simple or Pro mode: Pro shows the After Effects style tools in the preview bar and the timeline."""
        self._settings.setValue("pro", on)
        self.preview.set_pro(on)
        self.timeline.set_pro(on)
        self.pro_changed.emit(on)

    def _open_source(self, page: int, kind: str, label: str) -> None:
        self.left_tabs.setCurrentIndex(page)
        if page == 0:
            self.media.set_filter(kind, label)

    def _montage(self) -> None:
        self.right_tabs.setCurrentWidget(self.beats_panel)
        self.beats_panel._montage()

    def _update_header(self) -> None:
        p = self.session.project
        self.composition.setText(f"Saved · {_aspect(p.width, p.height)} · {p.fps:g} fps")
        self.composition.setToolTip(f"{p.width}×{p.height} · {p.fps:g} fps · click to change the size, frame rate and background")
        self.export_button.setEnabled(p.duration() > 0)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.session.close()
        self.closed.emit()
        super().closeEvent(event)
