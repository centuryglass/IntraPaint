"""Tests the Select menu's actions, with an image stack and no `AppController`."""
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QColor, QImage, QPainter

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.select_menu import SelectMenu, MENU_SELECT
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase


class SelectMenuTest(IntraPaintTestCase):
    """Tests `SelectMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.menu = SelectMenu(self.app_state, self.window, self.image_stack, Cache(), KeyConfig())
        self.menu.build_menus()
        self.selection = self.image_stack.selection_layer

    def test_menu_layout(self) -> None:
        """Every action is in the Select menu, with separators before the three groups after the first."""
        actions = self.menu.menu_actions(MENU_SELECT)
        self.assertEqual(len([action for action in actions if action.text()]), 8)
        self.assertEqual(len([action for action in actions if not action.text()]), 3)

    def test_select_all_and_none(self) -> None:
        """Select all selects every pixel, and select none empties the selection."""
        self.menu.select_all()
        self.assertFalse(self.selection.empty)
        self.menu.select_none()
        self.assertTrue(self.selection.empty)

    def test_invert_selection(self) -> None:
        """Inverting an empty selection selects the whole image."""
        self.menu.invert_selection()
        self.assertFalse(self.selection.empty)

    def test_grow_and_shrink_selection(self) -> None:
        """Shrinking a selected block drops its edge pixels, and growing it adds them back."""
        block = QImage(self.image_stack.size, QImage.Format.Format_Alpha8)
        block.fill(0)
        painter = QPainter(block)
        painter.fillRect(QRect(2, 2, 4, 4), QColor('white'))
        painter.end()
        self.selection.image = block
        self.menu.shrink_selection()
        selected = self.selection.get_qimage()
        self.assertEqual(selected.pixelColor(2, 2).alpha(), 0)
        self.assertGreater(selected.pixelColor(3, 3).alpha(), 0)
        self.menu.grow_selection()
        self.assertGreater(self.selection.get_qimage().pixelColor(2, 2).alpha(), 0)

    def test_clear_context_pins_needs_generation(self) -> None:
        """Context pins are cleared only while an image generator is available."""
        self.image_stack.context_pins.set_points([QPoint(2, 2)], False)
        Cache().set(Cache.IMAGE_GENERATION_AVAILABLE, False)
        self.menu.clear_context_pins()
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(2, 2)])
        Cache().set(Cache.IMAGE_GENERATION_AVAILABLE, True)
        self.menu.clear_context_pins()
        self.assertEqual(self.image_stack.context_pins.points, [])
