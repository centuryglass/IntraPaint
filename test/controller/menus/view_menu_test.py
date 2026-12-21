"""Tests the View menu's zoom and rotation actions, toggles and full screen entry."""
from unittest.mock import MagicMock, call

from PySide6.QtCore import Qt, QSize

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.menus.view_menu import ViewMenu, MENU_VIEW
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.widget.image_graphics_view import VIEW_ROTATION_STEP
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase


class ViewMenuTest(IntraPaintTestCase):
    """Tests `ViewMenu` with a mock image viewer."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(512, 512)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        self.window = MainWindow(image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.viewer = MagicMock()
        self.viewer.view_flipped = False
        self.menu = ViewMenu(self.app_state, self.window, self.viewer, self.app_config, self.cache, self.key_config)
        self.menus = MenuBuilder(self.window, self.key_config)
        self.menus.add_commands(self.menu)

    def test_actions_in_declaration_order(self) -> None:
        """The menu holds the zoom actions, the rotation actions and the toggles, each group after a separator, ending
        with full screen."""
        menu = self.menu
        layout = ['----' if action.isSeparator() else action for action in self.menus.menu_actions(MENU_VIEW)]
        methods = [menu.zoom_in, menu.zoom_out, menu.reset_view, menu.zoom_to_actual_size,
                   menu.zoom_to_generation_area, '----', menu.rotate_view_left, menu.rotate_view_right,
                   menu.reset_view_rotation, menu.flip_view_horizontally, '----',
                   menu.toggle_rulers, menu.toggle_control_hints, menu.toggle_selection_overlay,
                   menu.toggle_canvas_extras, menu.toggle_full_screen]
        self.assertEqual(layout, [m if m == '----' else self.menus.get_action_for_method(m) for m in methods])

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

    def test_rotation_actions_call_viewer(self) -> None:
        """The rotate actions turn the viewer by one step each way, and reset view rotation resets it."""
        self.menu.rotate_view_left()
        self.menu.rotate_view_right()
        self.menu.reset_view_rotation()
        self.assertEqual(self.viewer.rotate_view.call_args_list, [call(-VIEW_ROTATION_STEP), call(VIEW_ROTATION_STEP)])
        self.viewer.reset_rotation.assert_called_once_with()

    def test_rotation_shortcuts(self) -> None:
        """The rotation actions use the numpad-style Alt keys, and flip uses Alt+Shift+H."""
        for method, shortcut in ((self.menu.rotate_view_left, 'Alt+4'), (self.menu.rotate_view_right, 'Alt+6'),
                                 (self.menu.reset_view_rotation, 'Alt+5'),
                                 (self.menu.flip_view_horizontally, 'Alt+Shift+H')):
            with self.subTest(shortcut=shortcut):
                self.assertEqual(self.menus.get_action_for_method(method).shortcut().toString(), shortcut)

    def test_flip_toggles_viewer_and_check_follows_it(self) -> None:
        """Flip view horizontally toggles the viewer's flip, and its check mark follows rotation_changed."""
        action = self.menus.get_action_for_method(self.menu.flip_view_horizontally)
        self.assertTrue(action.isCheckable())
        self.assertFalse(action.isChecked())
        self.menu.flip_view_horizontally()
        self.assertTrue(self.viewer.view_flipped)
        rotation_changed_slot = self.viewer.rotation_changed.connect.call_args[0][0]
        rotation_changed_slot()
        self.assertTrue(action.isChecked())
        self.viewer.view_flipped = False
        rotation_changed_slot()
        self.assertFalse(action.isChecked())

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
                action = self.menus.get_action_for_method(method)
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
        action = self.menus.get_action_for_method(self.menu.toggle_full_screen)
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
