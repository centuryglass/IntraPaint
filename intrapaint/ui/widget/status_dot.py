"""A small filled circle in a status color, and the status colors the theme has no role for.

The backend window marks a backend's state with it: `OK_COLOR` for a working backend, the theme's caution and signal
colors, or their fallbacks, for one with a problem.
"""
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from intrapaint.ui.ink_style import caution_color, signal_color

OK_COLOR = QColor('#5cc97a')
FALLBACK_CAUTION_COLOR = QColor('#f2b53b')
FALLBACK_SIGNAL_COLOR = QColor('#e0524f')
DOT_SIZE = 9


def warning_color() -> QColor:
    """Returns the theme's caution color, or a fallback amber."""
    return caution_color() or FALLBACK_CAUTION_COLOR


def failure_color() -> QColor:
    """Returns the theme's signal color, or a fallback red."""
    return signal_color() or FALLBACK_SIGNAL_COLOR


class StatusDot(QWidget):
    """A small filled circle in a status color."""

    def __init__(self) -> None:
        super().__init__()
        self._color: Optional[QColor] = None
        self.setFixedSize(DOT_SIZE, DOT_SIZE)

    def set_color(self, color: Optional[QColor]) -> None:
        """Changes the color, or hides the dot with None."""
        self._color = color
        self.setVisible(color is not None)
        self.update()

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the dot."""
        if self._color is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))
        painter.end()
