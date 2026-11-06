"""The editor window: media browser, preview, effect controls and timeline."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QFont, QKeySequence, QPainter, QPainterPath, QShortcut
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from ..model import Project
from ..session import Session
from . import theme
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
    """The app mark: a violet rounded square with a lightning bolt."""

    def __init__(self, size: int = 28) -> None:
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(self.rect()), self.width() * 0.29, self.width() * 0.29)
        s = self.width() * 0.57 / 24
        ox, oy = (self.width() - 24 * s) / 2, (self.height() - 24 * s) / 2
        bolt = QPainterPath()
        for i, (x, y) in enumerate([(13, 2), (4, 14), (11, 14), (10, 22), (19, 10), (12, 10)]):
            point = QPointF(ox + x * s, oy + y * s)
            bolt.moveTo(point) if i == 0 else bolt.lineTo(point)
        bolt.closeSubpath()
        p.setBrush(QColor("white"))
        p.drawPath(bolt)


class EditorWindow(QMainWindow):
    closed = Signal()
    back = Signal()

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.session = Session(project)
        self.setWindowTitle(f"{project.name} – CCEditz")
        self.resize(1500, 920)

        projects = QPushButton("‹  Projects")
        projects.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        projects.clicked.connect(self.back.emit)
        self.title = QLabel(project.name)
        self.title.setStyleSheet("font-weight: 700; font-size: 15px;")
        self.composition = QPushButton()
        self.composition.setObjectName("chip")
        self.composition.setFont(QFont(theme.MONO_FONT, 9))
        self.composition.setCursor(Qt.CursorShape.PointingHandCursor)
        self.composition.setToolTip("Size, frame rate and background")
        self.composition.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.composition.setStyleSheet(f"QPushButton#chip {{ color: {theme.FG}; }}")
        self.composition.clicked.connect(lambda: CompositionDialog(self.session, self).exec())

        def icon(text: str, tip: str, handler) -> QToolButton:
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setObjectName("iconButton")
            b.setFixedSize(30, 30)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(handler)
            return b

        undo = icon("↶", "Undo  (Ctrl+Z)", lambda: self.session.undo())
        redo = icon("↷", "Redo  (Ctrl+Shift+Z)", lambda: self.session.redo())
        saved = QLabel(f'<span style="color:{theme.OK}">●</span>&nbsp; Saved automatically')
        saved.setObjectName("muted")
        saved.setStyleSheet("font-size: 12px;")
        export = QPushButton("⤓  Export")
        export.setObjectName("primary")
        export.setFixedHeight(34)
        export.setStyleSheet("padding: 0 18px;")
        export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        export.clicked.connect(lambda: ExportDialog(self.session, self).exec())
        self.export_button = export

        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(52)
        bar = QHBoxLayout(header)
        bar.setContentsMargins(14, 0, 14, 0)
        bar.setSpacing(12)
        bar.addWidget(projects)
        bar.addWidget(LogoTile())
        bar.addWidget(self.title)
        bar.addWidget(self.composition)
        bar.addStretch(1)
        bar.addWidget(undo)
        bar.addWidget(redo)
        bar.addWidget(saved)
        bar.addWidget(export)

        media = MediaBrowser(self.session)
        preview = self.preview = PreviewPanel(self.session)
        effects = EffectControls(self.session)
        self.timeline = TimelinePanel(self.session)
        self.media = media

        # Left: the project's media and a YouTube search. Right: effects, captions and beat sync.
        self.left_tabs = QTabWidget()
        self.left_tabs.addTab(media, "Media")
        self.left_tabs.addTab(YouTubePanel(media.import_files), "YouTube")
        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(effects, "Clip")
        self.right_tabs.addTab(TextPanel(self.session), "Text")
        self.right_tabs.addTab(FXPanel(self.session), "FX")
        self.right_tabs.addTab(CaptionsPanel(self.session), "Captions")
        self.right_tabs.addTab(BeatsPanel(self.session, media.selected_assets), "Beats")
        for tabs in (self.left_tabs, self.right_tabs):
            tabs.setDocumentMode(True)
            tabs.tabBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.left_tabs)
        top.addWidget(preview)
        top.addWidget(self.right_tabs)
        top.setStretchFactor(0, 0)
        top.setStretchFactor(1, 1)
        top.setStretchFactor(2, 0)
        self.left_tabs.setMinimumWidth(300)
        self.right_tabs.setMinimumWidth(380)
        top.setSizes([340, 740, 420])
        top.setChildrenCollapsible(False)
        main = QSplitter(Qt.Orientation.Vertical)
        main.addWidget(top)
        main.addWidget(self.timeline)
        main.setStretchFactor(0, 1)
        main.setSizes([650, 300])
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

        for keys, handler in (("Ctrl+Z", self.session.undo), ("Ctrl+Shift+Z", self.session.redo), ("Ctrl+Y", self.session.redo)):
            QShortcut(QKeySequence(keys), self, activated=handler)
        QShortcut(QKeySequence("Space"), self, activated=self.session.player.toggle)

    def _update_header(self) -> None:
        p = self.session.project
        self.composition.setText(f"{p.width}×{p.height} · {p.fps} fps")
        self.export_button.setEnabled(p.duration() > 0)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.session.close()
        self.closed.emit()
        super().closeEvent(event)
