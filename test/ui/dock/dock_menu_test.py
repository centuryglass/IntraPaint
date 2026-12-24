"""Tests the dock context menu: its entries, the moves it makes, and where right-clicking opens it."""
import sys
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QTabBar

from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.dock.dock_menu import MENU_DOCK, MENU_FLOAT, MENU_GROUP, MENU_HIDE_PANEL, \
    MENU_MOVE_ALL_TO_EDGE, MENU_MOVE_GROUP_TO_EDGE, MENU_MOVE_TO_EDGE, MENU_SPLIT_BESIDE, MENU_SPLIT_GROUP_BESIDE, \
    MENU_TAB_GROUP_WITH, MENU_TAB_WITH, edge_title, group_label, side_title
from intrapaint.ui.dock.dock_placement import DockEdge, SplitSide, move_all_to_edge, move_to_edge, tab_with
from intrapaint.ui.dock.dock_registry import DockID
from intrapaint.ui.dock.dock_state import read_dock_groups
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.ui.dock.panel_dock import PanelDock
from test.base_test_case import IntraPaintTestCase
from test.ui.dock.procedural_layout import use_procedural_layout

app = QApplication.instance() or QApplication(sys.argv)

Area = Qt.DockWidgetArea


class DockMenuTest(IntraPaintTestCase):
    """Builds a MainWindow without AppController, with content in every dock but ControlNet."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: QSize(4000, 3000))
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        test_size = QSize(64, 64)
        self.window = MainWindow(ImageStack(test_size, test_size, test_size, test_size,
                                            self.undo_stack, self.app_config, self.cache), self.app_state,
                                 self.hotkey_filter, self.app_config, self.cache, self.key_config)
        for dock in self.window.docks:
            if dock is not self.window.dock(DockID.CONTROLNET):
                dock.set_content(QLabel(dock.windowTitle()))
        self.window.resize(1600, 1000)
        self.window.show()
        self._activate()

    def tearDown(self) -> None:
        for dock in self.window.docks:
            dock.setFloating(False)
        self.window.hide()
        super().tearDown()

    def _activate(self) -> None:
        layout = self.window.layout()
        assert layout is not None
        layout.activate()

    @staticmethod
    def _entries(menu: QMenu) -> dict[str, QAction]:
        return {action.text(): action for action in menu.actions() if not action.isSeparator()}

    def _submenu(self, dock: PanelDock, title: str) -> QMenu:
        submenu = self._entries(self.window.dock_menu(dock))[title].menu()
        assert submenu is not None
        return submenu

    def _trigger(self, dock: PanelDock, *path: str) -> None:
        """Triggers a dock menu entry, given the titles leading to it."""
        menu = self.window.dock_menu(dock)
        for title in path[:-1]:
            submenu = self._entries(menu)[title].menu()
            assert submenu is not None
            menu = submenu
        self._entries(menu)[path[-1]].trigger()
        self._activate()

    @staticmethod
    def _group(dock: PanelDock) -> set[PanelDock]:
        return {dock, *dock.group_mates()}

    def _open_docks(self) -> set[PanelDock]:
        return {dock for dock in self.window.docks if not dock.isHidden()}

    def _shown_tab_bars(self) -> list[QTabBar]:
        return [bar for bar in self.window.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
                if not bar.isHidden() and not bar.size().isNull()]

    def test_menu_entries(self) -> None:
        """An open docked dock's menu has every entry in order, with one edge per Move to edge entry."""
        menu = self.window.dock_menu(self.window.dock(DockID.TOOLS))
        self.assertEqual(list(self._entries(menu)),
                         [MENU_TAB_WITH, MENU_SPLIT_BESIDE, MENU_MOVE_TO_EDGE, MENU_GROUP, MENU_FLOAT,
                          MENU_HIDE_PANEL, MENU_MOVE_ALL_TO_EDGE])
        for title in (MENU_MOVE_TO_EDGE, MENU_MOVE_ALL_TO_EDGE):
            self.assertEqual(list(self._entries(self._submenu(self.window.dock(DockID.TOOLS), title))),
                             [edge_title(edge) for edge in DockEdge])
        group_menu = self._submenu(self.window.dock(DockID.TOOLS), MENU_GROUP)
        self.assertEqual(list(self._entries(group_menu)),
                         [MENU_MOVE_GROUP_TO_EDGE, MENU_TAB_GROUP_WITH, MENU_SPLIT_GROUP_BESIDE])
        edge_menu = self._entries(group_menu)[MENU_MOVE_GROUP_TO_EDGE].menu()
        assert edge_menu is not None
        self.assertEqual(list(self._entries(edge_menu)), [edge_title(edge) for edge in DockEdge])

    def test_tab_with_lists_other_groups(self) -> None:
        """Tab with lists each other docked group by its open dock, counting its closed docks with content, and leaves
        out the dock's own group."""
        window = self.window
        expected_lower = group_label([window.dock(DockID.LAYERS), window.dock(DockID.COLOR), window.dock(DockID.NAVIGATION)])
        self.assertEqual(list(self._entries(self._submenu(window.dock(DockID.TOOLS), MENU_TAB_WITH))), [expected_lower])
        expected_upper = group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)])
        self.assertEqual(list(self._entries(self._submenu(window.dock(DockID.COLOR), MENU_TAB_WITH))), [expected_upper])

    def test_tab_with_lists_a_group_with_no_open_dock(self) -> None:
        """A group whose docks are all closed is still a Tab with target, labeled by its first dock."""
        window = self.window
        window.dock(DockID.LAYERS).hide()
        self._trigger(window.dock(DockID.TOOLS), MENU_TAB_WITH,
                      group_label([window.dock(DockID.LAYERS), window.dock(DockID.COLOR), window.dock(DockID.NAVIGATION)]))
        self.assertIn(window.dock(DockID.LAYERS), self._group(window.dock(DockID.TOOLS)))
        self.assertTrue(window.dock(DockID.TOOLS).is_showing)

    def test_tab_with_joins_group(self) -> None:
        """Tab with moves the dock into the target's group as its open dock, and closes the dock that was open."""
        window = self.window
        self._trigger(window.dock(DockID.COLOR), MENU_TAB_WITH, group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)]))
        self.assertIn(window.dock(DockID.TOOLS), self._group(window.dock(DockID.COLOR)))
        self.assertNotIn(window.dock(DockID.LAYERS), self._group(window.dock(DockID.COLOR)))
        self.assertTrue(window.dock(DockID.COLOR).is_showing)
        self.assertEqual(self._open_docks(), {window.dock(DockID.COLOR), window.dock(DockID.LAYERS)})
        self.assertEqual(self._shown_tab_bars(), [])

    def test_split_beside_each_side(self) -> None:
        """Split beside puts the dock on that side of the target group, in a group of its own, open, and leaves the
        target group's docks and open dock as they were."""
        window = self.window
        upper_label = group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)])
        tools_group = self._group(window.dock(DockID.TOOLS))
        checks = {
            SplitSide.LEFT: lambda moved, target: moved.geometry().right() < target.geometry().left(),
            SplitSide.RIGHT: lambda moved, target: moved.geometry().left() > target.geometry().right(),
            SplitSide.ABOVE: lambda moved, target: moved.geometry().bottom() < target.geometry().top(),
            SplitSide.BELOW: lambda moved, target: moved.geometry().top() > target.geometry().bottom()
        }
        for side, is_beside in checks.items():
            with self.subTest(side=side):
                window.reset_dock_layout()
                self._activate()
                self._trigger(window.dock(DockID.COLOR), MENU_SPLIT_BESIDE, upper_label, side_title(side))
                self.assertTrue(is_beside(window.dock(DockID.COLOR), window.dock(DockID.TOOLS)))
                self.assertEqual(self._group(window.dock(DockID.COLOR)), {window.dock(DockID.COLOR)})
                self.assertEqual(self._group(window.dock(DockID.TOOLS)), tools_group)
                self.assertEqual(self._open_docks(), {window.dock(DockID.TOOLS), window.dock(DockID.COLOR), window.dock(DockID.LAYERS)})
                self.assertEqual(self._shown_tab_bars(), [])
                self.assertEqual(window.rails.rail_for(window.dock(DockID.COLOR)).area, Area.RightDockWidgetArea)

    def test_split_beside_shares_the_group_size(self) -> None:
        """The split dock and the target group share the group's old size equally."""
        window = self.window
        self._trigger(window.dock(DockID.COLOR), MENU_SPLIT_BESIDE, group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)]),
                      side_title(SplitSide.LEFT))
        self.assertLessEqual(abs(window.dock(DockID.COLOR).width() - window.dock(DockID.TOOLS).width()), 1)

    def test_split_beside_its_own_group(self) -> None:
        """A dock splits beside its own group while the group holds another dock with content, and the group keeps
        its other docks."""
        window = self.window
        lower_label = group_label([window.dock(DockID.LAYERS), window.dock(DockID.COLOR), window.dock(DockID.NAVIGATION)])
        self._trigger(window.dock(DockID.LAYERS), MENU_SPLIT_BESIDE, lower_label, side_title(SplitSide.BELOW))
        self.assertGreater(window.dock(DockID.LAYERS).geometry().top(), window.dock(DockID.COLOR).geometry().bottom())
        self.assertEqual(self._group(window.dock(DockID.COLOR)),
                         {window.dock(DockID.COLOR), window.dock(DockID.NAVIGATION), window.dock(DockID.HISTORY)})
        self.assertEqual(self._group(window.dock(DockID.LAYERS)), {window.dock(DockID.LAYERS)})
        self.assertFalse(window.dock(DockID.COLOR).isHidden())

    def test_split_beside_leaves_out_a_group_of_only_the_dock(self) -> None:
        """A group holding only the dock isn't a Split beside target, and with no other group the entry is
        disabled."""
        window = self.window
        window.move_all_docks_to_edge(DockEdge.LEFT)
        self._activate()
        self.assertTrue(self._entries(window.dock_menu(window.dock(DockID.TOOLS)))[MENU_SPLIT_BESIDE].isEnabled())
        self._trigger(window.dock(DockID.TOOLS), MENU_MOVE_TO_EDGE, edge_title(DockEdge.RIGHT))
        split_menu = self._submenu(window.dock(DockID.TOOLS), MENU_SPLIT_BESIDE)
        others = [dock for dock in window.docks if dock.is_available and dock is not window.dock(DockID.TOOLS)]
        self.assertEqual(list(self._entries(split_menu)), [group_label(sorted(others, key=lambda d: d.isHidden()))])

    def test_split_beside_docks_a_floating_or_closed_dock(self) -> None:
        """A floating or closed dock split beside a group is docked there and open."""
        window = self.window
        upper_label = group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)])
        self._trigger(window.dock(DockID.NAVIGATION), MENU_FLOAT)
        self._trigger(window.dock(DockID.NAVIGATION), MENU_SPLIT_BESIDE, upper_label, side_title(SplitSide.ABOVE))
        self.assertFalse(window.dock(DockID.NAVIGATION).isFloating())
        self.assertTrue(window.dock(DockID.NAVIGATION).is_showing)
        self.assertLess(window.dock(DockID.NAVIGATION).geometry().bottom(), window.dock(DockID.TOOLS).geometry().top())
        window.dock(DockID.COLOR).hide()
        self._trigger(window.dock(DockID.COLOR), MENU_SPLIT_BESIDE, upper_label, side_title(SplitSide.LEFT))
        self.assertTrue(window.dock(DockID.COLOR).is_showing)
        self.assertLess(window.dock(DockID.COLOR).geometry().right(), window.dock(DockID.TOOLS).geometry().left())

    def test_split_beside_another_area(self) -> None:
        """A dock in another area moves to the target group's area."""
        window = self.window
        self._trigger(window.dock(DockID.COLOR), MENU_MOVE_TO_EDGE, edge_title(DockEdge.BOTTOM))
        self._trigger(window.dock(DockID.COLOR), MENU_SPLIT_BESIDE,
                      group_label([window.dock(DockID.LAYERS), window.dock(DockID.NAVIGATION)]), side_title(SplitSide.RIGHT))
        self.assertEqual(window.dockWidgetArea(window.dock(DockID.COLOR)), Area.RightDockWidgetArea)
        self.assertGreater(window.dock(DockID.COLOR).geometry().left(), window.dock(DockID.LAYERS).geometry().right())
        self.assertEqual(window.rails.rail_for(window.dock(DockID.COLOR)).area, Area.RightDockWidgetArea)

    def test_tab_with_disabled_without_other_groups(self) -> None:
        """With every dock in one group, Tab with is disabled."""
        window = self.window
        window.move_all_docks_to_edge(DockEdge.LEFT)
        self._activate()
        tab_with = self._entries(window.dock_menu(window.dock(DockID.TOOLS)))[MENU_TAB_WITH]
        self.assertFalse(tab_with.isEnabled())

    def test_move_to_each_edge(self) -> None:
        """Move to edge docks the dock in that edge's area, outside its old group."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        for edge in (DockEdge.LEFT, DockEdge.TOP, DockEdge.BOTTOM, DockEdge.RIGHT):
            self._trigger(dock, MENU_MOVE_TO_EDGE, edge_title(edge))
            self.assertEqual(window.dockWidgetArea(dock), edge.value, edge)
            self.assertTrue(dock.is_showing, edge)
            self.assertEqual(self._group(dock), {dock}, edge)
            self.assertEqual(self._shown_tab_bars(), [], edge)

    def test_rail_button_follows_a_move_to_each_edge(self) -> None:
        """Moving a dock to an edge, alone or with every panel, moves its rail button to that edge's rail."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        for edge in (DockEdge.LEFT, DockEdge.RIGHT, DockEdge.TOP, DockEdge.BOTTOM):
            self._trigger(dock, MENU_MOVE_TO_EDGE, edge_title(edge))
            rail = window.rails.rail_for(dock)
            self.assertEqual(rail.area, edge.value, edge)
            self.assertIn(dock, [button.dock for button in rail.buttons if not button.isHidden()], edge)
        for edge in (DockEdge.TOP, DockEdge.RIGHT):
            window.move_all_docks_to_edge(edge)
            for moved in (dock for dock in window.docks if dock.is_available):
                self.assertEqual(window.rails.rail_for(moved).area, edge.value, (edge, moved.objectName()))

    def test_move_to_edge_spans_the_edge(self) -> None:
        """Moving to an edge that holds docks adds a strip running the full length of that edge."""
        window = self.window
        self._trigger(window.dock(DockID.LAYERS), MENU_MOVE_TO_EDGE, edge_title(DockEdge.BOTTOM))
        self._trigger(window.dock(DockID.TOOLS), MENU_MOVE_TO_EDGE, edge_title(DockEdge.BOTTOM))
        self.assertTrue(window.dock(DockID.LAYERS).geometry().bottom() < window.dock(DockID.TOOLS).geometry().top()
                        or window.dock(DockID.TOOLS).geometry().bottom() < window.dock(DockID.LAYERS).geometry().top())
        self.assertEqual(window.dock(DockID.TOOLS).width(), window.dock(DockID.LAYERS).width())
        # Right holds two stacked groups, and the new column spans both:
        self._trigger(window.dock(DockID.NAVIGATION), MENU_MOVE_TO_EDGE, edge_title(DockEdge.RIGHT))
        self.assertGreater(window.dock(DockID.NAVIGATION).height(), window.dock(DockID.COLOR).height())
        self.assertGreater(window.dock(DockID.NAVIGATION).height(), window.dock(DockID.GENERATION).height())

    def test_move_to_edge_goes_outermost(self) -> None:
        """A dock moved to an edge that holds docks lands on that edge's outer side, away from the canvas."""
        window = self.window
        moved = window.dock(DockID.NAVIGATION)
        others = [window.dock(DockID.TOOLS), window.dock(DockID.LAYERS)]
        outermost = {
            DockEdge.LEFT: lambda dock: -dock.geometry().left(),
            DockEdge.RIGHT: lambda dock: dock.geometry().right(),
            DockEdge.TOP: lambda dock: -dock.geometry().top(),
            DockEdge.BOTTOM: lambda dock: dock.geometry().bottom()
        }
        for edge, extent in outermost.items():
            for dock in others:
                self._trigger(dock, MENU_MOVE_TO_EDGE, edge_title(edge))
            self._trigger(moved, MENU_MOVE_TO_EDGE, edge_title(edge))
            self.assertEqual(window.dockWidgetArea(moved), edge.value, edge)
            for dock in others:
                self.assertEqual(window.dockWidgetArea(dock), edge.value, edge)
                self.assertGreater(extent(moved), extent(dock), (edge, dock.objectName()))
            self.assertTrue(moved.is_showing, edge)

    def test_move_to_edge_opens_closed_dock(self) -> None:
        """A closed dock opens when moved, as from its rail button."""
        window = self.window
        window.dock(DockID.COLOR).hide()
        self.assertNotIn(MENU_HIDE_PANEL, self._entries(window.dock_menu(window.dock(DockID.COLOR))))
        self._trigger(window.dock(DockID.COLOR), MENU_MOVE_TO_EDGE, edge_title(DockEdge.LEFT))
        self.assertTrue(window.dock(DockID.COLOR).is_showing)
        self.assertEqual(window.dockWidgetArea(window.dock(DockID.COLOR)), Area.LeftDockWidgetArea)

    def test_float_and_dock(self) -> None:
        """Float floats the dock, and a floating dock's menu offers Dock instead."""
        window = self.window
        self._trigger(window.dock(DockID.NAVIGATION), MENU_FLOAT)
        self.assertTrue(window.dock(DockID.NAVIGATION).isFloating())
        entries = self._entries(window.dock_menu(window.dock(DockID.NAVIGATION)))
        self.assertNotIn(MENU_FLOAT, entries)
        self.assertNotIn(group_label([window.dock(DockID.NAVIGATION)]), self._entries(entries[MENU_TAB_WITH].menu()))
        self._trigger(window.dock(DockID.NAVIGATION), MENU_DOCK)
        self.assertFalse(window.dock(DockID.NAVIGATION).isFloating())

    def test_moving_the_open_dock_out_of_its_group_opens_the_next_dock_in_its_place(self) -> None:
        """Each move that takes the open dock out of its group leaves the group open at the same size, with its next
        dock in front."""
        window = self.window
        window.setAnimated(False)
        upper_label = group_label([window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)])
        moves = {
            'tab with': (MENU_TAB_WITH, upper_label),
            'split beside': (MENU_SPLIT_BESIDE, upper_label, side_title(SplitSide.LEFT)),
            'move to edge': (MENU_MOVE_TO_EDGE, edge_title(DockEdge.LEFT)),
            'float': (MENU_FLOAT,)
        }
        for name, path in moves.items():
            with self.subTest(move=name):
                window.reset_dock_layout()
                self._activate()
                layers, color, navigation, _history = window.lower_docks
                layers_geometry = layers.geometry()
                self._trigger(layers, *path)
                self.assertNotIn(layers, self._group(color))
                self.assertTrue(color.is_showing)
                self.assertTrue(navigation.isHidden())
                self.assertEqual(color.geometry(), layers_geometry)
                self.assertEqual(self._shown_tab_bars(), [])

    def test_moving_a_closed_dock_out_of_its_group_leaves_the_open_dock(self) -> None:
        """Floating a closed dock leaves its group's open dock open, at the same size."""
        window = self.window
        window.setAnimated(False)
        layers_geometry = window.dock(DockID.LAYERS).geometry()
        self._trigger(window.dock(DockID.COLOR), MENU_FLOAT)
        self.assertTrue(window.dock(DockID.COLOR).isFloating())
        self.assertTrue(window.dock(DockID.LAYERS).is_showing)
        self.assertEqual(window.dock(DockID.LAYERS).geometry(), layers_geometry)

    def test_moving_a_floating_dock_closes_nothing(self) -> None:
        """Moving a floating dock to an edge leaves the open dock of the group it floated from open."""
        window = self.window
        self._trigger(window.dock(DockID.COLOR), MENU_FLOAT)
        self.assertFalse(window.dock(DockID.LAYERS).isHidden())
        self._trigger(window.dock(DockID.COLOR), MENU_MOVE_TO_EDGE, edge_title(DockEdge.LEFT))
        self.assertEqual(self._open_docks(), {window.dock(DockID.TOOLS), window.dock(DockID.LAYERS), window.dock(DockID.COLOR)})

    def test_hide_panel(self) -> None:
        """Hide panel closes the dock."""
        self._trigger(self.window.dock(DockID.LAYERS), MENU_HIDE_PANEL)
        self.assertTrue(self.window.dock(DockID.LAYERS).isHidden())

    def test_move_all_to_edge(self) -> None:
        """Move all panels to edge puts every dock with content in one group on that edge, with the first open dock
        open and the rest closed."""
        window = self.window
        window.dock(DockID.TOOLS).hide()
        self._trigger(window.dock(DockID.LAYERS), MENU_MOVE_ALL_TO_EDGE, edge_title(DockEdge.LEFT))
        available = [dock for dock in window.docks if dock.is_available]
        for dock in available:
            self.assertEqual(window.dockWidgetArea(dock), Area.LeftDockWidgetArea, dock.objectName())
        self.assertEqual(self._group(window.dock(DockID.TOOLS)), set(available))
        self.assertEqual(self._open_docks(), {window.dock(DockID.LAYERS)})
        window.move_all_docks_to_edge(DockEdge.BOTTOM)
        self._activate()
        for dock in available:
            self.assertEqual(window.dockWidgetArea(dock), Area.BottomDockWidgetArea, dock.objectName())
        self.assertEqual(self._open_docks(), {window.dock(DockID.LAYERS)})
        self.assertEqual(self._shown_tab_bars(), [])

    def _group_names(self, dock: PanelDock) -> list[str]:
        return [member.objectName() for member in dock.group()]

    def _layout_names(self) -> list[str]:
        groups = read_dock_groups(self.window.saveState().data())
        assert groups is not None
        return [saved.name for group in groups for saved in group.docks]

    def _lower(self) -> list[PanelDock]:
        """Returns the lower group's docks that a group move moves. The removed History dock stays behind."""
        return [self.window.dock(dock_id) for dock_id in (DockID.LAYERS, DockID.COLOR, DockID.NAVIGATION)]

    def _upper_label(self) -> str:
        return group_label([self.window.dock(DockID.TOOLS), self.window.dock(DockID.GENERATION)])

    def test_move_group_to_each_edge(self) -> None:
        """Move group to edge moves every dock of the group to that edge in one group, in tab order, with its open
        dock open, and leaves each dock in the layout once."""
        window = self.window
        lower = self._lower()
        lower_names = [dock.objectName() for dock in lower]
        upper_names = self._group_names(window.dock(DockID.TOOLS))
        for edge in (DockEdge.LEFT, DockEdge.TOP, DockEdge.BOTTOM, DockEdge.RIGHT):
            with self.subTest(edge=edge):
                self._trigger(window.dock(DockID.COLOR), MENU_GROUP, MENU_MOVE_GROUP_TO_EDGE, edge_title(edge))
                for dock in lower:
                    self.assertEqual(window.dockWidgetArea(dock), edge.value, dock.objectName())
                self.assertEqual(self._group_names(window.dock(DockID.LAYERS)), lower_names)
                self.assertEqual(self._group_names(window.dock(DockID.TOOLS)), upper_names)
                self.assertEqual(self._open_docks(), {window.dock(DockID.TOOLS), window.dock(DockID.LAYERS)})
                self.assertEqual(sorted(self._layout_names()), sorted(dock.objectName() for dock in window.docks))
                self.assertEqual(self._shown_tab_bars(), [])
                self.assertEqual(window.rails.rail_for(window.dock(DockID.NAVIGATION)).area, edge.value)

    def test_tab_group_with_joins_group(self) -> None:
        """Tab group with moves every dock of the group into the target's group, after its docks, and the moved
        group's open dock opens in front."""
        window = self.window
        self._trigger(window.dock(DockID.LAYERS), MENU_GROUP, MENU_TAB_GROUP_WITH, self._upper_label())
        self.assertEqual(self._group_names(window.dock(DockID.TOOLS)),
                         [DockID.LAYERS, DockID.TOOLS, DockID.GENERATION, DockID.CONTROLNET, DockID.COLOR,
                          DockID.NAVIGATION])
        self.assertEqual(self._open_docks(), {window.dock(DockID.LAYERS)})
        self.assertEqual(sorted(self._layout_names()), sorted(dock.objectName() for dock in window.docks))
        self.assertEqual(self._shown_tab_bars(), [])

    def test_tab_group_with_keeps_the_target_open_dock_for_a_closed_group(self) -> None:
        """A group with no open dock joins the target's group closed, and the target's open dock stays open."""
        window = self.window
        window.dock(DockID.LAYERS).hide()
        self._trigger(window.dock(DockID.LAYERS), MENU_GROUP, MENU_TAB_GROUP_WITH, self._upper_label())
        self.assertEqual(set(window.dock(DockID.TOOLS).group()),
                         {dock for dock in window.docks if not dock.is_removed})
        self.assertEqual(self._open_docks(), {window.dock(DockID.TOOLS)})

    def test_split_group_beside_each_side(self) -> None:
        """Split group beside puts the whole group on that side of the target group, keeping its order and open dock,
        and leaves the target group as it was."""
        window = self.window
        lower_names = [dock.objectName() for dock in self._lower()]
        upper_names = self._group_names(window.dock(DockID.TOOLS))
        checks = {
            SplitSide.LEFT: lambda moved, target: moved.geometry().right() < target.geometry().left(),
            SplitSide.RIGHT: lambda moved, target: moved.geometry().left() > target.geometry().right(),
            SplitSide.ABOVE: lambda moved, target: moved.geometry().bottom() < target.geometry().top(),
            SplitSide.BELOW: lambda moved, target: moved.geometry().top() > target.geometry().bottom()
        }
        for side, is_beside in checks.items():
            with self.subTest(side=side):
                window.reset_dock_layout()
                self._activate()
                self._trigger(window.dock(DockID.NAVIGATION), MENU_GROUP, MENU_SPLIT_GROUP_BESIDE,
                              self._upper_label(), side_title(side))
                self.assertTrue(is_beside(window.dock(DockID.LAYERS), window.dock(DockID.TOOLS)))
                self.assertEqual(self._group_names(window.dock(DockID.LAYERS)), lower_names)
                self.assertEqual(self._group_names(window.dock(DockID.TOOLS)), upper_names)
                self.assertEqual(self._open_docks(), {window.dock(DockID.TOOLS), window.dock(DockID.LAYERS)})
                self.assertEqual(sorted(self._layout_names()), sorted(dock.objectName() for dock in window.docks))
                self.assertEqual(self._shown_tab_bars(), [])

    def test_group_move_carries_a_dock_without_content(self) -> None:
        """A dock without content moves with its group, so it is still there once content arrives."""
        window = self.window
        controlnet = window.dock(DockID.CONTROLNET)
        self._trigger(window.dock(DockID.TOOLS), MENU_GROUP, MENU_MOVE_GROUP_TO_EDGE, edge_title(DockEdge.LEFT))
        self.assertIn(controlnet, window.dock(DockID.TOOLS).group())
        self.assertEqual(window.dockWidgetArea(controlnet), Area.LeftDockWidgetArea)
        self.assertTrue(controlnet.isHidden())

    def test_group_move_leaves_a_removed_dock(self) -> None:
        """A removed dock stays where it was when its group moves, and adding it back returns it there."""
        window = self.window
        window.set_dock_removed(DockID.COLOR, True)
        self._trigger(window.dock(DockID.LAYERS), MENU_GROUP, MENU_MOVE_GROUP_TO_EDGE, edge_title(DockEdge.BOTTOM))
        self.assertEqual(self._group_names(window.dock(DockID.LAYERS)), [DockID.LAYERS, DockID.NAVIGATION])
        self.assertEqual(window.dockWidgetArea(window.dock(DockID.COLOR)), Area.RightDockWidgetArea)
        window.set_dock_removed(DockID.COLOR, False)
        self._activate()
        self.assertEqual(window.dockWidgetArea(window.dock(DockID.COLOR)), Area.RightDockWidgetArea)
        self.assertNotIn(window.dock(DockID.COLOR), window.dock(DockID.LAYERS).group())

    def test_group_menu_left_out_without_another_dock(self) -> None:
        """The Group entry is left out for a dock alone in its group and for a floating dock."""
        window = self.window
        self._trigger(window.dock(DockID.COLOR), MENU_MOVE_TO_EDGE, edge_title(DockEdge.LEFT))
        self.assertNotIn(MENU_GROUP, self._entries(window.dock_menu(window.dock(DockID.COLOR))))
        self._trigger(window.dock(DockID.NAVIGATION), MENU_FLOAT)
        self.assertNotIn(MENU_GROUP, self._entries(window.dock_menu(window.dock(DockID.NAVIGATION))))
        # Tools' group holds ControlNet, which has no content, and Image Generation:
        window.set_dock_removed(DockID.GENERATION, True)
        self.assertNotIn(MENU_GROUP, self._entries(window.dock_menu(window.dock(DockID.TOOLS))))

    def test_group_targets_leave_out_the_own_group(self) -> None:
        """Tab group with and Split group beside list every other docked group, and are disabled when there is
        none."""
        window = self.window
        group_menu = self._submenu(window.dock(DockID.TOOLS), MENU_GROUP)
        lower_label = group_label(self._lower())
        for title in (MENU_TAB_GROUP_WITH, MENU_SPLIT_GROUP_BESIDE):
            submenu = self._entries(group_menu)[title].menu()
            assert submenu is not None
            self.assertEqual(list(self._entries(submenu)), [lower_label], title)
        window.move_all_docks_to_edge(DockEdge.LEFT)
        self._activate()
        group_menu = self._submenu(window.dock(DockID.TOOLS), MENU_GROUP)
        for title in (MENU_TAB_GROUP_WITH, MENU_SPLIT_GROUP_BESIDE):
            self.assertFalse(self._entries(group_menu)[title].isEnabled(), title)

    def test_rail_button_right_click_opens_menu(self) -> None:
        """Right-clicking a rail button opens its dock's menu, though the rail blocks context menus."""
        window = self.window
        rail = window.rails.rail_for(window.dock(DockID.LAYERS))
        button = next(button for button in rail.buttons if button.dock is window.dock(DockID.LAYERS))
        center = button.rect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, center, button.mapToGlobal(center))
        with patch.object(MainWindow, '_show_dock_menu') as show_menu:
            QApplication.sendEvent(button, event)
        show_menu.assert_called_once_with(window.dock(DockID.LAYERS), button.mapToGlobal(center))
        # A mock sits in a reference cycle, so the dock in its recorded call would be left in one too:
        show_menu.reset_mock()

    def test_dock_at_finds_no_docked_title(self) -> None:
        """A docked dock has no title area, so right-click lookup finds no dock at its top edge or over its content.
        Its rail button opens its menu instead."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        self.assertIsNone(window.dock_at(dock, dock.mapToGlobal(QPoint(dock.width() // 2, 2))))
        content = window.dock(DockID.LAYERS).content
        assert content is not None
        self.assertIsNone(window.dock_at(content, content.mapToGlobal(content.rect().center())))


class BundledLayoutPlacementTest(IntraPaintTestCase):
    """Builds a MainWindow whose first layout is a bundled one, as the application's is."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: QSize(4000, 3000))
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        test_size = QSize(64, 64)
        self.window = MainWindow(ImageStack(test_size, test_size, test_size, test_size,
                                            self.undo_stack, self.app_config, self.cache), self.app_state,
                                 self.hotkey_filter, self.app_config, self.cache, self.key_config)
        for dock in self.window.docks:
            dock.set_content(QLabel(dock.windowTitle()))
        self.window.resize(1600, 1000)
        self.window.show()

    def tearDown(self) -> None:
        self.window.hide()
        super().tearDown()

    def test_tab_with_leaves_no_copy_in_the_old_place(self) -> None:
        """A dock in a column beside the target group, with only the removed History dock, ends up only in the target
        group, open."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        target = window.dock(DockID.NAVIGATION)
        groups = read_dock_groups(window.saveState().data())
        assert groups is not None
        self.assertIn([dock.objectName(), DockID.HISTORY], [[saved.name for saved in group.docks] for group in groups])
        tab_with(window, dock, target)
        groups = read_dock_groups(window.saveState().data())
        assert groups is not None
        names = [saved.name for group in groups for saved in group.docks]
        self.assertEqual(names.count(dock.objectName()), 1)
        self.assertIn(dock, {target, *target.group_mates()})
        self.assertTrue(dock.is_showing)

    def test_move_all_to_edge_leaves_no_copies(self) -> None:
        """Moving every dock to one edge leaves each dock in the layout once."""
        window = self.window
        move_all_to_edge(window, window.docks, DockEdge.TOP)
        groups = read_dock_groups(window.saveState().data())
        assert groups is not None
        names = [saved.name for group in groups for saved in group.docks]
        self.assertEqual(sorted(names), sorted(dock.objectName() for dock in window.docks))

    def test_move_to_edge_leaves_no_copy(self) -> None:
        """Moving a dock to an edge leaves it in the layout once."""
        window = self.window
        dock = window.dock(DockID.LAYERS)
        move_to_edge(window, dock, DockEdge.BOTTOM)
        groups = read_dock_groups(window.saveState().data())
        assert groups is not None
        names = [saved.name for group in groups for saved in group.docks]
        self.assertEqual(names.count(dock.objectName()), 1)
        self.assertEqual(window.dockWidgetArea(dock), Qt.DockWidgetArea.BottomDockWidgetArea)
        self.assertTrue(dock.is_showing)
