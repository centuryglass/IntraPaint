"""Tests that `AppController.start_app` opens the image generator window when auto mode finds no generator."""
import sys
from contextlib import ExitStack
from typing import Optional
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
from intrapaint.controller.app_controller import AppController
from intrapaint.controller.generator_manager import GENERATION_MODE_AUTO, GENERATION_MODE_NONE, \
    GENERATION_MODE_SD_WEBUI
from intrapaint.controller.image_generation.glid3_webservice_generator import Glid3WebserviceGenerator
from intrapaint.controller.image_generation.glid3_xl_generator import Glid3XLGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from intrapaint.controller.image_generation.sd_webui_generator import SDWebUIGenerator
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from intrapaint.util.arg_parser import build_arg_parser
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry

app = QApplication.instance() or QApplication(sys.argv)

MANAGER_MODULE = 'intrapaint.controller.generator_manager'


class StartupSetupTest(IntraPaintTestCase):
    """Starts an `AppController` with every generator unavailable, and checks whether the setup window opens.

    `start_app` runs without an event loop, and the setup window's `show` is replaced, so the window runs no network
    checks.
    """

    def setUp(self) -> None:
        super().setUp()
        self._patches = ExitStack()
        for generator_class in (SDWebUIGenerator, SDComfyUIGenerator, Glid3WebserviceGenerator, Glid3XLGenerator):
            self._patches.enter_context(patch.object(generator_class, 'is_available', return_value=False))
        self._patches.enter_context(patch.object(SDWebUIGenerator, 'configure_or_connect', return_value=False))
        self.error_dialog = self._patches.enter_context(patch(f'{MANAGER_MODULE}.show_error_dialog'))
        self._patches.enter_context(patch.object(QApplication, 'exec'))
        self.controller: Optional[AppController] = None

    def tearDown(self) -> None:
        self._patches.close()
        self.error_dialog.reset_mock()  # Its recorded calls hold the main window.
        super().tearDown()

    def _start(self, mode: str = GENERATION_MODE_AUTO, server_url: str = '') -> Optional[GeneratorSetupWindow]:
        """Builds and starts the app in `mode`, and returns the setup window if it was shown."""
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600'])
        args.mode = mode
        args.dev = False
        args.server_url = server_url
        args.fast_ngrok_connection = False
        self.controller = AppController(args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.undo_stack, self.app_state, self.hotkey_filter)
        generators = self.controller._generators  # pylint: disable=protected-access
        with patch.object(GeneratorSetupWindow, 'show') as show:
            self.controller.start_app()
            generators.offer_setup_at_startup()
        self.assertLessEqual(show.call_count, 1, 'The setup window opened more than once')
        return generators._setup_window if show.called else None  # pylint: disable=protected-access

    def _active_generator(self) -> object:
        assert self.controller is not None
        return self.controller._generators.generator  # pylint: disable=protected-access

    def test_opens_once_on_add_page_with_startup_footer(self) -> None:
        """With nothing to connect to, the window opens once, on the add page, with the startup footer."""
        window = self._start()
        assert window is not None
        self.assertIsInstance(self._active_generator(), NullGenerator)
        self.assertTrue(window.is_add_page_shown())
        self.assertTrue(window.add_page().is_startup_footer_shown())
        self.error_dialog.assert_not_called()

    def test_opens_on_add_page_with_unreachable_saved_server(self) -> None:
        """A saved server that doesn't answer and that IntraPaint can't start still opens the add page."""
        self.cache.set(Cache.BACKENDS, [SavedBackend.create(KIND_COMFYUI, 'http://box:8188').to_json()])
        window = self._start()
        assert window is not None
        self.assertTrue(window.is_add_page_shown())

    def test_continue_keeps_null_generator(self) -> None:
        """"Continue without an image generator" leaves the null generator in use. `GeneratorSetupWindowTest`
        checks that it closes the window."""
        window = self._start()
        assert window is not None
        window.add_page().continue_button.click()
        self.assertIsInstance(self._active_generator(), NullGenerator)

    def test_skip_at_startup_saves(self) -> None:
        """"Don't show at startup" saves the choice."""
        window = self._start()
        assert window is not None
        window.add_page().skip_at_startup_box.click()
        self.assertTrue(self.cache.get(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP))

    def test_not_shown_with_skip_at_startup(self) -> None:
        """The window stays closed while "Don't show at startup" is set."""
        self.cache.set(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP, True)
        self.assertIsNone(self._start())

    def test_not_shown_with_launchable_install(self) -> None:
        """The window stays closed with a saved install IntraPaint can start, even with "Start with IntraPaint"
        off."""
        self.cache.set(Cache.BACKENDS, [launchable_entry('managed', 8189, start_with_app=False).to_json()])
        self.assertIsNone(self._start())

    def test_not_shown_with_mode_none(self) -> None:
        """The window stays closed with `--mode none`."""
        self.assertIsNone(self._start(GENERATION_MODE_NONE))

    def test_not_shown_with_explicit_mode(self) -> None:
        """The window stays closed when an explicit backend mode fails to connect."""
        self.assertIsNone(self._start(GENERATION_MODE_SD_WEBUI))
        self.assertIsInstance(self._active_generator(), NullGenerator)

    def test_not_shown_with_server_url(self) -> None:
        """The window stays closed when auto mode is given a `--server_url` that doesn't answer."""
        self.assertIsNone(self._start(server_url='http://box:8188'))
        self.assertIsInstance(self._active_generator(), NullGenerator)
