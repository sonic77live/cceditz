"""The preview: the composition at the playhead, with transport controls."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..frames import timecode
from ..session import Session
from . import theme


class PreviewWidget(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.setMinimumSize(320, 180)
        session.player.picture_changed.connect(self.update)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG))
        project = self.session.project

        # The composition is the largest box with the project's aspect ratio that fits.
        space = QRectF(self.rect()).adjusted(20, 20, -20, -20)
        scale = min(space.width() / project.width, space.height() / project.height)
        w, h = project.width * scale, project.height * scale
        box = QRectF(space.center().x() - w / 2, space.center().y() - h / 2, w, h)

        for i in range(6):  # a soft shadow around the picture
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 38 - i * 6))
            p.drawRoundedRect(box.adjusted(-i * 3, -i * 3 + 4, i * 3, i * 3 + 4), 4 + i, 4 + i)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(box, self.session.player.image())
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(box.adjusted(-0.5, -0.5, 0.5, 0.5))


class PreviewPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.preview = PreviewWidget(session)
        player = session.player

        def tool(text: str, tip: str, handler) -> QToolButton:
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setObjectName("iconButton")
            b.setFixedSize(34, 32)
            b.clicked.connect(handler)
            return b

        self.to_start = tool("|◀", "Go to the start", lambda: player.seek(0.0))
        self.back = tool("◀", "One frame back  (←)", lambda: player.seek(max(0.0, player.time - 1 / session.project.fps)))
        self.play = QPushButton("Play")
        self.play.setObjectName("primary")
        self.play.setFixedSize(96, 32)
        self.play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.play.clicked.connect(player.toggle)
        self.forward = tool("▶", "One frame forward  (→)", lambda: player.seek(player.time + 1 / session.project.fps))
        self.to_end = tool("▶|", "Go to the end", lambda: player.seek(max(0.0, session.project.duration() - 1 / session.project.fps)))

        self.time_label = QLabel()
        mono = QFont("Consolas", 11)
        self.time_label.setFont(mono)
        self.info_label = QLabel()
        self.info_label.setObjectName("muted")

        bar = QFrame()
        bar.setObjectName("transport")
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 6, 12, 10)
        row.setSpacing(6)
        row.addWidget(self.time_label)
        row.addStretch(1)
        for b in (self.to_start, self.back, self.play, self.forward, self.to_end):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.info_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.preview, 1)
        layout.addWidget(bar)

        player.time_changed.connect(self._update_labels)
        player.playing_changed.connect(lambda playing: self.play.setText("Pause" if playing else "Play"))
        session.changed.connect(self._update_labels)
        self._update_labels()

    def _update_labels(self, *_args) -> None:
        project, player = self.session.project, self.session.player
        self.time_label.setText(f"{timecode(player.time, project.fps)} / {timecode(project.duration(), project.fps)}")
        self.info_label.setText(f"{project.width}×{project.height} · {project.fps} fps")
        self.play.setEnabled(project.duration() > 0)
