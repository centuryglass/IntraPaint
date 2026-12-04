"""Tests reading and editing saved dock layouts: tab groups, moving a dock to the start of its area or within its tab
group, and refusing layouts of another shape."""
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow

from intrapaint.ui.window.dock_state import SavedDock, SavedGroup, move_dock_in_tab_group, move_dock_to_area_start, \
    read_dock_groups, split_dock_beside
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

LEFT = Qt.DockWidgetArea.LeftDockWidgetArea
HORIZONTAL = Qt.Orientation.Horizontal


class DockStateTest(IntraPaintTestCase):
    """Builds a plain QMainWindow with a column of two docks in the left area."""

    def setUp(self) -> None:
        super().setUp()
        self.window = QMainWindow()
        self.window.setDockNestingEnabled(True)
        self.window.setCentralWidget(QLabel('center'))
        self.docks = {}
        for name in ('first', 'second', 'moved'):
            dock = QDockWidget(name, self.window)
            dock.setObjectName(name)
            dock.setWidget(QLabel(name))
            self.docks[name] = dock
        self.window.addDockWidget(LEFT, self.docks['first'])
        self.window.addDockWidget(LEFT, self.docks['second'], Qt.Orientation.Vertical)
        self.window.addDockWidget(LEFT, self.docks['moved'], HORIZONTAL)
        self.window.resize(1000, 800)
        self.window.show()
        self._activate()

    def tearDown(self) -> None:
        self.window.hide()
        self.window.deleteLater()
        super().tearDown()

    def _activate(self) -> None:
        layout = self.window.layout()
        assert layout is not None
        layout.activate()

    def test_moves_dock_to_area_start(self) -> None:
        """The appended column moves to the outer side, and the other docks keep their column."""
        self.assertGreater(self.docks['moved'].x(), self.docks['first'].x())
        state = move_dock_to_area_start(self.window.saveState().data(), LEFT, HORIZONTAL, 'moved')
        assert state is not None
        self.assertTrue(self.window.restoreState(state))
        self._activate()
        self.assertLess(self.docks['moved'].x(), self.docks['first'].x())
        self.assertEqual(self.docks['first'].x(), self.docks['second'].x())
        self.assertLess(self.docks['first'].y(), self.docks['second'].y())

    def test_refuses_other_shapes(self) -> None:
        """A dock that isn't last in its area, a different orientation, or broken bytes give None."""
        state = self.window.saveState().data()
        self.assertIsNone(move_dock_to_area_start(state, LEFT, HORIZONTAL, 'first'))
        self.assertIsNone(move_dock_to_area_start(state, LEFT, Qt.Orientation.Vertical, 'moved'))
        self.assertIsNone(move_dock_to_area_start(state, Qt.DockWidgetArea.TopDockWidgetArea, HORIZONTAL, 'moved'))
        self.assertIsNone(move_dock_to_area_start(state[:40], LEFT, HORIZONTAL, 'moved'))
        self.assertIsNone(move_dock_to_area_start(b'', LEFT, HORIZONTAL, 'moved'))

    def test_only_dock_in_area_is_unchanged(self) -> None:
        """A dock alone in its area is already at the start."""
        window = self.window
        top = Qt.DockWidgetArea.TopDockWidgetArea
        window.addDockWidget(top, self.docks['moved'], Qt.Orientation.Vertical)
        self._activate()
        state = window.saveState().data()
        self.assertEqual(move_dock_to_area_start(state, top, Qt.Orientation.Vertical, 'moved'), state)

    def test_reads_lone_docks_in_layout_order(self) -> None:
        """Each untabbed dock is a group of one, in front while open."""
        self.docks['second'].hide()
        groups = read_dock_groups(self.window.saveState().data())
        self.assertEqual(groups, [SavedGroup([SavedDock('first', True, False)], 0),
                                  SavedGroup([SavedDock('second', False, False)], -1),
                                  SavedGroup([SavedDock('moved', True, False)], 0)])

    def test_reads_tab_groups_with_closed_and_floating_docks(self) -> None:
        """A tab group lists every dock in tab order, closed and floating ones included, and the dock in front."""
        window = self.window
        window.tabifyDockWidget(self.docks['first'], self.docks['second'])
        window.tabifyDockWidget(self.docks['first'], self.docks['moved'])
        self.docks['second'].raise_()
        self.docks['moved'].setFloating(True)
        self.docks['first'].hide()
        self._activate()
        groups = read_dock_groups(window.saveState().data())
        self.assertEqual(groups, [SavedGroup([SavedDock('first', False, False), SavedDock('second', True, False),
                                              SavedDock('moved', True, True)], 1)])

    def test_unreadable_layout_gives_none(self) -> None:
        """Broken or empty bytes give None."""
        state = self.window.saveState().data()
        self.assertIsNone(read_dock_groups(state[:40]))
        self.assertIsNone(read_dock_groups(b''))

    def test_split_beside_a_tab_group(self) -> None:
        """A dock split beside a tab group lands beside the whole group, open, and the group keeps its other docks."""
        window = self.window
        window.tabifyDockWidget(self.docks['first'], self.docks['second'])
        self._activate()
        state = split_dock_beside(window.saveState().data(), 'moved', 'first', Qt.Orientation.Vertical, True)
        assert state is not None
        self.assertTrue(window.restoreState(state))
        self._activate()
        groups = read_dock_groups(window.saveState().data())
        assert groups is not None
        self.assertEqual([[dock.name for dock in group.docks] for group in groups], [['first', 'second'], ['moved']])
        self.assertGreater(self.docks['moved'].y(), self.docks['second'].geometry().bottom())

    def test_split_beside_nests_across_a_row(self) -> None:
        """Splitting across the target's row nests the target and the dock in a new column, keeping the row."""
        window = self.window
        state = split_dock_beside(window.saveState().data(), 'second', 'moved', Qt.Orientation.Vertical, False)
        assert state is not None
        self.assertTrue(window.restoreState(state))
        self._activate()
        self.assertLess(self.docks['second'].geometry().bottom(), self.docks['moved'].y())
        self.assertEqual(self.docks['second'].x(), self.docks['moved'].x())
        self.assertLess(self.docks['first'].x(), self.docks['moved'].x())

    def test_split_beside_refuses_bad_targets(self) -> None:
        """The same dock, a missing dock, or broken bytes give None."""
        state = self.window.saveState().data()
        self.assertIsNone(split_dock_beside(state, 'first', 'first', HORIZONTAL, True))
        self.assertIsNone(split_dock_beside(state, 'first', 'missing', HORIZONTAL, True))
        self.assertIsNone(split_dock_beside(state, 'missing', 'first', HORIZONTAL, True))
        self.assertIsNone(split_dock_beside(state[:40], 'first', 'second', HORIZONTAL, True))

    def _tab_all(self) -> None:
        self.window.tabifyDockWidget(self.docks['first'], self.docks['second'])
        self.window.tabifyDockWidget(self.docks['first'], self.docks['moved'])
        self.docks['second'].raise_()
        self._activate()

    def _tab_order(self) -> tuple[list[str], int]:
        groups = read_dock_groups(self.window.saveState().data())
        assert groups is not None
        group = next(group for group in groups if len(group.docks) > 1)
        return [dock.name for dock in group.docks], group.current

    def test_moves_a_dock_within_its_tab_group(self) -> None:
        """A dock moves before another dock of its group, or to the end, and the dock in front stays in front."""
        self._tab_all()
        self.assertEqual(self._tab_order(), (['first', 'second', 'moved'], 1))
        state = move_dock_in_tab_group(self.window.saveState().data(), 'moved', 'first')
        assert state is not None
        self.assertTrue(self.window.restoreState(state))
        self.assertEqual(self._tab_order(), (['moved', 'first', 'second'], 2))
        state = move_dock_in_tab_group(self.window.saveState().data(), 'moved', None)
        assert state is not None
        self.assertTrue(self.window.restoreState(state))
        self.assertEqual(self._tab_order(), (['first', 'second', 'moved'], 1))
        self.assertFalse(self.docks['second'].isHidden())

    def test_move_within_tab_group_refuses_bad_targets(self) -> None:
        """A dock outside a tab group, a target outside its group, the dock itself, or broken bytes give None."""
        state = self.window.saveState().data()
        self.assertIsNone(move_dock_in_tab_group(state, 'first', None))
        self._tab_all()
        state = self.window.saveState().data()
        self.assertIsNone(move_dock_in_tab_group(state, 'first', 'first'))
        self.assertIsNone(move_dock_in_tab_group(state, 'first', 'missing'))
        self.assertIsNone(move_dock_in_tab_group(state, 'missing', None))
        self.assertIsNone(move_dock_in_tab_group(state[:40], 'first', None))

    def test_split_from_the_front_of_a_tab_group_puts_its_open_dock_in_front(self) -> None:
        """Splitting the front dock out of a tab group puts the group's remaining open dock in front."""
        self._tab_all()
        self.docks['first'].show()
        self.docks['moved'].hide()
        self._activate()
        state = split_dock_beside(self.window.saveState().data(), 'second', 'first', HORIZONTAL, True)
        assert state is not None
        self.assertTrue(self.window.restoreState(state))
        self._activate()
        groups = read_dock_groups(self.window.saveState().data())
        assert groups is not None
        tabbed = next(group for group in groups if len(group.docks) > 1)
        self.assertEqual([dock.name for dock in tabbed.docks], ['first', 'moved'])
        self.assertEqual(tabbed.current, 0)
        self.assertTrue(self.docks['first'].isVisible())
