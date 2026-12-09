"""Builds the main window (from a mock-mode AppController, so it has its default docks) at a matrix of sizes and checks
that layout never fails or overflows."""
import sys
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication

from intrapaint.ui.window.dock_placement import DockEdge
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow, MIN_CANVAS_SIZE
from test.base_test_case import IntraPaintTestCase
from test.ui.panel_capture import mock_app_controller

app = QApplication.instance() or QApplication(sys.argv)

TARGET_SIZE = QSize(1024, 600)
LARGE_WINDOW = QSize(1920, 1080)
LARGE_SCREEN = QSize(4000, 4000)
DOCK_AREAS = (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
              Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea)


def _sweep_sizes() -> list[QSize]:
    """The smallest supported window size and a large one. Panels change layout with the size their dock gives them,
    which `test/ui/layout/panel_fit_test.py` and `test/ui/layout/dock_panel_test.py` cover."""
    return [TARGET_SIZE, LARGE_WINDOW]


class MainWindowSizeSweepTest(IntraPaintTestCase):
    """Resizes the controller's MainWindow offscreen across every size in `_sweep_sizes`."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: LARGE_SCREEN)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        self.controller = mock_app_controller(self.services)
        self.window: MainWindow = self.controller._window  # pylint: disable=protected-access
        self.window.show()

    def tearDown(self) -> None:
        self.window.hide()
        super().tearDown()

    def test_minimum_size_hint_fits_target(self) -> None:
        """The default layout for a 1024x600 window fits it."""
        self.window.resize(TARGET_SIZE)
        self.window.reset_dock_layout()
        hint = self.window.minimumSizeHint()
        self.assertLessEqual(hint.width(), TARGET_SIZE.width())
        self.assertLessEqual(hint.height(), TARGET_SIZE.height())

    def test_closed_panels_on_one_edge_leave_the_minimum_size(self) -> None:
        """With every panel moved to any one edge, the window's minimum size along that edge's rail is what it is
        with only Tools and Image Generation, since a crowded rail shrinks its buttons and hides the ones that don't
        fit. Across the rail, the open dock's panel sets the minimum."""
        extra = (DockID.LAYERS, DockID.COLOR, DockID.NAVIGATION)
        for edge in DockEdge:
            with self.subTest(edge=edge):
                for dock_id in extra:
                    self.window.set_dock_removed(dock_id, False)
                self.window.move_all_docks_to_edge(edge)
                self.window.layout().activate()
                crowded = self.window.minimumSizeHint()
                for dock_id in extra:
                    self.window.set_dock_removed(dock_id, True)
                self.window.move_all_docks_to_edge(edge)
                self.window.layout().activate()
                fewer = self.window.minimumSizeHint()
                if edge in (DockEdge.TOP, DockEdge.BOTTOM):
                    self.assertEqual(crowded.width(), fewer.width())
                else:
                    self.assertEqual(crowded.height(), fewer.height())
                self.assertLessEqual(crowded.width(), TARGET_SIZE.width())
                self.assertLessEqual(crowded.height(), TARGET_SIZE.height())
        for dock_id in extra:
            self.window.set_dock_removed(dock_id, False)

    def _move_docks_to(self, area: Qt.DockWidgetArea) -> None:
        """Tabifies every dock in one area and opens each one that has content."""
        first = self.window.docks[0]
        for dock in self.window.docks:
            self.window.removeDockWidget(dock)
            self.window.addDockWidget(area, dock)
            if dock is not first:
                self.window.tabifyDockWidget(first, dock)
            if dock.is_available:
                dock.show()

    def _assert_canvas_fits(self) -> None:
        """Asserts the canvas is at least `MIN_CANVAS_SIZE`."""
        canvas = self.window.centralWidget().size()
        self.assertGreaterEqual(canvas.width(), MIN_CANVAS_SIZE.width())
        self.assertGreaterEqual(canvas.height(), MIN_CANVAS_SIZE.height())

    def test_every_dock_area_fits_the_window(self) -> None:
        """With the docks in any one area, the window's minimum size stays within the window."""
        for size in _sweep_sizes():
            for area in DOCK_AREAS:
                with self.subTest(size=size, area=area):
                    self.window.resize(size)
                    self._move_docks_to(area)
                    hint = self.window.minimumSizeHint()
                    self.assertLessEqual(hint.height(), self.window.height())
                    self.assertLessEqual(hint.width(), self.window.width())

    def test_opening_every_dock_keeps_the_canvas(self) -> None:
        """At the target size, opening every dock in the first-run layout closes none and leaves the canvas at its
        minimum size or larger."""
        self.window.resize(TARGET_SIZE)
        self.window.reset_dock_layout()
        available = [dock for dock in self.window.docks if dock.is_available]
        for dock in available:
            dock.show()
        self.window.layout().activate()
        for dock in available:
            self.assertFalse(dock.isHidden(), dock.objectName())
        self._assert_canvas_fits()

    def test_oversized_dock_leaves_the_canvas(self) -> None:
        """A dock sized past the window in any area stops at the canvas's minimum size."""
        for area in DOCK_AREAS:
            with self.subTest(area=area):
                self._move_docks_to(area)
                self.window.resize(TARGET_SIZE)
                vertical = area in (Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea)
                orientation = Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal
                self.window.resizeDocks([self.window.docks[0]], [5000], orientation)
                self.window.layout().activate()
                self.assertEqual(self.window.size(), TARGET_SIZE)
                self._assert_canvas_fits()
