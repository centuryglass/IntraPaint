"""Tests that Image > Image metadata opens a metadata window that follows the open file's metadata."""
import os
import sys
import tempfile

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from intrapaint.config.a1111_config import A1111Config
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.app_controller import AppController
from intrapaint.util.arg_parser import build_arg_parser
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)


class AppControllerMetadataWindowTest(IntraPaintTestCase):
    """Opens the window from a mock-mode controller."""

    def setUp(self) -> None:
        super().setUp()
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.controller = AppController(args, AppConfig(), Cache(), KeyConfig(), A1111Config())
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def test_window_follows_loaded_file(self) -> None:
        """The window is reused, and shows the metadata of each file loaded while it is open."""
        path = os.path.join(self.temp_dir.name, 'plain.png')
        image = QImage(QSize(8, 8), QImage.Format.Format_ARGB32)
        image.fill(QColor('red'))
        self.assertTrue(image.save(path))
        self.controller._image_menu.show_metadata_window()
        window = self.controller._image_menu._metadata_window
        assert window is not None
        self.controller._image_io.metadata.text['note'] = 'first'
        self.controller._image_menu.show_metadata_window()
        self.assertIs(window, self.controller._image_menu._metadata_window)
        self.controller._file_menu.load_image(path)
        self.assertNotIn('note', window._metadata.text)
        self.assertIsNot(window._metadata, self.controller._image_io.metadata)

    def test_applied_edits_become_the_image_metadata(self) -> None:
        """Edits reach the image's metadata only when applied."""
        self.controller._image_menu.show_metadata_window()
        window = self.controller._image_menu._metadata_window
        assert window is not None
        window._add_text_entry()
        self.assertNotIn('new_entry', self.controller._image_io.metadata.text)
        window.apply_changes()
        self.assertIn('new_entry', self.controller._image_io.metadata.text)
        self.assertFalse(window.is_modified)
