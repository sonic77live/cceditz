"""The preview: the composition at the playhead, with transport controls."""

from __future__ import annotations

from math import gcd

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget

import numpy as np

from .. import edit_ops as ops
from ..frames import timecode
from ..player import QUALITIES
from ..session import Session
from . import gizmo, icons, theme


class PreviewWidget(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.setMinimumSize(320, 180)
        self.zoom = 1.0          # 1 = as large as fits
        self.safe_area = False   # draw the title-safe frame
        self.handles = True      # the move / scale / rotate handles of the selected layer
        self.grid = False        # thirds, center lines and a fine grid
        self.motion_path = True  # the path of animated positions (Pro)
        self.beat_pill = True    # tempo and beat number in the top right corner
        self._drag: gizmo.GizmoDrag | None = None
        self.setMouseTracking(True)
        session.player.picture_changed.connect(self.update)
        session.selection_changed.connect(self.update)
        session.mask_changed.connect(self.update)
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

    def mask_geometry(self) -> "gizmo.MaskGeometry | None":
        """The mask being edited (it gets its own handles and takes the mouse before the layer does)."""
        clip, mask = self.session.selected_clip, self.session.selected_mask
        player = self.session.player
        if not self.handles or clip is None or mask is None or not (clip.start <= player.time <= clip.end):
            return None
        geo = gizmo.MaskGeometry(self.session.project, clip, mask, player.time)
        return geo if geo.valid else None

    def mouseDoubleClickEvent(self, e) -> None:
        geo = self.mask_geometry()
        if geo is not None and geo.vertices and gizmo.add_vertex(geo, self._to_composition(e.position())):
            self.session.commit()

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        point = self._to_composition(e.position())
        _, scale = self._box()
        mask_geo = self.mask_geometry()
        if mask_geo is not None:
            hit = gizmo.mask_hit(mask_geo, point, 1 / scale)
            if hit is not None:
                if hit[0] == "vertex" and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:  # Shift + click removes a point
                    if gizmo.remove_vertex(mask_geo, hit[1]):
                        self.session.commit()
                    return
                if not mask_geo.clip.locked:
                    self._drag = gizmo.MaskDrag(hit, mask_geo, point, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                return
            self.session.select_mask(None)  # a click outside the mask goes back to the layer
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
        if not (e.modifiers() & Qt.KeyboardModifier.ControlModifier):  # Ctrl: no snapping
            self._drag.snap = 7 / scale

    def mouseMoveEvent(self, e) -> None:
        point = self._to_composition(e.position())
        if self._drag is not None:
            self._drag.shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._drag.update(point)
            self.session.touch()
            return
        _, scale = self._box()
        mask_geo = self.mask_geometry()
        if mask_geo is not None:
            hit = gizmo.mask_hit(mask_geo, point, 1 / scale)
            self._set_shape({"move": Qt.CursorShape.SizeAllCursor, "corner": Qt.CursorShape.SizeFDiagCursor,
                             "vertex": Qt.CursorShape.PointingHandCursor}.get(hit[0] if hit else None, Qt.CursorShape.ArrowCursor))
            return
        geo = self.geometry()
        mode = gizmo.hit_test(geo, point, 1 / scale, bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)) if geo else None
        self._set_shape({"move": Qt.CursorShape.SizeAllCursor, "scale": Qt.CursorShape.SizeFDiagCursor,
                         "rotate": Qt.CursorShape.CrossCursor, "anchor": Qt.CursorShape.PointingHandCursor}.get(mode, Qt.CursorShape.ArrowCursor))

    def _set_shape(self, shape) -> None:
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def mouseReleaseEvent(self, e) -> None:
        drag, self._drag = self._drag, None
        if drag is not None:
            self.session.commit()

    def _paint_grid(self, p: QPainter, box: QRectF) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        for i in range(1, 20):  # a fine grid: every 5 %
            x, y = box.left() + box.width() * i / 20, box.top() + box.height() * i / 20
            p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        p.setPen(QPen(QColor(255, 255, 255, 80), 1))
        for f in (1 / 3, 2 / 3):  # the rule of thirds
            p.drawLine(QPointF(box.left() + box.width() * f, box.top()), QPointF(box.left() + box.width() * f, box.bottom()))
            p.drawLine(QPointF(box.left(), box.top() + box.height() * f), QPointF(box.right(), box.top() + box.height() * f))
        p.setPen(QPen(QColor(255, 120, 120, 120), 1, Qt.PenStyle.DashLine))  # the center
        p.drawLine(QPointF(box.center().x(), box.top()), QPointF(box.center().x(), box.bottom()))
        p.drawLine(QPointF(box.left(), box.center().y()), QPointF(box.right(), box.center().y()))

    def _paint_guides(self, p: QPainter, box: QRectF) -> None:
        """The lines a layer snaps to while it is dragged."""
        p.setPen(QPen(QColor("#ff3df0"), 1.2))
        for axis, value in self._drag.guides:
            a = self._to_widget(QPointF(value, 0)) if axis == "v" else self._to_widget(QPointF(0, value))
            if axis == "v":
                p.drawLine(QPointF(a.x(), box.top() - 6), QPointF(a.x(), box.bottom() + 6))
            else:
                p.drawLine(QPointF(box.left() - 6, a.y()), QPointF(box.right() + 6, a.y()))

    def _paint_motion_path(self, p: QPainter) -> None:
        clip = self.session.selected_clip
        if clip is None or clip.type in ("adjust",):
            return
        path, keys = gizmo.motion_path(self.session.project, clip)
        if len(path) < 2:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 150), 1.2, Qt.PenStyle.DashLine))
        p.drawPolyline(QPolygonF([self._to_widget(q) for q in path]))
        p.setPen(QPen(QColor("#ffd24a"), 1.5))
        p.setBrush(QColor("#ffd24a"))
        for q in keys:
            w = self._to_widget(q)
            p.drawEllipse(w, 3.5, 3.5)

    def _paint_mask(self, p: QPainter, geo: "gizmo.MaskGeometry") -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        outline = QPolygonF([self._to_widget(q) for q in geo.outline()])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#ffb020"), 2))
        p.drawPolygon(outline)
        p.setPen(QPen(QColor("#ffb020"), 1.5))
        p.setBrush(QColor("white"))
        for q in (geo.vertices or geo.corners):
            w = self._to_widget(q)
            p.drawRect(QRectF(w.x() - 4, w.y() - 4, 8, 8))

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
        if self.grid:
            self._paint_grid(p, box)
        if self.handles and self.motion_path and not self.session.player.playing:
            self._paint_motion_path(p)
        if isinstance(self._drag, gizmo.GizmoDrag):
            self._paint_guides(p, box)
        mask_geo = self.mask_geometry()
        if mask_geo is not None and not self.session.player.playing:
            self._paint_mask(p, mask_geo)
        else:
            geo = self.geometry()
            if geo is not None and not self.session.player.playing:
                self._paint_handles(p, geo)
        if self.beat_pill:
            self._paint_beat_pill(p)

    def _paint_beat_pill(self, p: QPainter) -> None:
        """"142 BPM · beat 17" in the top right corner, while there is analyzed music."""
        project = self.session.project
        bpm = next((a.bpm for a in project.assets if a.kind == "audio" and a.bpm), 0.0)
        if not bpm:
            return
        beats = ops.project_beats(project)
        text = f"{bpm:g} BPM"
        if len(beats):
            text += f" · beat {int(np.searchsorted(beats, self.session.player.time + 1e-6, side='right'))}"
        font = QFont(theme.UI_FONT)
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        w = p.fontMetrics().horizontalAdvance(text) + 20
        r = QRectF(self.width() - 16 - w, 14, w, 22)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(252, 211, 77, 36))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(QColor(theme.BEAT))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)


