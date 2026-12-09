"""Dragging a dock's rail button: within its rail to tab or split the dock, or out of the rail into Qt's dock drag.

- A press on a rail button becomes a drag once it moves `DRAG_DISTANCE` px. A shorter press stays a click.
- Within the rail, a marker shows the drop. Over another group's buttons, the drop tabs the dock into that group
  (`tab_with`). Between groups, it splits the dock beside the nearer group, on that side (`split_beside`). Over its
  own group's buttons, it moves the dock to that point in the group's order, and the group's new first dock opens
  (`reorder_in_group`).
- Leaving the rail hands the drag to Qt (`start_qt_dock_drag`), which floats the dock and follows the mouse as for any
  title bar drag.
- A floating dock dragged over a rail, whether handed off from a rail or dragged by its own title bar, shows the same
  marker there. Released over the rail, Qt finishes its own drag first, then the dock is placed as a rail drop would
  place it.
- Where `uses_platform_dock_drag` is true, floating docks aren't followed, since the events they get would place them
  where nobody aimed. Qt's drag reaches the main window as drag-and-drop events instead (`PLATFORM_DOCK_DRAG_FORMAT`),
  and the rail drop follows those. Over a rail, Qt's own drop gap is cleared, so Qt leaves the dock floating, and the
  rail drop is applied once Qt's drag has ended (`finish_platform_drag`).
"""
from dataclasses import dataclass
from typing import Callable, Optional
from weakref import ref

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QDrag, QDragLeaveEvent, QDropEvent, QMouseEvent, QPainter, QPaintEvent, QPalette, \
    QPen
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget

from intrapaint.ui.window.dock_placement import SplitSide, reorder_in_group, split_beside, tab_with
from intrapaint.ui.window.dock_rail import DockRail, DockRails, RailButton
from intrapaint.ui.window.rail_style import RAIL_SPACING
from intrapaint.ui.window.panel_dock import PanelDock
from intrapaint.ui.window.qt_dock_drag import start_qt_dock_drag, uses_platform_dock_drag

DRAG_DISTANCE = 6
# How far the pointer may stray past a rail's edges before the drag leaves the rail:
RAIL_LEAVE_MARGIN = 8
MARKER_WIDTH = 3
# The mime format of Qt's dock drag where it runs as a platform drag. Its data is the dragged window's pointer, so the
# dock is found from the drag's source:
PLATFORM_DOCK_DRAG_FORMAT = 'application/x-qt-mainwindowdrag-window'


@dataclass(frozen=True)
class RailDrop:
    """Where a rail button drag would put its dock: tabbed with `target`, or split beside it on `side`."""
    target: PanelDock
    side: Optional[SplitSide]
    marker: QRect


@dataclass(frozen=True)
class RailReorder:
    """Where a rail button drag within its own group would move its dock: just before `before` in the group's order,
    or to the group's end when `before` is None."""
    before: Optional[PanelDock]
    marker: QRect


