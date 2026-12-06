"""Tests named dock layouts: the layout store, and capturing and applying a layout on a MainWindow."""
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel

from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window import saved_layouts
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.dock_state import read_dock_groups
from intrapaint.ui.window.main_window import MainWindow, DOCK_STATE_VERSION
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase
from test.ui.window.procedural_layout import use_procedural_layout

app = QApplication.instance() or QApplication(sys.argv)

Area = Qt.DockWidgetArea


class SavedLayoutsStoreTest(IntraPaintTestCase):
    """Tests the functions over `Cache.SAVED_LAYOUTS`."""

    def test_default_name_skips_used_numbers(self) -> None:
        """The default name is the first "Layout N" nobody uses."""
        self.assertEqual(saved_layouts.default_layout_name(self.cache), 'Layout 1')
        saved_layouts.save_layout(self.cache, 'Layout 1', 'a')
        saved_layouts.save_layout(self.cache, 'Layout 3', 'b')
        self.assertEqual(saved_layouts.default_layout_name(self.cache), 'Layout 2')

    def test_names_sorted_case_insensitively(self) -> None:
        """Names list without regard to case."""
        for name in ('beta', 'Alpha', 'carbon'):
            saved_layouts.save_layout(self.cache, name, 'x')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['Alpha', 'beta', 'carbon'])

    def test_save_overwrites_and_trims(self) -> None:
        """Saving under an existing name replaces its state, and names are trimmed."""
        saved_layouts.save_layout(self.cache, '  mine ', 'first')
        saved_layouts.save_layout(self.cache, 'mine', 'second')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['mine'])
        self.assertEqual(saved_layouts.get_layout_state(self.cache, 'mine'), 'second')
        self.assertTrue(saved_layouts.has_layout(self.cache, ' mine'))

    def test_empty_names_rejected(self) -> None:
        """Empty and whitespace-only names raise ValueError and save nothing."""
        for name in ('', '   '):
            with self.assertRaises(ValueError):
                saved_layouts.save_layout(self.cache, name, 'x')
        saved_layouts.save_layout(self.cache, 'real', 'x')
        with self.assertRaises(ValueError):
            saved_layouts.rename_layout(self.cache, 'real', ' ')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['real'])

    def test_rename_re_keys(self) -> None:
        """Rename moves the state to the new name without duplicating it, and refuses a missing source."""
        saved_layouts.save_layout(self.cache, 'old', 'state')
        saved_layouts.rename_layout(self.cache, 'old', ' new ')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['new'])
        self.assertEqual(saved_layouts.get_layout_state(self.cache, 'new'), 'state')
        with self.assertRaises(KeyError):
            saved_layouts.rename_layout(self.cache, 'missing', 'other')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['new'])

    def test_delete_removes_only_that_name(self) -> None:
        """Delete leaves the other layouts, and a missing name is a no-op."""
        saved_layouts.save_layout(self.cache, 'a', '1')
        saved_layouts.save_layout(self.cache, 'b', '2')
        saved_layouts.delete_layout(self.cache, 'a')
        saved_layouts.delete_layout(self.cache, 'missing')
        self.assertEqual(saved_layouts.layout_names(self.cache), ['b'])
        with self.assertRaises(KeyError):
            saved_layouts.get_layout_state(self.cache, 'a')


class ApplyDockStateTest(IntraPaintTestCase):
    """Captures and applies layouts on a MainWindow built without AppController."""

    def setUp(self) -> None:
        super().setUp()
        screen = SimpleNamespace(size=QSize(4000, 3000))
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: screen.size)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        test_size = QSize(64, 64)
        self.image_stack = ImageStack(test_size, test_size, test_size, test_size, UndoStack(), self.app_config,
                                      self.cache)
        self.window = MainWindow(self.image_stack, AppStateTracker(), HotkeyFilter(), self.app_config, self.cache,
                                 self.key_config)
        for dock in (self.window.dock(DockID.TOOLS), self.window.dock(DockID.GENERATION), self.window.dock(DockID.LAYERS),
                     self.window.dock(DockID.COLOR), self.window.dock(DockID.NAVIGATION)):
            dock.set_content(QLabel(dock.windowTitle()))
        self.window.resize(1280, 720)
        self.window.show()
        self.window.layout().activate()

    def tearDown(self) -> None:
        self.window.hide()
        super().tearDown()

    def _arrangement(self) -> list[tuple[list[tuple[str, bool, bool]], int]]:
        groups = read_dock_groups(self.window.saveState(DOCK_STATE_VERSION).data())
        assert groups is not None
        return [([(dock.name, dock.visible, dock.floating) for dock in group.docks], group.current)
                for group in groups]

    def _rearrange(self) -> None:
        window = self.window
        window.removeDockWidget(window.dock(DockID.TOOLS))
        window.addDockWidget(Area.LeftDockWidgetArea, window.dock(DockID.TOOLS))
        window.dock(DockID.TOOLS).show()
        window.dock(DockID.COLOR).setFloating(True)
        window.dock(DockID.NAVIGATION).hide()
        window.layout().activate()

    def test_apply_restores_arrangement(self) -> None:
        """Applying a saved layout brings back the saved tab groups, areas, floating docks and closed docks."""
        self._rearrange()
        saved = self.window.save_dock_state()
        expected = self._arrangement()
        expected_area = self.window.dockWidgetArea(self.window.dock(DockID.TOOLS))

        self.window.reset_dock_layout()
        self.window.layout().activate()
        self.assertNotEqual(self._arrangement(), expected)
        self.assertTrue(self.window.apply_dock_state(saved))
        self.assertEqual(self._arrangement(), expected)
        self.assertEqual(self.window.dockWidgetArea(self.window.dock(DockID.TOOLS)), expected_area)
        self.assertTrue(self.window.dock(DockID.COLOR).isFloating())

    def test_waiting_dock_survives_round_trip(self) -> None:
        """A closed dock that opens once its content arrives is saved shown, and opens when applied and filled."""
        self.window.dock(DockID.TOOLS).hide()
        self.window.dock(DockID.CONTROLNET).set_open(True)
        saved = self.window.save_dock_state()
        self.window.reset_dock_layout()
        self.assertTrue(self.window.apply_dock_state(saved))
        self.assertTrue(self.window.dock(DockID.CONTROLNET).isHidden())
        self.window.dock(DockID.CONTROLNET).set_content(QLabel('controlnet'))
        self.assertFalse(self.window.dock(DockID.CONTROLNET).isHidden())

    def test_invalid_state_leaves_layout_unchanged(self) -> None:
        """Empty, corrupt and wrong-version text is rejected and the live layout is kept."""
        self._rearrange()
        before = self._arrangement()
        wrong_version = self.window.saveState(99).toBase64().data().decode()
        for saved in ('', 'not a saved state', wrong_version):
            with self.subTest(saved=saved[:12]):
                self.assertFalse(self.window.apply_dock_state(saved))
                self.assertEqual(self._arrangement(), before)

    def test_apply_closes_image_selector(self) -> None:
        """Applying with the image selector showing closes it first."""
        saved = self.window.save_dock_state()
        self.window.set_image_selector_visible(True)
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertTrue(self.window.apply_dock_state(saved))
        self.assertFalse(self.window.is_image_selector_visible())
