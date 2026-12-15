"""Wraps every plain-text tooltip wider than a cap, so long tooltips don't stretch across the screen.

Qt wraps a plain-text tooltip only once it is wider than the whole screen, while rich text wraps at a readable width.
`TooltipWrapFilter` watches Qt's shared tooltip label, a `QLabel` of the private class `QTipLabel`, so it covers every
tooltip whatever showed it. Rich-text tooltips keep Qt's own wrapping.
"""
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRect
from PySide6.QtGui import QCursor, Qt
from PySide6.QtWidgets import QApplication, QLabel

# The widest a plain-text tooltip gets, in average characters of its font:
MAX_TOOLTIP_CHARS = 60

# The vertical gap between the anchor and a tooltip that `QTipLabel::placeTip` flips above it. Qt puts a tip 16 px
# below the anchor, or 24 px plus its height above that point:
_FLIP_GAP = 24

_FILTER_NAME = 'intrapaint_tooltip_wrap_filter'


def tooltip_max_width(label: QLabel) -> int:
    """Returns the widest a plain-text tooltip label gets, in pixels."""
    return label.fontMetrics().averageCharWidth() * MAX_TOOLTIP_CHARS


def is_tooltip_label(obj: Optional[QObject]) -> bool:
    """Returns whether an object is Qt's tooltip label."""
    return isinstance(obj, QLabel) and obj.metaObject().className() == 'QTipLabel'


class TooltipWrapFilter(QObject):
    """Wraps Qt's tooltip label at `tooltip_max_width` when it shows plain text wider than that.

    Install it on the QApplication with `install_tooltip_wrapping`. It acts on the label's `Resize` event:

    - A label reused while visible is resized before Qt places it, so Qt places the wrapped label.
    - A new label's resize arrives at show time, after Qt placed it and before its window appears, so the filter
      places the wrapped label itself, as `_place_wrapped` describes.
    """

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Wraps the tooltip label at the cap when it is resized to show plain text wider than that.

        Consumes no events.
        """
        if event.type() == QEvent.Type.Resize and is_tooltip_label(watched):
            assert isinstance(watched, QLabel)
            max_width = tooltip_max_width(watched)
            # Qt wraps plain text only when it is wider than the screen, which is wider than the cap, so plain text it
            # wrapped is rewrapped at the cap too:
            too_wide = watched.width() > max_width or (watched.wordWrap() and watched.width() != max_width)
            if too_wide and not Qt.mightBeRichText(watched.text()):
                old_geometry = watched.geometry()
                watched.setWordWrap(True)
                watched.resize(max_width, watched.heightForWidth(max_width))
                self._place_wrapped(watched, old_geometry)
        return False

    @staticmethod
    def _place_wrapped(label: QLabel, old_geometry: QRect) -> None:
        """Moves a newly wrapped label to where Qt would have placed it, given where Qt placed it unwrapped.

        The label keeps the edges nearest its anchor: its left edge, or its right edge when Qt flipped it left of the
        cursor, and its top edge, or its bottom edge when Qt flipped it above the cursor. A label that would then run
        off the bottom of the screen flips above the anchor, and the result is clamped to the screen. Qt places a
        label it reused after this, which overrides the move.
        """
        cursor = QCursor.pos()
        geometry = QRect(old_geometry.topLeft(), label.size())
        if old_geometry.right() < cursor.x():
            geometry.moveRight(old_geometry.right())
        if old_geometry.bottom() < cursor.y():
            geometry.moveBottom(old_geometry.bottom())
        screen = label.screen().geometry()
        if geometry.bottom() > screen.bottom():
            geometry.moveTop(old_geometry.top() - _FLIP_GAP - geometry.height())
        geometry.moveRight(min(geometry.right(), screen.right()))
        geometry.moveBottom(min(geometry.bottom(), screen.bottom()))
        geometry.moveLeft(max(geometry.left(), screen.left()))
        geometry.moveTop(max(geometry.top(), screen.top()))
        label.move(geometry.topLeft())


def install_tooltip_wrapping(app: QApplication) -> None:
    """Installs a `TooltipWrapFilter` on the application, unless it already has one.

    The QApplication owns the filter. A Python event filter on the application runs for every event, so the filter
    checks the event type first.
    """
    if app.findChild(TooltipWrapFilter, _FILTER_NAME) is not None:
        return
    wrap_filter = TooltipWrapFilter(app)
    wrap_filter.setObjectName(_FILTER_NAME)
    app.installEventFilter(wrap_filter)
