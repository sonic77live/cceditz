"""Drawing text clips: layout, per-letter animation, glow, outlines, 3D extrusion, gradients.

The letters are laid out once (cached) as vector paths. Every frame each letter gets its own small transform
from the animation settings of the text style (see `model.TextStyle`): how the letters appear (`INTROS`), a
continuous motion (`LOOPS`) and a kick on every beat. No keyframes are needed, so a whole caption track can
share one look. Everything is a pure function of the time, so preview and export are identical.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen)

from . import effects
from .effects import _hash
from .model import Clip, Effect, TextStyle

INTROS = ["None", "Fade", "Line reveal", "Wipe", "Track in", "Rise", "Typewriter", "Pop", "Drop", "Spin", "Bounce", "Zoom out", "Flip",
          "Slide", "Glitch"]
LOOPS = ["None", "Wave", "Jitter", "Glitch", "Flicker", "Float", "Pulse", "Shake"]
GRADIENTS = ["solid", "gradient", "chrome"]


# --- easing ---------------------------------------------------------------------------------------------------------------------------


def _clamp(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def ease_out_cubic(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_out_back(p: float) -> float:
    c1 = 1.70158
    return 1 + (c1 + 1) * (p - 1) ** 3 + c1 * (p - 1) ** 2


def ease_out_bounce(p: float) -> float:
    n, d = 7.5625, 2.75
    if p < 1 / d:
        return n * p * p
    if p < 2 / d:
        p -= 1.5 / d
        return n * p * p + 0.75
    if p < 2.5 / d:
        p -= 2.25 / d
        return n * p * p + 0.9375
    p -= 2.625 / d
    return n * p * p + 0.984375


# --- layout ---------------------------------------------------------------------------------------------------------------------------


@dataclass
class Glyph:
    path: QPainterPath
    center: QPointF
    char: int   # number of the letter in the text (spaces do not count)
    word: int
    line: int


def _wrap(text: str, metrics: QFontMetricsF, max_width: float) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if line and metrics.horizontalAdvance(candidate) > max_width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return lines


def make_font(style: TextStyle, k: float) -> QFont:
    font = QFont(style.font)
    font.setPixelSize(max(1, round(style.size * k)))
    font.setBold(style.bold)
    if style.weight:
        font.setWeight(QFont.Weight(max(1, min(1000, int(style.weight)))))
    font.setItalic(style.italic)
    if style.word_spacing:
        font.setWordSpacing(style.word_spacing * k)
    if style.letter_spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, style.letter_spacing * k)
    return font


_layouts: dict[tuple, list[Glyph]] = {}


def layout(clip: Clip, width: float, k: float) -> list[Glyph]:
    """The letters of a text clip as paths, centered on (0, 0)."""
    style = clip.style
    key = (clip.text, tuple(vars(style).values()), round(width), round(k, 4))
    cached = _layouts.get(key)
    if cached is not None:
        return cached
    font = make_font(style, k)
    metrics = QFontMetricsF(font)
    text = clip.text.upper() if style.uppercase else clip.text
    lines = _wrap(text, metrics, style.box_width * k if style.box_width > 0 else width * 0.92)
    widest = max((metrics.horizontalAdvance(line) for line in lines), default=0.0)
    step = metrics.lineSpacing() * style.line_height
    top = -step * len(lines) / 2 + metrics.ascent()
    glyphs: list[Glyph] = []
    word = char = 0
    for li, line in enumerate(lines):
        line_width = metrics.horizontalAdvance(line)
        baseline = top + li * step
        for ci, ch in enumerate(line):
            if ch == " ":
                word += 1
                continue
            origin = {"left": -widest / 2, "right": widest / 2 - line_width}.get(style.align, -line_width / 2)
            x = metrics.horizontalAdvance(line[:ci]) + origin
            path = QPainterPath()
            path.addText(QPointF(x, baseline), font, ch)
            center = QPointF(x + metrics.horizontalAdvance(ch) / 2, baseline - metrics.ascent() * 0.35)
            glyphs.append(Glyph(path, center, char, word, li))
            char += 1
        word += 1
    if len(_layouts) > 64:
        _layouts.clear()
    _layouts[key] = glyphs
    return glyphs


# --- animation of the letters -----------------------------------------------------------------------------------------------------------


@dataclass
class State:
    dx: float = 0.0   # pixels of the canvas
    dy: float = 0.0
    sx: float = 1.0
    sy: float = 1.0
    rot: float = 0.0  # degrees
    op: float = 1.0
    reveal: bool = False  # the letter is only seen inside the band of its line (letters rise out of an invisible slot)
    wipe: float = -1.0    # 0..1: how much of the line has been uncovered from the left (-1 = no wipe)

    def identity(self) -> bool:
        return (abs(self.dx) < 1e-6 and abs(self.dy) < 1e-6 and abs(self.sx - 1) < 1e-6 and abs(self.sy - 1) < 1e-6
                and abs(self.rot) < 1e-6 and abs(self.op - 1) < 1e-6 and not self.reveal and self.wipe < 0)


def _intro(name: str, p: float, size: float, seed: int, frame: int, started: bool) -> State:
    s = State()
    if name == "Typewriter":
        s.op = 1.0 if started else 0.0
    elif name == "Pop":
        s.sx = s.sy = ease_out_back(p)
        s.op = min(1.0, p * 5)
    elif name == "Rise":
        s.dy = (1 - ease_out_cubic(p)) * size * 0.7
        s.op = p
    elif name == "Drop":
        s.dy = -(1 - ease_out_bounce(p)) * size * 1.6
        s.op = min(1.0, p * 6)
    elif name == "Spin":
        s.rot = -(1 - ease_out_cubic(p)) * 360
        s.sx = s.sy = ease_out_cubic(p)
        s.op = min(1.0, p * 4)
    elif name == "Bounce":
        s.sx = s.sy = max(0.0, ease_out_bounce(p))
        s.op = 1.0 if started else 0.0
    elif name == "Zoom out":
        s.sx = s.sy = 1 + (1 - ease_out_cubic(p)) * 3.5
        s.op = p
    elif name == "Flip":
        s.sx = math.cos((1 - ease_out_cubic(p)) * math.pi / 2)
        s.op = 1.0 if started else 0.0
    elif name == "Slide":
        s.dx = -(1 - ease_out_cubic(p)) * size * 2.0
        s.op = p
    elif name == "Fade":
        s.op = ease_out_cubic(p)
    elif name == "Line reveal":  # clean: each line slides up out of an invisible slot
        s.reveal = True
        s.dy = (1 - ease_out_cubic(p)) * size * 1.15
    elif name == "Wipe":  # clean: each line is uncovered from the left
        s.wipe = ease_out_cubic(p)
    elif name == "Track in":  # clean: the letters start far apart, settle together and fade in (see `states`)
        s.op = ease_out_cubic(p)
    elif name == "Glitch":
        if p < 1.0:
            flicker = _hash(seed, frame, 1)
            s.op = 1.0 if flicker > 0.45 and started else 0.0
            s.dx = (_hash(seed, frame, 2) - 0.5) * size * 0.5 * (1 - p)
    return s


def _loop(name: str, amount: float, t: float, index: int, count: int, size: float, seed: int, frame: int) -> State:
    s = State()
    a = amount / 100
    if name == "Wave":
        s.dy = math.sin(2 * math.pi * (t * 1.2 - index * 0.12)) * size * 0.14 * a
    elif name == "Jitter":
        step = int(t * 14)
        s.dx = (_hash(seed, index, step, 1) - 0.5) * size * 0.1 * a
        s.dy = (_hash(seed, index, step, 2) - 0.5) * size * 0.1 * a
        s.rot = (_hash(seed, index, step, 3) - 0.5) * 8 * a
    elif name == "Glitch":
        step = int(t * 10)
        if _hash(seed, step, 5) < 0.3 * a + 0.05:
            s.dx = (_hash(seed, index, step, 6) - 0.5) * size * 0.8 * a
            s.sx = 1 + (_hash(seed, index, step, 7) - 0.5) * 0.6 * a
    elif name == "Flicker":
        s.op = 1 - 0.8 * a * (1 if _hash(seed, index, int(t * 20), 8) < 0.25 else 0)
    elif name == "Float":
        s.dy = math.sin(2 * math.pi * (t * 0.6 + index * 0.03)) * size * 0.08 * a
        s.rot = math.sin(2 * math.pi * (t * 0.4 + index * 0.05)) * 3 * a
    elif name == "Pulse":
        s.sx = s.sy = 1 + 0.12 * a * math.sin(2 * math.pi * t * 1.5)
    elif name == "Shake":
        step = int(t * 24)
        s.dx = (_hash(seed, step, 11) - 0.5) * size * 0.07 * a
        s.dy = (_hash(seed, step, 12) - 0.5) * size * 0.07 * a
    return s


def states(clip: Clip, glyphs: list[Glyph], local: float, ctx: "effects.Context", k: float) -> list[State]:
    style = clip.style
    size = style.size * k
    seed = int(clip.id.replace("-", "")[:12], 16)
    counts = {"char": max(1, len(glyphs)), "word": max(1, max((g.word for g in glyphs), default=0) + 1),
              "line": max(1, max((g.line for g in glyphs), default=0) + 1)}
    unit = style.anim_by if style.anim_by in counts else "char"
    if style.anim == "Wipe":
        unit = "line"
    kick = 0.0
    if style.beat != "off":
        kick = effects.envelope(Effect("beat", window=style.beat, length=0.2), ctx, clip, local)
    out: list[State] = []
    for g in glyphs:
        index = {"char": g.char, "word": g.word, "line": g.line}[unit]
        st = State()
        if style.anim != "None":
            span = max(0.01, style.anim_time)
            began = local - index * style.anim_stagger
            p = _clamp(began / span)
            if style.anim_out:
                remaining = clip.duration - local - (counts[unit] - 1 - index) * style.anim_stagger
                p = min(p, _clamp(remaining / span))
            st = _intro(style.anim, p, size, seed + index, ctx.frame, began >= 0)
            if style.anim == "Track in":
                st.dx = g.center.x() * (1 - ease_out_cubic(p)) * 0.55
        if style.loop != "None":
            loop = _loop(style.loop, style.loop_amount, local, g.char, counts["char"], size, seed, ctx.frame)
            st.dx, st.dy, st.rot = st.dx + loop.dx, st.dy + loop.dy, st.rot + loop.rot
            st.sx, st.sy, st.op = st.sx * loop.sx, st.sy * loop.sy, st.op * loop.op
        if kick > 0:
            boost = 1 + style.beat_amount / 100 * 0.45 * kick
            st.sx, st.sy = st.sx * boost, st.sy * boost
        out.append(st)
    return out


# --- drawing --------------------------------------------------------------------------------------------------------------------------


def _darker(color: str, factor: int) -> QColor:
    return QColor(color).darker(factor)


def _pen(color: QColor | str, width: float) -> QPen:
    return QPen(QColor(color), max(0.0, width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _fill_brush(style: TextStyle, block: QRectF) -> QBrush:
    if style.fill_mode == "solid":
        return QBrush(QColor(style.color))
    angle = math.radians(style.gradient_angle)
    d = QPointF(math.cos(angle), math.sin(angle))
    half = (abs(block.width() * d.x()) + abs(block.height() * d.y())) / 2 or 1.0
    c = block.center()
    gradient = QLinearGradient(c - d * half, c + d * half)
    if style.fill_mode == "chrome":  # light sky, a sharp dark horizon, a warm reflection
        gradient.setColorAt(0.0, QColor(style.color))
        gradient.setColorAt(0.49, QColor(style.color2).lighter(130))
        gradient.setColorAt(0.5, QColor(style.color2).darker(260))
        gradient.setColorAt(1.0, QColor(style.color2).lighter(110))
    else:
        gradient.setColorAt(0.0, QColor(style.color))
        gradient.setColorAt(1.0, QColor(style.color2))
    return QBrush(gradient)


def draw_text(painter: QPainter, width: float, k: float, clip: Clip, local: float, ctx: "effects.Context") -> None:
    """Draws the text centered on the painter's origin."""
    if not clip.text.strip():
        return
    style = clip.style
    glyphs = layout(clip, width, k)
    if not glyphs:
        return
    animation = states(clip, glyphs, local, ctx, k)
    block = QRectF()
    bands: dict[int, QRectF] = {}  # the area of every line (letters that "reveal" are only seen inside it)
    for g in glyphs:
        rect = g.path.boundingRect()
        block = block.united(rect)
        bands[g.line] = bands[g.line].united(rect) if g.line in bands else QRectF(rect)
    pad = style.size * k * 0.12
    for line, rect in bands.items():
        bands[line] = rect.adjusted(-pad, -pad * 1.6, pad, pad * 1.6)
    if all(s.identity() for s in animation):  # nothing moves: one path is much cheaper
        whole = QPainterPath()
        for g in glyphs:
            whole.addPath(g.path)
        items = [(whole, QPointF(0, 0), State(), 0)]
    else:
        items = [(g.path, g.center, s, g.line) for g, s in zip(glyphs, animation)]
    lead = max((s.op for s in animation), default=1.0)  # boxes and rules fade in with the first letter

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if style.skew:
        painter.shear(-math.tan(math.radians(style.skew)), 0)
    base_opacity = painter.opacity()

    def each(draw, mult: float = 1.0) -> None:
        for path, center, st, line in items:
            painter.save()
            painter.setOpacity(base_opacity * max(0.0, min(1.0, st.op)) * mult)
            band = bands.get(line)
            if band is not None and st.reveal:
                painter.setClipRect(band, Qt.ClipOperation.IntersectClip)
            elif band is not None and st.wipe >= 0:
                painter.setClipRect(QRectF(band.left(), band.top(), band.width() * st.wipe, band.height()), Qt.ClipOperation.IntersectClip)
            painter.translate(center.x() + st.dx, center.y() + st.dy)
            painter.rotate(st.rot)
            painter.scale(st.sx, st.sy)
            painter.translate(-center.x(), -center.y())
            draw(path)
            painter.restore()

    if style.bg_color:  # a box behind the text, like a subtitle plate
        plate = QColor(style.bg_color)
        plate.setAlphaF(max(0.0, min(1.0, style.bg_opacity / 100)) * max(0.0, min(1.0, lead)))
        box = block.adjusted(-style.bg_pad * k, -style.bg_pad * k * 0.6, style.bg_pad * k, style.bg_pad * k * 0.6)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(plate)
        painter.drawRoundedRect(box, style.bg_radius * k, style.bg_radius * k)
        painter.restore()
    if style.rule != "none":  # thin rules above and / or below
        rule_color = QColor(style.rule_color or style.color)
        rule_color.setAlphaF(max(0.0, min(1.0, lead)))
        thick = max(1.0, style.size * k * 0.03)
        gap = style.size * k * 0.42
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(rule_color)
        if style.rule in ("above", "both"):
            painter.drawRect(QRectF(block.left(), block.top() - gap - thick, block.width(), thick))
        if style.rule in ("below", "both"):
            painter.drawRect(QRectF(block.left(), block.bottom() + gap, block.width(), thick))
        painter.restore()

    stroke = style.stroke_width * k
    stroke2 = stroke + style.outline2_width * k
    if style.glow_radius > 0:  # additive rings of light that fade out
        steps, radius = 7, style.glow_radius * k
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for i in reversed(range(steps)):
            color = QColor(style.glow_color)
            color.setAlphaF(min(1.0, style.glow_strength / 100 * 0.32 * (1 - i / steps) ** 1.6))
            width_i = 2 * (max(stroke2, stroke) + radius * (i + 1) / steps)
            each(lambda path, c=color, w=width_i: painter.strokePath(path, _pen(c, w)))
        painter.restore()
    if style.shadow:
        offset = max(1.0, style.size * k * 0.045)
        shadow = QColor(0, 0, 0, 150)
        painter.save()
        painter.translate(offset, offset)
        each(lambda path: (painter.fillPath(path, shadow), painter.strokePath(path, _pen(shadow, max(stroke2, stroke) * 2)) if stroke > 0 else None))
        painter.restore()
    if style.depth > 0:  # 3D: stacked copies, darker the farther away
        slices = max(2, min(60, int(style.depth * k / 1.5)))
        angle = math.radians(style.extrude_angle)
        reach = style.depth * k
        near = QColor(style.depth_color) if style.depth_color else _darker(style.color, 160)
        far = QColor(near).darker(180)
        for i in range(slices, 0, -1):
            f = i / slices
            color = QColor(int(near.red() + (far.red() - near.red()) * f), int(near.green() + (far.green() - near.green()) * f),
                           int(near.blue() + (far.blue() - near.blue()) * f))
            painter.save()
            painter.translate(math.cos(angle) * reach * f, math.sin(angle) * reach * f)
            each(lambda path, c=color: (painter.fillPath(path, c), painter.strokePath(path, _pen(c, stroke * 2)) if stroke > 0 else None))
            painter.restore()
    if style.outline2_width > 0:
        each(lambda path: painter.strokePath(path, _pen(style.outline2_color, stroke2 * 2)))
    if stroke > 0:
        each(lambda path: painter.strokePath(path, _pen(style.stroke_color, stroke * 2)))
    brush = _fill_brush(style, block)
    each(lambda path: painter.fillPath(path, brush), max(0.0, min(1.0, style.fill_opacity / 100)))
    painter.restore()
