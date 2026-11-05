"""The editor window: media browser, preview, effect controls and timeline."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget

from ..model import Project
from ..session import Session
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


class EditorWindow(QMainWindow):
    closed = Signal()
    back = Signal()

    def __init__(self, project: Project) -> None:
        super().__init__()
        self.session = Session(project)
        self.setWindowTitle(f"{project.name} – CCEditz")
        self.resize(1500, 920)

        projects = QPushButton("← Projects")
        projects.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        projects.clicked.connect(self.back.emit)
        self.title = QLabel(project.name)
        self.title.setStyleSheet("font-weight: 700; font-size: 15px;")
        self.composition = QPushButton()
        self.composition.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.composition.clicked.connect(lambda: CompositionDialog(self.session, self).exec())
        export = QPushButton("Export")
        export.setObjectName("primary")
        export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        export.clicked.connect(lambda: ExportDialog(self.session, self).exec())
        self.export_button = export

        header = QFrame()
        header.setObjectName("header")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(12)
        bar.addWidget(projects)
        bar.addWidget(self.title)
        bar.addWidget(self.composition)
        bar.addStretch(1)
        bar.addWidget(export)

        media = MediaBrowser(self.session)
        preview = PreviewPanel(self.session)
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
        top.setStretchFactor(1, 1)
        top.setSizes([340, 640, 420])
        top.setChildrenCollapsible(False)
        main = QSplitter(Qt.Orientation.Vertical)
        main.addWidget(top)
        main.addWidget(self.timeline)
        main.setStretchFactor(0, 1)
        main.setSizes([560, 360])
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
        self.composition.setText(f"Composition: {p.width}×{p.height} · {p.fps} fps")
        self.export_button.setEnabled(p.duration() > 0)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.session.close()
        self.closed.emit()
        super().closeEvent(event)
