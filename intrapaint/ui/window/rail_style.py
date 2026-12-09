"""Sizes and drawing shared by the widgets in a dock rail.

The drawing covers the plate behind a pressed or hovered button, and a dock's badge pill.
"""
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import QWidget

from intrapaint.ui.ink_style import caution_color

SIDE_RAIL_WIDTH = 32
# Space between neighboring items along a rail:
RAIL_SPACING = 2
PLATE_RADIUS = 5.0
BUTTON_MARGIN = 2
# A dock's badge is a pill this tall that overhangs the icon's upper right corner:
BADGE_SIZE = 12
BADGE_FONT_PIXELS = 9
BADGE_TEXT_PADDING = 3
BADGE_OVERHANG = 4


def plate_rect(widget: QWidget) -> QRectF:
    """Returns the area a button's plate fills, inset from the button's edges."""
    return QRectF(widget.rect()).adjusted(BUTTON_MARGIN, 1, -BUTTON_MARGIN, -1)


def draw_press_plate(painter: QPainter, widget: QWidget, down: bool, hovered: bool) -> None:
    """Draws an unchecked button's plate: the button color while pressed, the midlight color while hovered, or
    nothing."""
    if not down and not hovered:
        return
    palette = widget.palette()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(palette.color(QPalette.ColorRole.Button if down else QPalette.ColorRole.Midlight))
    painter.drawRoundedRect(plate_rect(widget), PLATE_RADIUS, PLATE_RADIUS)


def draw_badge(painter: QPainter, widget: QWidget, icon_rect: QRect, accent: QColor, text: str,
               caution: bool) -> None:
    """Draws a badge's text in a pill over the icon's upper right corner, if there is any. The pill takes the accent
    color, or the caution color for a caution badge when the style has one."""
    if text == '':
        return
    font = QFont(widget.font())
    font.setBold(True)
    font.setPixelSize(BADGE_FONT_PIXELS)
    metrics = QFontMetrics(font)
    width = max(BADGE_SIZE, metrics.horizontalAdvance(text) + 2 * BADGE_TEXT_PADDING)
    right = min(icon_rect.right() + BADGE_OVERHANG, widget.width() - 1)
    bounds = QRectF(right - width + 1, max(0, icon_rect.top() - BADGE_OVERHANG), width, BADGE_SIZE)
    palette = widget.palette()
    fill = accent
    text_color = palette.color(QPalette.ColorRole.HighlightedText)
    caution_fill = caution_color() if caution else None
    if caution_fill is not None:
        # The caution color is a text color on the window background, so the window color reads on it:
        fill = caution_fill
        text_color = palette.color(QPalette.ColorRole.Window)
    painter.setPen(QPen(palette.color(QPalette.ColorRole.Window), 1))
    painter.setBrush(fill)
    painter.drawRoundedRect(bounds, BADGE_SIZE / 2, BADGE_SIZE / 2)
    painter.setPen(text_color)
    painter.setFont(font)
    painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, text)
