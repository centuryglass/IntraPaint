"""Tests the Window menu's layout, its saved layouts list and the actions that apply them."""
from unittest.mock import patch

from PySide6.QtCore import QSize

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.window_menu import WindowMenu, MENU_WINDOW, MENU_WINDOW_LAYOUTS, \
    MENU_WINDOW_MOVE_ALL_PANELS, LAYOUT_ACTION_PROPERTY
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window import saved_layouts
from intrapaint.ui.window.dock_placement import DockEdge
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase


class WindowMenuTest(IntraPaintTestCase):
    """Tests `WindowMenu` in a real `MainWindow`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(512, 512)
        image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        self.window = MainWindow(image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.menu = WindowMenu(self.app_state, self.window, Cache(), KeyConfig())
        self.menu.build_menus()

    def _layout_entries(self) -> list[str]:
        """Opens the Layouts submenu and returns the saved-layout entry texts."""
        menu = self.menu.get_menu(MENU_WINDOW_LAYOUTS)
        menu.aboutToShow.emit()
        return [action.text() for action in menu.actions() if action.property(LAYOUT_ACTION_PROPERTY)
                and not action.isSeparator()]

    def test_menu_layout(self) -> None:
        """The menu holds the panel toggles, a separator, the Layouts submenu, reset and the move-to-edge submenu."""
        toggles = self.window.dock_toggle_actions()
        actions = self.menu.menu_actions(MENU_WINDOW)
        count = len(toggles)
        self.assertEqual(actions[:count], toggles)
        self.assertTrue(actions[count].isSeparator())
        self.assertEqual(actions[count + 1].menu(), self.menu.get_menu(MENU_WINDOW_LAYOUTS))
        self.assertEqual(actions[count + 2], self.menu.get_action_for_method(self.menu.reset_panel_layout))
        self.assertEqual(actions[count + 3].menu(), self.menu.get_menu(MENU_WINDOW_MOVE_ALL_PANELS))
        self.assertEqual(len(actions), count + 4)
        layouts = self.menu.menu_actions(MENU_WINDOW_LAYOUTS)
        self.assertEqual(layouts, [self.menu.get_action_for_method(self.menu.save_panel_layout),
                                   self.menu.get_action_for_method(self.menu.manage_panel_layouts)])
        self.assertEqual(len(self.menu.menu_actions(MENU_WINDOW_MOVE_ALL_PANELS)), len(DockEdge))

    def test_layout_menu_lists_saved_layouts(self) -> None:
        """The Layouts submenu lists exactly the saved names, with "&" shown literally."""
        self.assertEqual(self._layout_entries(), [])
        saved_layouts.save_layout(Cache(), 'Wide & tall', self.window.save_dock_state())
        saved_layouts.save_layout(Cache(), 'alpha', 'bad')
        self.assertEqual(self._layout_entries(), ['alpha', 'Wide && tall'])
        saved_layouts.rename_layout(Cache(), 'alpha', 'zed')
        self.assertEqual(self._layout_entries(), ['Wide && tall', 'zed'])
        saved_layouts.delete_layout(Cache(), 'zed')
        self.assertEqual(self._layout_entries(), ['Wide && tall'])

    @patch('intrapaint.controller.menus.window_menu.show_error_dialog')
    def test_apply_saved_layout(self, mock_error_dialog) -> None:
        """A good layout applies silently, and a corrupt one shows an error."""
        saved_layouts.save_layout(Cache(), 'good', self.window.save_dock_state())
        saved_layouts.save_layout(Cache(), 'bad', 'not a layout')
        self.menu._apply_saved_layout('good')
        mock_error_dialog.assert_not_called()
        self.menu._apply_saved_layout('bad')
        self.menu._apply_saved_layout('missing')
        self.assertEqual(mock_error_dialog.call_count, 2)
        mock_error_dialog.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).
