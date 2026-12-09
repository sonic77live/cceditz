"""The timeline: ruler, lanes with clips, keyframe rows and the playhead."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QKeyEvent, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from .. import animation as an
from .. import edit_ops as ops
from .. import fxlooks, remap, shapes
from ..waveform import CACHE as WAVEFORMS, PEAKS_PER_SECOND
import numpy as np
from ..frames import snap_to_frame, timecode
from ..model import Clip, Key
from ..session import Session
from . import theme
from .. import stills

ASSET_MIME = "application/x-cceditz-asset"

BEAT_STRIP = 4    # the top of the ruler: bars, parts and breaks of the music as tiny marks
RULER_H = 24
LANE_H = 38
GAP = 0
CLIP_INSET = 5    # a clip is drawn 28 px tall, centered in its 38 px lane
KEY_ROW_H = 24
HANDLE = 8       # width in pixels of the trim handles at both ends of a clip
SNAP_PX = 8      # how close (in pixels) something must be to snap to it
KIND_COLORS = theme.CLIP_COLORS
TEXT_COLOR = theme.CLIP_COLORS["text"]
GUTTER = 150     # width of the lane labels on the left
BEAT_COLOR = QColor(252, 211, 77, 56)
MARKER_COLOR = QColor("#ff9f43")
WORK_COLOR = QColor(76, 201, 255)


@dataclass
class _Drag:
    kind: str  # scrub | move | trim_start | trim_end | key | band | keyband
    clip: Clip | None = None
    y0: float = 0.0
    lane0: int = 0
    group: list = field(default_factory=list)  # clips moving together: (clip, start, lane)
    base: list = field(default_factory=list)   # ids that stay selected while a selection rectangle is drawn
    moved: bool = False
    pressed: str = ""
    x0: float = 0.0
    start: float = 0.0
    duration: float = 0.0
    source_in: float = 0.0
    prev_start: float = 0.0
    moving: list = field(default_factory=list)  # keys being dragged: (key, original time)
    speed0: object = None  # the speed animation when a trim started
    map0: object = None    # the time-remap curve when a trim started
    first: float = 0.0
    last: float = 0.0


class TimelineCanvas(QWidget):
    keys_selected = Signal(int)  # how many keyframes are selected

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.pps = 80.0           # pixels per second
        self.show_keys = True     # the keyframe rows under the lanes
        self.band: QRectF | None = None  # the selection rectangle while it is drawn
        self.scroll_x = 0.0
        self.scroll_y = 0.0       # lanes scroll vertically when there are more than fit
        self.ghost: tuple[int, float, float] | None = None  # (lane, start, duration) while dragging media over
        self.snap_line: float | None = None
        self.selected_keys: set[str] = set()
        self._drag: _Drag | None = None
        self.clipboard: list[Clip] = []   # copied clips (Ctrl+C), pasted at the playhead with Ctrl+V
        self.effects_clipboard: Clip | None = None
        self.key_clipboard: list = []  # copied keyframes: (property label, time after the first key, value, ease)
        self.key_clipboard_active = False  # True after copying keyframes, False after copying clips

        self.setMinimumHeight(RULER_H + 5 * (LANE_H + GAP) + 24)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # While playing, everything but the playhead is drawn once into a picture and reused: redrawing every clip and
        # waveform for every frame would steal time from the sound and the preview.
        self._still: QPixmap | None = None
        self._still_key: tuple | None = None

        session.changed.connect(self._invalidate)
        session.live_changed.connect(self._invalidate)
        session.selection_changed.connect(self._selection_changed)
        session.player.time_changed.connect(self._time_changed)
        WAVEFORMS.ready.connect(lambda _path: self._invalidate())

    def _invalidate(self) -> None:
        self._still = None
        self.update()

    def event(self, e) -> bool:
        if e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.KeyPress, QEvent.Type.Drop,
                        QEvent.Type.Wheel, QEvent.Type.DragMove):
            self._still = None  # (anything the user does may change how the lanes look)
        return super().event(e)

    # --- coordinates ----------------------------------------------------------------------------

    @property
    def project(self):
        return self.session.project

    @property
    def playhead(self) -> float:
        return self.session.player.time

    def _offset(self) -> float:
        return GUTTER + 4  # second 0 starts right after the lane names

    def x_of(self, sec: float) -> float:
        return self._offset() + sec * self.pps - self.scroll_x

    def sec_at(self, x: float) -> float:
        return (x + self.scroll_x - self._offset()) / self.pps

    def time_at(self, x: float) -> float:
        return max(0.0, self.sec_at(x))

    def _frame(self, sec: float) -> float:
        return snap_to_frame(sec, self.project.fps)

    def _lanes_top(self) -> float:
        return RULER_H + 4 - self.scroll_y

    def _key_lane(self) -> int:
        """The lane of the selected clip, under which its keyframe rows are shown (-1: no rows)."""
        clip = self.session.selected_clip
        if clip is None or not self._animated_rows():
            return -1
        if self._drag is not None and self._drag.kind in ("move", "trim_start", "trim_end"):
            return self._drag.lane0  # (while the clip is dragged to another lane, the lanes must not shift under the pointer)
        return self.project.lane_of(clip.id)

    def _key_h(self) -> float:
        """Height of the keyframe block (like the property rows under a layer in After Effects); 0 when there is none."""
        rows = len(self._animated_rows())
        return rows * KEY_ROW_H + 8 if rows and self._key_lane() >= 0 else 0.0

    def lane_top(self, lane: int) -> float:
        extra = self._key_h() if lane > self._key_lane() >= 0 else 0.0
        return self._lanes_top() + lane * (LANE_H + GAP) + extra

    def _lane_pos(self, y: float) -> tuple[int, float]:
        """(lane, offset inside the lane's slot) for a y position; the keyframe block counts as part of its lane's slot."""
        y -= self._lanes_top()
        key_lane, key_h = self._key_lane(), self._key_h()
        if key_lane >= 0 and key_h:
            block_top = (key_lane + 1) * (LANE_H + GAP)
            if y >= block_top + key_h:
                y -= key_h
            elif y >= block_top:
                return key_lane, LANE_H + GAP  # inside the block: not on a clip
        return int(y // (LANE_H + GAP)), y % (LANE_H + GAP)

    def lane_at(self, y: float) -> int:
        lane = self._lane_pos(y)[0]
        return min(len(self.project.tracks) - 1, max(0, lane))

    def _content_h(self) -> float:
        return len(self.project.tracks) * (LANE_H + GAP) + self._key_h() + 8

    def clamp_scroll_y(self) -> None:
        room = self.height() - RULER_H - 4
        self.scroll_y = min(max(0.0, self._content_h() - room), max(0.0, self.scroll_y))

    def _tolerance(self) -> float:
        return SNAP_PX / self.pps

    def _keys_top(self) -> float:
        return self.lane_top(max(0, self._key_lane())) + LANE_H + 4

    # --- looking up what is under the mouse --------------------------------------------------------

    def _clip_at(self, x: float, y: float) -> tuple[Clip, str] | None:
        lane, offset = self._lane_pos(y)
        if not 0 <= lane < len(self.project.tracks) or offset > LANE_H:
            return None
        for clip in reversed(self.project.tracks[lane].clips):
            x0, x1 = self.x_of(clip.start), self.x_of(clip.end)
            if x0 <= x <= x1:
                if x1 - x0 > 3 * HANDLE and x - x0 < HANDLE:
                    return clip, "trim_start"
                if x1 - x0 > 3 * HANDLE and x1 - x < HANDLE:
                    return clip, "trim_end"
                return clip, "move"
        return None

    def _animated_rows(self):
        clip = self.session.selected_clip
        if clip is None or not self.show_keys:
            return []
        return [(ref.label, ref.prop) for ref in an.clip_refs(clip)]  # transform, effects and masks

    def _key_at(self, x: float, y: float):
        clip = self.session.selected_clip
        for row, (_, prop) in enumerate(self._animated_rows()):
            cy = self._keys_top() + row * KEY_ROW_H + KEY_ROW_H / 2
            for key in prop.keys:
                if abs(x - self.x_of(clip.start + key.time)) <= 7 and abs(y - cy) <= 9:
                    return key
        return None

    # --- painting ------------------------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        scrubbing = self._drag is not None and self._drag.kind == "scrub"
        quiet = (self._drag is None or scrubbing) and self.band is None and not self.ghost and self.snap_line is None
        if (self.session.player.playing or scrubbing) and quiet:
            ratio = self.devicePixelRatioF()
            key = (self.width(), self.height(), self.scroll_x, self.scroll_y, self.pps, ratio)
            if self._still is None or self._still_key != key:
                self._still = QPixmap(int(self.width() * ratio), int(self.height() * ratio))
                self._still.setDevicePixelRatio(ratio)
                self._still_key = key
                q = QPainter(self._still)
                self._paint_all(q, playhead=False)
                q.end()
            p.drawPixmap(0, 0, self._still)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_playhead(p)
            return
        self._paint_all(p, playhead=True)

    def _paint_all(self, p: QPainter, playhead: bool) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        p.fillRect(self.rect(), QColor(theme.LANE))
        self.clamp_scroll_y()

        for lane in range(len(self.project.tracks)):
            ghost = self.ghost is not None and self.ghost[0] == lane
            p.fillRect(QRectF(0, self.lane_top(lane), w, LANE_H), QColor(255, 255, 255, 18) if ghost else QColor(theme.LANE))
        zero = self.x_of(0)
        if zero > 0:  # the area before second 0 is darker
            p.fillRect(QRectF(0, self._lanes_top(), zero, self._content_h() - 8), QColor(0, 0, 0, 90))

        self._paint_beats(p)
        self._paint_markers_and_work_area(p)
        fm = QFontMetrics(p.font())
        selected = set(self.session.selected_ids)
        for lane, track in enumerate(self.project.tracks):
            for clip in track.clips:
                self._paint_clip(p, fm, clip, lane, clip.id in selected)

        self._paint_keys(p)
        self._paint_gutter(p)
        if self.band is not None:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)  # a crisp one-pixel marquee, like After Effects
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.setBrush(QColor(255, 255, 255, 36))
            p.drawRect(self.band.adjusted(0.5, 0.5, -0.5, -0.5))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self.ghost:
            lane, start, duration = self.ghost
            p.setPen(QPen(QColor("white"), 2, Qt.PenStyle.DashLine))
            p.setBrush(QColor(255, 255, 255, 64))
            p.drawRoundedRect(QRectF(self.x_of(start), self.lane_top(lane) + CLIP_INSET, duration * self.pps, LANE_H - 2 * CLIP_INSET), 6, 6)
        if self.snap_line is not None:
            p.setPen(QPen(QColor("#fcd34d"), 1))
            p.drawLine(QPointF(self.x_of(self.snap_line), RULER_H), QPointF(self.x_of(self.snap_line), self.lane_top(len(self.project.tracks))))

        self._paint_ruler(p)
        self._paint_beat_ticks(p)
        self._paint_ruler_marks(p)
        if playhead:
            self._paint_playhead(p)

    def _lane_name(self, lane: int) -> tuple[str, str]:
        """What a lane holds, from its clips: a name and the color of that kind."""
        counts: dict[str, int] = {}
        for clip in self.project.tracks[lane].clips:
            asset = self.project.asset(clip.asset_id) if clip.type == "media" else None
            kind = clip.type if clip.type != "media" else (asset.kind if asset else "video")
            counts[kind] = counts.get(kind, 0) + 1
        if not counts:
            return f"Lane {lane + 1}", theme.LINE_STRONG
        kind = max(counts, key=counts.get)
        names = {"video": "Video", "audio": "Music", "image": "Video", "text": "Text", "adjust": "Effect layer", "solid": "Solid",
                 "null": "Null", "shape": "Shape"}
        name = names.get(kind, kind.title())
        if name == "Video":  # Video 1 is the bottom one, as in other editors
            below = sum(1 for other in range(lane + 1, len(self.project.tracks)) if self._lane_kind(other) in ("video", "image"))
            name = f"Video {below + 1}"
        return name, KIND_COLORS.get(kind, theme.LINE_STRONG)

    def _lane_kind(self, lane: int) -> str:
        counts: dict[str, int] = {}
        for clip in self.project.tracks[lane].clips:
            asset = self.project.asset(clip.asset_id) if clip.type == "media" else None
            kind = clip.type if clip.type != "media" else (asset.kind if asset else "video")
            counts[kind] = counts.get(kind, 0) + 1
        return max(counts, key=counts.get) if counts else ""

    def _paint_gutter(self, p: QPainter) -> None:
        """The lane names on the left, over the lanes."""
        top, bottom = self._lanes_top(), self.height()
        p.fillRect(QRectF(0, 0, GUTTER, bottom), QColor(theme.SURFACE))
        font = p.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        for lane in range(len(self.project.tracks)):
            name, color = self._lane_name(lane)
            y = self.lane_top(lane)
            p.setPen(QPen(QColor(theme.RAISED), 1))
            p.drawLine(QPointF(0, y + LANE_H - 0.5), QPointF(GUTTER, y + LANE_H - 0.5))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(12, y + LANE_H / 2 - 4, 8, 8), 2, 2)
            p.setPen(QColor(theme.SOFT))
            p.drawText(QRectF(28, y, GUTTER - 32, LANE_H), Qt.AlignmentFlag.AlignVCenter, name)
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawLine(QPointF(GUTTER - 0.5, 0), QPointF(GUTTER - 0.5, bottom))
        rows = self._animated_rows()
        if rows and self._key_lane() >= 0:  # the property names of the selected clip, under its lane
            top = self._keys_top()
            p.fillRect(QRectF(0, top - 4, GUTTER - 1, self._key_h()), QColor(theme.SURFACE))
            small = p.font()
            small.setPixelSize(11)
            p.setFont(small)
            metrics = QFontMetrics(small)
            for row, (label, _) in enumerate(rows):
                cy = top + row * KEY_ROW_H + KEY_ROW_H / 2
                p.setPen(QColor(theme.MUTED))
                p.drawText(QPointF(16, cy + 4), metrics.elidedText(label, Qt.TextElideMode.ElideMiddle, GUTTER - 22))
            font.setPixelSize(12)
            p.setFont(font)

    def _paint_beats(self, p: QPainter) -> None:
        """A faint line through all lanes at every beat of the music (analyzed in the Beats tab)."""
        beats = ops.project_beats(self.project)
        if len(beats) < 2:
            return
        xs = self._offset() + beats * self.pps - self.scroll_x
        if (xs[-1] - xs[0]) / len(xs) < 5:  # zoomed out too far: lines would only be a smear
            return
        top, bottom = self.lane_top(0), self.lane_top(len(self.project.tracks)) - GAP
        p.setPen(QPen(BEAT_COLOR, 1))
        for x in xs[(xs > -1) & (xs < self.width() + 1)]:
            p.drawLine(QPointF(x, top), QPointF(x, bottom))

    def _paint_clip(self, p: QPainter, fm: QFontMetrics, clip: Clip, lane: int, selected: bool) -> None:
        asset = self.project.asset(clip.asset_id) if clip.type == "media" else None
        if clip.type in ("solid", "shape"):
            color = QColor(clip.color)
        else:
            color = QColor(KIND_COLORS.get(clip.type if clip.type != "media" else (asset.kind if asset else ""), "#6b7280"))
        rect = QRectF(self.x_of(clip.start), self.lane_top(lane), clip.duration * self.pps, LANE_H)
        if rect.right() < 0 or rect.left() > self.width():
            return
        body = rect.adjusted(1, CLIP_INSET, -1, -CLIP_INSET)
        music = asset is not None and asset.kind == "audio"
        if not clip.visible:  # hidden layers are dimmed
            color.setAlpha(80)
        if music:  # music: a dark green bar with its waveform
            p.setPen(QPen(QColor("#0e9f77"), 1))
            p.setBrush(QColor("#0b3d30"))
            p.drawRoundedRect(body.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(body, 6, 6)
        if clip.type == "null":  # a dashed outline: an invisible helper
            p.setPen(QPen(QColor(255, 255, 255, 150), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body.adjusted(1, 1, -1, -1), 5, 5)
        if music:
            self._paint_waveform(p, clip, asset, body)
        if selected:
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(body.adjusted(-1, -1, 1, 1), 7, 7)
        if clip.type == "text":
            name = "T " + (clip.name or clip.text.replace("\n", " "))
        elif clip.type in ("solid", "adjust", "null", "shape"):
            name = ops.clip_label(self.project, clip)
        else:
            name = ops.clip_label(self.project, clip)
            if remap.has_map(clip):
                name += " · remap"
            elif not remap.is_plain(clip):
                speed = clip.transform.speed
                name += f" · {speed.value:g}%" + ("↘" if speed.value < 100 else "↗") if not speed.keys else " · ramp"
        if clip.locked:
            name = "(locked) " + name
        if clip.muted:
            name += "   [muted]"
        if not clip.visible:
            name = "(hidden) " + name
        if clip.solo:
            name += "   S"
        if clip.parent and self.project.find_clip(clip.parent) is not None:
            name += "   child of " + ops.clip_label(self.project, self.project.find_clip(clip.parent))
        if clip.matte != "none" and self.project.find_clip(clip.matte_id) is not None:
            name += "   [matte]"
        if clip.motion_blur > 0.5:
            name += "   [blur]"
        if any(an.has_expression(p) for p in clip.transform.props()):
            name += "   [wiggle/loop]"
        badge = len([e for e in clip.effects if e.enabled])
        if music:
            return  # the waveform is the label
        font = p.font()
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        label_width = max(0.0, body.width() - 20 - (30 if badge else 0))
        text_rect = QRectF(body.left() + 10, body.top(), label_width, body.height())
        elided = fm.elidedText(name, Qt.TextElideMode.ElideRight, int(label_width))
        p.setPen(QColor("white"))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        if badge and rect.width() > 60:
            pill = QRectF(body.right() - 32, body.center().y() - 7, 26, 14)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 110))
            p.drawRoundedRect(pill, 7, 7)
            p.setPen(QColor("white"))
            small = QFont(font)
            small.setPixelSize(9)
            small.setWeight(QFont.Weight.Bold)
            p.setFont(small)
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, f"fx{badge}")

    def _paint_waveform(self, p: QPainter, clip: Clip, asset, body: QRectF) -> None:
        peaks = WAVEFORMS.peaks(asset.path)
        if peaks is None or len(peaks) < 2:
            return
        left, right = max(body.left(), 0.0), min(body.right(), float(self.width()))
        if right - left < 2:
            return
        xs = np.arange(int(left) + 8, int(right) - 6, 3.0)
        if not len(xs):
            return
        local = np.clip((xs - body.left()) / self.pps, 0, clip.duration)
        index = ((clip.source_in + remap.source_offset(clip, local)) * PEAKS_PER_SECOND).astype(int)
        index = np.clip(index, 0, len(peaks) - 1)
        heights = np.maximum(peaks[index], 0.12)
        mid = body.center().y()
        amp = body.height() / 2 - 3
        p.setPen(QPen(QColor("#34d399"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        top = mid - heights * amp
        bottom = mid + heights * amp
        p.drawLines([QLineF(x, a, x, b) for x, a, b in zip(xs.tolist(), top.tolist(), bottom.tolist())])  # (one call, not hundreds)

    def _paint_keys(self, p: QPainter) -> None:
        clip = self.session.selected_clip
        rows = self._animated_rows()
        if clip is None or not rows:
            return
        top = self._keys_top()
        p.fillRect(QRectF(GUTTER, top - 4, self.width(), self._key_h()), QColor(theme.BG))
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawLine(QPointF(0, top - 4), QPointF(self.width(), top - 4))
        p.drawLine(QPointF(0, top - 4 + self._key_h()), QPointF(self.width(), top - 4 + self._key_h()))
        for row, (label, prop) in enumerate(rows):
            cy = top + row * KEY_ROW_H + KEY_ROW_H / 2
            p.fillRect(QRectF(self.x_of(clip.start), cy - KEY_ROW_H / 2 + 3, clip.duration * self.pps, KEY_ROW_H - 6), QColor(255, 255, 255, 14))
            for key in prop.keys:
                self._paint_key(p, self.x_of(clip.start + key.time), cy, key.ease, key.id in self.selected_keys)

    @staticmethod
    def _paint_key(p: QPainter, x: float, y: float, ease: str, selected: bool) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BEAT) if selected else QColor(theme.ACCENT_HOVER))
        r = 5.5
        if ease not in ("linear", "hold"):  # any eased key is round; the shape tells linear (diamond) and hold (square) apart
            p.drawEllipse(QPointF(x, y), r, r)
        elif ease == "hold":
            p.drawRect(QRectF(x - r + 1, y - r + 1, 2 * r - 2, 2 * r - 2))
        else:
            p.drawPolygon(QPolygonF([QPointF(x, y - r - 1), QPointF(x + r + 1, y), QPointF(x, y + r + 1), QPointF(x - r - 1, y)]))

    def _paint_ruler(self, p: QPainter) -> None:
        p.fillRect(QRectF(0, 0, self.width(), RULER_H), QColor(theme.SURFACE))
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawLine(QPointF(0, RULER_H - 0.5), QPointF(self.width(), RULER_H - 0.5))
        step = next((s for s in (1, 2, 5, 10, 30, 60, 120, 300) if s * self.pps >= 60), 600)
        small = p.font()
        small.setFamily(theme.MONO_FONT)
        small.setPixelSize(10)
        small.setWeight(QFont.Weight.Medium)
        p.setFont(small)
        p.setPen(QColor(theme.MUTED))
        n = max(0, math.ceil(self.sec_at(GUTTER - 40) / step))
        while self.x_of(n * step) < self.width():
            x = self.x_of(n * step)
            sec = n * step
            p.drawText(QPointF(x + 2, 15), f"{sec // 60}:{sec % 60:02d}")
            n += 1
        p.fillRect(QRectF(0, 0, GUTTER, RULER_H), QColor(theme.SURFACE))
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.drawLine(QPointF(GUTTER - 0.5, 0), QPointF(GUTTER - 0.5, RULER_H))

    def _paint_markers_and_work_area(self, p: QPainter) -> None:
        """Faint lines through the lanes at the markers, and the work area (what plays and exports) lit up."""
        project = self.project
        top, bottom = self.lane_top(0), self.lane_top(len(project.tracks)) - GAP
        if project.work_out > project.work_in + 1e-6:
            x0, x1 = self.x_of(project.work_in), self.x_of(project.work_out)
            p.fillRect(QRectF(0, top, max(0.0, x0), bottom - top), QColor(0, 0, 0, 90))
            p.fillRect(QRectF(max(0.0, x1), top, self.width(), bottom - top), QColor(0, 0, 0, 90))
        p.setPen(QPen(QColor(255, 159, 67, 70), 1))
        for m in project.markers:
            x = self.x_of(m)
            if 0 <= x <= self.width():
                p.drawLine(QPointF(x, top), QPointF(x, bottom))

    def _paint_ruler_marks(self, p: QPainter) -> None:
        project = self.project
        if project.work_out > project.work_in + 1e-6:
            x0, x1 = self.x_of(project.work_in), self.x_of(project.work_out)
            p.fillRect(QRectF(x0, RULER_H - 4, x1 - x0, 4), QColor(WORK_COLOR))
            for x in (x0, x1):
                p.fillRect(QRectF(x - 1, 0, 2, RULER_H), QColor(WORK_COLOR))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(MARKER_COLOR)
        for m in project.markers:
            x = self.x_of(m)
            if -8 <= x <= self.width() + 8:
                p.drawPolygon(QPolygonF([QPointF(x - 5, 0), QPointF(x + 5, 0), QPointF(x, 9)]))

    def _paint_beat_ticks(self, p: QPainter) -> None:
        """Marks along the bottom of the ruler: beats (yellow), hits (red) and accents (blue). Bars, parts and breaks of the
        song are tiny marks along its top."""
        p.setPen(Qt.PenStyle.NoPen)
        for kind, color, width, height in (("beats", theme.BEAT, 1, 4), ("accents", theme.ACCENT_MARK, 3, 7), ("hits", theme.HIT, 3, 7)):
            marks = ops.project_beats(self.project, kind)
            if not len(marks):
                continue
            xs = self._offset() + marks * self.pps - self.scroll_x
            p.setBrush(QColor(color))
            for x in xs[(xs > GUTTER) & (xs < self.width())]:
                p.drawRect(QRectF(x - width / 2, RULER_H - 1 - height, width, height))
        for row, (kind, color) in enumerate((("bars", "#ffffff"), ("parts", "#b36bff"), ("breaks", theme.DANGER))):
            marks = ops.project_beats(self.project, kind)
            if not len(marks):
                continue
            xs = self._offset() + marks * self.pps - self.scroll_x
            p.setPen(QPen(QColor(color), 1))
            for x in xs[(xs > GUTTER) & (xs < self.width())]:
                p.drawLine(QPointF(x, 0), QPointF(x, BEAT_STRIP - 1))
            p.setPen(Qt.PenStyle.NoPen)

    def _paint_playhead(self, p: QPainter) -> None:
        x = self.x_of(self.playhead)
        if x < GUTTER - 8:
            return
        accent = QColor(theme.ACCENT)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRect(QRectF(x - 1, 0, 2, self.height()))
        p.drawRoundedRect(QRectF(x - 7, 0, 14, 12), 3, 3)

    # --- time and selection changes ----------------------------------------------------------------------

    def _selection_changed(self) -> None:
        self.selected_keys.clear()
        self.keys_selected.emit(0)
        self.update()

    def _time_changed(self, _time: float) -> None:
        if self.session.player.playing:  # keep the playhead in view while playing
            x = self.x_of(self.playhead)
            if x < 0 or x > self.width():
                self.scroll_x = max(0.0, self.playhead * self.pps - 40)
        self.update()

    def set_zoom(self, pps: float, anchor_x: float | None = None) -> None:
        pps = min(300.0, max(10.0, pps))
        anchor = self.width() / 2 if anchor_x is None else anchor_x
        sec = self.sec_at(anchor)
        self.pps = pps
        self.scroll_x = max(0.0, self._offset() + sec * pps - anchor)
        self.update()

    # --- mouse -----------------------------------------------------------------------------------------------

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        if e.button() != Qt.MouseButton.LeftButton:
            return
        x, y = e.position().x(), e.position().y()
        if y < RULER_H:
            self._drag = _Drag("scrub")
            self.session.player.scrubbing = True
            self.session.player.seek(self._frame(self.time_at(x)))
            return

        key = self._key_at(x, y)
        if key is not None:
            self._start_key_drag(key, x, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return

        additive = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        rows = self._animated_rows()
        if rows and self._keys_top() - 3 <= y < self._keys_top() + len(rows) * KEY_ROW_H:  # between keyframes:
            base = set(self.selected_keys) if additive else set()                              # a rectangle selects keyframes
            if not additive:
                self.selected_keys = set()
                self.keys_selected.emit(0)
            self._drag = _Drag("keyband", x0=x, y0=y, base=base)
            self.update()
            return
        hit = self._clip_at(x, y)
        if hit is None:  # empty space: draw a selection rectangle
            base = self.session.selected_ids if additive else []
            if not additive and y < self.lane_top(len(self.project.tracks)):
                self.session.select(None)
            self._drag = _Drag("band", x0=x, y0=y, base=base)
            return
        clip, part = hit
        if clip.locked and not additive:  # a locked layer is only selected, never dragged
            self.session.select(clip.id)
            return
        if additive:  # Ctrl or Shift: add the clip to the selection or take it out
            self.session.toggle(clip.id)
            return
        ids = self.session.selected_ids
        if part == "move" and clip.id in ids and len(ids) > 1:
            self.session.select_many([*[i for i in ids if i != clip.id], clip.id])  # drag them all, this one leads
        else:
            self.session.select(clip.id)
        group = [(c, c.start, self.project.lane_of(c.id)) for c in self.session.selected_clips if not c.locked] if part == "move" else []
        self._drag = _Drag(part, clip, x0=x, y0=y, start=clip.start, duration=clip.duration,
                           source_in=clip.source_in, prev_start=clip.start, speed0=copy.deepcopy(clip.transform.speed),
                           map0=copy.deepcopy(clip.transform.time_map),
                           lane0=self.project.lane_of(clip.id), group=group, pressed=clip.id)

    def mouseMoveEvent(self, e) -> None:
        x, y = e.position().x(), e.position().y()
        if self._drag is None:
            hit = self._clip_at(x, y)
            shape = (Qt.CursorShape.SizeHorCursor if hit and hit[1] != "move" or self._key_at(x, y) is not None
                     else Qt.CursorShape.ArrowCursor)
            if self.cursor().shape() != shape:
                self.setCursor(shape)
            return
        drag = self._drag
        if drag.kind == "scrub":
            self.session.player.seek(self._frame(self.time_at(x)))
            return
        if drag.kind == "band":
            self._band(drag, x, y)
            return
        if drag.kind == "keyband":
            self._key_band(drag, x, y)
            return
        if abs(x - drag.x0) > 3 or abs(y - drag.y0) > 3:
            drag.moved = True
        dx = (x - drag.x0) / self.pps
        if drag.kind == "move" and len(drag.group) > 1:
            self._move_group(drag, dx, y)
        elif drag.kind == "move":
            self._move(drag, dx, y)
        elif drag.kind == "trim_end":
            self._trim_end(drag, dx)
        elif drag.kind == "trim_start":
            self._trim_start(drag, dx)
        elif drag.kind == "key":
            self._move_keys(drag, dx)
        self.session.touch()

    def mouseReleaseEvent(self, e) -> None:
        drag, self._drag = self._drag, None
        if drag is not None and drag.kind == "scrub":
            player = self.session.player
            player.scrubbing = False
            player.time_changed.emit(player.time)  # (the panels show the values where the playhead was let go)
        self.snap_line = None
        self.band = None
        if drag is not None and drag.kind == "move" and len(drag.group) > 1 and not drag.moved:
            self.session.select(drag.pressed)  # a click on one of several selected clips selects just that one
        elif drag is not None and drag.kind not in ("scrub", "band", "keyband"):
            self.session.commit()
        elif drag is not None and drag.kind == "move" and drag.moved:
            self.session.commit()
        self.update()

    # --- dragging clips --------------------------------------------------------------------------------------------

    def _move(self, d: _Drag, dx: float, y: float) -> None:
        project, clip = self.project, d.clip
        want = max(0.0, self._frame(ops.snap_clip(project, d.start + dx, clip.duration, self.playhead, self._tolerance(), clip.id)))
        from_lane, to = project.lane_of(clip.id), self.lane_at(y)
        # Land in the nearest free spot; if the lane under the pointer has no room, stay in the current one.
        start = ops.fit(project, to, want, clip.duration, clip.id)
        if start is None:
            to = from_lane
            start = ops.fit(project, from_lane, want, clip.duration, clip.id)
            if start is None:
                start = clip.start
        clip.start = start
        self.snap_line = ops.touching(project, start, clip.duration, self.playhead, clip.id)
        ops.move_to_lane(project, clip, to)
        project.fit_lanes()

    def _move_group(self, d: _Drag, dx: float, y: float) -> None:
        """Moves all selected clips by the same time and the same number of lanes."""
        project = self.project
        ids = {c.id for c, _, _ in d.group}
        low = min(s for _, s, _ in d.group)
        high = max(s + c.duration for c, s, _ in d.group)
        snapped = ops.snap_clip(project, low + dx, high - low, self.playhead, self._tolerance(), ids)
        shift = max(-low, self._frame(snapped - low))
        lanes = self.lane_at(y) - d.lane0
        for lane_shift in (lanes, 0):
            placements = [(c, lane + lane_shift, s + shift) for c, s, lane in d.group]
            if ops.group_fits(project, placements):
                for clip, lane, start in placements:
                    clip.start = start
                    ops.move_to_lane(project, clip, lane)
                project.fit_lanes()
                self.snap_line = ops.touching(project, low + shift, high - low, self.playhead, ids)
                return

    def _band(self, d: _Drag, x: float, y: float) -> None:
        """The selection rectangle: selects the clips it touches (plus the ones kept with Ctrl or Shift)."""
        self.band = QRectF(min(x, d.x0), min(y, d.y0), abs(x - d.x0), abs(y - d.y0)).intersected(QRectF(self.rect()))
        hits = []
        for lane, track in enumerate(self.project.tracks):
            top = self.lane_top(lane)
            if top + LANE_H < self.band.top() or top > self.band.bottom():
                continue
            for clip in track.clips:
                if self.x_of(clip.end) >= self.band.left() and self.x_of(clip.start) <= self.band.right():
                    hits.append(clip.id)
        self.session.select_many([*d.base, *[h for h in hits if h not in d.base]])
        self.update()

    def _key_band(self, d: _Drag, x: float, y: float) -> None:
        """A rectangle over the keyframe rows: selects the keyframes inside it."""
        clip = self.session.selected_clip
        if clip is None:
            return
        self.band = QRectF(min(x, d.x0), min(y, d.y0), abs(x - d.x0), abs(y - d.y0))
        chosen = set(d.base)
        for row, (_, prop) in enumerate(self._animated_rows()):
            cy = self._keys_top() + row * KEY_ROW_H + KEY_ROW_H / 2
            for key in prop.keys:
                if self.band.contains(QPointF(self.x_of(clip.start + key.time), cy)):
                    chosen.add(key.id)
        if chosen != self.selected_keys:
            self.selected_keys = chosen
            self.keys_selected.emit(len(chosen))
        self.update()

    def nudge_keys(self, frames: int) -> None:
        """Moves the selected keyframes by whole frames (Alt+arrows)."""
        clip = self.session.selected_clip
        if clip is None or not self.selected_keys:
            return
        keys = [k for _, k in an.clip_all_keys(clip) if k.id in self.selected_keys]
        if not keys:
            return
        step = frames / self.project.fps
        delta = min(clip.duration - max(k.time for k in keys), max(-min(k.time for k in keys), step))
        for key in keys:
            key.time += delta
        an.clip_sort_keys(clip)
        self.session.commit()

    def copy_keys(self) -> bool:
        """Copies the selected keyframes (with their easing); Ctrl+V then pastes them at the playhead onto the same properties."""
        clip = self.session.selected_clip
        if clip is None or not self.selected_keys:
            return False
        picked = [(ref.label, k) for ref in an.clip_refs(clip) for k in ref.prop.keys if k.id in self.selected_keys]
        if not picked:
            return False
        first = min(k.time for _, k in picked)
        self.key_clipboard = [(label, k.time - first, k.value, k.ease) for label, k in picked]
        self.key_clipboard_active = True
        return True

    def paste_keys(self) -> bool:
        clip = self.session.selected_clip
        if clip is None or not self.key_clipboard:
            return False
        local = min(max(self.playhead - clip.start, 0.0), clip.duration)
        refs = {ref.label: ref for ref in an.clip_refs(clip, animated_only=False)}
        pasted = set()
        for label, dt, value, ease in self.key_clipboard:
            ref = refs.get(label)
            if ref is None or local + dt > clip.duration + 1e-9:
                continue
            existing = an.key_at(ref.prop, local + dt)
            if existing is not None:
                existing.value, existing.ease = value, ease
                pasted.add(existing.id)
            else:
                key = Key(local + dt, value, ease)
                ref.prop.keys.append(key)
                pasted.add(key.id)
        if not pasted:
            return False
        for ref in refs.values():
            ref.prop.keys.sort(key=lambda k: k.time)
            if any(k.id in pasted for k in ref.prop.keys):
                ref.commit()
        self.selected_keys = pasted
        self.keys_selected.emit(len(pasted))
        self.session.commit()
        return True

    def _trim_end(self, d: _Drag, dx: float) -> None:
        project, clip = self.project, d.clip
        _, next_start = ops.neighbours(project, clip)
        end = ops.nearest(project, d.start + d.duration + dx, self.playhead, self._tolerance(), clip.id)
        if end is None:
            end = d.start + d.duration + dx
        length = min(ops.max_length(project, clip), next_start - d.start, max(ops.min_length(project), end - d.start))
        clip.duration = self._frame(length)
        self.snap_line = ops.touching(project, clip.start, clip.duration, self.playhead, clip.id)

    def _trim_start(self, d: _Drag, dx: float) -> None:
        project, clip = self.project, d.clip
        prev_end, _ = ops.neighbours(project, clip)
        end_sec = d.start + d.duration
        can_extend = clip.type == "media" and (project.asset(clip.asset_id) or None) is not None and project.asset(clip.asset_id).kind != "image"
        start = ops.nearest(project, d.start + dx, self.playhead, self._tolerance(), clip.id)
        if start is None:
            start = d.start + dx
        start = min(end_sec - ops.min_length(project), max(prev_end, start))
        mapped = bool(d.map0 is not None and d.map0.keys)
        if can_extend and not mapped:  # (a time-remap curve just holds its first picture)
            rate = float(d.speed0.value if not d.speed0.keys else an.value_at(d.speed0, 0)) / 100
            room = d.source_in / rate if rate > 1e-9 else float("inf")
            start = max(start, d.start - room)  # cannot start before the file does
        start = self._frame(start)
        an.clip_shift(clip, d.prev_start - start)  # keyframes stay on the same picture content
        d.prev_start = start
        clip.start = start
        clip.duration = end_sec - start
        if can_extend and mapped:  # the curve says which part of the file is shown: cut its start off (or extend it)
            clip.transform.time_map = remap.trimmed_speed(d.map0, start - d.start)
            clip.source_in = max(0.0, float(remap.curve(d.map0, start - d.start)))
        elif can_extend:  # the file position moves with the speed of the clip
            clip.transform.speed = remap.trimmed_speed(d.speed0, start - d.start)
            clip.source_in = d.source_in + float(remap.integral(d.speed0, start - d.start))
        self.snap_line = ops.touching(project, clip.start, clip.duration, self.playhead, clip.id)

    # --- keyframes ------------------------------------------------------------------------------------------------------

    def _start_key_drag(self, key, x: float, shift: bool) -> None:
        clip = self.session.selected_clip
        if shift:
            self.selected_keys ^= {key.id}
        elif key.id not in self.selected_keys:
            self.selected_keys = {key.id}
        self.keys_selected.emit(len(self.selected_keys))
        moving = [(k, k.time) for _, k in an.clip_all_keys(clip) if k.id in self.selected_keys]
        if moving:
            times = [t for _, t in moving]
            self._drag = _Drag("key", clip, x0=x, moving=moving, first=min(times), last=max(times))
        self.update()

    def _move_keys(self, d: _Drag, dx: float) -> None:
        # Keys stay on whole frames and inside the clip.
        delta = min(d.clip.duration - d.last, max(-d.first, self._frame(dx)))
        for key, original in d.moving:
            key.time = original + delta
        an.clip_sort_keys(d.clip)

    # --- commands (also used by the toolbar) -------------------------------------------------------------------------------

    def split(self) -> None:
        if ops.split(self.project, self.playhead, self.session.selected_ids):
            self.session.commit()

    def _video_under_playhead(self):
        """The clip a still is made from: the selected video clip, or else the top video clip at the playhead."""
        project = self.project
        chosen = self.session.selected_clip
        if stills.can_freeze(project, chosen) and chosen.start <= self.playhead <= chosen.end:
            return chosen
        for clip in reversed(project.layers_bottom_up()):
            if stills.can_freeze(project, clip) and clip.start <= self.playhead < clip.end:
                return clip
        return None

    def add_still(self, freeze_rest: bool = False) -> None:
        """A still frame of the video at the playhead: on top of the edit, or (freeze_rest) in place of the rest of the clip."""
        clip = self._video_under_playhead()
        if clip is None:
            QMessageBox.information(self, "Still frame", "Put the playhead on a video clip (or select one) to make a still frame of it.")
            return
        try:
            new = stills.freeze_rest(self.project, clip, self.playhead) if freeze_rest else stills.still_on_top(self.project, clip, self.playhead)
        except (ValueError, OSError, RuntimeError) as error:
            QMessageBox.information(self, "Still frame", str(error))
            return
        self.session.select(new.id)
        self.session.commit()

    def add_solid(self) -> None:
        clip = ops.add_solid(self.project, self.playhead)
        if clip:
            self.session.select(clip.id)
            self.session.commit()

    def add_adjustment(self) -> None:
        clip = fxlooks.add_adjustment(self.project, self.playhead, max(1.0, min(5.0, self.project.duration() or 5.0)))
        if clip:
            self.session.select(clip.id)
            self.session.commit()

    def add_shape(self, kind: str) -> None:
        clip = ops.add_shape(self.project, self.playhead, kind)
        if clip:
            self.session.select(clip.id)
            self.session.commit()

    def add_null(self) -> None:
        clip = ops.add_null(self.project, self.playhead)
        if clip:
            self.session.select(clip.id)
            self.session.commit()

    def toggle_marker(self) -> None:
        ops.toggle_marker(self.project, self.playhead, self.project.fps)
        self.session.commit()

    def jump_marker(self, direction: int) -> None:
        half = 0.5 / self.project.fps
        marks = sorted(self.project.markers)
        target = next((m for m in (reversed(marks) if direction < 0 else marks)
                       if (m < self.playhead - half if direction < 0 else m > self.playhead + half)), None)
        if target is not None:
            self.session.player.seek(self._frame(target))

    def set_work_area(self, edge: str | None) -> None:
        """B / N: the work area starts / ends at the playhead. Without an edge it is cleared."""
        project = self.project
        now = self._frame(self.playhead)
        if edge == "in":
            project.work_in = now
            if project.work_out <= now + 1e-6:
                project.work_out = max(project.duration(), now + 1.0)
        elif edge == "out":
            project.work_out = now
            if project.work_in >= now - 1e-6:
                project.work_in = 0.0
        else:
            project.work_in = project.work_out = 0.0
        self.session.commit()

    def copy_selected(self) -> None:
        if self.copy_keys():  # keyframes are selected: they are what Ctrl+C copies
            return
        ids = self.session.selected_ids
        if ids:
            self.key_clipboard_active = False
            self.clipboard = ops.copy_clips(self.project, ids)
            self.effects_clipboard = copy.deepcopy(self.session.selected_clip) if self.session.selected_clip else None

    def paste(self, at: float | None = None) -> None:
        if at is None and self.key_clipboard_active and self.paste_keys():
            return
        pasted = ops.paste_clips(self.project, self.clipboard, self.playhead if at is None else at)
        if pasted:
            self.session.select_many([c.id for c in pasted])
            self.session.commit()

    def duplicate_selected(self) -> None:
        """Ctrl+D: a copy of the selected clips right after them."""
        chosen = self.session.selected_clips
        if not chosen:
            return
        copies = ops.copy_clips(self.project, [c.id for c in chosen])
        pasted = ops.paste_clips(self.project, copies, max(c.end for c in chosen))
        if pasted:
            self.session.select_many([c.id for c in pasted])
            self.session.commit()

    def paste_effects_to_selected(self) -> None:
        source = self.effects_clipboard
        targets = self.session.selected_clips
        if source is None or not targets or not source.effects:
            return
        ops.paste_effects(source, targets)
        self.session.commit()

    def contextMenuEvent(self, e) -> None:
        pos = e.pos()
        hit = self._clip_at(pos.x(), pos.y())
        if hit is not None and hit[0].id not in self.session.selected_ids:
            self.session.select(hit[0].id)
        has = bool(self.session.selected_ids)
        menu = QMenu(self)
        acts = {}
        for key, label, on in (("copy", "Copy\tCtrl+C", has), ("paste", "Paste at playhead\tCtrl+V", bool(self.clipboard)),
                               ("dup", "Duplicate\tCtrl+D", has),
                               ("pfx", "Paste effects of the copied clip", bool(self.effects_clipboard and self.effects_clipboard.effects) and has),
                               ("split", "Split at playhead\tS", has), ("del", "Delete\tDel", has)):
            acts[key] = menu.addAction(label)
            acts[key].setEnabled(on)
        menu.addSeparator()
        acts["marker"] = menu.addAction("Add / remove marker at playhead\tM")
        acts["win"] = menu.addAction("Work area starts here\tB")
        acts["wout"] = menu.addAction("Work area ends here\tN")
        acts["wclear"] = menu.addAction("Clear the work area\tShift+B")
        chosen = menu.exec(e.globalPos())
        actions = {"copy": self.copy_selected, "paste": self.paste, "dup": self.duplicate_selected,
                   "pfx": self.paste_effects_to_selected, "split": self.split, "del": self.delete_selected,
                   "marker": self.toggle_marker, "win": lambda: self.set_work_area("in"),
                   "wout": lambda: self.set_work_area("out"), "wclear": lambda: self.set_work_area(None)}
        for key, act in acts.items():
            if chosen is act:
                actions[key]()

    def add_text(self) -> None:
        clip = ops.add_text(self.project, self.playhead)
        if clip:
            self.session.select(clip.id)
            self.session.commit()

    def delete_selected(self) -> None:
        clip = self.session.selected_clip
        if clip is None:
            return
        if self.selected_keys:
            an.clip_remove_keys(clip, self.selected_keys, self.playhead - clip.start)
            self.selected_keys.clear()
            self.keys_selected.emit(0)
        else:
            for doomed in self.session.selected_ids:
                if not (self.project.find_clip(doomed) and self.project.find_clip(doomed).locked):
                    ops.remove_clip(self.project, doomed)
            self.session.select(None)
        self.session.commit()

    def set_ease(self, kind: str | None = None) -> None:
        """Sets the easing of the selected keys; without an argument it toggles easy ease on and off."""
        clip = self.session.selected_clip
        if clip is None or not self.selected_keys:
            return
        keys = [k for _, k in an.clip_all_keys(clip) if k.id in self.selected_keys]
        if kind is None:
            kind = "linear" if all(k.ease == "ease" for k in keys) else "ease"
        an.clip_set_ease(clip, self.selected_keys, kind)
        self.session.commit()

    def jump_to_key(self, direction: int) -> None:
        clip = self.session.selected_clip
        if clip is None:
            return
        half = 0.5 / self.project.fps
        times = [clip.start + t for t in an.clip_key_times(clip)]
        target = next((t for t in (reversed(times) if direction < 0 else times)
                       if (t < self.playhead - half if direction < 0 else t > self.playhead + half)), None)
        if target is not None:
            self.session.player.seek(self._frame(target))

    # --- keyboard ----------------------------------------------------------------------------------------------------------

    def keyPressEvent(self, e: QKeyEvent) -> None:
        key = e.key()
        if key == Qt.Key.Key_A and e.modifiers() == Qt.KeyboardModifier.ControlModifier:  # select every clip
            self.session.select_many([c.id for c in self.project.clips()])
            return
        if e.modifiers() == Qt.KeyboardModifier.ControlModifier and key in (Qt.Key.Key_C, Qt.Key.Key_V, Qt.Key.Key_D):
            {Qt.Key.Key_C: self.copy_selected, Qt.Key.Key_V: self.paste, Qt.Key.Key_D: self.duplicate_selected}[key]()
            return
        if e.modifiers() == (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier) and key == Qt.Key.Key_V:
            self.paste_effects_to_selected()
            return
        if e.modifiers() == Qt.KeyboardModifier.ShiftModifier and key == Qt.Key.Key_B:
            self.set_work_area(None)
            return
        if key == Qt.Key.Key_F9 and e.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            self.set_ease("ease_in")
            return
        if key == Qt.Key.Key_F9 and e.modifiers() == (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            self.set_ease("ease_out")
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and e.modifiers() & Qt.KeyboardModifier.AltModifier and self.selected_keys:
            frames = (10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1) * (1 if key == Qt.Key.Key_Right else -1)
            self.nudge_keys(frames)
            return
        if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return super().keyPressEvent(e)
        step = 1 / self.project.fps
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif key == Qt.Key.Key_S:
            self.split()
        elif key == Qt.Key.Key_Left:
            self.session.player.seek(max(0.0, self._frame(self.playhead - step)))
        elif key == Qt.Key.Key_Right:
            self.session.player.seek(self._frame(self.playhead + step))
        elif key == Qt.Key.Key_J:
            self.jump_to_key(-1)
        elif key == Qt.Key.Key_K:
            self.jump_to_key(1)
        elif key == Qt.Key.Key_F9:
            self.set_ease()
        elif key == Qt.Key.Key_M:
            self.toggle_marker()
        elif key == Qt.Key.Key_B:
            self.set_work_area("in")
        elif key == Qt.Key.Key_N:
            self.set_work_area("out")
        elif key == Qt.Key.Key_Comma:
            self.jump_marker(-1)
        elif key == Qt.Key.Key_Period:
            self.jump_marker(1)
        elif key == Qt.Key.Key_Space:
            self.session.player.toggle()
        else:
            super().keyPressEvent(e)

    # --- scrolling and zooming ----------------------------------------------------------------------------------------------

    def wheelEvent(self, e) -> None:
        delta = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.pps * (1.15 if delta > 0 else 1 / 1.15), e.position().x())
        elif e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.scroll_y -= delta / 2
            self.clamp_scroll_y()
            self.update()
        else:
            limit = (self.project.duration() + 10) * self.pps
            self.scroll_x = min(limit, max(0.0, self.scroll_x - delta))
            self.update()

    # --- dropping media from the media browser -----------------------------------------------------------------------------------

    def _dragged_asset(self, e):
        if not e.mimeData().hasFormat(ASSET_MIME):
            return None
        return self.project.asset(bytes(e.mimeData().data(ASSET_MIME)).decode())

    def dragEnterEvent(self, e) -> None:
        if self._dragged_asset(e):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        asset = self._dragged_asset(e)
        if asset is None:
            return
        duration = ops.asset_length(self.project, asset)
        lane = self.lane_at(e.position().y())
        want = max(0.0, self._frame(ops.snap_clip(self.project, self.time_at(e.position().x()), duration, self.playhead, self._tolerance())))
        start = ops.fit(self.project, lane, want, duration)
        if start is None:  # no room in this lane: not a valid drop target
            self.ghost = None
            e.ignore()
        else:
            self.ghost = (lane, start, duration)
            self.snap_line = ops.touching(self.project, start, duration, self.playhead)
            e.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, e) -> None:
        self.ghost = self.snap_line = None
        self.update()

    def dropEvent(self, e) -> None:
        asset = self._dragged_asset(e)
        if asset is None or self.ghost is None:
            return
        lane, start, _ = self.ghost
        clip = ops.make_media_clip(self.project, asset, start)
        self.project.tracks[lane].clips.append(clip)
        self.project.fit_lanes()
        self.ghost = self.snap_line = None
        self.session.select(clip.id)
        self.session.commit()
        e.acceptProposedAction()


class _Legend(QWidget):
    """beat · hit · accent: what the marks along the ruler mean."""

    ITEMS = (("beat", theme.BEAT), ("hit", theme.HIT), ("accent", theme.ACCENT_MARK))

    def __init__(self) -> None:
        super().__init__()
        self._font = QFont(theme.UI_FONT)
        self._font.setPixelSize(11)
        fm = QFontMetrics(self._font)
        self.setFixedSize(sum(fm.horizontalAdvance(t) + 7 + 10 for t, _ in self.ITEMS), 20)
        self.setToolTip("The marks along the ruler: beats, strong hits (kicks) and accents of the analyzed music")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setFont(self._font)
        fm = p.fontMetrics()
        x = 0.0
        for text, color in self.ITEMS:
            p.fillRect(QRectF(x, 5, 3, 10), QColor(color))
            p.setPen(QColor(color))
            p.drawText(QRectF(x + 6, 0, 80, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            x += fm.horizontalAdvance(text) + 7 + 10


class TimelinePanel(QWidget):
    """The timeline with its toolbar."""

    def __init__(self, session: Session) -> None:
        super().__init__()
        self.session = session
        self.canvas = TimelineCanvas(session)

        def button(text: str, handler, tip: str = "") -> QPushButton:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys keep going to the timeline
            b.clicked.connect(handler)
            return b

        def menu_button(text: str, tip: str) -> tuple[QToolButton, QMenu]:
            b = QToolButton()
            b.setText(text)
            b.setObjectName("menuButton")
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            menu = QMenu(b)
            b.setMenu(menu)
            return b, menu

        toolbar = QFrame()
        toolbar.setObjectName("header")
        toolbar.setFixedHeight(42)
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 0, 12, 0)
        bar.setSpacing(6)
        bar.addWidget(button("Split  S", self.canvas.split, "Cut at the playhead"))
        still, still_menu = menu_button("Still  ▾", "A still frame of the video at the playhead")
        still_menu.addAction("Still frame on top (2 s)").triggered.connect(lambda: self.canvas.add_still(False))
        still_menu.addAction("Freeze the rest of the clip").triggered.connect(lambda: self.canvas.add_still(True))
        bar.addWidget(still)
        divider = QFrame()
        divider.setFixedSize(1, 20)
        divider.setStyleSheet(f"background: {theme.LINE};")
        bar.addSpacing(4)
        bar.addWidget(divider)
        bar.addSpacing(4)
        bar.addWidget(button("+ Text", self.canvas.add_text, "Add a text clip at the playhead"))
        bar.addWidget(button("+ Effect layer", self.canvas.add_adjustment,
                             "Add an effect layer (adjustment layer): its effects apply to everything below it"))

        # Pro: After Effects style layers and easing
        shape, shape_menu = menu_button("+ Shape", "Add a vector shape layer: rectangle, ellipse, line, polygon or star")
        for kind, label in shapes.KINDS:
            shape_menu.addAction(label).triggered.connect(lambda _=False, k=kind: self.canvas.add_shape(k))
        solid = button("+ Solid", self.canvas.add_solid, "Add a solid color at the playhead")
        null = button("+ Null", self.canvas.add_null, "Add a null object: an invisible layer. Make other layers its children "
                                                      "(Clip tab → Layer controls → Parent) and move, rotate or scale them together")
        easing, easing_menu = menu_button("Easing  ▾", "How the selected keyframes ease: smooth, linear, hold, overshoot, bounce, ...")
        for kind, label in (("ease", "Ease  (F9)"), ("linear", "Linear"), ("hold", "Hold")):
            easing_menu.addAction(label).triggered.connect(lambda _=False, k=kind: self.canvas.set_ease(k))
        easing_menu.addSeparator()
        for kind, label in an.EASES.items():
            if kind not in ("linear", "ease", "hold"):
                easing_menu.addAction(label).triggered.connect(lambda _=False, k=kind: self.canvas.set_ease(k))
        easing_menu.addSeparator()
        for label, spec in an.BEZIER_PRESETS.items():
            easing_menu.addAction(label).triggered.connect(lambda _=False, s=spec: self.canvas.set_ease(s))
        curve = button("Curve editor", self._custom_curve, "Draw your own easing curve for the selected keyframes")
        self.pro_widgets = [shape, solid, null, easing, curve]
        for w in self.pro_widgets:
            bar.addWidget(w)
        self.key_buttons = [easing, curve]
        self.key_label = QLabel()
        self.key_label.setObjectName("muted")
        self.key_label.setStyleSheet("font-size: 12px;")
        bar.addSpacing(4)
        bar.addWidget(self.key_label)
        bar.addStretch(1)

        self.snap_beats = QPushButton()
        self.snap_beats.setObjectName("beatPill")
        self.snap_beats.setCheckable(True)
        self.snap_beats.setCursor(Qt.CursorShape.PointingHandCursor)
        self.snap_beats.setToolTip("Clips and the playhead snap to the beats of analyzed music (Beats tab)")
        self.snap_beats.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.snap_beats.toggled.connect(self._snap_beats_toggled)
        self.snap_beats.setChecked(session.project.snap_beats)
        self._snap_text(session.project.snap_beats)
        bar.addWidget(self.snap_beats)
        bar.addSpacing(6)
        bar.addWidget(_Legend())

        # (not in the toolbar: Ctrl + wheel zooms, and the keyframe rows always show under the selected clip)
        self.keys_chip = QPushButton("Keyframes")
        self.keys_chip.setCheckable(True)
        self.keys_chip.setChecked(True)
        self.keys_chip.toggled.connect(self._keys_toggled)
        self.keys_chip.hide()
        zoom = QSlider(Qt.Orientation.Horizontal)
        zoom.setRange(10, 300)
        zoom.setValue(int(self.canvas.pps))
        zoom.valueChanged.connect(lambda v: self.canvas.set_zoom(float(v)))
        zoom.hide()
        self.zoom = zoom

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(toolbar)
        layout.addWidget(self.canvas, 1)

        self.canvas.keys_selected.connect(self._keys_selected)
        self._keys_selected(0)

    def set_pro(self, on: bool) -> None:
        """Pro mode shows shapes, solids, nulls and the easing tools."""
        for w in self.pro_widgets:
            w.setVisible(on)

    def _custom_curve(self) -> None:
        """The visual curve editor: drag two handles, see a dot move with the curve, apply it to the selected keyframes."""
        from .curve_editor import CurveEditor

        clip = self.session.selected_clip
        current = "ease"
        if clip is not None:
            chosen = [k for _, k in an.clip_all_keys(clip) if k.id in self.canvas.selected_keys]
            current = chosen[0].ease if chosen else "ease"
        spec = CurveEditor.ask(self, current)
        if spec:
            self.canvas.set_ease(spec)

    def _keys_toggled(self, on: bool) -> None:
        self.canvas.show_keys = on
        self.canvas.update()

    def _snap_text(self, on: bool) -> None:
        self.snap_beats.setText("Snap to beats  ✓" if on else "Snap to beats")

    def _snap_beats_toggled(self, on: bool) -> None:
        self._snap_text(on)
        if self.session.project.snap_beats != on:
            self.session.project.snap_beats = on
            self.session.commit()

    def _keys_selected(self, count: int) -> None:
        self.key_label.setText(f"{count} keyframe{'s' if count != 1 else ''}" if count else "")
        self.key_label.setVisible(count > 0)
        for b in self.key_buttons:
            b.setEnabled(count > 0)
