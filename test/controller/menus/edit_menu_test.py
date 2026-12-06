"""Tests the Edit menu's actions and enable checks, with an image stack and no `AppController`."""
from unittest.mock import MagicMock

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menu_requirements import met_requirements
from intrapaint.controller.menus.edit_menu import EditMenu, MENU_EDIT, KEYBINDINGS_CATEGORY
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.undo_stack import UndoStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from test.base_test_case import IntraPaintTestCase


class EditMenuTest(IntraPaintTestCase):
    """Tests `EditMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.show_settings = MagicMock()
        self.menu = EditMenu(self.app_state, self.window, self.image_stack, self.window.image_panel.image_viewer,
                             HotkeyFilter(), AppConfig(), Cache(), KeyConfig(), self.show_settings,
                             lambda _widget: None)
        self.menu.build_menus()
        self.app_state.set_app_state(APP_STATE_EDITING)

    def _refresh(self) -> None:
        self.menu.update_required_actions(met_requirements(self.image_stack), APP_STATE_EDITING)
        self.menu.refresh_actions()

    def test_menu_layout(self) -> None:
        """The menu holds every Edit action, with separators before cut, fill and the settings entries."""
        actions = self.menu.menu_actions(MENU_EDIT)
        self.assertEqual(len([action for action in actions if action.text()]), 12)
        self.assertEqual(len([action for action in actions if action.isSeparator()]), 3)

    def test_settings_actions_open_settings(self) -> None:
        """Settings opens the settings window, and keyboard shortcuts opens it on the Keybindings category."""
        self.menu.show_settings()
        self.show_settings.assert_called_with(None)
        self.menu.show_keyboard_shortcuts()
        self.show_settings.assert_called_with(KEYBINDINGS_CATEGORY)

    def test_clipboard_actions_follow_selection(self) -> None:
        """Copy, cut and clear are enabled only with a selection on an unlocked layer."""
        actions = [self.menu.get_action_for_method(method) for method in (self.menu.copy, self.menu.cut,
                                                                           self.menu.clear)]
        self._refresh()
        self.assertEqual([False] * 3, [action.isEnabled() for action in actions])
        self.image_stack.selection_layer.select_all()
        self._refresh()
        self.assertEqual([True] * 3, [action.isEnabled() for action in actions])
        self.image_stack.active_layer.locked = True
        self._refresh()
        self.assertEqual([True, False, False], [action.isEnabled() for action in actions])

    def test_copy_makes_paste_available(self) -> None:
        """Copying a selection enables paste."""
        paste_action = self.menu.get_action_for_method(self.menu.paste)
        self.image_stack.selection_layer.select_all()
        self._refresh()
        self.menu.copy()
        self.assertTrue(paste_action.isEnabled())

    def test_undo_follows_undo_stack(self) -> None:
        """Undo is enabled while the undo stack has a change to revert."""
        undo_action = self.menu.get_action_for_method(self.menu.undo)
        self._refresh()
        self.assertFalse(undo_action.isEnabled())
        self.image_stack.create_layer()
        self._refresh()
        self.assertTrue(undo_action.isEnabled())
        self.menu.undo()
        self._refresh()
        self.assertFalse(undo_action.isEnabled())
