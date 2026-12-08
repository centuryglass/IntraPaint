"""A wrapping grid of clickable, draggable swatches, and a scroll area that shows a few of its rows.

`SwatchGrid` holds the layout, hit-testing, click-versus-drag handling and drop insertion mark that every swatch grid
shares. A subclass sets the swatch size and supplies what depends on the item type: painting a swatch, its tooltip, the
key that compares items, and the drag data it sends and accepts. It also declares the signals, which carry the item
type, and emits them from `_emit_clicked` and `_emit_dropped`.

Swatches wrap to the widget's width, and the height follows through `heightForWidth`, so a grid works in narrow and
wide panels alike. A layout measures only the one-row minimum, so a grid built with `wrapped_minimum` raises its
minimum height to every row it wraps to at its current width, for owners that plan from minimum sizes.
"""
from typing import Generic, Optional, TypeVar

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QSize, Qt
from PySide6.QtGui import (QColor, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QHelpEvent,
                           QMouseEvent, QPainter, QPaintEvent, QPalette, QPen, QResizeEvent)
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QSizePolicy, QToolTip, QWidget

SWATCH_SPACING = 3
# sizeHint asks for room for this many swatches per row.
PREFERRED_COLUMNS = 8

ItemT = TypeVar('ItemT')


class SwatchGrid(QWidget, Generic[ItemT]):
    """A wrapping grid of swatches, one per item.

    The swatch whose key matches `set_current_key` gets a highlighted border, unless a subclass's `_is_current` picks
    another. A left click emits the subclass's click
    signal on release. Dragging a swatch starts the subclass's drag. With `accept_drops` set, a drop the subclass can
    read emits its drop signal with the insertion index under the drop point.
    """

    SWATCH_WIDTH = 20
    SWATCH_HEIGHT = 20

    def __init__(self, parent: Optional[QWidget] = None, accept_drops: bool = False,
                 wrapped_minimum: bool = False) -> None:
        super().__init__(parent)
        self._wrapped_minimum = wrapped_minimum
        self._items: list[ItemT] = []
        self._current_key = ''
        self._press_index = -1
        self._press_pos = QPoint()
        self._drop_index = -1
        self.setAcceptDrops(accept_drops)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    # Item-type hooks:

    def item_key(self, item: ItemT) -> str:
        """Returns the string that identifies an item, for highlighting the current one."""
        raise NotImplementedError()

    def _paint_swatch(self, painter: QPainter, bounds: QRect, item: ItemT) -> None:
        """Fills a swatch's bounds. The grid draws the border over it."""
        raise NotImplementedError()

    def _tooltip(self, item: ItemT) -> str:
        """Returns the hovered swatch's tooltip."""
        raise NotImplementedError()

    def _start_drag(self, item: ItemT) -> None:
        """Starts a drag carrying an item. Returns once the drag ends."""
        raise NotImplementedError()

    def _item_from_mime(self, mime_data: QMimeData) -> Optional[ItemT]:
        """Returns the item a drag carries, or None if it carries none this grid accepts."""
        raise NotImplementedError()

    def _emit_clicked(self, item: ItemT) -> None:
        """Emits the click signal for an item."""
        raise NotImplementedError()

    def _emit_dropped(self, item: ItemT, index: int) -> None:
        """Emits the drop signal for an item and the index it should be inserted before."""
        raise NotImplementedError()

    def _is_current(self, item: ItemT) -> bool:
        """Returns whether an item's swatch is highlighted: by default, whether its key matches `set_current_key`."""
        return self.item_key(item) == self._current_key

    # Items and geometry:

    def items(self) -> list[ItemT]:
        """Returns the displayed items, in order."""
        return list(self._items)

    def set_items(self, items: list[ItemT]) -> None:
        """Displays a list of items, left to right then top to bottom."""
        self._items = list(items)
        self._fit_minimum_height()
        self.updateGeometry()
        self.update()

    def set_current_key(self, key: str) -> None:
        """Highlights the swatch whose `item_key` matches, if any."""
        self._current_key = key
        self.update()

    def column_step(self) -> int:
        """Returns the distance between the left edges of neighboring swatches."""
        return self.SWATCH_WIDTH + SWATCH_SPACING

    def row_step(self) -> int:
        """Returns the distance between the top edges of neighboring rows."""
        return self.SWATCH_HEIGHT + SWATCH_SPACING

    def columns(self, width: Optional[int] = None) -> int:
        """Returns how many swatches fit in one row at a width, defaulting to the current width."""
        if width is None:
            width = self.width()
        return max(1, (width + SWATCH_SPACING) // self.column_step())

    def _rows(self, width: int) -> int:
        """Returns the row count at a width. An empty grid keeps one row, so the layout doesn't jump on the first
        item."""
        columns = self.columns(width)
        return max(1, (len(self._items) + columns - 1) // columns)

    def hasHeightForWidth(self) -> bool:
        """The row count depends on the width."""
        return True

    def heightForWidth(self, width: int) -> int:
        """Returns the height that fits every swatch at a width."""
        return self._rows(width) * self.row_step() - SWATCH_SPACING

    def sizeHint(self) -> QSize:
        """Room for PREFERRED_COLUMNS swatches per row."""
        width = PREFERRED_COLUMNS * self.column_step() - SWATCH_SPACING
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        """One swatch wide."""
        return QSize(self.SWATCH_WIDTH, self.SWATCH_HEIGHT)

    def swatch_rect(self, index: int) -> QRect:
        """Returns the bounds of the swatch at an index, in widget coordinates."""
        row, column = divmod(index, self.columns())
        return QRect(column * self.column_step(), row * self.row_step(), self.SWATCH_WIDTH, self.SWATCH_HEIGHT)

    def index_at(self, point: QPoint) -> int:
        """Returns the index of the swatch under a point, or -1."""
        for index in range(len(self._items)):
            if self.swatch_rect(index).contains(point):
                return index
        return -1

    def insertion_index_at(self, point: QPoint) -> int:
        """Returns the index an item dropped at a point is inserted before: the nearest gap between swatches."""
        columns = self.columns()
        row = max(0, point.y()) // self.row_step()
        column = min(max(0, round(point.x() / self.column_step())), columns)
        return min(row * columns + column, len(self._items))

    # Events:

    def mousePressEvent(self, event: Optional[QMouseEvent]) -> None:
        """Remembers the pressed swatch, which a release clicks and a move drags."""
        assert event is not None
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._press_pos = event.position().toPoint()
        self._press_index = self.index_at(self._press_pos)

    def mouseMoveEvent(self, event: Optional[QMouseEvent]) -> None:
        """Starts dragging the pressed swatch once the mouse moves far enough."""
        assert event is not None
        if self._press_index < 0 or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        item = self._items[self._press_index]
        self._press_index = -1
        self._start_drag(item)

    def mouseReleaseEvent(self, event: Optional[QMouseEvent]) -> None:
        """Releasing on the pressed swatch, without dragging it, emits the click signal."""
        assert event is not None
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        index = self._press_index
        self._press_index = -1
        if 0 <= index == self.index_at(event.position().toPoint()):
            self._emit_clicked(self._items[index])

    def dragEnterEvent(self, event: Optional[QDragEnterEvent]) -> None:
        """Accepts drags that carry an item this grid reads."""
        assert event is not None
        if self._item_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: Optional[QDragMoveEvent]) -> None:
        """Marks the gap the item would be inserted into."""
        assert event is not None
        if self._item_from_mime(event.mimeData()) is None:
            event.ignore()
            return
        self._drop_index = self.insertion_index_at(event.position().toPoint())
        event.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, event: Optional[QDragLeaveEvent]) -> None:
        """Clears the insertion mark."""
        self._drop_index = -1
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Optional[QDropEvent]) -> None:
        """Emits the drop signal with the dropped item and its insertion index."""
        assert event is not None
        self._drop_index = -1
        self.update()
        item = self._item_from_mime(event.mimeData())
        if item is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self._emit_dropped(item, self.insertion_index_at(event.position().toPoint()))

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Raises a `wrapped_minimum` grid's minimum height to the rows it wraps to at its new width."""
        super().resizeEvent(event)
        self._fit_minimum_height()

    def _fit_minimum_height(self) -> None:
        if self._wrapped_minimum:
            height = self.heightForWidth(self.width())
            self.setMinimumHeight(height if height > self.SWATCH_HEIGHT else 0)

    def event(self, event: Optional[QEvent]) -> bool:
        """Shows the hovered swatch's tooltip, or the grid's own away from the swatches."""
        if event is not None and event.type() == QEvent.Type.ToolTip:
            assert isinstance(event, QHelpEvent)
            index = self.index_at(event.pos())
            if index >= 0:
                QToolTip.showText(event.globalPos(), self._tooltip(self._items[index]), self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    def paintEvent(self, unused_event: Optional[QPaintEvent]) -> None:
        """Draws each swatch with a border, highlighting the current item."""
        painter = QPainter(self)
        border_color = self.palette().color(QPalette.ColorRole.Dark)
        highlight_color = self.palette().color(QPalette.ColorRole.Highlight)
        for index, item in enumerate(self._items):
            bounds = self.swatch_rect(index)
            self._paint_swatch(painter, bounds, item)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self._is_current(item):
                painter.setPen(QPen(highlight_color, 2))
                painter.drawRect(bounds.adjusted(1, 1, -1, -1))
            else:
                painter.setPen(QPen(border_color, 1))
                painter.drawRect(bounds.adjusted(0, 0, -1, -1))
        if self._drop_index >= 0:
            self._draw_insertion_mark(painter, highlight_color)
        painter.end()

    def _draw_insertion_mark(self, painter: QPainter, color: QColor) -> None:
        """Draws a bar in the gap before the swatch at `_drop_index`, or after the last swatch."""
        if self._drop_index < len(self._items):
            bounds = self.swatch_rect(self._drop_index)
            x = bounds.left() - SWATCH_SPACING // 2 - 1
        elif self._items:
            bounds = self.swatch_rect(len(self._items) - 1)
            x = bounds.right() + SWATCH_SPACING // 2
        else:
            bounds = self.swatch_rect(0)
            x = bounds.left()
        painter.fillRect(QRect(x, bounds.top(), 2, bounds.height()), color)


class SwatchScrollArea(QScrollArea):
    """Scrolls a swatch grid, showing every row up to `max_rows` and shrinking to `min_rows`. An empty grid keeps one
    row, so there is somewhere to drop an item."""

    def __init__(self, grid: SwatchGrid, max_rows: int, min_rows: int) -> None:
        super().__init__()
        self._grid = grid
        self._max_rows = max_rows
        self._min_rows = min_rows
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(grid)

    def sizeHint(self) -> QSize:
        """Asks for the full maximum height, so layouts show every row they have room for."""
        return QSize(super().sizeHint().width(), self.maximumHeight())

    def minimumSizeHint(self) -> QSize:
        """Asks for the minimum height update_height_limits sets, which can be below a scroll area's usual minimum."""
        return QSize(super().minimumSizeHint().width(), self.minimumHeight())

    def resizeEvent(self, event) -> None:
        """Updates the height limits for the new width."""
        super().resizeEvent(event)
        self.update_height_limits()

    def update_height_limits(self) -> None:
        """Sets the height limits from the grid's rows at the current width."""
        grid = self._grid
        content_height = grid.heightForWidth(max(self.viewport().width(), grid.SWATCH_WIDTH))
        row_step = grid.row_step()
        content_height = max(content_height, grid.SWATCH_HEIGHT)
        maximum = min(content_height, self._max_rows * row_step - SWATCH_SPACING)
        minimum = min(content_height, self._min_rows * row_step - SWATCH_SPACING)
        if maximum != self.maximumHeight() or minimum != self.minimumHeight():
            self.setMaximumHeight(maximum)
            self.setMinimumHeight(minimum)
            # The size hint follows the maximum height, so layouts need to re-read it.
            self.updateGeometry()
