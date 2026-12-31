"""Tests the Edit menu's actions and enable checks, with an image stack and no `AppController`."""
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent
from PySide6.QtWidgets import QApplication

from intrapaint.controller.menu_requirements import met_requirements
from intrapaint.controller.menus.edit_menu import EditMenu, MENU_EDIT, KEYBINDINGS_CATEGORY
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING, APP_STATE_NO_IMAGE, \
    APP_STATE_SELECTION
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase


class EditMenuTest(IntraPaintTestCase):
    """Tests `EditMenu`."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.show_settings = MagicMock()
        self.menu = EditMenu(self.app_state, self.window, self.image_stack, self.window.image_panel.image_viewer,
                             self.hotkey_filter, self.app_config, self.cache, self.key_config, self.show_settings,
                             lambda _widget: None)
        self.menus = MenuBuilder(self.window, self.key_config)
        self.menus.add_commands(self.menu)
        self.app_state.set_app_state(APP_STATE_EDITING)

    def _refresh(self) -> None:
        self.menu.evaluate(met_requirements(self.image_stack))

    def test_menu_layout(self) -> None:
        """The menu holds every Edit action, with separators before cut, fill and the settings entries."""
        actions = self.menus.menu_actions(MENU_EDIT)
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
        actions = [self.menus.get_action_for_method(method) for method in (self.menu.copy, self.menu.cut,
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
        paste_action = self.menus.get_action_for_method(self.menu.paste)
        self.image_stack.selection_layer.select_all()
        self._refresh()
        self.menu.copy()
        self.assertTrue(paste_action.isEnabled())

    def test_undo_follows_undo_stack(self) -> None:
        """Undo is enabled while the undo stack has a change to revert."""
        undo_action = self.menus.get_action_for_method(self.menu.undo)
        self._refresh()
        self.assertFalse(undo_action.isEnabled())
        self.image_stack.create_layer()
        self._refresh()
        self.assertTrue(undo_action.isEnabled())
        self.menu.undo()
        self._refresh()
        self.assertFalse(undo_action.isEnabled())

    def test_image_edits_need_the_editing_state(self) -> None:
        """While images generate or their options show, only a focused text field enables undo, cut, copy and clear."""
        self.image_stack.selection_layer.select_all()
        self.menu.clear()
        methods = (self.menu.undo, self.menu.cut, self.menu.copy, self.menu.clear)
        actions = [self.menus.get_action_for_method(method) for method in methods]
        self._refresh()
        self.assertEqual([True] * 4, [action.isEnabled() for action in actions])
        tracker = self.menu.active_text_field_tracker
        for state in (APP_STATE_LOADING, APP_STATE_SELECTION):
            with self.subTest(state=state):
                self.app_state.set_app_state(state)
                self._refresh()
                self.assertEqual([False] * 4, [action.isEnabled() for action in actions])
                with (patch.object(tracker, 'focused_can_undo', return_value=True),
                      patch.object(tracker, 'focused_can_copy', return_value=True),
                      patch.object(tracker, 'focused_can_cut_or_clear', return_value=True)):
                    self._refresh()
                    self.assertEqual([True] * 4, [action.isEnabled() for action in actions])

    def test_shortcuts_leave_the_image_alone_while_options_show(self) -> None:
        """The undo and cut keys reach the image only while editing, since the hotkey filter runs them directly."""
        self.image_stack.selection_layer.select_all()
        self._refresh()
        undo_count = self.undo_stack.undo_count()
        self.app_state.set_app_state(APP_STATE_SELECTION)
        self._refresh()
        for key in (Qt.Key.Key_X, Qt.Key.Key_Z):
            self.assertFalse(self._press_ctrl(key))
        self.assertEqual(self.undo_stack.undo_count(), undo_count)
        self.app_state.set_app_state(APP_STATE_EDITING)
        self._refresh()
        self.assertTrue(self._press_ctrl(Qt.Key.Key_X))
        self.assertEqual(self.undo_stack.undo_count(), undo_count + 1)
        self.assertTrue(self._press_ctrl(Qt.Key.Key_Z))
        self.assertEqual(self.undo_stack.undo_count(), undo_count)

    def test_paste_works_with_no_image_open(self) -> None:
        """Paste stays enabled with no image open, where it starts a layer, and not while options show."""
        paste_action = self.menus.get_action_for_method(self.menu.paste)
        self.image_stack.selection_layer.select_all()
        self.menu.copy()
        for state, enabled in ((APP_STATE_NO_IMAGE, True), (APP_STATE_SELECTION, False)):
            with self.subTest(state=state):
                self.app_state.set_app_state(state)
                self._refresh()
                self.assertEqual(paste_action.isEnabled(), enabled)

    def _press_ctrl(self, key: Qt.Key) -> bool:
        """Sends a Ctrl key press to the hotkey filter, and returns whether a binding used it."""
        event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.ControlModifier)
        # The filter reads the held modifiers from the application, not the event:
        with patch.object(QApplication, 'keyboardModifiers', return_value=Qt.KeyboardModifier.ControlModifier):
            return self.hotkey_filter.eventFilter(self.window, event)
