"""Direct manipulation in the preview, like the viewer of After Effects.

The selected layer gets a box with handles: drag inside to move, a corner to scale (around the anchor point), the round
handle above the box to rotate, and Alt + drag on the cross-hair (the anchor point) to move the anchor *without moving the
picture* ("pan behind"). Everything writes ordinary properties (keyframes if the property is animated), so it can be undone, keyframed
and edited by number afterwards. The maths works in composition pixels; the widget only converts mouse positions.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QTransform

from PySide6.QtGui import QPolygonF

from .. import animation as an
from .. import masks as mk
from .. import shapes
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
    if clip.type == "shape":
        return shapes.bounds(clip).adjusted(-clip.sh_stroke_w / 2, -clip.sh_stroke_w / 2, clip.sh_stroke_w / 2, clip.sh_stroke_w / 2)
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
    return clip.type in ("media", "text", "solid", "shape", "null") and clip.visible and clip.start <= time < clip.end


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
        self.snap = 0.0          # snapping distance in composition pixels (0 = off); the preview sets it
        self.guides: list[tuple[str, float]] = []  # ("v", x) / ("h", y): the lines the layer is snapped to, for drawing
        self.angle0 = math.atan2(start.y() - self.anchor0.y(), start.x() - self.anchor0.x())
        self.reach0 = max(_dist(start, self.anchor0), 1e-6)
        full_inverse, _ = geometry.transform.inverted()
        self.full_inverse = full_inverse

    def _snapped(self, dx: float, dy: float) -> tuple[float, float]:
        """Moves the layer so its edges or its middle meet the edges or the middle of the composition (smart guides).
        Only for layers without a parent (a parent's own movement makes the positions relative)."""
        self.guides = []
        if self.snap <= 0 or not self.geo.corners or parent_chain(self.geo.project, self.clip):
            return dx, dy
        xs, ys = [c.x() for c in self.geo.corners], [c.y() for c in self.geo.corners]
        W, H = self.geo.project.width, self.geo.project.height
        for axis, shift, lows, highs, targets in (("v", dx, min(xs), max(xs), (0.0, W / 2, float(W))),
                                                  ("h", dy, min(ys), max(ys), (0.0, H / 2, float(H)))):
            features = (lows + shift, (lows + highs) / 2 + shift, highs + shift)
            best = min(((t - f, t) for f in features for t in targets), key=lambda d: abs(d[0]))
            if abs(best[0]) <= self.snap:
                shift += best[0]
                self.guides.append((axis, best[1]))
            if axis == "v":
                dx = shift
            else:
                dy = shift
        return dx, dy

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
            dx, dy = self._snapped(dx, dy)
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


# --- masks -----------------------------------------------------------------------------------------------------------------------


class MaskGeometry:
    """The selected mask in composition pixels: its outline and its handles."""

    def __init__(self, project: Project, clip: Clip, mask, time: float) -> None:
        self.project, self.clip, self.mask = project, clip, mask
        self.local = local_time(clip, time)
        self.layer = layer_transform(project.width, project.height, 1.0, clip, self.local, project=project)
        self.v = mk.values(mask, self.local)
        self.valid = self.layer.isInvertible()
        if not self.valid:
            return
        tr = QTransform(self.layer)
        tr.translate(self.v["x"], self.v["y"])
        tr.rotate(self.v["rotation"])
        self.to_comp = tr
        self.half_w = max(1.0, self.v["width"] / 2 + self.v["expansion"])
        self.half_h = max(1.0, self.v["height"] / 2 + self.v["expansion"])
        if mask.shape == "polygon" and len(mask.points) >= 3:
            self.vertices = [tr.map(QPointF(px * self.half_w, py * self.half_h)) for px, py in mask.points]
            self.corners = []
        else:
            self.vertices = []
            self.corners = [tr.map(QPointF(sx * self.half_w, sy * self.half_h)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        self.center = tr.map(QPointF(0, 0))

    def outline(self) -> list[QPointF]:
        """The outline as a polygon (an ellipse is sampled)."""
        if self.vertices:
            return self.vertices
        if self.mask.shape == "ellipse":
            return [self.to_comp.map(QPointF(math.cos(a) * self.half_w, math.sin(a) * self.half_h))
                    for a in (i * 2 * math.pi / 64 for i in range(64))]
        return self.corners

    def contains(self, point: QPointF) -> bool:
        return self.valid and QPolygonF(self.outline()).containsPoint(point, Qt.FillRule.OddEvenFill)


def mask_hit(geo: MaskGeometry, point: QPointF, px: float) -> tuple[str, int] | None:
    if not geo.valid:
        return None
    reach = HANDLE_PX * px
    for i, v in enumerate(geo.vertices):
        if _dist(point, v) <= reach:
            return "vertex", i
    for i, c in enumerate(geo.corners):
        if _dist(point, c) <= reach:
            return "corner", i
    if geo.contains(point):
        return "move", 0
    return None


class MaskDrag:
    def __init__(self, hit: tuple[str, int], geo: MaskGeometry, start: QPointF, shift: bool = False) -> None:
        self.mode, self.index = hit
        self.geo, self.mask, self.shift = geo, geo.mask, shift
        inverse, _ = geo.layer.inverted()
        self.layer_inverse = inverse
        self.start_layer = inverse.map(start)
        self.x0, self.y0 = geo.v["x"], geo.v["y"]
        local_inverse, _ = geo.to_comp.inverted()
        self.mask_inverse = local_inverse

    def update(self, point: QPointF) -> None:
        local, mask = self.geo.local, self.mask
        if self.mode == "move":
            now = self.layer_inverse.map(point)
            dx, dy = now.x() - self.start_layer.x(), now.y() - self.start_layer.y()
            if self.shift:
                if abs(dx) > abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            an.set_value(mask.x, local, round(self.x0 + dx, 2))
            an.set_value(mask.y, local, round(self.y0 + dy, 2))
        elif self.mode == "corner":
            q = self.mask_inverse.map(point)
            grow = self.geo.v["expansion"]
            w, h = abs(q.x()) - grow, abs(q.y()) - grow
            if self.shift:  # keep the proportions
                half_w, half_h = max(1e-6, self.geo.v["width"] / 2), max(1e-6, self.geo.v["height"] / 2)
                f = max(w / half_w, h / half_h)
                w, h = f * half_w, f * half_h
            an.set_value(mask.width, local, round(max(1.0, 2 * w), 2))
            an.set_value(mask.height, local, round(max(1.0, 2 * h), 2))
        elif self.mode == "vertex":
            q = self.mask_inverse.map(point)
            mask.points[self.index] = [round(max(-4.0, min(4.0, q.x() / self.geo.half_w)), 4),
                                       round(max(-4.0, min(4.0, q.y() / self.geo.half_h)), 4)]


def add_vertex(geo: MaskGeometry, point: QPointF) -> bool:
    """Adds a point to a polygon mask on the edge closest to `point`."""
    if not geo.vertices:
        return False
    best, where = 1e18, 0
    n = len(geo.vertices)
    for i in range(n):
        a, b = geo.vertices[i], geo.vertices[(i + 1) % n]
        abx, aby = b.x() - a.x(), b.y() - a.y()
        t = max(0.0, min(1.0, ((point.x() - a.x()) * abx + (point.y() - a.y()) * aby) / max(1e-9, abx * abx + aby * aby)))
        d = _dist(point, QPointF(a.x() + abx * t, a.y() + aby * t))
        if d < best:
            best, where = d, i
    inverse, _ = geo.to_comp.inverted()
    local = inverse.map(point)
    geo.mask.points.insert(where + 1, [round(local.x() / geo.half_w, 4), round(local.y() / geo.half_h, 4)])
    return True


def remove_vertex(geo: MaskGeometry, index: int) -> bool:
    if len(geo.mask.points) <= 3:
        return False
    del geo.mask.points[index]
    return True


def motion_path(project: Project, clip: Clip, samples: int = 400) -> tuple[list[QPointF], list[QPointF]]:
    """Where the layer's position goes over the clip, in composition pixels: (the path, the keyframe points).
    Empty when position is not animated."""
    t = clip.transform
    if not (t.x.keys or t.y.keys or an.has_expression(t.x) or an.has_expression(t.y)):
        return [], []
    steps = max(2, min(samples, int(clip.duration * project.fps) + 1))
    path = []
    for i in range(steps):
        local = clip.duration * i / (steps - 1)
        path.append(parent_matrix(project, clip, local, project.width, project.height).map(
            QPointF(an.value_at(t.x, local), an.value_at(t.y, local))))
    keys = sorted({k.time for k in (*t.x.keys, *t.y.keys)})
    points = [parent_matrix(project, clip, kt, project.width, project.height).map(QPointF(an.value_at(t.x, kt), an.value_at(t.y, kt)))
              for kt in keys]
    return path, points
