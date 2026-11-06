"""Direct manipulation in the preview, like the viewer of After Effects.

The selected layer gets a box with handles: drag inside to move, a corner to scale (around the anchor point), the round
handle above the box to rotate, and Alt + drag on the cross-hair (the anchor point) to move the anchor *without moving the
picture* ("pan behind"). Everything writes ordinary properties (keyframes if the property is animated), so it can be undone, keyframed
and edited by number afterwards. The maths works in composition pixels; the widget only converts mouse positions.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QTransform

from .. import animation as an
from .. import textfx
from ..compositor import _apply, layer_transform, parent_chain
from ..model import Clip, Project

HANDLE_PX = 9          # how close (in screen pixels) the mouse must be to a handle
ROTATE_PX = 28         # how far the rotation handle sits above the box (screen pixels)


def content_rect(project: Project, clip: Clip) -> QRectF | None:
    """The layer's picture in its own coordinates (centered on 0, 0), in composition pixels. None: nothing to show."""
    w, h = project.width, project.height
    full = QRectF(-w / 2, -h / 2, w, h)
    if clip.type == "solid":
        return full
    if clip.type == "null":
        return QRectF(-50, -50, 100, 100)
    if clip.type == "text":
        glyphs = textfx.layout(clip, w, 1.0)
        if not glyphs:
            return QRectF(-60, -30, 120, 60)
        box = glyphs[0].path.boundingRect().translated(0, 0)
        for g in glyphs[1:]:
            box = box.united(g.path.boundingRect())
        return box.adjusted(-8, -8, 8, 8)
    if clip.type != "media":
        return None
    asset = project.asset(clip.asset_id)
    if asset is None or asset.kind == "audio":
        return None
    pw, ph = asset.width or w, asset.height or h
    if clip.fit == "stretch":
        return full
    scale = max(w / pw, h / ph) if clip.fit == "fill" else min(w / pw, h / ph)
    return QRectF(-pw * scale / 2, -ph * scale / 2, pw * scale, ph * scale)


def local_time(clip: Clip, time: float) -> float:
    return min(max(time - clip.start, 0.0), clip.duration)


def parent_matrix(project: Project, clip: Clip, local: float, width: int, height: int) -> QTransform:
    """Composition center and all parents: what turns the layer's position values into composition pixels."""
    tr = QTransform()
    tr.translate(width / 2, height / 2)
    for parent in parent_chain(project, clip):
        _apply(tr, parent, local_time(parent, clip.start + local), width, height, 1.0, 0, 0, 1.0, 0.0)
    return tr


def selectable(clip: Clip, time: float) -> bool:
    return clip.type in ("media", "text", "solid", "null") and clip.visible and clip.start <= time < clip.end


class Geometry:
    """Where the handles of a layer are (composition pixels) at one moment."""

    def __init__(self, project: Project, clip: Clip, time: float) -> None:
        self.project, self.clip = project, clip
        self.local = local_time(clip, time)
        rect = content_rect(project, clip)
        self.rect = rect
        self.transform = layer_transform(project.width, project.height, 1.0, clip, self.local, project=project)
        self.valid = rect is not None and self.transform.isInvertible()
        if not self.valid:
            return
        self.corners = [self.transform.map(p) for p in (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())]
        t = clip.transform
        self.anchor = self.transform.map(QPointF(an.value_at(t.anchor_x, self.local), an.value_at(t.anchor_y, self.local)))
        self.center = QPointF(sum(c.x() for c in self.corners) / 4, sum(c.y() for c in self.corners) / 4)

    def contains(self, point: QPointF) -> bool:
        if not self.valid:
            return False
        inverse, ok = self.transform.inverted()
        return ok and self.rect.contains(inverse.map(point))

    def rotate_handle(self, px: float) -> QPointF:
        """The rotation handle: above the middle of the top edge. `px` = composition pixels per screen pixel."""
        mid = QPointF((self.corners[0].x() + self.corners[1].x()) / 2, (self.corners[0].y() + self.corners[1].y()) / 2)
        dx, dy = mid.x() - self.center.x(), mid.y() - self.center.y()
        length = math.hypot(dx, dy) or 1.0
        return QPointF(mid.x() + dx / length * ROTATE_PX * px, mid.y() + dy / length * ROTATE_PX * px)


