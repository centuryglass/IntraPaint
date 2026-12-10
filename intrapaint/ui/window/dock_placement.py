"""Moves that place a main window dock: tab it with a group, split it beside a group, or move it to a window edge.

- The dock menu and dragging a rail button both place docks through these functions.
- A placed dock opens in front of its group. Moves run inside `PanelDock.placing_docks`, so docking a floating dock
  along the way closes nothing.
- A dock moved out of its group while open leaves the group open at its size, with the group's next dock in front
  (`PanelDock.open_next_in_group`).
- `QMainWindow.splitDockWidget` tabs the new dock into the first dock's group when that dock is tabbed, and only
  places after. Splitting beside a group edits the saved layout instead (`split_dock_beside`).
- A group move places the group's first dock with content as a single move would, then tabs the group's other docks in
  behind it in order (`movable_group` lists them). The group's open dock opens in front, and a group with none stays
  closed.
"""
import logging
from enum import Enum
from typing import Optional

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtWidgets import QMainWindow

from intrapaint.ui.window.dock_state import move_dock_to_area_start, split_dock_beside
from intrapaint.ui.window.panel_dock import PanelDock

logger = logging.getLogger(__name__)


class DockEdge(Enum):
    """A window edge a dock can be moved to, as its dock area."""
    LEFT = Qt.DockWidgetArea.LeftDockWidgetArea
    RIGHT = Qt.DockWidgetArea.RightDockWidgetArea
    TOP = Qt.DockWidgetArea.TopDockWidgetArea
    BOTTOM = Qt.DockWidgetArea.BottomDockWidgetArea


class SplitSide(Enum):
    """A side of a tab group a dock can be split onto, as the split's orientation and whether the dock goes after."""
    LEFT = (Qt.Orientation.Horizontal, False)
    RIGHT = (Qt.Orientation.Horizontal, True)
    ABOVE = (Qt.Orientation.Vertical, False)
    BELOW = (Qt.Orientation.Vertical, True)


def _show_for_placement(dock: PanelDock) -> None:
    dock.open_next_in_group()
    dock.setFloating(False)
    dock.show()


def _tabify(window: QMainWindow, target: PanelDock, dock: PanelDock) -> None:
    """Moves a docked dock into a docked target's tab group, leaving it hidden.

    `QMainWindow.tabifyDockWidget` can leave the dock's old item in the layout, so the dock is in two places, and it
    ignores a dock tabbed with another visible dock. Removing the dock first avoids both.
    """
    window.removeDockWidget(dock)
    window.tabifyDockWidget(target, dock)


def tab_with(window: QMainWindow, dock: PanelDock, target: PanelDock) -> None:
    """Moves a dock into a docked target's tab group, open in front."""
    with PanelDock.placing_docks():
        dock.open_next_in_group()
        dock.setFloating(False)
        _tabify(window, target, dock)
    dock.open_in_group()


def reorder_in_group(dock: PanelDock, before: Optional[PanelDock]) -> None:
    """Moves a dock within its tab group's order, just before another dock of the group, or to the group's end with
    None. The group's first dock with content then opens in front."""
    dock.move_in_group(before)
    leader = next((member for member in dock.group() if member.is_available), None)
    if leader is not None:
        leader.open_in_group()


def move_to_edge(window: QMainWindow, dock: PanelDock, edge: DockEdge) -> None:
    """Moves a dock into a new strip running the full length of a window edge, outside every other strip there: a
    column for Left and Right, a row for Top and Bottom."""
    with PanelDock.placing_docks():
        _show_for_placement(dock)
        across = Qt.Orientation.Horizontal if edge in (DockEdge.LEFT, DockEdge.RIGHT) else Qt.Orientation.Vertical
        # `addDockWidget` can leave the dock's old item in the layout, as `tabifyDockWidget` can (`_tabify`):
        window.removeDockWidget(dock)
        window.addDockWidget(edge.value, dock, across)
        dock.show()
        if edge in (DockEdge.LEFT, DockEdge.TOP):
            # addDockWidget appends, which is the side nearest the canvas for Left and Top:
            reordered = move_dock_to_area_start(window.saveState().data(), edge.value, across, dock.objectName())
            if reordered is None:
                logger.warning(f'Could not move {dock.objectName()} to the outer side of its area')
            else:
                window.restoreState(QByteArray(reordered))