PLATFORMS = {"9:16": "TikTok", "16:9": "YouTube", "1:1": "Square", "4:5": "Instagram", "21:9": "Cinema"}


def format_label(width: int, height: int) -> str:
    """'9:16 TikTok', '16:9 YouTube', or the size when the shape has no common name."""
    g = gcd(width, height) or 1
    w, h = width // g, height // g
    if w > 32 or h > 32:
        return f"{width}×{height}"
    aspect = f"{w}:{h}"
    return f"{aspect} {PLATFORMS[aspect]}" if aspect in PLATFORMS else aspect


class PreviewPanel(QWidget):
    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.preview = PreviewWidget(session)
        player = session.player

        def tool(name: str, tip: str, handler) -> QToolButton:
            b = QToolButton()
            b.setIcon(icons.icon(name, theme.MUTED, 16))
            b.setIconSize(QSize(16, 16))
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setObjectName("transport")
            b.setFixedSize(32, 32)
            b.setAutoRepeat(True)  # hold to step through frames
            b.clicked.connect(handler)
            return b

        self.to_start = tool("prev", "Go to the start", lambda: player.seek(0.0))
        self.back = tool("prev", "One frame back  (←)", lambda: player.seek(max(0.0, player.time - 1 / session.project.fps)))
        self.play = QPushButton()
        self.play.setObjectName("round")
        self.play.setFixedSize(40, 40)
        self.play.setIconSize(QSize(16, 16))
        self.play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play.setToolTip("Play / pause  (Space)")
        self.play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.play.clicked.connect(player.toggle)
        self._play_icon, self._pause_icon = icons.icon("play", "white", 16), icons.icon("pause", "white", 16)
        self.play.setIcon(self._play_icon)
        self.forward = tool("next", "One frame forward  (→)", lambda: player.seek(player.time + 1 / session.project.fps))
        self.to_end = tool("next", "Go to the end", lambda: player.seek(max(0.0, session.project.duration() - 1 / session.project.fps)))
        for b in (self.to_start, self.to_end):  # still available as methods, not shown (the design has frame steps only)
            b.hide()

        self.time_label = QLabel()
        self.time_label.setObjectName("transportTime")
        self.total_label = QLabel()
        self.total_label.setObjectName("transportTime")
        self.total_label.setStyleSheet(f"color: {theme.MUTED};")

        def chip(text: str, tip: str = "", checkable: bool = False) -> QPushButton:
            b = QPushButton(text)
            b.setObjectName("toolToggle" if checkable else "toolChip")
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            return b

        top = QFrame()
        top.setObjectName("previewTop")
        top.setFixedHeight(40)
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(14, 0, 14, 0)
        top_row.setSpacing(8)

        self.fit_button = chip("", "Format, preview zoom and the title-safe frame")
        fit_menu = QMenu(self.fit_button)
        fit_menu.addSection("Preview zoom")
        for label, zoom in (("Fit", 1.0), ("75 %", 0.75), ("50 %", 0.5)):
            fit_menu.addAction(label).triggered.connect(lambda _=False, l=label, z=zoom: self._set_zoom(l, z))
        fit_menu.addSeparator()
        self.safe_button = fit_menu.addAction("Show safe area")
        self.safe_button.setCheckable(True)
        self.safe_button.toggled.connect(self._set_safe)
        fit_menu.addSeparator()
        fit_menu.addAction("Size, frame rate and background…").triggered.connect(self._composition)
        self.fit_button.setMenu(fit_menu)
        self.quality_button = chip("Quality: Auto  ▾", "Preview resolution: lower it to keep heavy edits playing smoothly. "
                                                       "Heavy effects draw smaller while playing; the export is always full quality.")
        quality_menu = QMenu(self.quality_button)
        for label in QUALITIES:
            quality_menu.addAction(label).triggered.connect(lambda _=False, l=label: self._set_quality(l))
        self.quality_button.setMenu(quality_menu)
        self.grid_button = chip("Grid", "Rule of thirds, center lines and a fine grid. Layers snap to the center and the edges while "
                                        "you drag them (hold Ctrl to move freely).", True)
        self.grid_button.toggled.connect(self._set_grid)
        self.path_button = chip("Motion path", "The path of the selected layer's animated position, with its keyframes", True)
        self.path_button.setChecked(True)
        self.path_button.toggled.connect(self._set_path)
        self.handles_button = chip("Handles", "Move, scale and rotate the selected layer right in the picture. The yellow cross-hair "
                                              "is the anchor point (Alt + drag it to move the pivot without moving the picture). "
                                              "Shift: keep to one axis / rotate in 15° steps.", True)
        self.handles_button.setChecked(True)
        self.handles_button.toggled.connect(self._set_handles)
        top_row.addWidget(self.fit_button)
        top_row.addWidget(self.quality_button)
        top_row.addStretch(1)
        top_row.addWidget(self.grid_button)
        top_row.addWidget(self.path_button)
        top_row.addWidget(self.handles_button)

        bar = QFrame()
        bar.setObjectName("transportBar")
        bar.setFixedHeight(46)
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 0, 14, 0)
        row.setSpacing(12)
        row.addStretch(1)
        row.addWidget(self.time_label)
        for b in (self.to_start, self.back, self.play, self.forward, self.to_end):
            row.addWidget(b)
        row.addWidget(self.total_label)
        row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(self.preview, 1)
        layout.addWidget(bar)

        player.time_changed.connect(self._update_labels)
        player.playing_changed.connect(lambda playing: self.play.setIcon(self._pause_icon if playing else self._play_icon))
        session.changed.connect(self._update_labels)
        self._update_labels()

    def set_pro(self, on: bool) -> None:
        """Pro mode shows the grid and the motion path buttons."""
        self.grid_button.setVisible(on)
        self.path_button.setVisible(on)
        if not on:
            self.grid_button.setChecked(False)
        self.preview.motion_path = on and self.path_button.isChecked()
        self.preview.update()

    def _composition(self) -> None:
        from .dialogs import CompositionDialog
        CompositionDialog(self.session, self.window()).exec()

    def _set_zoom(self, _label: str, zoom: float) -> None:
        self.preview.zoom = zoom
        self.preview.update()

    def _set_quality(self, label: str) -> None:
        self.quality_button.setText(f"Quality: {label}  ▾")
        self.session.player.set_quality(label)

    def _set_grid(self, on: bool) -> None:
        self.preview.grid = on
        self.preview.update()

    def _set_path(self, on: bool) -> None:
        self.preview.motion_path = on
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
        self.time_label.setText(now)
        self.total_label.setText(total)
        self.play.setEnabled(project.duration() > 0)
        self.fit_button.setText(f"{format_label(project.width, project.height)}  ▾")