class _DropMarker(QWidget):
    """Outlines a tab drop's group, or fills a split or reorder drop's line."""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tab = False
        self.hide()

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the outline or line in the highlight color."""
        painter = QPainter(self)
        highlight = self.palette().color(QPalette.ColorRole.Highlight)
        if self.tab:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(highlight, 2))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4, 4)
        else:
            painter.fillRect(self.rect(), highlight)
        painter.end()


class RailDrag(QObject):
    """Watches rail buttons for drags, and places their docks where they're dropped."""

    @property
    def _window(self) -> QMainWindow:
        # Held weakly, since the window holds it:
        window = self._window_ref()
        assert window is not None, 'A rail drag outlived its window'
        return window

    def __init__(self, window: QMainWindow, rails: DockRails, moved: Callable[[], None]) -> None:
        """`moved` is called after a drop within a rail moves a dock."""
        super().__init__(window)
        self._window_ref = ref(window)
        self._rails = rails
        self._moved = moved
        self._marker = _DropMarker()
        self._button: Optional[RailButton] = None
        self._press_pos = QPoint()
        self._dragging = False
        self._floating_drop: Optional[RailDrop | RailReorder] = None
        # Whether a platform dock drag is over a rail, whether its end is watched, and the drop it ended with, waiting
        # for Qt's drag to end:
        self._platform_over_rail = False
        self._platform_drag_watched = False
        self._platform_drop: Optional[tuple[PanelDock, RailDrop | RailReorder]] = None
        window.installEventFilter(self)

    @property
    def marker(self) -> QWidget:
        """Returns the drop marker, shown in the rail while a drag is over it."""
        return self._marker

    def watch(self, button: RailButton) -> None:
        """Lets a rail button be dragged, and its dock be dropped on a rail while floating."""
        button.installEventFilter(self)
        dock = button.dock
        dock.installEventFilter(self)
        # A floating dock without native decorations gets Qt's resize handler as an event filter, which takes mouse
        # moves first. Installing this filter again puts it back in front:
        dock.topLevelChanged.connect(lambda _floating, watched=dock: watched.installEventFilter(self))
        dock.topLevelChanged.connect(self._dock_floating_changed)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Starts, follows and ends drags of watched buttons, leaving clicks to the buttons, and follows floating
        docks dragged over rails."""
        if watched is self._window_ref():
            return self._platform_drag_event(event)
        if isinstance(watched, PanelDock):
            return self._floating_dock_event(watched, event)
        if not isinstance(watched, RailButton) or not isinstance(event, QMouseEvent):
            return False
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._button = watched
            self._press_pos = event.position().toPoint()
            self._dragging = False
        elif event.type() == QEvent.Type.MouseMove and watched is self._button \
                and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._dragging:
                if (event.position().toPoint() - self._press_pos).manhattanLength() < DRAG_DISTANCE:
                    return False
                self._dragging = True
                watched.setDown(False)
            self._drag_to(watched, event.globalPosition().toPoint())
            return True
        elif event.type() == QEvent.Type.MouseButtonRelease and watched is self._button:
            if self._dragging:
                drop = self.drop_at(watched, event.globalPosition().toPoint())
                self._end()
                watched.setDown(False)
                if drop is not None:
                    self._apply(watched.dock, drop)
            self._button = None
        return False

    def _end(self) -> None:
        self._dragging = False
        self._marker.hide()

    def _rail(self, button: RailButton) -> DockRail:
        return self._rails.rail_for(button.dock)

    def _drag_to(self, button: RailButton, global_pos: QPoint) -> None:
        rail = self._rail(button)
        margin = RAIL_LEAVE_MARGIN
        if not rail.rect().adjusted(-margin, -margin, margin, margin).contains(rail.mapFromGlobal(global_pos)):
            self._hand_off(button, global_pos)
            return
        self._show_marker(rail, self.drop_at(button, global_pos))

    def _show_marker(self, rail: DockRail, drop: Optional[RailDrop | RailReorder]) -> None:
        if drop is None:
            self._marker.hide()
            return
        self._marker.setParent(rail.content)
        self._marker.tab = isinstance(drop, RailDrop) and drop.side is None
        self._marker.setGeometry(drop.marker)
        self._marker.show()
        self._marker.raise_()
        self._marker.update()

    def drop_at(self, button: RailButton, global_pos: QPoint) -> Optional[RailDrop | RailReorder]:
        """Returns where dropping a dragged button at a screen position puts its dock, or None for nowhere."""
        return self.drop_in(self._rail(button), button.dock, global_pos)

    def drop_in(self, rail: DockRail, dock: PanelDock, global_pos: QPoint) -> Optional[RailDrop | RailReorder]:
        """Returns where dropping a dock on a rail at a screen position puts it, or None for nowhere."""
        side_rail = rail.is_side
        content = rail.content
        local = content.mapFromGlobal(global_pos)
        along = local.y() if side_rail else local.x()
        groups = [[member for member in group if not member.isHidden()] for group in rail.groups]
        groups = [group for group in groups if len(group) > 0]
        spans = [(self._start(group[0], side_rail), self._end_of(group[-1], side_rail)) for group in groups]
        for group, (start, end) in zip(groups, spans):
            if start <= along <= end:
                if any(member.dock is dock for member in group):
                    return self._reorder_at(content, side_rail, group, dock, along)
                return RailDrop(group[0].dock, None, self._span_rect(content, side_rail, start, end))
        before = [idx for idx, (start, _end) in enumerate(spans) if start > along]
        after = [idx for idx, (_start, end) in enumerate(spans) if end < along]
        if len(before) > 0 and (len(after) == 0
                                or spans[before[0]][0] - along <= along - spans[after[-1]][1]):
            idx, is_after = before[0], False
        elif len(after) > 0:
            idx, is_after = after[-1], True
        else:
            return None
        others = [member.dock for member in groups[idx] if member.dock is not dock]
        if len(others) == 0:
            return None
        if side_rail:
            side = SplitSide.BELOW if is_after else SplitSide.ABOVE
        else:
            side = SplitSide.RIGHT if is_after else SplitSide.LEFT
        edge = spans[idx][1] + MARKER_WIDTH if is_after else spans[idx][0] - 2 * MARKER_WIDTH
        return RailDrop(others[0], side, self._span_rect(content, side_rail, edge, edge + MARKER_WIDTH - 1))

    def _reorder_at(self, content: QWidget, side_rail: bool, group: list[RailButton], dock: PanelDock,
                    along: int) -> Optional[RailReorder]:
        """Returns where a drop at `along` within the dock's own group moves it: before the first other button whose
        middle is past `along`, or to the end. Returns None if that leaves the order as it is."""
        others = [member for member in group if member.dock is not dock]
        idx = sum(1 for member in others
                  if (self._start(member, side_rail) + self._end_of(member, side_rail)) / 2 < along)
        order = [member.dock for member in others]
        order.insert(idx, dock)
        if order == [member.dock for member in group]:
            return None
        if idx < len(others):
            edge = self._start(others[idx], side_rail) - (MARKER_WIDTH + 1) // 2
        else:
            edge = self._end_of(others[-1], side_rail) + 1 + (RAIL_SPACING - MARKER_WIDTH) // 2
        marker = self._span_rect(content, side_rail, edge, edge + MARKER_WIDTH - 1)
        return RailReorder(others[idx].dock if idx < len(others) else None, marker)

    @staticmethod
    def _start(button: RailButton, side_rail: bool) -> int:
        return button.geometry().top() if side_rail else button.geometry().left()

    @staticmethod
    def _end_of(button: RailButton, side_rail: bool) -> int:
        return button.geometry().bottom() if side_rail else button.geometry().right()

    @staticmethod
    def _span_rect(content: QWidget, side_rail: bool, start: int, end: int) -> QRect:
        if side_rail:
            return QRect(0, start, content.width(), end - start + 1)
        return QRect(start, 0, end - start + 1, content.height())

    def _rail_at(self, global_pos: QPoint) -> Optional[DockRail]:
        margin = RAIL_LEAVE_MARGIN
        for area in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
                     Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea):
            rail = self._rails.rail(area)
            if rail.isVisible() and rail.rect().adjusted(-margin, -margin, margin, margin).contains(
                    rail.mapFromGlobal(global_pos)):
                return rail
        return None

    def _floating_dock_event(self, dock: PanelDock, event: QEvent) -> bool:
        """Shows the marker while a floating dock is dragged over a rail, and places it there when released."""
        if not dock.isFloating() or uses_platform_dock_drag():
            return False
        moves = (QEvent.Type.MouseMove, QEvent.Type.NonClientAreaMouseMove)
        releases = (QEvent.Type.MouseButtonRelease, QEvent.Type.NonClientAreaMouseButtonRelease)
        if event.type() in moves and isinstance(event, QMouseEvent) and event.buttons() & Qt.MouseButton.LeftButton:
            self._hover_floating(dock, event.globalPosition().toPoint())
        elif event.type() == QEvent.Type.Move and QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            # Native title bars move the window without mouse events:
            self._hover_floating(dock, QCursor.pos())
        elif event.type() in releases and self._floating_drop is not None:
            drop = self._floating_drop
            self._floating_drop = None
            self._marker.hide()
            # Qt ends its own drag first, so the placement isn't undone by it:
            dock.event(event)
            self._apply(dock, drop)
            return True
        return False

    def _dock_floating_changed(self, floating: bool) -> None:
        """Drops a pending floating-dock drop once a dock docks, so a later release can't apply it."""
        if not floating and self._floating_drop is not None:
            self._floating_drop = None
            self._marker.hide()

    def _hover_floating(self, dock: PanelDock, global_pos: QPoint) -> None:
        rail = self._rail_at(global_pos)
        self._floating_drop = None if rail is None else self.drop_in(rail, dock, global_pos)
        if rail is None:
            self._marker.hide()
        else:
            self._show_marker(rail, self._floating_drop)

    def _platform_drag_event(self, event: QEvent) -> bool:
        """Shows the marker while a platform dock drag is over a rail, and keeps Qt from placing the dock there.

        Over a rail, drag moves don't reach Qt's layout, and Qt's drop gap is cleared once on the way in, so Qt's drop
        leaves the dock floating. A drop on a rail placement is accepted and applied once Qt's drag ends.
        """
        kind = event.type()
        if kind == QEvent.Type.DragLeave:
            self._platform_over_rail = False
            self._marker.hide()
            return False
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) \
                or not isinstance(event, QDropEvent):
            return False
        mime_data = event.mimeData()
        dock = event.source()
        if mime_data is None or not mime_data.hasFormat(PLATFORM_DOCK_DRAG_FORMAT) or not isinstance(dock, PanelDock):
            return False
        self._watch_platform_drag_end(dock)
        global_pos = self._window.mapToGlobal(event.position().toPoint())
        rail = self._rail_at(global_pos)
        if rail is None:
            if self._platform_over_rail:
                self._platform_over_rail = False
                self._marker.hide()
            return False
        drop = self.drop_in(rail, dock, global_pos)
        if not self._platform_over_rail:
            self._platform_over_rail = True
            # Qt's leave handling hovers outside the window, which removes any gap an earlier move opened:
            QMainWindow.event(self._window, QDragLeaveEvent())
        if kind == QEvent.Type.DragEnter:
            # Qt's layout accepts the enter, and the drag needs that to continue:
            self._show_marker(rail, drop)
            return False
        if kind == QEvent.Type.DragMove:
            self._show_marker(rail, drop)
            event.acceptProposedAction()
            return True
        self._platform_over_rail = False
        self._marker.hide()
        if drop is None:
            return False
        event.acceptProposedAction()
        self._platform_drop = (dock, drop)
        if not self._platform_drag_watched:
            self._schedule_platform_drag_end()
        return True

    def _watch_platform_drag_end(self, dock: PanelDock) -> None:
        """Calls `finish_platform_drag` once the platform drag of a dock has ended."""
        if self._platform_drag_watched:
            return
        # Qt's drag object is the dock's child until `QDrag::exec` returns, and Qt finishes the drop right after:
        drag = dock.findChild(QDrag)
        if drag is not None:
            self._platform_drag_watched = True
            drag.destroyed.connect(self._schedule_platform_drag_end)

    def _schedule_platform_drag_end(self, *_args) -> None:
        QTimer.singleShot(0, self, self.finish_platform_drag)

    def finish_platform_drag(self) -> None:
        """Lays the window out again after a platform dock drag, and places the dock as its rail drop says, if it
        ended on one.

        A drop that leaves the dock floating puts back Qt's layout from before the drag without fitting it to the
        window, so the dock's old place stays empty until the layout is invalidated.
        """
        self._platform_drag_watched = False
        layout = self._window.layout()
        if layout is not None:
            layout.invalidate()
        if self._platform_drop is None:
            return
        dock, drop = self._platform_drop
        self._platform_drop = None
        self._apply(dock, drop)

    def _apply(self, dock: PanelDock, drop: RailDrop | RailReorder) -> None:
        if isinstance(drop, RailReorder):
            reorder_in_group(dock, drop.before)
        elif drop.side is None:
            tab_with(self._window, dock, drop.target)
        else:
            split_beside(self._window, dock, drop.target, drop.side)
        self._moved()

    def _hand_off(self, button: RailButton, global_pos: QPoint) -> None:
        """Ends the rail drag and starts Qt's dock drag from the dock's title bar, at the pointer."""
        self._end()
        self._button = None
        button.setDown(False)
        start_qt_dock_drag(self._window, button.dock, global_pos)
