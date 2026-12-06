"""Tests the Filters menu, with an image stack and no `AppController`."""
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.filters_menu import FiltersMenu, MENU_FILTERS
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase


class FiltersMenuTest(IntraPaintTestCase):
    """Tests `FiltersMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('red'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.menu = FiltersMenu(self.app_state, self.window, self.image_stack, Cache(), KeyConfig(),
                                lambda _widget: None)
        self.menu.build_menus()

    def test_menu_layout(self) -> None:
        """The menu holds Repeat, a separator, five filters, a separator and two more filters."""
        actions = self.menu.menu_actions(MENU_FILTERS)
        self.assertEqual([bool(action.text()) for action in actions],
                         [True, False, True, True, True, True, True, False, True, True])

    def test_repeat_starts_disabled(self) -> None:
        """Repeat is disabled and does nothing until a filter has been applied from its dialog."""
        self.assertFalse(self.menu.repeat_filter_action.isEnabled())
        self.menu.repeat_last_filter()
        self.assertEqual(self.image_stack.active_layer.image.pixelColor(0, 0), QColor('red'))

    def test_filter_tool_options(self) -> None:
        """The filter tool's selectable filters are the menu's filters."""
        options = Cache().get_options(Cache.FILTER_TOOL_SELECTED_FILTER)
        self.assertEqual(len(options), 7)
