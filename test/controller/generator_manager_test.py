"""Tests startup generator selection and `GeneratorManager`'s switching, with a main window and no `AppController`."""
from typing import Optional
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QWidget

from src.config.application_config import AppConfig
from src.config.cache import Cache
from src.controller.generator_manager import GeneratorManager, GeneratorSet, choose_initial_generator, \
    GENERATION_MODE_AUTO, GENERATION_MODE_COMFYUI, GENERATION_MODE_LOCAL_GLID, GENERATION_MODE_NONE, \
    GENERATION_MODE_SD_WEBUI, GENERATION_MODE_TEST, GENERATION_MODE_WEB_GLID
from src.controller.image_generation.backend_install.detected_backend import DEFAULT_COMFYUI_URL, DEFAULT_WEBUI_URL
from src.controller.image_generation.glid3_webservice_generator import DEFAULT_GLID_URL
from src.controller.image_generation.image_generator import ImageGenerator
from src.controller.settings_controller import SettingsController
from src.hotkey_filter import HotkeyFilter
from src.image.layers.image_stack import ImageStack
from src.ui.window.dock_registry import DockID
from src.ui.window.main_window import MainWindow
from src.undo_stack import UndoStack
from src.util.application_state import AppStateTracker, APP_STATE_EDITING
from src.util.arg_parser import build_arg_parser
from test.base_test_case import IntraPaintTestCase

OTHER_URL = 'http://localhost:9999'


