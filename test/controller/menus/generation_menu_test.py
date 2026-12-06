"""Tests the Generation menu's callbacks, generator anchor and restore check, with an image stack and no
`AppController`."""
from typing import Optional
from unittest.mock import MagicMock

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.controller.menus.generation_menu import GenerationMenu, MENU_GENERATION
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE
from test.base_test_case import IntraPaintTestCase


class GenerationMenuTest(IntraPaintTestCase):
    """Tests `GenerationMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        image_stack.load_image(image)
        self.window = MainWindow(image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.generate = MagicMock()
        self.select_generator = MagicMock()
        self.generator: Optional[ImageGenerator] = TestGenerator(self.window, image_stack, self.app_state, Cache(),
                                                                 AppConfig(), KeyConfig())
        self.null_generator = NullGenerator(self.window, image_stack, self.app_state, Cache(), AppConfig(), KeyConfig())
        self.menu = GenerationMenu(self.app_state, self.window, KeyConfig(), self.generate, self.select_generator,
                                   lambda: self.generator)
        self.menu.build_menus()
        self.app_state.set_app_state(APP_STATE_EDITING)

    def test_actions_call_back_to_owner(self) -> None:
        """Generate and Select generator call the callbacks they were given."""
        self.menu.generate()
        self.generate.assert_called_once_with()
        self.menu.show_generator_window()
        self.select_generator.assert_called_once_with()

    def test_generator_anchor_sits_above_select_generator(self) -> None:
        """The anchor is the lower of two separators directly above "Select generator"."""
        actions = self.menu.menu_actions(MENU_GENERATION)
        select_action = self.menu.get_action_for_method(self.menu.show_generator_window)
        anchor = self.menu.generator_anchor
        self.assertIsNotNone(anchor)
        assert anchor is not None
        self.assertTrue(anchor.isSeparator())
        self.assertEqual(actions.index(anchor) + 1, actions.index(select_action))
        self.assertTrue(actions[actions.index(anchor) - 1].isSeparator())

    def test_restore_follows_stored_batch(self) -> None:
        """"Reopen last generated options" is disabled until the window holds a batch that can be restored."""
        action = self.menu.get_action_for_method(self.menu.restore_previous_image_choices)
        self.menu.refresh_actions()
        self.assertFalse(action.isEnabled())
        self.window.can_restore_previous_options = MagicMock(return_value=True)
        self.menu.refresh_actions()
        self.assertTrue(action.isEnabled())

    def test_generate_needs_a_generator(self) -> None:
        """Generate is enabled only in the editing state, with a generator other than the null generator."""
        action = self.menu.get_action_for_method(self.menu.generate)
        generator = self.generator
        self.menu.refresh_actions()
        self.assertTrue(action.isEnabled())
        for missing in (None, self.null_generator):
            self.generator = missing
            self.menu.refresh_actions()
            self.assertFalse(action.isEnabled(), missing)
        self.generator = generator
        self.app_state.set_app_state(APP_STATE_NO_IMAGE)
        self.menu.refresh_actions()
        self.assertFalse(action.isEnabled())