def _dist(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


class GizmoDrag:
    """One mouse drag on a handle. `start` and `update` take composition pixels."""

    def __init__(self, mode: str, geometry: Geometry, start: QPointF, shift: bool) -> None:
        self.mode, self.geo, self.clip, self.shift = mode, geometry, geometry.clip, shift
        self.start = start
        t = self.clip.transform
        local = geometry.local
        self.x0, self.y0 = an.value_at(t.x, local), an.value_at(t.y, local)
        self.scale0, self.rot0 = an.value_at(t.scale, local), an.value_at(t.rotation, local)
        self.parent = parent_matrix(geometry.project, self.clip, local, geometry.project.width, geometry.project.height)
        inverse, _ = self.parent.inverted()
        self.parent_inverse = inverse
        self.start_in_parent = inverse.map(start)
        self.anchor0 = geometry.anchor
        self.angle0 = math.atan2(start.y() - self.anchor0.y(), start.x() - self.anchor0.x())
        self.reach0 = max(_dist(start, self.anchor0), 1e-6)
        full_inverse, _ = geometry.transform.inverted()
        self.full_inverse = full_inverse

    def update(self, point: QPointF) -> None:
        t, local = self.clip.transform, self.geo.local
        if self.mode == "move":
            now = self.parent_inverse.map(point)
            dx, dy = now.x() - self.start_in_parent.x(), now.y() - self.start_in_parent.y()
            if self.shift:  # keep to one axis
                if abs(dx) > abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            an.set_value(t.x, local, round(self.x0 + dx, 2))
            an.set_value(t.y, local, round(self.y0 + dy, 2))
        elif self.mode == "scale":
            factor = _dist(point, self.anchor0) / self.reach0
            an.set_value(t.scale, local, round(max(0.0, self.scale0 * factor), 2))
        elif self.mode == "rotate":
            angle = math.atan2(point.y() - self.anchor0.y(), point.x() - self.anchor0.x()) - self.angle0
            degrees = math.degrees(angle)
            value = self.rot0 + degrees
            if self.shift:
                value = round(value / 15) * 15
            an.set_value(t.rotation, local, round(value, 2))
        elif self.mode == "anchor":  # the point under the mouse becomes the anchor; the picture stays where it is
            ax = self.full_inverse.map(point)
            pos = self.parent_inverse.map(point)
            an.set_value(t.anchor_x, local, round(ax.x(), 2))
            an.set_value(t.anchor_y, local, round(ax.y(), 2))
            an.set_value(t.x, local, round(pos.x(), 2))
            an.set_value(t.y, local, round(pos.y(), 2))


def hit_test(geo: Geometry, point: QPointF, px: float, alt: bool = False) -> str | None:
    """Which handle is at `point` (composition pixels); `px` = composition pixels per screen pixel.
    The anchor point is only grabbed with Alt held: a new layer's anchor sits in its middle, where you click to move it."""
    if not geo.valid:
        return None
    reach = HANDLE_PX * px
    if alt and _dist(point, geo.anchor) <= reach:
        return "anchor"
    if _dist(point, geo.rotate_handle(px)) <= reach:
        return "rotate"
    if any(_dist(point, c) <= reach for c in geo.corners):
        return "scale"
    if geo.contains(point):
        return "move"
    return None


def pick(project: Project, point: QPointF, time: float) -> Clip | None:
    """The top layer under a click in the preview."""
    for clip in reversed(project.layers_bottom_up()):
        if clip.type == "null" or not selectable(clip, time):
            continue
        geo = Geometry(project, clip, time)
        if geo.contains(point):
            return clip
    return None
