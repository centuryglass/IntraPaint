"""Tests the Window menu's layout, its saved layouts list and the actions that apply them."""
from unittest.mock import patch

from PySide6.QtCore import QSize

from intrapaint.controller.menus.window_menu import WindowMenu, MENU_WINDOW, MENU_WINDOW_LAYOUTS, \
    MENU_WINDOW_MOVE_ALL_PANELS, MENU_WINDOW_PANELS, LAYOUT_ACTION_PROPERTY
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.dock import saved_layouts
from intrapaint.ui.dock.dock_placement import DockEdge
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase


class WindowMenuTest(IntraPaintTestCase):
    """Tests `WindowMenu` in a real `MainWindow`."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(512, 512)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        self.window = MainWindow(image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.menu = WindowMenu(self.app_state, self.window, self.cache, self.key_config)
        self.menus = MenuBuilder(self.window, self.key_config)
        self.menus.add_commands(self.menu)

    def _layout_entries(self) -> list[str]:
        """Opens the Layouts submenu and returns the saved-layout entry texts."""
        menu = self.menus.get_menu(MENU_WINDOW_LAYOUTS)
        menu.aboutToShow.emit()
        return [action.text() for action in menu.actions() if action.property(LAYOUT_ACTION_PROPERTY)
                and not action.isSeparator()]

    def test_menu_layout(self) -> None:
        """The menu holds the panel toggles, a separator, the Panels and Layouts submenus, reset and the move-to-edge
        submenu."""
        toggles = self.window.dock_toggle_actions()
        actions = self.menus.menu_actions(MENU_WINDOW)
        count = len(toggles)
        self.assertEqual(actions[:count], toggles)
        self.assertTrue(actions[count].isSeparator())
        self.assertEqual(actions[count + 1].menu(), self.menus.get_menu(MENU_WINDOW_PANELS))
        self.assertEqual(actions[count + 2].menu(), self.menus.get_menu(MENU_WINDOW_LAYOUTS))
        self.assertEqual(actions[count + 3], self.menus.get_action_for_method(self.menu.reset_panel_layout))
        self.assertEqual(actions[count + 4].menu(), self.menus.get_menu(MENU_WINDOW_MOVE_ALL_PANELS))
        self.assertEqual(len(actions), count + 5)
        layouts = self.menus.menu_actions(MENU_WINDOW_LAYOUTS)
        self.assertEqual(layouts, [self.menus.get_action_for_method(self.menu.save_panel_layout),
                                   self.menus.get_action_for_method(self.menu.manage_panel_layouts)])
        self.assertEqual(len(self.menus.menu_actions(MENU_WINDOW_MOVE_ALL_PANELS)), len(DockEdge))

    def test_layout_menu_lists_saved_layouts(self) -> None:
        """The Layouts submenu lists exactly the saved names, with "&" shown literally."""
        self.assertEqual(self._layout_entries(), [])
        saved_layouts.save_layout(self.cache, 'Wide & tall', self.window.save_dock_state())
        saved_layouts.save_layout(self.cache, 'alpha', 'bad')
        self.assertEqual(self._layout_entries(), ['alpha', 'Wide && tall'])
        saved_layouts.rename_layout(self.cache, 'alpha', 'zed')
        self.assertEqual(self._layout_entries(), ['Wide && tall', 'zed'])
        saved_layouts.delete_layout(self.cache, 'zed')
        self.assertEqual(self._layout_entries(), ['Wide && tall'])

    @patch('intrapaint.controller.menus.window_menu.show_error_dialog')
    def test_apply_saved_layout(self, mock_error_dialog) -> None:
        """A good layout applies silently, and a corrupt one shows an error."""
        saved_layouts.save_layout(self.cache, 'good', self.window.save_dock_state())
        saved_layouts.save_layout(self.cache, 'bad', 'not a layout')
        self.menu._apply_saved_layout('good')
        mock_error_dialog.assert_not_called()
        self.menu._apply_saved_layout('bad')
        self.menu._apply_saved_layout('missing')
        self.assertEqual(mock_error_dialog.call_count, 2)
        mock_error_dialog.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).
