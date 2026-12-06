"""Tests dragging rail buttons: tabbing and splitting docks within a rail, handing off to Qt's dock drag, and the
title bars that drag uses."""
import sys
from unittest.mock import patch

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.dock_rail import RailButton
from intrapaint.ui.window.floating_title_bar import FloatingTitleBar
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.ui.window.panel_dock import PanelDock
from intrapaint.ui.window.qt_dock_drag import TITLE_PRESS_INSET, TITLE_PRESS_Y
from intrapaint.ui.window.rail_drag import DRAG_DISTANCE, PLATFORM_DOCK_DRAG_FORMAT, RailReorder
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase
from test.ui.window.procedural_layout import use_procedural_layout

app = QApplication.instance() or QApplication(sys.argv)

Area = Qt.DockWidgetArea
LEFT = Qt.MouseButton.LeftButton
NO_BUTTON = Qt.MouseButton.NoButton


def _send(widget: QWidget, event_type: QEvent.Type, global_pos: QPoint, button: Qt.MouseButton,
          buttons: Qt.MouseButton) -> None:
    local = widget.mapFromGlobal(global_pos)
    QApplication.sendEvent(widget, QMouseEvent(event_type, QPointF(local), QPointF(global_pos), button, buttons,
                                               Qt.KeyboardModifier.NoModifier))


def _dock_drag_data() -> QMimeData:
    data = QMimeData()
    data.setData(PLATFORM_DOCK_DRAG_FORMAT, b'')
    return data


# The pinned PySide6 takes only a QPoint position for drag enter and move events. Later versions deprecate it in favor
# of QPointF, which the pinned version rejects.
class _DockDragEnter(QDragEnterEvent):
    """A drag enter from a platform dock drag, which names its dock as Qt's would."""

    def __init__(self, pos: QPoint, dock: QObject) -> None:
        # Events don't own their data:
        self._data = _dock_drag_data()
        super().__init__(pos, Qt.DropAction.MoveAction, self._data, NO_BUTTON, Qt.KeyboardModifier.NoModifier)
        self._dock = dock

    def source(self) -> QObject:  # pylint: disable=missing-function-docstring
        return self._dock


class _DockDragMove(QDragMoveEvent):
    """A drag move from a platform dock drag, which names its dock as Qt's would."""

    def __init__(self, pos: QPoint, dock: QObject) -> None:
        # Events don't own their data:
        self._data = _dock_drag_data()
        super().__init__(pos, Qt.DropAction.MoveAction, self._data, NO_BUTTON, Qt.KeyboardModifier.NoModifier)
        self._dock = dock

    def source(self) -> QObject:  # pylint: disable=missing-function-docstring
        return self._dock


class _DockDrop(QDropEvent):
    """A drop from a platform dock drag, which names its dock as Qt's would."""

    def __init__(self, pos: QPoint, dock: QObject) -> None:
        self._data = _dock_drag_data()
        super().__init__(QPointF(pos), Qt.DropAction.MoveAction, self._data, NO_BUTTON,
                         Qt.KeyboardModifier.NoModifier)
        self._dock = dock

    def source(self) -> QObject:  # pylint: disable=missing-function-docstring
        return self._dock


