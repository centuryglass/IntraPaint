"""Tests the dock declarations in `intrapaint.ui.dock.dock_registry` and how `MainWindow` builds and places their
docks."""
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel

from intrapaint.help.help_definitions import help_entry
from intrapaint.help.help_id import get_help_id
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.dock.default_layouts import LAYOUT_1080P
from intrapaint.ui.dock.dock_rail import RailButton
from intrapaint.ui.dock.dock_registry import DOCK_SPECS, DockGroup, DockID, DockSpec
from intrapaint.ui.dock.dock_state import read_dock_groups
from intrapaint.ui.window.main_window import MainWindow, DOCK_STATE_VERSION
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

EXTRA_DOCK_NAME = 'extra_dock'


class DockSpecsTest(IntraPaintTestCase):
    """Tests `DOCK_SPECS` alone."""

    def test_dock_ids_are_unique(self) -> None:
        """Each spec has its own dock ID, and every `DockID` has a spec."""
        ids = [spec.dock_id for spec in DOCK_SPECS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), set(DockID))

    def test_toggle_keys_exist(self) -> None:
        """Every toggle key is a `KeyConfig` key."""
        keys = set(self.key_config.get_keys())
        for spec in DOCK_SPECS:
            if spec.toggle_key is not None:
                with self.subTest(dock=spec.dock_id):
                    self.assertIn(spec.toggle_key, keys)

    def test_help_entries_match_titles(self) -> None:
        """Each spec has its own help entry, titled with the dock's title."""
        self.assertEqual([help_entry(spec.help_id).title for spec in DOCK_SPECS], [spec.title for spec in DOCK_SPECS])


class RegistryWindowTest(IntraPaintTestCase):
    """Builds MainWindows without AppController on a 1920x1080 screen."""

    def setUp(self) -> None:
        super().setUp()
        screen = SimpleNamespace(size=QSize(1920, 1080))
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: screen.size)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        test_size = QSize(64, 64)
        self.image_stack = ImageStack(test_size, test_size, test_size, test_size, self.undo_stack, self.app_config,
                                      self.cache)

    def _new_window(self) -> MainWindow:
        window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                            self.key_config)
        for dock in window.docks:
            dock.set_content(QLabel(dock.windowTitle()))
        return window

    def test_docks_follow_specs(self) -> None:
        """`MainWindow.docks` follows `DOCK_SPECS` order, and each dock has its spec's title, icon and key."""
        window = self._new_window()
        self.assertEqual([dock.objectName() for dock in window.docks], [spec.dock_id for spec in DOCK_SPECS])
        for spec in DOCK_SPECS:
            with self.subTest(dock=spec.dock_id):
                dock = window.dock(spec.dock_id)
                self.assertEqual(dock.windowTitle(), spec.title)
                self.assertFalse(dock.windowIcon().isNull())
                self.assertEqual(dock.shortcut_config_key, spec.toggle_key)
        self.assertEqual(window.upper_docks,
                         [window.dock(spec.dock_id) for spec in DOCK_SPECS if spec.group == DockGroup.UPPER])
        self.assertEqual(window.lower_docks,
                         [window.dock(spec.dock_id) for spec in DOCK_SPECS if spec.group == DockGroup.LOWER])

    def test_rail_buttons_share_their_docks_help(self) -> None:
        """Each dock, its toggle action and its rail button have its spec's help ID."""
        window = self._new_window()
        buttons = {button.dock.objectName(): button for button in window.findChildren(RailButton)}
        for spec in DOCK_SPECS:
            with self.subTest(dock=spec.dock_id):
                dock = window.dock(spec.dock_id)
                for target in (dock, dock.toggleViewAction(), buttons[spec.dock_id]):
                    self.assertEqual(get_help_id(target), spec.help_id)

    def test_unnamed_dock_joins_its_group_closed(self) -> None:
        """A registered dock that a bundled layout doesn't name is docked and closed in its group's tab group."""
        extra = DockSpec(EXTRA_DOCK_NAME, 'Extra', DOCK_SPECS[0].help_id,  # type: ignore[arg-type]
                         DOCK_SPECS[0].icon_path, None, DockGroup.LOWER, None)
        with patch('intrapaint.ui.window.main_window.DOCK_SPECS', (*DOCK_SPECS, extra)):
            window = self._new_window()
            self.assertTrue(window.apply_dock_state(LAYOUT_1080P))
        dock = window.dock(EXTRA_DOCK_NAME)  # type: ignore[arg-type]
        layers = window.dock(DockID.LAYERS)
        self.assertFalse(dock.isFloating())
        self.assertTrue(dock.isHidden())
        self.assertEqual(window.dockWidgetArea(dock), window.dockWidgetArea(layers))
        self.assertNotEqual(window.dockWidgetArea(dock), Qt.DockWidgetArea.NoDockWidgetArea)
        groups = read_dock_groups(window.saveState(DOCK_STATE_VERSION).data())
        assert groups is not None
        group_names = next(([saved.name for saved in group.docks] for group in groups
                            if EXTRA_DOCK_NAME in [saved.name for saved in group.docks]), [])
        self.assertIn(DockID.LAYERS.value, group_names)
        self.assertFalse(layers.isHidden())
