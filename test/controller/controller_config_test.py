"""Tests that the controllers and menus show the stored config values they are built from."""
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import tool_controller
from intrapaint.controller.app_controller import AppController
from intrapaint.controller.menus.view_menu import ViewMenu
from intrapaint.controller.settings_controller import SettingsController
from intrapaint.controller.tool_controller import ToolController
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.draw_tool import DrawTool
from intrapaint.tools.eyedropper_tool import EyedropperTool
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.arg_parser import build_arg_parser
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase
from test.tools.tool_test_case import ToolTestCase

DEFAULT_IMAGE_SIZE = QSize(640, 480)
EDIT_SIZE = QSize(320, 256)
MIN_EDIT_SIZE = QSize(64, 64)
MAX_EDIT_SIZE = QSize(2048, 2048)
NEW_IMAGE_COLOR = '#ff123456'


class AppControllerConfigTest(IntraPaintTestCase):
    """Builds an AppController after setting non-default values, and checks it shows them.

    These pin what the controller reads while it is built, so a controller wired to the wrong config shows the wrong
    values.
    """

    def setUp(self) -> None:
        super().setUp()
        self.args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600'])
        self.args.mode = 'mock'
        self.args.server_url = ''
        self.args.fast_ngrok_connection = False

    def test_initial_image_follows_stored_values(self) -> None:
        """The first image has the stored default size and new image color, and the generation area the stored edit
        size and limits."""
        self.app_config.set(AppConfig.DEFAULT_IMAGE_SIZE, DEFAULT_IMAGE_SIZE)
        self.app_config.set(AppConfig.MIN_EDIT_SIZE, MIN_EDIT_SIZE)
        self.app_config.set(AppConfig.MAX_EDIT_SIZE, MAX_EDIT_SIZE)
        self.cache.set(Cache.EDIT_SIZE, EDIT_SIZE)
        self.cache.set(Cache.NEW_IMAGE_USES_BACKGROUND_COLOR, False)
        self.cache.set(Cache.NEW_IMAGE_BACKGROUND_COLOR, NEW_IMAGE_COLOR)
        controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                   self.undo_stack, self.app_state, self.hotkey_filter)
        image_stack = controller._image_stack  # pylint: disable=protected-access
        self.assertEqual(image_stack.size, DEFAULT_IMAGE_SIZE)
        self.assertEqual(image_stack.generation_area.size(), EDIT_SIZE)
        self.assertEqual(image_stack.min_generation_area_size, MIN_EDIT_SIZE)
        self.assertEqual(image_stack.max_generation_area_size, MAX_EDIT_SIZE)
        self.assertEqual(image_stack.qimage().pixelColor(0, 0), QColor(NEW_IMAGE_COLOR))

    def test_error_handler_follows_setting(self) -> None:
        """With the error handler setting off, no exception hook is installed."""
        self.app_config.set(AppConfig.USE_ERROR_HANDLER, False)
        controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                   self.undo_stack, self.app_state, self.hotkey_filter)
        self.assertIsNone(controller._except_hook)  # pylint: disable=protected-access


class ToolControllerConfigTest(ToolTestCase):
    """Builds a ToolController after changing the color picker override modifier, and checks the delegation."""

    def test_eyedropper_delegate_uses_stored_modifier(self) -> None:
        """The full tool set delegates to the color picker under the stored modifier only."""
        self.key_config.set(KeyConfig.EYEDROPPER_OVERRIDE_MODIFIER, 'Alt')
        with patch.object(tool_controller, 'show_warning_dialog'):
            controller = ToolController(self.image_stack, self.image_viewer, self.app_config, self.cache,
                                        self.key_config,
                                            load_all_tools=True, use_hotkeys=False)
        draw_tool = controller.find_tool_by_class(DrawTool)
        eyedropper_tool = controller.find_tool_by_class(EyedropperTool)
        assert draw_tool is not None
        delegates = controller._tool_modifier_delegates[draw_tool]  # pylint: disable=protected-access
        self.assertEqual(delegates, {Qt.KeyboardModifier.AltModifier: eyedropper_tool})


class ViewMenuConfigTest(IntraPaintTestCase):
    """Builds a ViewMenu after setting non-default values, and checks it shows them."""

    def test_toggles_start_at_stored_values(self) -> None:
        """Each toggle starts checked to match its stored setting, and the canvas extras start hidden."""
        cases = ((self.app_config, AppConfig.SHOW_RULERS, 'toggle_rulers'),
                 (self.app_config, AppConfig.SHOW_TOOL_CONTROL_HINTS, 'toggle_control_hints'),
                 (self.app_config, AppConfig.SHOW_SELECTION_OVERLAY, 'toggle_selection_overlay'),
                 (self.cache, Cache.SHOW_CANVAS_EXTRAS, 'toggle_canvas_extras'))
        for config, key, _ in cases:
            config.set(key, not config.get(key))
        size = QSize(512, 512)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        app_state = self.app_state
        window = MainWindow(image_stack, app_state, self.hotkey_filter, self.app_config, self.cache, self.key_config)
        viewer = MagicMock()
        viewer.canvas_extras.hide_mode = False
        menu = ViewMenu(app_state, window, viewer, self.app_config, self.cache, self.key_config)
        menus = MenuBuilder(window, self.key_config)
        menus.add_commands(menu)
        for config, key, method_name in cases:
            with self.subTest(key=key):
                action = menus.get_action_for_method(getattr(menu, method_name))
                self.assertEqual(action.isChecked(), config.get(key))
        self.assertTrue(viewer.canvas_extras.hide_mode)


class SettingsControllerConfigTest(IntraPaintTestCase):
    """Builds a SettingsController after setting non-default values, and checks its window shows them."""

    def test_window_shows_stored_values(self) -> None:
        """The settings window starts with the stored application setting and keybinding."""
        self.app_config.set(AppConfig.MAX_UNDO, 17)
        self.key_config.set(KeyConfig.ERASER_TOOL_KEY, ['Ctrl+F9'])
        settings = SettingsController(QWidget(), self.app_config, self.cache, self.key_config, lambda _window: None)
        inputs = settings.modal._inputs  # pylint: disable=protected-access
        self.assertEqual(inputs[AppConfig.MAX_UNDO].value(), 17)
        self.assertEqual(inputs[KeyConfig.ERASER_TOOL_KEY].value(), ['Ctrl+F9'])