class RailDragTest(IntraPaintTestCase):
    """Builds a MainWindow without AppController, with content in every dock but ControlNet."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: QSize(4000, 3000))
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        size = QSize(64, 64)
        self.window = MainWindow(ImageStack(size, size, size, size,
                                            UndoStack(), AppConfig(), Cache()), AppStateTracker(), HotkeyFilter(),
                                 AppConfig(), Cache(), KeyConfig())
        for dock in self.window.docks:
            if dock is not self.window.dock(DockID.CONTROLNET):
                dock.set_content(QLabel(dock.windowTitle()))
        self.window.resize(1600, 1000)
        self.window.show()
        self._activate()
        self.rail = self.window.rails.rail(Area.RightDockWidgetArea)

    def tearDown(self) -> None:
        for dock in self.window.docks:
            dock.setFloating(False)
        self.window.hide()
        super().tearDown()

    def _activate(self) -> None:
        layout = self.window.layout()
        assert layout is not None
        layout.activate()

    def _button(self, dock: PanelDock) -> RailButton:
        return next(button for button in self.window.rails.rail_for(dock).buttons if button.dock is dock)

    def _center(self, widget: QWidget) -> QPoint:
        return widget.mapToGlobal(widget.rect().center())

    def _press_and_move(self, button: RailButton, *points: QPoint) -> None:
        _send(button, QEvent.Type.MouseButtonPress, self._center(button), LEFT, LEFT)
        for point in points:
            _send(button, QEvent.Type.MouseMove, point, NO_BUTTON, LEFT)

    def _drag(self, button: RailButton, *points: QPoint) -> None:
        """Presses a button, moves through each point, and releases at the last one."""
        self._press_and_move(button, *points)
        _send(button, QEvent.Type.MouseButtonRelease, points[-1], LEFT, NO_BUTTON)
        self._activate()

    def _rail_point(self, along: int) -> QPoint:
        """Returns the screen position `along` px down the right rail's content, at its middle."""
        content = self.rail.content
        return content.mapToGlobal(QPoint(content.width() // 2, along))

    def _group_end(self, group_index: int) -> int:
        group = [button for button in self.rail.groups[group_index] if not button.isHidden()]
        return group[-1].geometry().bottom()

    @staticmethod
    def _group(dock: PanelDock) -> set[PanelDock]:
        return {dock, *dock.group_mates()}

    def test_docked_docks_have_no_title_bar_and_floating_docks_do(self) -> None:
        """A docked dock's content starts at its top edge. Floating shows its floating title bar, and docking hides it
        again."""
        dock = self.window.dock(DockID.LAYERS)
        assert dock.content is not None
        self.assertEqual(dock.content.geometry().top(), 0)
        dock.setFloating(True)
        self.assertIsInstance(dock.titleBarWidget(), FloatingTitleBar)
        dock.setFloating(False)
        self._activate()
        self.assertEqual(dock.content.geometry().top(), 0)

    def test_notch_shows_only_while_docked_and_above_the_content(self) -> None:
        """A docked dock shows its notch in the upper-left corner above the content. Floating hides it."""
        dock = self.window.dock(DockID.LAYERS)
        notch = dock.notch
        self.assertTrue(notch.isVisible())
        self.assertEqual(notch.pos(), QPoint(0, 0))
        children = dock.children()
        self.assertGreater(children.index(notch), children.index(dock.content))
        dock.setFloating(True)
        self.assertFalse(notch.isVisible())
        dock.setFloating(False)
        self._activate()
        self.assertTrue(notch.isVisible())

    def test_dragging_the_notch_floats_the_dock_under_the_pointer(self) -> None:
        """Dragging the notch out of the dock hands off to Qt's dock drag, as a rail button drag does."""
        dock = self.window.dock(DockID.LAYERS)
        notch = dock.notch
        start = notch.mapToGlobal(QPoint(2, 2))
        outside = self.window.mapToGlobal(QPoint(300, 300))
        _send(notch, QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
        _send(notch, QEvent.Type.MouseMove, start + QPoint(DRAG_DISTANCE, DRAG_DISTANCE), NO_BUTTON, LEFT)
        self.assertTrue(dock.isFloating())
        _send(dock, QEvent.Type.MouseMove, outside, NO_BUTTON, LEFT)
        _send(dock, QEvent.Type.MouseButtonRelease, outside, LEFT, NO_BUTTON)
        self.assertTrue(dock.isFloating())

    def test_short_notch_press_does_not_drag(self) -> None:
        """A press that moves less than the drag distance leaves the dock docked."""
        dock = self.window.dock(DockID.LAYERS)
        start = dock.notch.mapToGlobal(QPoint(2, 2))
        _send(dock.notch, QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
        _send(dock.notch, QEvent.Type.MouseMove, start + QPoint(1, 0), NO_BUTTON, LEFT)
        _send(dock.notch, QEvent.Type.MouseButtonRelease, start, LEFT, NO_BUTTON)
        self.assertFalse(dock.isFloating())

    def test_notch_press_off_the_triangle_is_ignored(self) -> None:
        """The corner of the notch's square opposite the triangle does not start a drag."""
        dock = self.window.dock(DockID.LAYERS)
        corner = dock.notch.mapToGlobal(QPoint(14, 14))
        _send(dock.notch, QEvent.Type.MouseButtonPress, corner, LEFT, LEFT)
        _send(dock.notch, QEvent.Type.MouseMove, corner + QPoint(DRAG_DISTANCE * 3, 0), NO_BUTTON, LEFT)
        self.assertFalse(dock.isFloating())

    def test_short_press_is_a_click(self) -> None:
        """Moving less than the drag distance before release still toggles the dock."""
        button = self._button(self.window.dock(DockID.LAYERS))
        start = self._center(button)
        self._drag(button, start + QPoint(DRAG_DISTANCE - 2, 0))
        self.assertTrue(self.window.dock(DockID.LAYERS).isHidden())

    def test_drag_onto_another_group_tabs_the_dock_there(self) -> None:
        """Dropping a button on another group's buttons tabs its dock into that group, open, and the rail regroups."""
        window = self.window
        tools_button = self._button(window.dock(DockID.TOOLS))
        target = self._center(self._button(window.dock(DockID.COLOR)))
        self._drag(tools_button, self._center(tools_button) + QPoint(0, DRAG_DISTANCE), target)
        self.assertIn(window.dock(DockID.TOOLS), self._group(window.dock(DockID.LAYERS)))
        self.assertTrue(window.dock(DockID.TOOLS).is_showing)
        self.assertTrue(window.dock(DockID.LAYERS).isHidden())
        self.assertIn(tools_button, self.rail.groups[1])
        self.assertFalse(window.rail_drag.marker.isVisible())

    def test_drag_past_the_last_group_splits_below_it(self) -> None:
        """Dropping a closed dock's button past the last group puts the dock below that group, open, alone."""
        window = self.window
        color_button = self._button(window.dock(DockID.COLOR))
        self._drag(color_button, self._center(color_button) + QPoint(0, DRAG_DISTANCE),
                   self._rail_point(self._group_end(1) + 20))
        self.assertEqual(self._group(window.dock(DockID.COLOR)), {window.dock(DockID.COLOR)})
        self.assertTrue(window.dock(DockID.COLOR).is_showing)
        self.assertGreater(window.dock(DockID.COLOR).geometry().top(), window.dock(DockID.LAYERS).geometry().bottom())

    def test_drag_between_groups_splits_beside_the_nearer_group(self) -> None:
        """Just after the upper group's buttons, the drop puts the dock below the upper group."""
        window = self.window
        nav_button = self._button(window.dock(DockID.NAVIGATION))
        self._drag(nav_button, self._center(nav_button) + QPoint(0, -DRAG_DISTANCE),
                   self._rail_point(self._group_end(0) + 4))
        self.assertGreater(window.dock(DockID.NAVIGATION).geometry().top(), window.dock(DockID.TOOLS).geometry().bottom())
        self.assertLess(window.dock(DockID.NAVIGATION).geometry().bottom(), window.dock(DockID.LAYERS).geometry().top())
        self.assertEqual(self._group(window.dock(DockID.NAVIGATION)), {window.dock(DockID.NAVIGATION)})

    def _rail_order(self, group_index: int) -> list[PanelDock]:
        return [button.dock for button in self.rail.groups[group_index] if not button.isHidden()]

    def test_drop_in_its_own_place_does_nothing(self) -> None:
        """Dropping a button where it already is in its group changes nothing, and shows no marker on the way."""
        window = self.window
        color_button = self._button(window.dock(DockID.COLOR))
        start = self._center(color_button)
        self._press_and_move(color_button, start + QPoint(0, DRAG_DISTANCE), start + QPoint(0, -DRAG_DISTANCE))
        self.assertFalse(window.rail_drag.marker.isVisible())
        _send(color_button, QEvent.Type.MouseButtonRelease, start, LEFT, NO_BUTTON)
        self.assertTrue(window.dock(DockID.COLOR).isHidden())
        self.assertEqual(self._rail_order(1), window.lower_docks)

    def test_drag_within_its_group_reorders_it_and_opens_the_new_first_dock(self) -> None:
        """Dragging the open first dock's button just past the second one's middle swaps them, and the second dock
        opens in its place, at its size."""
        window = self.window
        layers, color, navigation = window.lower_docks
        layers_geometry = layers.geometry()
        layers_button = self._button(layers)
        past_color = self._center(self._button(color)) + QPoint(0, 2)
        self._press_and_move(layers_button, self._center(layers_button) + QPoint(0, DRAG_DISTANCE), past_color)
        marker = window.rail_drag.marker
        self.assertTrue(marker.isVisible())
        self.assertGreater(marker.geometry().top(), self._button(color).geometry().center().y())
        _send(layers_button, QEvent.Type.MouseButtonRelease, past_color, LEFT, NO_BUTTON)
        self._activate()
        self.assertEqual(self._rail_order(1), [color, layers, navigation])
        self.assertTrue(color.is_showing)
        self.assertTrue(layers.isHidden())
        self.assertEqual(color.geometry(), layers_geometry)
        self.assertFalse(marker.isVisible())

    def test_drag_to_the_front_of_its_group_opens_the_dock(self) -> None:
        """A closed dock's button dragged before its group's first button moves to the front and opens."""
        window = self.window
        layers, color, navigation = window.lower_docks
        navigation_button = self._button(navigation)
        before_layers = self._button(layers).mapToGlobal(QPoint(self._button(layers).width() // 2, 1))
        self._drag(navigation_button, self._center(navigation_button) + QPoint(0, -DRAG_DISTANCE), before_layers)
        self.assertEqual(self._rail_order(1), [navigation, layers, color])
        self.assertTrue(navigation.is_showing)
        self.assertTrue(layers.isHidden())

    def test_clicking_a_closed_dock_moves_its_button_to_the_front_of_its_group(self) -> None:
        """Opening a closed dock from its button puts the button first in its group, ahead of the closed dock."""
        window = self.window
        layers, color, navigation = window.lower_docks
        self._button(navigation).click()
        self._activate()
        self.assertEqual(self._rail_order(1), [navigation, layers, color])
        self.assertTrue(navigation.is_showing)
        self._button(color).click()
        self.assertEqual(self._rail_order(1), [color, navigation, layers])

    def test_marker_outlines_the_target_group(self) -> None:
        """While over another group, the marker covers that group's buttons."""
        window = self.window
        tools_button = self._button(window.dock(DockID.TOOLS))
        layers_button = self._button(window.dock(DockID.LAYERS))
        self._press_and_move(tools_button, self._center(tools_button) + QPoint(0, DRAG_DISTANCE),
                             self._center(layers_button))
        marker = window.rail_drag.marker
        self.assertTrue(marker.isVisible())
        self.assertTrue(marker.geometry().contains(layers_button.geometry()))
        _send(tools_button, QEvent.Type.MouseButtonRelease, self._center(layers_button), LEFT, NO_BUTTON)

    def test_leaving_the_rail_hands_off_to_qt_dock_drag(self) -> None:
        """Dragging a button out of its rail floats its dock under the pointer through Qt's own dock drag."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        button = self._button(dock)
        outside = window.mapToGlobal(QPoint(300, 300))
        self._press_and_move(button, self._center(button) + QPoint(0, DRAG_DISTANCE), outside)
        self.assertTrue(dock.isFloating())
        self.assertIsInstance(dock.titleBarWidget(), FloatingTitleBar)
        _send(dock, QEvent.Type.MouseButtonRelease, outside, LEFT, NO_BUTTON)
        self.assertTrue(dock.isFloating())
        self.assertTrue(dock.geometry().contains(outside) or dock.frameGeometry().contains(outside))

    def _hand_off(self, dock: PanelDock, outside: QPoint) -> None:
        button = self._button(dock)
        self._press_and_move(button, self._center(button) + QPoint(0, DRAG_DISTANCE), outside)

    def test_handing_off_the_open_dock_opens_the_next_dock_in_its_place(self) -> None:
        """Dragging the open dock's button out of the rail leaves its group open at the same size, with the next dock
        in front."""
        window = self.window
        # Qt animates docks into place on the event loop, which tests don't run:
        window.setAnimated(False)
        layers, color, navigation = window.lower_docks
        layers_geometry = layers.geometry()
        outside = window.mapToGlobal(QPoint(300, 300))
        self._hand_off(layers, outside)
        _send(layers, QEvent.Type.MouseButtonRelease, outside, LEFT, NO_BUTTON)
        self._activate()
        self.assertTrue(layers.isFloating())
        self.assertTrue(color.is_showing)
        self.assertEqual(color.geometry(), layers_geometry)
        self.assertTrue(navigation.isHidden())
        self.assertEqual(self._rail_order(1), [color, navigation])

    def test_handing_off_a_closed_dock_leaves_its_group_as_it_was(self) -> None:
        """Dragging a closed dock's button out of the rail floats it, and its group's open dock stays open in place."""
        window = self.window
        # Qt animates docks into place on the event loop, which tests don't run:
        window.setAnimated(False)
        layers, color, _navigation = window.lower_docks
        layers_geometry = layers.geometry()
        outside = window.mapToGlobal(QPoint(300, 300))
        self._hand_off(color, outside)
        self.assertTrue(color.isFloating())
        self.assertTrue(layers.is_showing)
        _send(color, QEvent.Type.MouseButtonRelease, outside, LEFT, NO_BUTTON)
        self._activate()
        self.assertTrue(color.isFloating())
        self.assertTrue(layers.is_showing)
        self.assertEqual(layers.geometry(), layers_geometry)

    def test_hand_off_holds_the_dock_by_its_upper_left(self) -> None:
        """The handed-off dock floats with the pointer near its upper-left corner, give or take Qt's frame offset."""
        dock = self.window.dock(DockID.LAYERS)
        outside = self.window.mapToGlobal(QPoint(300, 300))
        self._hand_off(dock, outside)
        held = dock.mapFromGlobal(outside)
        self.assertLessEqual(abs(held.x() - TITLE_PRESS_INSET), 4)
        self.assertLessEqual(abs(held.y() - TITLE_PRESS_Y), 4)
        _send(dock, QEvent.Type.MouseButtonRelease, outside, LEFT, NO_BUTTON)

    def test_handed_off_drag_back_over_the_rail_places_the_dock_there(self) -> None:
        """Dragging a handed-off dock back over its rail shows the marker, and releasing there places it as a rail
        drop would."""
        window = self.window
        dock = window.dock(DockID.TOOLS)
        self._hand_off(dock, window.mapToGlobal(QPoint(300, 300)))
        self.assertTrue(dock.isFloating())
        target = self._center(self._button(window.dock(DockID.COLOR)))
        _send(dock, QEvent.Type.MouseMove, target, NO_BUTTON, LEFT)
        self.assertTrue(window.rail_drag.marker.isVisible())
        _send(dock, QEvent.Type.MouseButtonRelease, target, LEFT, NO_BUTTON)
        self._activate()
        self.assertFalse(dock.isFloating())
        self.assertIn(dock, self._group(window.dock(DockID.LAYERS)))
        self.assertTrue(dock.is_showing)
        self.assertFalse(window.rail_drag.marker.isVisible())

    def test_floating_dock_dragged_onto_a_rail_is_placed_there(self) -> None:
        """A floating dock dragged by its own title bar and released on another group's buttons is tabbed into that
        group, open."""
        window = self.window
        dock = window.dock(DockID.NAVIGATION)
        dock.open_in_group()
        dock.setFloating(True)
        target = self._center(self._button(window.dock(DockID.TOOLS)))
        _send(dock, QEvent.Type.MouseMove, target, NO_BUTTON, LEFT)
        _send(dock, QEvent.Type.MouseButtonRelease, target, LEFT, NO_BUTTON)
        self._activate()
        self.assertFalse(dock.isFloating())
        self.assertIn(dock, self._group(window.dock(DockID.TOOLS)))
        self.assertTrue(dock.is_showing)

    def test_floating_dock_released_off_the_rails_stays_floating(self) -> None:
        """Leaving the rail hides the marker, and a release elsewhere leaves the dock to Qt."""
        window = self.window
        dock = window.dock(DockID.NAVIGATION)
        dock.open_in_group()
        dock.setFloating(True)
        _send(dock, QEvent.Type.MouseMove, self._rail_point(self._group_end(1) + 20), NO_BUTTON, LEFT)
        away = window.mapToGlobal(QPoint(300, 300))
        _send(dock, QEvent.Type.MouseMove, away, NO_BUTTON, LEFT)
        self.assertFalse(window.rail_drag.marker.isVisible())
        _send(dock, QEvent.Type.MouseButtonRelease, away, LEFT, NO_BUTTON)
        self.assertTrue(dock.isFloating())

    def test_drop_pending_when_a_dock_docks_is_not_applied_later(self) -> None:
        """A floating dock docked while over a rail drops that rail placement, so its next release leaves it
        floating."""
        window = self.window
        dock = window.dock(DockID.NAVIGATION)
        dock.open_in_group()
        dock.setFloating(True)
        target = self._center(self._button(window.dock(DockID.TOOLS)))
        _send(dock, QEvent.Type.MouseMove, target, NO_BUTTON, LEFT)
        self.assertTrue(window.rail_drag.marker.isVisible())
        dock.setFloating(False)
        self.assertFalse(window.rail_drag.marker.isVisible())
        dock.setFloating(True)
        _send(dock, QEvent.Type.MouseButtonRelease, target, LEFT, NO_BUTTON)
        self._activate()
        self.assertTrue(dock.isFloating())

    def test_platform_dock_drag_events_do_not_place_a_floating_dock(self) -> None:
        """Where Qt's dock drag is a platform drag, the mouse and move events a floating dock gets over a rail leave it
        floating."""
        window = self.window
        dock = window.dock(DockID.NAVIGATION)
        dock.open_in_group()
        dock.setFloating(True)
        target = self._center(self._button(window.dock(DockID.TOOLS)))
        with patch('intrapaint.ui.window.rail_drag.uses_platform_dock_drag', return_value=True):
            _send(dock, QEvent.Type.MouseMove, target, NO_BUTTON, LEFT)
            self.assertFalse(window.rail_drag.marker.isVisible())
            _send(dock, QEvent.Type.MouseButtonRelease, target, LEFT, NO_BUTTON)
        self._activate()
        self.assertTrue(dock.isFloating())

    def test_platform_dock_drag_hand_off_sends_no_move_after_the_drag(self) -> None:
        """Where the move that starts Qt's dock drag returns after the drop, the hand-off sends the dock nothing
        more."""
        dock = self.window.dock(DockID.LAYERS)
        sent: list[QEvent.Type] = []

        def record(widget: QWidget, event: QEvent) -> bool:
            if widget is dock and isinstance(event, QMouseEvent):
                sent.append(event.type())
            return send_event(widget, event)
        send_event = QApplication.sendEvent
        start = dock.notch.mapToGlobal(QPoint(2, 2))
        with patch('intrapaint.ui.window.qt_dock_drag.uses_platform_dock_drag', return_value=True), \
                patch('intrapaint.ui.window.qt_dock_drag.QApplication.sendEvent', side_effect=record):
            _send(dock.notch, QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
            _send(dock.notch, QEvent.Type.MouseMove, start + QPoint(DRAG_DISTANCE, DRAG_DISTANCE), NO_BUTTON, LEFT)
        self.assertEqual(sent, [QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove])
        _send(dock, QEvent.Type.MouseButtonRelease, start, LEFT, NO_BUTTON)

    def _send_drag(self, event: QEvent) -> None:
        """Passes a drag event to the rail drag's window filter. QApplication delivers drag moves and drops only during
        a real drag."""
        self.window.rail_drag.eventFilter(self.window, event)

    def _platform_drag(self, dock: PanelDock, *points: QPoint) -> bool:
        """Sends a platform dock drag of a floating dock through each screen point, dropped at the last. Returns
        whether the drop was accepted."""
        window = self.window
        local = [window.mapFromGlobal(point) for point in points]
        self._send_drag(_DockDragEnter(local[0], dock))
        for point in local:
            self._send_drag(_DockDragMove(point, dock))
        drop = _DockDrop(local[-1], dock)
        self._send_drag(drop)
        return drop.isAccepted()

    def _floating_navigation_dock(self) -> PanelDock:
        dock = self.window.dock(DockID.NAVIGATION)
        dock.open_in_group()
        dock.setFloating(True)
        return dock

    def test_platform_dock_drag_onto_a_rail_shows_the_marker(self) -> None:
        """A platform dock drag moving over another group's buttons shows the tab marker, and leaving the window hides
        it."""
        window = self.window
        dock = self._floating_navigation_dock()
        target = window.mapFromGlobal(self._center(self._button(window.dock(DockID.TOOLS))))
        self._send_drag(_DockDragEnter(target, dock))
        move = _DockDragMove(target, dock)
        self._send_drag(move)
        self.assertTrue(move.isAccepted())
        self.assertTrue(window.rail_drag.marker.isVisible())
        self._send_drag(QDragLeaveEvent())
        self.assertFalse(window.rail_drag.marker.isVisible())

    def test_platform_dock_drag_dropped_on_a_rail_is_placed_there(self) -> None:
        """A platform dock drag dropped on another group's buttons is accepted, and once Qt's drag ends the dock is
        tabbed into that group, open."""
        window = self.window
        dock = self._floating_navigation_dock()
        away = window.mapToGlobal(QPoint(300, 300))
        self.assertTrue(self._platform_drag(dock, away, self._center(self._button(window.dock(DockID.TOOLS)))))
        self.assertTrue(dock.isFloating())
        self.assertFalse(window.rail_drag.marker.isVisible())
        window.rail_drag.finish_platform_drag()
        self._activate()
        self.assertFalse(dock.isFloating())
        self.assertIn(dock, self._group(window.dock(DockID.TOOLS)))
        self.assertTrue(dock.is_showing)

    def test_platform_dock_drag_between_groups_splits_beside_the_nearer_group(self) -> None:
        """A platform dock drag dropped just past a group's buttons splits the dock below that group."""
        window = self.window
        dock = self._floating_navigation_dock()
        point = self._rail_point(self._group_end(0) + 2)
        target = window.rail_drag.drop_in(self.rail, dock, point)
        assert target is not None and not isinstance(target, RailReorder)
        self.assertTrue(self._platform_drag(dock, point))
        window.rail_drag.finish_platform_drag()
        self._activate()
        self.assertFalse(dock.isFloating())
        self.assertNotIn(dock, self._group(target.target))
        self.assertEqual(window.dockWidgetArea(dock), Area.RightDockWidgetArea)

    def test_platform_dock_drag_moved_off_the_rail_is_left_to_qt(self) -> None:
        """A platform dock drag that leaves the rail hides the marker, and its drop elsewhere places nothing."""
        window = self.window
        dock = self._floating_navigation_dock()
        on_rail = self._center(self._button(window.dock(DockID.TOOLS)))
        away = window.mapToGlobal(QPoint(300, 300))
        self._platform_drag(dock, on_rail, away)
        self.assertFalse(window.rail_drag.marker.isVisible())
        window.rail_drag.finish_platform_drag()
        self._activate()
        self.assertTrue(dock.isFloating())

    def test_drag_without_dock_drag_data_is_ignored(self) -> None:
        """A drag over a rail that isn't Qt's dock drag shows no marker."""
        window = self.window
        dock = self._floating_navigation_dock()
        target = window.mapFromGlobal(self._center(self._button(window.dock(DockID.TOOLS))))
        data = QMimeData()
        self._send_drag(QDragMoveEvent(target, Qt.DropAction.MoveAction, data, NO_BUTTON,
                                       Qt.KeyboardModifier.NoModifier))
        self.assertFalse(window.rail_drag.marker.isVisible())
        window.rail_drag.finish_platform_drag()
        self.assertTrue(dock.isFloating())
