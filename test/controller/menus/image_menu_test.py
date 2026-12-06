"""Tests the Image menu's layout and its whole-image actions, in a real `MainWindow`."""
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_io import ImageIO
from intrapaint.controller.menus.image_menu import ImageMenu, MENU_IMAGE, MENU_IMAGE_TRANSFORM
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase


class ImageMenuTest(IntraPaintTestCase):
    """Tests `ImageMenu` with an image stack and no `AppController`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 4)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        image.setPixelColor(0, 0, QColor('red'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.image_io = ImageIO(self.window, self.image_stack, self.app_state, AppConfig(), Cache(),
                                lambda: None)
        self.generator = None
        self.menu = ImageMenu(self.app_state, self.window, self.image_stack, self.image_io, AppConfig(), Cache(),
                              KeyConfig(), lambda: self.generator, lambda _widget: None)
        self.menu.build_menus()

    def test_menu_layout(self) -> None:
        """The Transform submenu holds the five transforms, and the crop and metadata entries follow separators."""
        transforms = self.menu.menu_actions(MENU_IMAGE_TRANSFORM)
        self.assertEqual(len(transforms), 5)
        titles = [action.text() for action in self.menu.menu_actions(MENU_IMAGE)]
        self.assertEqual(titles.count(''), 2)

    def test_rotate_cw_swaps_dimensions(self) -> None:
        """Rotating a quarter turn swaps the image's width and height."""
        self.menu.image_rotate_cw()
        self.assertEqual(self.image_stack.size, QSize(4, 8))

    def test_flip_horizontal_moves_pixels(self) -> None:
        """Flipping horizontally moves the top-left pixel to the top-right."""
        self.menu.image_flip_horizontal()
        self.image_stack.flush_render()
        image = self.image_stack.qimage()
        self.assertEqual(image.pixelColor(7, 0), QColor('red'))

    def test_scale_uses_generator_upscaler(self) -> None:
        """A generator that handles upscaling replaces the default scaling."""
        self.generator = MagicMock()
        self.generator.upscale.return_value = True
        with patch('intrapaint.controller.menus.image_menu.ImageScaleModal') as modal_class:
            modal_class.return_value.show_image_modal.return_value = QSize(16, 8)
            with patch.object(self.menu, '_scale') as scale:
                self.menu.scale_image()
        self.generator.upscale.assert_called_once_with(QSize(16, 8))
        scale.assert_not_called()

    def test_scale_without_generator_scales_layers(self) -> None:
        """With no generator, the image scales to the chosen size."""
        with patch('intrapaint.controller.menus.image_menu.ImageScaleModal') as modal_class:
            modal_class.return_value.show_image_modal.return_value = QSize(16, 8)
            self.menu.scale_image()
        self.assertEqual(self.image_stack.size, QSize(16, 8))