class _FakeGenerator:
    """Stands in for a generator in `choose_initial_generator`, which only checks availability."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.available = False

    def is_available(self) -> bool:
        """Returns the availability the test set."""
        return self.available

    def __repr__(self) -> str:
        return self.name


def _fake_generators(with_local_glid: bool = True) -> GeneratorSet:
    """Returns a set of unavailable fake generators, named after their fields."""
    fakes = {name: _FakeGenerator(name) for name in ('null', 'sd_webui', 'sd_comfyui', 'glid_web', 'glid_local',
                                                      'test')}
    if not with_local_glid:
        fakes['glid_local'] = None  # type: ignore
    return GeneratorSet(**fakes)  # type: ignore


class ChooseInitialGeneratorTest(IntraPaintTestCase):
    """Tests `choose_initial_generator`."""

    def _choose(self, mode: str, server_url: str = '', dev: bool = False, available: tuple[str, ...] = (),
                bundled: bool = False) -> str:
        """Returns the name of the generator chosen when the named generators are available."""
        generators = _fake_generators(with_local_glid=not bundled)
        for name in available:
            generator = getattr(generators, name)
            assert generator is not None
            generator.available = True
        return getattr(choose_initial_generator(mode, server_url, dev, generators, bundled), 'name')

    def test_explicit_modes(self) -> None:
        """Each explicit mode picks its generator, whatever is available."""
        everything = ('null', 'sd_webui', 'sd_comfyui', 'glid_web', 'glid_local', 'test')
        for mode, expected in ((GENERATION_MODE_NONE, 'null'),
                               (GENERATION_MODE_SD_WEBUI, 'sd_webui'),
                               (GENERATION_MODE_COMFYUI, 'sd_comfyui'),
                               (GENERATION_MODE_WEB_GLID, 'glid_web'),
                               (GENERATION_MODE_LOCAL_GLID, 'glid_local'),
                               (GENERATION_MODE_TEST, 'test')):
            with self.subTest(mode=mode):
                self.assertEqual(self._choose(mode), expected)
                self.assertEqual(self._choose(mode, DEFAULT_COMFYUI_URL, True, everything), expected)

    def test_bundle_auto_detects_for_glid_modes(self) -> None:
        """Inside a bundle, both GLID-3-XL modes fall back to auto-detection."""
        for mode in (GENERATION_MODE_WEB_GLID, GENERATION_MODE_LOCAL_GLID):
            with self.subTest(mode=mode):
                self.assertEqual(self._choose(mode, available=('sd_comfyui',), bundled=True), 'sd_comfyui')
                self.assertEqual(self._choose(mode, bundled=True), 'null')

    def test_auto_detect_order(self) -> None:
        """Auto-detection prefers a default server URL, then availability, then --dev, then local GLID-3-XL."""
        cases = (
            # (server_url, dev, available, bundled, expected)
            (DEFAULT_WEBUI_URL, False, ('sd_comfyui',), False, 'sd_webui'),
            (DEFAULT_COMFYUI_URL, False, ('sd_webui',), False, 'sd_comfyui'),
            (DEFAULT_GLID_URL, False, ('sd_webui',), False, 'glid_web'),
            (OTHER_URL, True, ('sd_webui', 'sd_comfyui', 'glid_web'), False, 'sd_webui'),
            (OTHER_URL, True, ('sd_comfyui', 'glid_web'), False, 'sd_comfyui'),
            (OTHER_URL, True, ('glid_web', 'glid_local'), False, 'glid_web'),
            (OTHER_URL, True, ('glid_local',), False, 'test'),
            (OTHER_URL, False, ('glid_local',), False, 'glid_local'),
            (OTHER_URL, False, ('glid_local',), True, 'null'),
            (OTHER_URL, False, (), False, 'null'),
        )
        for server_url, dev, available, bundled, expected in cases:
            if bundled:
                available = tuple(name for name in available if name != 'glid_local')
            with self.subTest(server_url=server_url, dev=dev, available=available, bundled=bundled):
                self.assertEqual(self._choose(GENERATION_MODE_AUTO, server_url, dev, available, bundled), expected)

    def test_unknown_mode_auto_detects(self) -> None:
        """An unrecognized mode logs an error and auto-detects."""
        with self.assertLogs('src.controller.generator_manager', 'ERROR'):
            self.assertEqual(self._choose('unknown', available=('glid_web',)), 'glid_web')


class GeneratorManagerTest(IntraPaintTestCase):
    """Tests `GeneratorManager` with the test and null generators."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state = AppStateTracker()
        size = QSize(8, 8)
        image_stack = ImageStack(size, size, size, size, UndoStack(), AppConfig(), Cache())
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        image_stack.load_image(image)
        self.window = MainWindow(image_stack, self.app_state, HotkeyFilter())
        self.app_state.set_app_state(APP_STATE_EDITING)
        args = build_arg_parser(include_edit_params=False).parse_args(['--mode', 'mock'])
        args.mode = GENERATION_MODE_TEST
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.placed: list[QWidget] = []
        self.settings = SettingsController(self.window, self.placed.append)
        self.manager = GeneratorManager(self.window, image_stack, self.app_state, args, self.settings,
                                        self.placed.append)
        self.manager.generation_menu.build_menus()
        self.loaded: list[Optional[ImageGenerator]] = []
        self.manager.generator_changed.connect(self.loaded.append)

    def test_initial_generator_follows_mode(self) -> None:
        """`load_initial_generator` loads the generator the mode names, and reports it once."""
        self.manager.load_initial_generator()
        self.assertIs(self.manager.generator, self.manager.generators.test)
        self.assertEqual(self.loaded, [self.manager.generators.test])
        self.assertIs(self.window.dock(DockID.GENERATION).content, self.manager.control_panel)

    def test_switch_reports_each_load(self) -> None:
        """Each successful load fires `generator_changed` once."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        self.manager.load_image_generator(generators.null)
        self.manager.load_image_generator(generators.test)
        self.assertEqual(self.loaded, [generators.test, generators.null, generators.test])
        self.assertIs(self.manager.current_generator(), generators.test)

    @patch('src.controller.generator_manager.show_error_dialog')
    def test_failed_load_restores_previous_generator(self, error_dialog) -> None:
        """A generator that fails to connect shows an error, and the previous generator loads again."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        with patch.object(generators.glid_web, 'configure_or_connect', return_value=False):
            self.manager.load_image_generator(generators.glid_web)
        error_dialog.assert_called_once()
        self.assertIs(self.manager.generator, generators.test)
        self.assertEqual(self.loaded, [generators.test, generators.test])

    @patch('src.controller.generator_manager.show_error_dialog')
    def test_failed_reload_falls_back_to_null(self, error_dialog) -> None:
        """When the generator that fails to connect is the active one, the null generator loads."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        with patch.object(generators.test, 'configure_or_connect', return_value=False):
            self.manager.load_image_generator(generators.test)
        error_dialog.assert_called_once()
        self.assertIs(self.manager.generator, generators.null)
        self.assertEqual(self.loaded, [generators.test, generators.null])

    def test_generate_opens_setup_window_without_generator(self) -> None:
        """Generating with the null generator opens the setup window instead, which lists the active generator."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.null)
        with patch('src.controller.generator_manager.GeneratorSetupWindow.show') as show:
            self.manager.start_and_manage_inpainting()
        show.assert_called_once_with()
        self.assertEqual(len(self.placed), 1)

    def test_generate_calls_active_generator(self) -> None:
        """Generating with a real generator starts that generator's generation."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        with patch.object(generators.test, 'start_and_manage_image_generation') as start:
            self.manager.start_and_manage_inpainting()
        start.assert_called_once_with()
