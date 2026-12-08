"""A clickable preview of a tool's gradient target, which points the tool's Gradient section at that target.

A tool with several gradient targets, such as shape outlines and fills, shows one beside each target's control while the
target uses a gradient.
"""
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.cache import Cache
from intrapaint.ui.widget.gradient_editor import GradientSwatch

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.gradient_source_swatch'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GRADIENT_SWATCH_TOOLTIP = _tr('Edit this gradient in the Gradient section')


class GradientSourceSwatch(GradientSwatch):
    """A preview of a gradient target's shared gradient, which emits `clicked` on a click, or on Space or Enter."""

    clicked = Signal()

    def __init__(self, cache: Cache, key: str, parent: QWidget) -> None:
        super().__init__(cache, parent, key)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(GRADIENT_SWATCH_TOOLTIP)
        self.setAccessibleName(GRADIENT_SWATCH_TOOLTIP)

    def mouseReleaseEvent(self, event: Optional[QMouseEvent]) -> None:  # pylint: disable=invalid-name
        """Emits `clicked` when released over the swatch."""
        if event is not None and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: Optional[QKeyEvent]) -> None:  # pylint: disable=invalid-name
        """Emits `clicked` on Space or Enter."""
        if event is not None and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
            return
        super().keyPressEvent(event)
