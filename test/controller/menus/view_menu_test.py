"""Tests the View menu's zoom actions, toggles and full screen entry."""
from unittest.mock import MagicMock

from PySide6.QtCore import Qt, QSize

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.menus.view_menu import ViewMenu, MENU_VIEW
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase


class ViewMenuTest(IntraPaintTestCase):
    """Tests `ViewMenu` with a mock image viewer."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(512, 512)
        image_stack = ImageStack(size, size, size, size, UndoStack(), self.app_config, self.cache)
        self.window = MainWindow(image_stack, self.app_state, HotkeyFilter(), self.app_config, self.cache,
                                 self.key_config)
        self.viewer = MagicMock()
        self.menu = ViewMenu(self.app_state, self.window, self.viewer, self.app_config, self.cache, self.key_config)
        self.menu.build_menus()

    def test_actions_in_declaration_order(self) -> None:
        """The menu holds the zoom actions, then a separator and the toggles, ending with full screen."""
        menu = self.menu
        layout = ['----' if action.isSeparator() else action for action in menu.menu_actions(MENU_VIEW)]
        methods = [menu.zoom_in, menu.zoom_out, menu.reset_view, menu.zoom_to_actual_size,
                   menu.zoom_to_generation_area, '----', menu.toggle_rulers, menu.toggle_control_hints,
                   menu.toggle_selection_overlay, menu.toggle_canvas_extras, menu.toggle_full_screen]
        self.assertEqual(layout, [m if m == '----' else menu.get_action_for_method(m) for m in methods])

    def test_zoom_actions_call_viewer(self) -> None:
        """Each zoom action calls the matching image viewer method."""
        self.menu.zoom_in()
        self.menu.zoom_out()
        self.menu.zoom_to_actual_size()
        self.menu.zoom_to_generation_area()
        self.viewer.zoom_in.assert_called_once_with()
        self.viewer.zoom_out.assert_called_once_with()
        self.viewer.zoom_to_actual_size.assert_called_once_with()
        self.viewer.zoom_to_generation_area.assert_called_once_with()

    def test_reset_view_stops_following_generation_area(self) -> None:
        """Reset view fits the whole image and stops the view from following the generation area."""
        self.viewer.follow_generation_area = True
        self.menu.reset_view()
        self.assertFalse(self.viewer.follow_generation_area)
        self.viewer.reset_scale.assert_called_once_with()

    def test_toggles_follow_settings(self) -> None:
        """Each toggle flips its setting, and its check state follows the setting."""
        cases = ((self.menu.toggle_rulers, self.app_config, AppConfig.SHOW_RULERS),
                 (self.menu.toggle_control_hints, self.app_config, AppConfig.SHOW_TOOL_CONTROL_HINTS),
                 (self.menu.toggle_selection_overlay, self.app_config, AppConfig.SHOW_SELECTION_OVERLAY),
                 (self.menu.toggle_canvas_extras, self.cache, Cache.SHOW_CANVAS_EXTRAS))
        for method, config, key in cases:
            with self.subTest(key=key):
                action = self.menu.get_action_for_method(method)
                self.assertTrue(action.isCheckable())
                self.assertEqual(action.isChecked(), config.get(key))
                initial = config.get(key)
                method()
                self.assertEqual(config.get(key), not initial)
                self.assertEqual(action.isChecked(), not initial)
                config.set(key, initial)
                self.assertEqual(action.isChecked(), initial)

    def test_canvas_extras_setting_hides_markers(self) -> None:
        """Turning off the canvas extras setting puts the viewer's canvas extras in hide mode."""
        self.cache.set(Cache.SHOW_CANVAS_EXTRAS, False)
        self.assertTrue(self.viewer.canvas_extras.hide_mode)
        self.cache.set(Cache.SHOW_CANVAS_EXTRAS, True)
        self.assertFalse(self.viewer.canvas_extras.hide_mode)

    def test_full_screen_entry_follows_window_state(self) -> None:
        """View > Full screen toggles the window's full screen flag, and its check state follows any change."""
        window = self.window
        action = self.menu.get_action_for_method(self.menu.toggle_full_screen)
        self.assertTrue(action.isCheckable())
        self.assertFalse(action.isChecked())
        self.menu.toggle_full_screen()
        self.assertTrue(window.isFullScreen())
        self.assertTrue(action.isChecked())
        # A change made outside the menu, as a window manager would:
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowFullScreen)
        self.assertFalse(window.isFullScreen())
        self.assertFalse(action.isChecked())
        self.menu.toggle_full_screen()
        self.menu.toggle_full_screen()
        self.assertFalse(window.isFullScreen())
        self.assertFalse(action.isChecked())
