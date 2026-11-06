"""The preview: the composition at the playhead, with transport controls."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..frames import timecode
from ..session import Session
from . import gizmo, theme


class PreviewWidget(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.setMinimumSize(320, 180)
        self.zoom = 1.0          # 1 = as large as fits
        self.safe_area = False   # draw the title-safe frame
        self.handles = True      # the move / scale / rotate handles of the selected layer
        self._drag: gizmo.GizmoDrag | None = None
        self.setMouseTracking(True)
        session.player.picture_changed.connect(self.update)
        session.selection_changed.connect(self.update)
        session.changed.connect(self.update)

    # --- the composition box and the handles of the selected layer ---------------------------------------------

    def _box(self) -> tuple[QRectF, float]:
        """(the rectangle the composition fills, widget pixels per composition pixel)."""
        project = self.session.project
        space = QRectF(self.rect()).adjusted(20, 20, -20, -20)
        scale = min(space.width() / project.width, space.height() / project.height) * self.zoom
        w, h = project.width * scale, project.height * scale
        return QRectF(space.center().x() - w / 2, space.center().y() - h / 2, w, h), scale

    def _to_composition(self, pos) -> QPointF:
        box, scale = self._box()
        return QPointF((pos.x() - box.left()) / scale, (pos.y() - box.top()) / scale)

    def _to_widget(self, point: QPointF) -> QPointF:
        box, scale = self._box()
        return QPointF(box.left() + point.x() * scale, box.top() + point.y() * scale)

    def geometry(self) -> "gizmo.Geometry | None":
        clip = self.session.selected_clip
        player = self.session.player
        if not self.handles or clip is None or clip.type == "adjust" or not (clip.start <= player.time <= clip.end):
            return None
        geo = gizmo.Geometry(self.session.project, clip, player.time)
        return geo if geo.valid else None

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        point = self._to_composition(e.position())
        _, scale = self._box()
        geo = self.geometry()
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
        mode = gizmo.hit_test(geo, point, 1 / scale, alt) if geo else None
        if mode is None:  # a click on another layer selects it
            clip = gizmo.pick(self.session.project, point, self.session.player.time)
            if clip is None:
                return
            self.session.select(clip.id)
            geo = self.geometry()
            mode = "move" if geo else None
            if mode is None:
                return
        if geo.clip.locked:
            return
        self._drag = gizmo.GizmoDrag(mode, geo, point, shift)

    def mouseMoveEvent(self, e) -> None:
        point = self._to_composition(e.position())
        if self._drag is not None:
            self._drag.shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._drag.update(point)
            self.session.touch()
            return
        geo = self.geometry()
        _, scale = self._box()
        mode = gizmo.hit_test(geo, point, 1 / scale, bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)) if geo else None
        self.setCursor({"move": Qt.CursorShape.SizeAllCursor, "scale": Qt.CursorShape.SizeFDiagCursor,
                        "rotate": Qt.CursorShape.CrossCursor, "anchor": Qt.CursorShape.PointingHandCursor}.get(mode, Qt.CursorShape.ArrowCursor))

    def mouseReleaseEvent(self, e) -> None:
        drag, self._drag = self._drag, None
        if drag is not None:
            self.session.commit()

    def _paint_handles(self, p: QPainter, geo: "gizmo.Geometry") -> None:
        _, scale = self._box()
        corners = [self._to_widget(c) for c in geo.corners]
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(theme.ACCENT), 1.5))
        p.drawPolygon(QPolygonF(corners))
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor(theme.ACCENT), 1.5))
        for c in corners:
            p.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        mid = QPointF((corners[0].x() + corners[1].x()) / 2, (corners[0].y() + corners[1].y()) / 2)
        handle = self._to_widget(geo.rotate_handle(1 / scale))
        p.drawLine(mid, handle)
        p.drawEllipse(handle, 5, 5)
        anchor = self._to_widget(geo.anchor)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#ffd24a"), 1.6))
        p.drawEllipse(anchor, 6, 6)
        p.drawLine(QPointF(anchor.x() - 10, anchor.y()), QPointF(anchor.x() + 10, anchor.y()))
        p.drawLine(QPointF(anchor.x(), anchor.y() - 10), QPointF(anchor.x(), anchor.y() + 10))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PREVIEW_BG))
        project = self.session.project

        # The composition is the largest box with the project's aspect ratio that fits.
        box, scale = self._box()
        w, h = box.width(), box.height()

        for i in range(6):  # a soft shadow around the picture
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 38 - i * 6))
            p.drawRoundedRect(box.adjusted(-i * 3, -i * 3 + 4, i * 3, i * 3 + 4), 4 + i, 4 + i)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(box, self.session.player.image())
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(box.adjusted(-0.5, -0.5, 0.5, 0.5))
        if self.safe_area:
            safe = QRectF(box.center().x() - w * 0.45, box.center().y() - h * 0.45, w * 0.9, h * 0.9)
            p.setPen(QPen(QColor(255, 255, 255, 110), 1, Qt.PenStyle.DashLine))
            p.drawRect(safe)
        geo = self.geometry()
        if geo is not None and not self.session.player.playing:
            self._paint_handles(p, geo)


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
        self.fit_button = QPushButton("Fit  ▾")
        self.fit_button.setObjectName("chip")
        self.fit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        fit_menu = QMenu(self.fit_button)
        for label, zoom in (("Fit", 1.0), ("75 %", 0.75), ("50 %", 0.5)):
            fit_menu.addAction(label).triggered.connect(lambda _=False, l=label, z=zoom: self._set_zoom(l, z))
        self.fit_button.setMenu(fit_menu)
        self.safe_button = QPushButton("Safe area")
        self.safe_button.setObjectName("chip")
        self.safe_button.setCheckable(True)
        self.safe_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.safe_button.toggled.connect(self._set_safe)
        self.handles_button = QPushButton("Handles")
        self.handles_button.setObjectName("chip")
        self.handles_button.setCheckable(True)
        self.handles_button.setChecked(True)
        self.handles_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.handles_button.setToolTip("Move, scale and rotate the selected layer right in the picture. The yellow cross-hair "
                                       "is the anchor point (Alt + drag it to move the pivot without moving the picture). "
                                       "Shift: keep to one axis / rotate in 15° steps.")
        self.handles_button.toggled.connect(self._set_handles)
        top_row.setSpacing(10)
        top_row.addWidget(self.fit_button)
        top_row.addWidget(self.safe_button)
        top_row.addWidget(self.handles_button)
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

    def _set_zoom(self, label: str, zoom: float) -> None:
        self.fit_button.setText(f"{label}  ▾")
        self.preview.zoom = zoom
        self.preview.update()

    def _set_handles(self, on: bool) -> None:
        self.preview.handles = on
        self.preview.update()

    def _set_safe(self, on: bool) -> None:
        self.preview.safe_area = on
        self.preview.update()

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
