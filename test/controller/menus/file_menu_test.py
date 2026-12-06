"""Tests the File menu's layout, quit handling and dropped files, with an image stack and no `AppController`."""
from unittest.mock import MagicMock

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.file_menu import FileMenu, MENU_FILE, SUBMENU_RECENT_FILES
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_LOADING
from test.base_test_case import IntraPaintTestCase


class FileMenuTest(IntraPaintTestCase):
    """Tests `FileMenu`."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        self.image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        self.image_stack.load_image(image)
        self.window = MainWindow(self.image_stack, self.app_state, HotkeyFilter(), AppConfig(), Cache(), KeyConfig())
        self.image_io = MagicMock()
        self.menu = FileMenu(self.app_state, self.window, self.image_stack, self.image_io, AppConfig(), Cache(),
                             KeyConfig())
        self.menu.build_menus()

    def test_menu_layout(self) -> None:
        """The menu holds the six file actions and the recent-files submenu, with separators before save and quit."""
        actions = self.menu.menu_actions(MENU_FILE)
        self.assertEqual(len([action for action in actions if action.text()]), 8)
        self.assertIn(SUBMENU_RECENT_FILES, [action.text() for action in actions])
        self.assertEqual(len([action for action in actions if action.isSeparator()]), 2)

    def test_actions_delegate_to_image_io(self) -> None:
        """Open, save and reload call the matching `ImageIO` methods."""
        self.menu.load_image('image.png')
        self.image_io.load.assert_called_once_with('image.png')
        self.menu.save_image()
        self.image_io.save.assert_called_once_with()
        self.menu.save_image_as('copy.png')
        self.image_io.save_as.assert_called_once_with('copy.png')
        self.menu.reload_image()
        self.image_io.reload.assert_called_once_with()

    def test_dropped_files_become_layers_when_an_image_is_open(self) -> None:
        """Dropping files on an open image adds them as layers."""
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.menu.open_dropped_files(['a.png', 'b.png'])
        self.image_io.add_layers_from_files.assert_called_once_with(['a.png', 'b.png'])
        self.image_io.load.assert_not_called()

    def test_dropped_files_ignored_while_busy(self) -> None:
        """Dropped files are ignored outside the editing and no-image states."""
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.menu.open_dropped_files(['a.png'])
        self.image_io.add_layers_from_files.assert_not_called()
        self.image_io.load.assert_not_called()

    def test_quit_skip_confirmation_closes_without_asking(self) -> None:
        """Quit with `skip_confirmation` waits for the save, then closes the window without its confirmation."""
        self.window.close_without_confirmation = MagicMock()
        self.menu.quit(skip_confirmation=True)
        self.image_io.wait_for_pending_save.assert_called_once_with()
        self.window.close_without_confirmation.assert_called_once_with()
