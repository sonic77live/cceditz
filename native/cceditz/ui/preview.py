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
        p.fillRect(self.rect(), QColor(theme.PREVIEW_BG))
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
            b.setFixedSize(30, 30)
            b.clicked.connect(handler)
            return b

        self.to_start = tool("|◀", "Go to the start", lambda: player.seek(0.0))
        self.back = tool("|◀", "One frame back  (←)", lambda: player.seek(max(0.0, player.time - 1 / session.project.fps)))
        self.play = QPushButton("▶")
        self.play.setObjectName("round")
        self.play.setFixedSize(42, 42)
        self.play.setStyleSheet("font-size: 16px;")
        self.play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.play.clicked.connect(player.toggle)
        self.forward = tool("▶|", "One frame forward  (→)", lambda: player.seek(player.time + 1 / session.project.fps))
        self.to_end = tool("▶|", "Go to the end", lambda: player.seek(max(0.0, session.project.duration() - 1 / session.project.fps)))
        for b in (self.to_start, self.to_end):  # still available as methods, not shown (the design has frame steps only)
            b.hide()

        self.time_label = QLabel()
        self.time_label.setObjectName("timecode")
        self.time_label.setFixedWidth(250)
        self.info_label = QLabel()
        self.info_label.setObjectName("muted")
        self.info_label.setStyleSheet("font-size: 12px;")

        top = QFrame()
        top.setObjectName("previewBar")
        top.setFixedHeight(44)
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(16, 0, 16, 0)
        top_row.addStretch(1)
        top_row.addWidget(self.info_label)

        self.bpm_label = QLabel()
        self.bpm_label.setObjectName("chipLabel")
        self.bpm_label.setFixedHeight(26)
        self.bpm_label.setStyleSheet(f"color: {theme.BEAT}; border-color: rgba(252,211,77,.35); font-family: '{theme.MONO_FONT}', Consolas;")
        self.snap_label = QLabel()
        self.snap_label.setObjectName("chipLabel")
        self.snap_label.setFixedHeight(26)
        self.snap_label.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas;")
        right = QWidget()
        right.setFixedWidth(250)
        right_row = QHBoxLayout(right)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(8)
        right_row.addStretch(1)
        right_row.addWidget(self.bpm_label)
        right_row.addWidget(self.snap_label)

        bar = QFrame()
        bar.setObjectName("transport")
        bar.setFixedHeight(64)
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(10)
        row.addWidget(self.time_label)
        row.addStretch(1)
        for b in (self.to_start, self.back, self.play, self.forward, self.to_end):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(right)
        self.back.setText("◀|")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(self.preview, 1)
        layout.addWidget(bar)

        player.time_changed.connect(self._update_labels)
        player.playing_changed.connect(lambda playing: self.play.setText("❚❚" if playing else "▶"))
        session.changed.connect(self._update_labels)
        self._update_labels()

    def _update_labels(self, *_args) -> None:
        project, player = self.session.project, self.session.player
        now, total = (f"{t.split(':')[0].zfill(2)}:{t.split(':')[1]}:{t.split(':')[2]}"
                      for t in (timecode(player.time, project.fps), timecode(project.duration(), project.fps)))
        self.time_label.setText(f'{now} <span style="color:{theme.MUTED}; font-size:12px">/ {total}</span>')
        self.info_label.setText("Heavy effects draw smaller while playing · export is always full quality")
        self.play.setEnabled(project.duration() > 0)
        bpm = next((a.bpm for a in project.assets if a.kind == "audio" and a.bpm), 0.0)
        self.bpm_label.setText(f"{bpm:g} BPM" if bpm else "")
        self.bpm_label.setVisible(bool(bpm))
        self.snap_label.setText("Snap: beats" if project.snap_beats else "Snap: off")