def movable_group(dock: PanelDock) -> list[PanelDock]:
    """Returns the docks a group move of a dock's tab group moves: the group in tab order, open or closed, docks
    without content included, and removed docks left out. A floating dock's group is itself alone.

    A removed dock stays where it was, so adding it back returns it there (see `PanelDock.set_removed`).
    """
    return [member for member in dock.group() if not member.is_removed]


def _group_front(group: list[PanelDock]) -> Optional[PanelDock]:
    return next((dock for dock in group if dock.is_available and not dock.isHidden()), None)


def _tab_in_behind(window: QMainWindow, leader: PanelDock, docks: list[PanelDock]) -> None:
    """Tabs each of `docks` but the leader into the leader's group, after its docks, in order, leaving them hidden."""
    with PanelDock.placing_docks():
        for dock in docks:
            if dock is not leader:
                dock.setFloating(False)
                _tabify(window, leader, dock)


def _reopen(group: list[PanelDock], front: Optional[PanelDock]) -> None:
    """Opens a moved group's front dock in its new group, or closes the group's docks with content if it had none."""
    if front is not None:
        front.open_in_group()
        return
    for dock in group:
        if dock.is_available:
            dock.hide()


def move_group_to_edge(window: QMainWindow, group: list[PanelDock], edge: DockEdge,
                       front: Optional[PanelDock] = None) -> None:
    """Moves a tab group into a new strip along a window edge, as `move_to_edge` moves one dock.

    `front` opens in front, defaulting to the group's open dock. Does nothing if no dock in the group has content.
    """
    leader = next((dock for dock in group if dock.is_available), None)
    if leader is None:
        return
    if front is None:
        front = _group_front(group)
    move_to_edge(window, leader, edge)
    _tab_in_behind(window, leader, group)
    _reopen(group, front)


def move_all_to_edge(window: QMainWindow, docks: list[PanelDock], edge: DockEdge) -> None:
    """Moves every dock with content into one tab group along a window edge. The first open dock stays open in front,
    or the first dock if none is open, and the others close."""
    docks = [dock for dock in docks if dock.is_available]
    if len(docks) == 0:
        return
    move_group_to_edge(window, docks, edge, next((dock for dock in docks if not dock.isHidden()), docks[0]))


def tab_group_with(window: QMainWindow, group: list[PanelDock], target: PanelDock) -> None:
    """Moves a tab group into a docked target's group, after the target group's docks. The moved group's open dock
    opens in front, and with none the target group's open dock stays open. Does nothing if the target is in `group`."""
    if target in group:
        return
    front = _group_front(group)
    _tab_in_behind(window, target, group)
    _reopen(group, front)


def split_beside(window: QMainWindow, dock: PanelDock, target: PanelDock, side: SplitSide) -> bool:
    """Moves a dock into a group of its own on one side of the target's tab group, open, and gives the two equal
    shares of the group's old size. Returns whether it moved.

    The target's group keeps its other docks and its open dock.
    """
    orientation, after = side.value
    successor = dock.open_next_in_group()
    with PanelDock.placing_docks():
        dock.setFloating(False)
        state = split_dock_beside(window.saveState().data(), dock.objectName(), target.objectName(), orientation,
                                  after)
        if state is None:
            logger.warning(f'Could not split {dock.objectName()} beside {target.objectName()}')
            if successor is not None:
                successor.hide()
            return False
        window.restoreState(QByteArray(state))
    dock.open_in_group()
    layout = window.layout()
    if layout is not None:
        layout.activate()
    front = next((mate for mate in [target, *target.group_mates()] if not mate.isHidden()), None)
    if front is not None:
        horizontal = orientation == Qt.Orientation.Horizontal
        total = sum(placed.width() if horizontal else placed.height() for placed in (front, dock))
        window.resizeDocks([front, dock], [total - total // 2, total // 2], orientation)
    return True


def split_group_beside(window: QMainWindow, group: list[PanelDock], target: PanelDock, side: SplitSide) -> bool:
    """Moves a tab group to one side of the target's tab group, as `split_beside` moves one dock, and returns whether it
    moved. The moved group keeps its open dock.

    Does nothing if the target is in `group` or no dock in the group has content.
    """
    leader = next((dock for dock in group if dock.is_available), None)
    if leader is None or target in group:
        return False
    front = _group_front(group)
    if not split_beside(window, leader, target, side):
        return False
    _tab_in_behind(window, leader, group)
    _reopen(group, front)
    return True
