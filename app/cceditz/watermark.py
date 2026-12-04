"""The small "Edited with CCEditz" mark at the bottom of exported videos: white text on a frosted-glass pill."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QTransform

from . import effects

TEXT = "Edited with CCEditz"


def draw(image: QImage) -> None:
    """Draws the mark onto a finished frame. All sizes follow the shorter side, so it looks the same in every format."""
    side = min(image.width(), image.height())
    font = QFont("Inter")
    font.setPixelSize(max(8, round(side * 0.024)))
    font.setWeight(QFont.Weight.Medium)
    metrics = QFontMetricsF(font)

    height = metrics.height() + font.pixelSize() * 0.7
    width = metrics.horizontalAdvance(TEXT) + font.pixelSize() * 1.8
    pill = QRectF((image.width() - width) / 2, image.height() - side * 0.03 - height, width, height)

    # the picture behind the pill, blurred (with some room around it, so the edges of the blur look natural)
    radius = height * 0.6
    pad = round(radius)
    area: QRect = pill.toAlignedRect().adjusted(-pad, -pad, pad, pad).intersected(image.rect())
    behind = effects.blur_image(image.copy(area), radius)
    glass = QBrush(behind)
    glass.setTransform(QTransform.fromTranslate(area.x(), area.y()))

    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    for brush in (glass, QColor(0, 0, 0, 70)):  # a light shade keeps the text readable on bright pictures
        p.setBrush(brush)
        p.drawRoundedRect(pill, height / 2, height / 2)
    p.setFont(font)
    p.setPen(QColor(255, 255, 255, 220))
    baseline = pill.top() + (height - metrics.height()) / 2 + metrics.ascent()
    p.drawText(QPointF(pill.left() + font.pixelSize() * 0.9, baseline), TEXT)
    p.end()
