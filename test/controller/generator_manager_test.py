"""Tests startup generator selection and `GeneratorManager`'s switching, with a main window and no `AppController`."""
import tempfile
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any, Iterator, Optional
from unittest.mock import patch

from sd_backend_client import BackendLaunchError, ControlNetModel, ControlNetPreprocessor, ControlNetUnit, \
    PreprocessorParams

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QLabel, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.generator_manager import GeneratorManager, GeneratorSet, choose_initial_generator, \
    GENERATION_MODE_AUTO, GENERATION_MODE_COMFYUI, GENERATION_MODE_LOCAL_GLID, GENERATION_MODE_NONE, \
    GENERATION_MODE_SD_WEBUI, GENERATION_MODE_TEST, GENERATION_MODE_WEB_GLID
from intrapaint.controller.image_generation.backend_install import backend_installer, model_downloader
from intrapaint.controller.image_generation.backend_install.backend_launcher import BackendLauncher
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import load_install_manifest
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadResult, ModelDownloader, is_downloaded
from intrapaint.controller.image_generation.backend_install.managed_comfyui import PendingInstall, \
    new_install_dict, pending_install
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import SavedControlNetUnit
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.controller.image_generation.sd_webui_generator import SDWebUIGenerator
from intrapaint.config.saved_backends import BackendTarget, DEFAULT_URLS, KIND_COMFYUI, \
    KIND_WEBUI, SavedBackend, load_backends
from intrapaint.controller.menu_requirements import met_requirements
from intrapaint.controller.settings_controller import SettingsController
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.panel.generators.stable_diffusion_panel import StableDiffusionPanel
from intrapaint.ui.dock.dock_registry import DockID
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import APP_STATE_EDITING
from intrapaint.util.arg_parser import build_arg_parser
from intrapaint.util.command_registry import CommandRegistry
from intrapaint.util.shared_constants import EDIT_MODE_TXT2IMG
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_install_engine import FAKE_ENGINE_ID, NVIDIA_PROFILE, \
    FakeInstallEngine
from test.controller.image_generation.backend_install.model_downloader_test import FakeDownload
from test.controller.image_generation.backend_install.fake_managed_processes import FakeManagedProcesses, \
    launchable_entry

MANAGER_MODULE = 'intrapaint.controller.generator_manager'
MODEL = load_install_manifest().models[0]

class _FakeGenerator:
    """Stands in for a generator in `choose_initial_generator`, which only checks availability and sets targets."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.available = False
        self.available_urls: set[str] = set()
        self.target: Optional[BackendTarget] = None

    def is_available(self) -> bool:
        """Returns whether the test made this generator, or its target's URL, available."""
        return self.available or (self.target is not None and self.target.url in self.available_urls)

    def set_backend_target(self, target: BackendTarget) -> None:
        """Records the target, as an `SDGenerator` would before connecting."""
        self.target = target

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

    def _choose(self, mode: str, dev: bool = False, available: tuple[str, ...] = (), bundled: bool = False) -> str:
        """Returns the name of the generator chosen when the named generators are available."""
        generators = _fake_generators(with_local_glid=not bundled)
        for name in available:
            generator = getattr(generators, name)
            assert generator is not None
            generator.available = True
        return getattr(choose_initial_generator(mode, dev, generators, bundled), 'name')

    def _choose_backend(self, mode: str, available_urls: tuple[str, ...], backends: list[SavedBackend],
                        active_id: str = '', server_url: str = '') -> tuple[str, Optional[BackendTarget]]:
        """Returns the name of the generator chosen when Stable Diffusion servers answer at `available_urls`, and
        the target it was given."""
        generators = _fake_generators()
        for generator in (generators.sd_webui, generators.sd_comfyui):
            generator.available_urls = set(available_urls)  # type: ignore
        chosen = choose_initial_generator(mode, False, generators, False, server_url, backends, active_id)
        return getattr(chosen, 'name'), getattr(chosen, 'target', None)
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
                self.assertEqual(self._choose(mode, True, everything), expected)

    def test_bundle_auto_detects_for_glid_modes(self) -> None:
        """Inside a bundle, both GLID-3-XL modes fall back to auto-detection."""
        for mode in (GENERATION_MODE_WEB_GLID, GENERATION_MODE_LOCAL_GLID):
            with self.subTest(mode=mode):
                self.assertEqual(self._choose(mode, available=('sd_comfyui',), bundled=True), 'sd_comfyui')
                self.assertEqual(self._choose(mode, bundled=True), 'null')

    def test_auto_detect_order(self) -> None:
        """Auto-detection prefers an available server, then --dev, then local GLID-3-XL."""
        cases = (
            # (dev, available, bundled, expected)
            (True, ('sd_webui', 'sd_comfyui', 'glid_web'), False, 'sd_webui'),
            (True, ('sd_comfyui', 'glid_web'), False, 'sd_comfyui'),
            (True, ('glid_web', 'glid_local'), False, 'glid_web'),
            (True, ('glid_local',), False, 'test'),
            (False, ('glid_local',), False, 'glid_local'),
            (False, ('glid_local',), True, 'null'),
            (False, (), False, 'null'),
        )
        for dev, available, bundled, expected in cases:
            if bundled:
                available = tuple(name for name in available if name != 'glid_local')
            with self.subTest(dev=dev, available=available, bundled=bundled):
                self.assertEqual(self._choose(GENERATION_MODE_AUTO, dev, available, bundled), expected)

    def test_unknown_mode_auto_detects(self) -> None:
        """An unrecognized mode logs an error and auto-detects."""
        with self.assertLogs('intrapaint.controller.generator_manager', 'ERROR'):
            self.assertEqual(self._choose('unknown', available=('glid_web',)), 'glid_web')

    def test_auto_detect_prefers_active_backend(self) -> None:
        """Auto-detection tries the active backend, then saved entries in order, then the local default servers."""
        remote_comfyui = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        remote_webui = SavedBackend.create(KIND_WEBUI, 'http://box:7861')
        backends = [remote_comfyui, remote_webui]
        local_webui = DEFAULT_URLS[KIND_WEBUI]
        everything = (remote_comfyui.url, remote_webui.url, local_webui, DEFAULT_URLS[KIND_COMFYUI])
        cases = (
            # (active id, available urls, expected generator, expected target)
            (remote_webui.id, everything, 'sd_webui', BackendTarget.for_entry(remote_webui)),
            ('local:comfyui', everything, 'sd_comfyui', BackendTarget.local_default(KIND_COMFYUI)),
            ('missing', everything, 'sd_comfyui', BackendTarget.for_entry(remote_comfyui)),
            (remote_comfyui.id, (remote_webui.url, local_webui), 'sd_webui', BackendTarget.for_entry(remote_webui)),
            ('', (local_webui,), 'sd_webui', BackendTarget.local_default(KIND_WEBUI)),
            ('', (), 'null', None),
        )
        for active_id, available_urls, expected, target in cases:
            with self.subTest(active_id=active_id, available=available_urls):
                self.assertEqual(self._choose_backend(GENERATION_MODE_AUTO, available_urls, backends, active_id),
                                 (expected, target))

    def test_server_url_is_session_only(self) -> None:
        """`--server_url` is tried as WebUI then ComfyUI, using a matching entry, and never sets the active backend."""
        saved = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        name, target = self._choose_backend(GENERATION_MODE_AUTO, ('http://box:8188',), [saved],
                                            server_url='http://box:8188/')
        self.assertEqual(name, 'sd_comfyui')
        assert target is not None
        self.assertIs(target.entry, saved)
        self.assertEqual(target.active_id, '')
        name, target = self._choose_backend(GENERATION_MODE_SD_WEBUI, (), [saved], saved.id, 'http://new:7860')
        self.assertEqual((name, target), ('sd_webui', BackendTarget(KIND_WEBUI, 'http://new:7860', None, True)))

    def test_sd_modes_pick_a_backend_of_their_kind(self) -> None:
        """An explicit Stable Diffusion mode uses the active backend of its kind, else the first saved one of its
        kind, else the local default, whatever answers."""
        first_comfyui = SavedBackend.create(KIND_COMFYUI, 'http://a:8188')
        second_comfyui = SavedBackend.create(KIND_COMFYUI, 'http://b:8188')
        webui = SavedBackend.create(KIND_WEBUI, 'http://c:7860')
        backends = [webui, first_comfyui, second_comfyui]
        cases = (
            # (mode, active id, expected generator, expected target)
            (GENERATION_MODE_COMFYUI, second_comfyui.id, 'sd_comfyui', BackendTarget.for_entry(second_comfyui)),
            (GENERATION_MODE_COMFYUI, webui.id, 'sd_comfyui', BackendTarget.for_entry(first_comfyui)),
            (GENERATION_MODE_COMFYUI, 'local:comfyui', 'sd_comfyui', BackendTarget.local_default(KIND_COMFYUI)),
            (GENERATION_MODE_SD_WEBUI, second_comfyui.id, 'sd_webui', BackendTarget.for_entry(webui)),
        )
        for mode, active_id, expected, target in cases:
            with self.subTest(mode=mode, active_id=active_id):
                self.assertEqual(self._choose_backend(mode, (), backends, active_id), (expected, target))
        self.assertEqual(self._choose_backend(GENERATION_MODE_SD_WEBUI, (), [first_comfyui]),
                         ('sd_webui', BackendTarget.local_default(KIND_WEBUI)))


class GeneratorManagerTest(IntraPaintTestCase):
    """Tests `GeneratorManager` with the test and null generators."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(8, 8)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor('blue'))
        image_stack.load_image(image)
        self.window = MainWindow(image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.app_state.set_app_state(APP_STATE_EDITING)
        args = build_arg_parser(include_edit_params=False).parse_args(['--mode', 'mock'])
        args.mode = GENERATION_MODE_TEST
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.placed: list[QWidget] = []
        self.settings = SettingsController(self.window, self.app_config, self.cache, self.key_config,
                                           self.placed.append)
        self.processes = FakeManagedProcesses()
        self.processes.start()
        self.install_engine = FakeInstallEngine()
        self.download = FakeDownload()
        self.menus = MenuBuilder(self.window, self.key_config)
        self.commands = CommandRegistry(partial(met_requirements, image_stack))
        self.manager = GeneratorManager(self.window, image_stack, self.app_state, args, self.settings, self.menus,
                                        self.commands, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.placed.append,
                                        launcher=BackendLauncher(managed_factory=self.processes.factory),
                                        install_engines=[self.install_engine],
                                        downloader=ModelDownloader(download=self.download))
        self.menus.add_commands(self.manager.generation_menu)
        self.commands.add_commands(self.manager.generation_menu)
        self.loaded: list[Optional[ImageGenerator]] = []
        self.manager.generator_changed.connect(self.loaded.append)

    def tearDown(self) -> None:
        self.processes.stop()
        super().tearDown()


    def test_initial_generator_follows_mode(self) -> None:
        """`load_initial_generator` loads the generator the mode names, and reports it once."""
        self.manager.load_initial_generator()
        self.assertIs(self.manager.generator, self.manager.generators.test)
        self.assertEqual(self.loaded, [self.manager.generators.test])
        self.assertIs(self.window.dock(DockID.GENERATION).content, self.manager.control_panel)

    def test_initial_load_stops_leftover_processes_first(self) -> None:
        """`load_initial_generator` stops a previous IntraPaint's leftover ComfyUI before choosing a generator, so
        detection never finds it."""
        calls: list[str] = []
        launcher = self.manager._launcher  # pylint: disable=protected-access
        with patch.object(launcher, 'stop_leftover_processes', lambda: calls.append('stop')), \
                patch('intrapaint.controller.generator_manager.choose_initial_generator',
                      side_effect=lambda *args: calls.append('choose') or self.manager.generators.test):
            self.manager.load_initial_generator()
        self.assertEqual(calls, ['stop', 'choose'])

    def test_switch_reports_each_load(self) -> None:
        """Each successful load fires `generator_changed` once."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        self.manager.load_image_generator(generators.null)
        self.manager.load_image_generator(generators.test)
        self.assertEqual(self.loaded, [generators.test, generators.null, generators.test])
        self.assertIs(self.manager.current_generator(), generators.test)

    @patch('intrapaint.controller.generator_manager.show_error_dialog')
    def test_failed_load_restores_previous_generator(self, error_dialog) -> None:
        """A generator that fails to connect shows an error, and the previous generator loads again."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        with patch.object(generators.glid_web, 'configure_or_connect', return_value=False):
            self.manager.load_image_generator(generators.glid_web)
        error_dialog.assert_called_once()
        self.assertIs(self.manager.generator, generators.test)
        self.assertEqual(self.loaded, [generators.test, generators.test])
        error_dialog.reset_mock()

    @patch('intrapaint.controller.generator_manager.show_error_dialog')
    def test_failed_reload_falls_back_to_null(self, error_dialog) -> None:
        """When the generator that fails to connect is the active one, the null generator loads."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        with patch.object(generators.test, 'configure_or_connect', return_value=False):
            self.manager.load_image_generator(generators.test)
        error_dialog.assert_called_once()
        self.assertIs(self.manager.generator, generators.null)
        self.assertEqual(self.loaded, [generators.test, generators.null])
        error_dialog.reset_mock()

    def test_generate_opens_setup_window_without_generator(self) -> None:
        """Generating with the null generator opens the setup window instead, which lists the active generator."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.null)
        with patch('intrapaint.controller.generator_manager.GeneratorSetupWindow.show') as show:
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

    @staticmethod
    def _connect_offline(generator: SDGenerator) -> Any:
        """Returns a patch under which the generator connects and disconnects without a server, and adds no settings
        or panels. Unload the generator inside the patch."""
        return patch.multiple(generator, configure_or_connect=lambda: True, init_settings=lambda *_: None,
                              refresh_settings=lambda *_: None, get_control_panel=lambda: None,
                              get_controlnet_panel=lambda: None, disconnect_or_disable=lambda: None)

    def test_load_backend_sets_active_backend(self) -> None:
        """Loading a saved entry connects its kind's generator to it and makes it the active backend."""
        generators = self.manager.generators
        backend = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        with self._connect_offline(generators.sd_comfyui):
            self.manager.load_backend(backend)
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            self.manager.load_image_generator(generators.test)
        self.assertEqual(generators.sd_comfyui.server_url, backend.url)
        self.assertEqual(self.cache.get(Cache.ACTIVE_BACKEND), backend.id)

    @contextmanager
    def _webui_with_controlnet(self) -> Iterator[StableDiffusionPanel]:
        """Loads the WebUI generator offline with a real Stable Diffusion panel, a ControlNet panel and one saved
        ControlNet unit slot, yields the panel, then loads the test generator."""
        panel = StableDiffusionPanel(True, self.app_state, self.cache, self.app_config)
        generator = self.manager.generators.sd_webui
        controlnet_panel = QLabel('controlnet')
        with self._connect_offline(generator), \
                patch.multiple(generator, get_control_panel=lambda: panel,
                               get_controlnet_panel=lambda: controlnet_panel,
                               get_controlnet_unit_cache_keys=lambda: [Cache.CONTROLNET_ARGS_0_WEBUI]):
            self.manager.load_image_generator(generator)
            try:
                yield panel
            finally:
                self.manager.load_image_generator(self.manager.generators.test)

    @staticmethod
    def _enabled_unit(preprocessor: str) -> str:
        typedef = ControlNetPreprocessor(name=preprocessor)
        unit = ControlNetUnit(preprocessor=PreprocessorParams(typedef=typedef, parameter_values={}),
                              model=ControlNetModel('control_model'))
        return SavedControlNetUnit(True, '', unit).to_json()

    def test_controlnet_note_stands_in_for_a_removed_controlnet_dock(self) -> None:
        """The Image Generation panel's ControlNet note shows the enabled units only while the ControlNet dock is
        removed, in the caution color when units are skipped, and clicking it opens the dock floating."""
        with self._webui_with_controlnet() as panel:
            self._check_controlnet_note(panel)

    def _check_controlnet_note(self, panel: StableDiffusionPanel) -> None:
        note = panel.controlnet_note
        dock = self.window.dock(DockID.CONTROLNET)
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, self._enabled_unit('canny'))
        self.assertEqual(dock.badge_text, '1')
        self.assertTrue(note.isHidden())
        self.window.set_dock_removed(DockID.CONTROLNET, True)
        self.assertFalse(note.isHidden())
        self.assertEqual(note.text(), dock.badge_tooltip)
        self.assertFalse(note.caution)
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, self._enabled_unit('inpaint_only'))
        self.assertTrue(note.caution)
        self.assertEqual(note.toolTip(), dock.badge_tooltip)
        note.click()
        self.assertTrue(dock.isFloating())
        self.assertFalse(dock.isHidden())
        dock.hide()
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, '')
        self.assertTrue(note.isHidden())
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, self._enabled_unit('canny'))
        self.window.set_dock_removed(DockID.CONTROLNET, False)
        self.assertTrue(note.isHidden())

    def _open_setup_window(self) -> GeneratorSetupWindow:
        """Opens the setup window without showing it, and returns it."""
        with patch('intrapaint.controller.generator_manager.GeneratorSetupWindow.show'):
            self.manager.show_generator_window()
        window = self.manager._setup_window  # pylint: disable=protected-access
        assert window is not None
        return window

    def test_reopening_setup_window_raises_it_without_moving_it(self) -> None:
        """Opening the setup window while it is showing raises it and leaves its geometry alone."""
        self.manager.load_image_generator(self.manager.generators.test)
        window = self._open_setup_window()
        placed_before = len(self.placed)
        with patch.object(window, 'isVisible', return_value=True), \
                patch('intrapaint.controller.generator_manager.raise_window') as raise_mock:
            self.manager.show_generator_window()
        self.assertEqual(placed_before, len(self.placed))
        raise_mock.assert_called_once_with(window)

    def test_setup_window_uses_chosen_backend(self) -> None:
        """"Use this image generator" on a saved entry or a local default connects its kind's generator to that server and
        makes it the active backend."""
        generators = self.manager.generators
        saved = SavedBackend.create(KIND_WEBUI, 'http://box:7861')
        self.cache.set(Cache.BACKENDS, [saved.to_json()])
        self.manager.load_image_generator(generators.test)
        window = self._open_setup_window()
        for generator, target, active_id in (
                (generators.sd_webui, BackendTarget.for_entry(saved), saved.id),
                (generators.sd_comfyui, BackendTarget.local_default(KIND_COMFYUI), 'local:comfyui')):
            with self.subTest(generator=generator.get_display_name()), self._connect_offline(generator), \
                    patch(f'{MANAGER_MODULE}.probe_backend', return_value=BackendStatus(BackendState.REACHABLE)):
                window.use_backend_requested.emit(target)
                self.assertIs(self.manager.generator, generator)
                self.assertEqual(generator.server_url, target.url)
                self.assertEqual(self.cache.get(Cache.ACTIVE_BACKEND), active_id)
                self.assertEqual(window.row_key_for_generator(generator), active_id)
                self.manager.load_image_generator(generators.test)

    def test_window_login_connects(self) -> None:
        """Using a WebUI that needs a login shows its login row without connecting, and the login the window accepts
        goes to the generator that connects."""
        webui = self.manager.generators.sd_webui
        assert isinstance(webui, SDWebUIGenerator)
        saved = SavedBackend.create(KIND_WEBUI, 'http://box:7861')
        self.cache.set(Cache.BACKENDS, [saved.to_json()])
        self.manager.load_image_generator(self.manager.generators.test)
        window = self._open_setup_window()
        window.select_row(saved.id)
        target = BackendTarget.for_entry(saved)
        with self._connect_offline(webui), patch.object(webui, 'set_next_login') as set_next_login, \
                patch(f'{MANAGER_MODULE}.probe_backend', return_value=BackendStatus(BackendState.LOGIN_REQUIRED)):
            window.use_backend_requested.emit(target)
            self.assertIs(self.manager.generator, self.manager.generators.test)
            self.assertTrue(window.backend_page().is_login_row_shown())
            window.login_accepted.emit(target, 'user', 'secret')
            set_next_login.assert_called_once_with('user', 'secret')
            self.assertIs(self.manager.generator, webui)
            self.assertFalse(window.backend_page().is_login_row_shown())
            # An address edited to a server that needs a login ends the connection to the old one:
            window.use_backend_requested.emit(target)
            self.assertIs(self.manager.generator, self.manager.generators.null)
            self.assertTrue(window.backend_page().is_login_row_shown())

    @patch('intrapaint.controller.generator_manager.show_error_dialog')
    def test_failed_window_connection_shows_reason_in_strip(self, error_dialog) -> None:
        """A backend that fails to connect from the window shows its reason in the window, opens no dialog, and the
        previous generator loads again."""
        generators = self.manager.generators
        saved = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        self.cache.set(Cache.BACKENDS, [saved.to_json()])
        self.manager.load_image_generator(generators.test)
        window = self._open_setup_window()
        window.select_row(saved.id)

        def _fail() -> bool:
            generators.sd_comfyui._connection_error = 'Nothing answered'  # pylint: disable=protected-access
            return False
        with patch.object(generators.sd_comfyui, 'configure_or_connect', _fail):
            window.use_backend_requested.emit(BackendTarget.for_entry(saved))
        error_dialog.assert_not_called()
        self.assertIs(self.manager.generator, generators.test)
        self.assertEqual(window.backend_page().status_text(), ('Connection failed', 'Nothing answered'))

    def test_visible_window_shows_connecting_first(self) -> None:
        """With the window visible, using a backend shows it as connecting before the connection is made."""
        generators = self.manager.generators
        saved = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        self.cache.set(Cache.BACKENDS, [saved.to_json()])
        self.manager.load_image_generator(generators.test)
        window = self._open_setup_window()
        window.select_row(saved.id)
        with self._connect_offline(generators.sd_comfyui), patch.object(window, 'isVisible', return_value=True), \
                patch.object(window, 'check_selected'):
            window.use_backend_requested.emit(BackendTarget.for_entry(saved))
            self.assertIs(self.manager.generator, generators.test)
            self.assertEqual(window.backend_page().status_text()[0], 'Connecting...')
            self.manager.run_pending_connection()
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            self.assertEqual(window.backend_page().status_text()[0], 'Connected and in use')
            self.manager.load_image_generator(generators.test)

    def test_pending_connection_is_cancelled(self) -> None:
        """Loading another generator, stopping the backend, removing it or quitting before the connection is made
        cancels it, and using another backend replaces it."""
        generators = self.manager.generators
        first = SavedBackend.create(KIND_COMFYUI, 'http://first:8188')
        second = SavedBackend.create(KIND_COMFYUI, 'http://second:8188')
        window = self._open_window_with((first, second))
        with self._connect_offline(generators.sd_comfyui), patch.object(window, 'isVisible', return_value=True), \
                patch.object(window, 'check_selected'):
            for name, cancel in (('load', lambda: self.manager.load_image_generator(generators.null)),
                                 ('stop', lambda: window.stop_requested.emit(first.id)),
                                 ('quit', self.manager.shutdown),
                                 ('remove', window.backend_page().remove_clicked.emit)):
                with self.subTest(name):
                    window.select_row(first.id)
                    window.use_backend_requested.emit(BackendTarget.for_entry(first))
                    cancel()
                    self.assertNotEqual(window.backend_page().status_text()[0], 'Connecting...')
                    self.manager.run_pending_connection()
                    self.assertIsNot(self.manager.generator, generators.sd_comfyui)
            window.use_backend_requested.emit(BackendTarget.for_entry(first))
            window.use_backend_requested.emit(BackendTarget.for_entry(second))
            self.manager.run_pending_connection()
            self.assertEqual(generators.sd_comfyui.server_url, second.url)
            self.manager.load_image_generator(generators.test)

    def _open_window_with(self, backends: tuple[SavedBackend, ...]) -> GeneratorSetupWindow:
        """Saves backends, loads the test generator and opens the setup window."""
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        self.manager.load_image_generator(self.manager.generators.test)
        return self._open_setup_window()

    def test_newer_choice_outlives_finished_launch(self) -> None:
        """An install that finishes starting doesn't replace a connection the user has asked for since."""
        entry = launchable_entry('managed', 8189, start_with_app=False)
        other = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        generators = self.manager.generators
        window = self._open_window_with((entry, other))
        with self._connect_offline(generators.sd_comfyui), patch.object(window, 'isVisible', return_value=True), \
                patch.object(window, 'check_selected'), \
                patch(f'{MANAGER_MODULE}.probe_backend', return_value=BackendStatus(BackendState.UNREACHABLE)):
            window.use_backend_requested.emit(BackendTarget.for_entry(entry))
            self.manager.run_pending_connection()
            self.assertTrue(window.is_starting(entry.id))
            window.use_backend_requested.emit(BackendTarget.for_entry(other))
            self.processes.run_tasks()
            self.manager.run_pending_connection()
            self.assertEqual(generators.sd_comfyui.server_url, other.url)
            self.manager.load_image_generator(generators.null)
            self.processes.run_tasks()

    @patch('intrapaint.controller.generator_manager.show_error_dialog')
    def test_startup_failure_shows_in_window(self, error_dialog) -> None:
        """A connection that fails at startup shows its reason in the dialog and in a window opened later."""
        saved = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        self.cache.set(Cache.ACTIVE_BACKEND, saved.id)
        self._start_in_mode(GENERATION_MODE_COMFYUI, [saved])
        error_dialog.assert_called_once()
        window = self._open_setup_window()
        window.select_row(saved.id)
        state, reason = window.backend_page().status_text()
        self.assertEqual(state, 'Connection failed')
        self.assertIn('Unable to load', reason)

    @patch('intrapaint.controller.generator_manager.show_error_dialog')
    def test_failed_switch_restores_previous_server(self, _error_dialog) -> None:
        """When switching the active Stable Diffusion generator to another server fails, it reconnects to the server
        it was using."""
        generators = self.manager.generators
        first = SavedBackend.create(KIND_COMFYUI, 'http://first:8188')
        second = SavedBackend.create(KIND_COMFYUI, 'http://second:8188')
        self.cache.set(Cache.BACKENDS, [first.to_json(), second.to_json()])
        with self._connect_offline(generators.sd_comfyui):
            self.manager.load_backend(first)
            window = self._open_setup_window()
            with patch.object(generators.sd_comfyui, 'configure_or_connect',
                              side_effect=lambda: generators.sd_comfyui.server_url == first.url):
                window.use_backend_requested.emit(BackendTarget.for_entry(second))
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            self.assertEqual(generators.sd_comfyui.server_url, first.url)
            self.assertEqual(self.cache.get(Cache.ACTIVE_BACKEND), first.id)
            self.manager.load_image_generator(generators.test)

    def test_disconnect_loads_null_generator(self) -> None:
        """Disconnect in the window switches to the null generator, which no row marks as in use."""
        generators = self.manager.generators
        self.manager.load_image_generator(generators.test)
        window = self._open_setup_window()
        window.disconnect_requested.emit()
        self.assertIs(self.manager.generator, generators.null)
        self.assertEqual(window.row_key_for_generator(generators.null), '')

    def test_other_lists_test_generator_only_with_dev(self) -> None:
        """The window's Other section lists the test generator with `--dev`, and otherwise not while another
        generator is active."""
        generators = self.manager.generators
        for dev in (False, True):
            with self.subTest(dev=dev):
                self.manager._setup_window = None  # pylint: disable=protected-access
                self.manager._args.dev = dev  # pylint: disable=protected-access
                self.manager.load_image_generator(generators.null)
                window = self._open_setup_window()
                self.assertEqual(window.row_key_for_generator(generators.test) != '', dev)

    # Launching saved installs:

    def _start_in_mode(self, mode: str, backends: list[SavedBackend], answering: tuple[str, ...] = ()) -> None:
        """Saves `backends` and loads the initial generator in `mode`, where only the URLs in `answering` answer."""
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        self.manager._args.mode = mode  # pylint: disable=protected-access
        generators = self.manager.generators

        def _probe(_kind: str, url: str) -> BackendStatus:
            return BackendStatus(BackendState.REACHABLE if url in answering else BackendState.UNREACHABLE)

        def _available(generator: SDGenerator) -> bool:
            return generator.backend_target.url in answering
        with patch(f'{MANAGER_MODULE}.probe_backend', _probe), \
                patch.object(generators.sd_webui, 'is_available', lambda: _available(generators.sd_webui)), \
                patch.object(generators.sd_comfyui, 'is_available', lambda: _available(generators.sd_comfyui)), \
                patch.object(generators.glid_web, 'is_available', return_value=False), \
                patch.object(generators.glid_local, 'is_available', return_value=False):
            self.manager.load_initial_generator()

    def test_auto_launches_unreachable_install(self) -> None:
        """With nothing answering, auto mode loads the null generator, launches the saved install, and connects to
        it once it serves."""
        entry = launchable_entry('managed', 8189)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [entry])
            self.assertIs(self.manager.generator, generators.null)
            self.assertTrue(self.manager.launcher.is_starting(entry.id))
            self.processes.run_tasks()
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            self.assertEqual(generators.sd_comfyui.server_url, entry.url)
            self.assertEqual(self.cache.get(Cache.ACTIVE_BACKEND), entry.id)
            self.manager.load_image_generator(generators.null)

    def test_auto_without_install_launches_nothing(self) -> None:
        """With nothing answering and no install saved, auto mode loads the null generator and opens no dialog."""
        with patch(f'{MANAGER_MODULE}.show_error_dialog') as error_dialog:
            self._start_in_mode(GENERATION_MODE_AUTO, [SavedBackend.create(KIND_COMFYUI, 'http://box:8188')])
        self.assertIs(self.manager.generator, self.manager.generators.null)
        self.assertEqual(self.processes.queued_tasks, [])
        error_dialog.assert_not_called()

    def test_reachable_install_is_not_launched(self) -> None:
        """A saved install whose server already answers is connected to without launching anything."""
        entry = launchable_entry('managed', 8189)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [entry], answering=(entry.url,))
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            self.manager.load_image_generator(generators.null)
        self.assertEqual(self.processes.runners, {})

    def test_startup_offer_follows_auto_detection(self) -> None:
        """Auto mode offers the setup window only when it loads the null generator and launches nothing."""
        entry = launchable_entry('managed', 8189)
        remote = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        generators = self.manager.generators
        cases = (('nothing answers', [remote], (), True),
                 ('a saved server answers', [remote], (remote.url,), False),
                 ('a saved install launches', [entry], (), False))
        for name, backends, answering, offered in cases:
            with self.subTest(name), self._connect_offline(generators.sd_comfyui), \
                    patch.object(self.manager, '_open_setup_window') as open_window:
                self._start_in_mode(GENERATION_MODE_AUTO, backends, answering)
                self.manager.offer_setup_at_startup()
                self.manager.offer_setup_at_startup()
                self.assertEqual(open_window.call_count, 1 if offered else 0)
                self.processes.run_tasks()
                self.manager.load_image_generator(generators.null)

    def test_start_with_app_off(self) -> None:
        """An install with "Start with IntraPaint" off isn't launched at startup, but "Use" in the window launches
        it."""
        entry = launchable_entry('managed', 8189, start_with_app=False)
        self._start_in_mode(GENERATION_MODE_AUTO, [entry])
        self.assertIs(self.manager.generator, self.manager.generators.null)
        self.assertFalse(self.manager.launcher.is_starting(entry.id))
        window = self._open_setup_window()
        with patch(f'{MANAGER_MODULE}.probe_backend', return_value=BackendStatus(BackendState.UNREACHABLE)):
            window.use_backend_requested.emit(BackendTarget.for_entry(entry))
        self.assertTrue(self.manager.launcher.is_starting(entry.id))
        self.assertTrue(window.is_starting(entry.id))
        window.select_row(entry.id)
        window.backend_page().strip_button().click()
        self.processes.run_tasks()
        self.assertFalse(self.manager.launcher.is_running(entry.id))
        self.assertFalse(window.is_starting(entry.id))

    def test_comfyui_mode_launches_without_dialog(self) -> None:
        """`--mode comfyui` with an unreachable saved install launches it, with no error dialog."""
        entry = launchable_entry('managed', 8189)
        self.cache.set(Cache.ACTIVE_BACKEND, entry.id)
        with patch(f'{MANAGER_MODULE}.show_error_dialog') as error_dialog:
            self._start_in_mode(GENERATION_MODE_COMFYUI, [entry])
        error_dialog.assert_not_called()
        self.assertIs(self.manager.generator, self.manager.generators.null)
        self.assertTrue(self.manager.launcher.is_starting(entry.id))

    def test_failed_launch_shows_in_window(self) -> None:
        """A launch that fails shows its message and output tail in the window opened later, with no dialog."""
        entry = launchable_entry('managed', 8189)
        with patch(f'{MANAGER_MODULE}.show_error_dialog') as error_dialog:
            self._start_in_mode(GENERATION_MODE_AUTO, [entry])
            runner = self.processes.runners['managed']
            runner.output.append('Port 8189 is already in use')
            runner.wait_error = lambda: BackendLaunchError('exited with code 1', 1, [])
            self.processes.run_tasks()
        error_dialog.assert_not_called()
        self.assertIs(self.manager.generator, self.manager.generators.null)
        window = self._open_setup_window()
        window.select_row(entry.id)
        self.assertEqual(window.backend_page().status_text(),
                         ('Not reachable', 'exited with code 1\nPort 8189 is already in use'))

    def test_switching_stops_only_owned_process(self) -> None:
        """Using another backend, or disconnecting, stops the install IntraPaint started, and never touches one it
        didn't start."""
        owned = launchable_entry('owned', 8189)
        foreign = launchable_entry('foreign', 8190)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [owned, foreign])
            self.processes.run_tasks()
            self.assertIs(self.manager.generator, generators.sd_comfyui)
            window = self._open_setup_window()
            with patch(f'{MANAGER_MODULE}.probe_backend', return_value=BackendStatus(BackendState.REACHABLE)):
                window.use_backend_requested.emit(BackendTarget.for_entry(foreign))
            self.processes.run_tasks()
            self.assertEqual(generators.sd_comfyui.server_url, foreign.url)
            self.assertEqual(self.processes.runners['owned'].stopped, 1)
            window.disconnect_requested.emit()
            self.processes.run_tasks()
        self.assertIs(self.manager.generator, generators.null)
        runners = self.processes.runners
        self.assertEqual((runners['owned'].started, runners['owned'].stopped), (1, 1))
        self.assertEqual((runners['foreign'].started, runners['foreign'].stopped), (0, 0))

    def test_shutdown_stops_owned_process(self) -> None:
        """Quitting stops the install IntraPaint started."""
        entry = launchable_entry('managed', 8189)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [entry])
            self.processes.run_tasks()
            self.manager.shutdown()
            self.manager.load_image_generator(generators.null)
        self.assertEqual(self.processes.runners['managed'].stopped, 1)

    def test_start_runs_without_connecting(self) -> None:
        """The window's Start runs an install without switching to it, and its Stop stops it."""
        entry = launchable_entry('managed', 8189, start_with_app=False)
        self._start_in_mode(GENERATION_MODE_AUTO, [entry])
        window = self._open_setup_window()
        window.select_row(entry.id)
        window.start_requested.emit(entry.id)
        self.processes.run_tasks()
        self.assertTrue(self.manager.launcher.is_running(entry.id))
        self.assertIs(self.manager.generator, self.manager.generators.null)
        self.assertEqual([button.text() for button in window.backend_page().strip_buttons()],
                         ['Restart', 'Stop', 'Use this image generator'])
        window.stop_requested.emit(entry.id)
        self.processes.run_tasks()
        self.assertFalse(self.manager.launcher.is_running(entry.id))
        self.assertIs(self.manager.generator, self.manager.generators.null)

    def test_restart_in_use_reconnects_with_new_settings(self) -> None:
        """Changing a running install's launch settings asks for a restart, and restarting the backend in use
        connects to it again once it serves."""
        entry = launchable_entry('managed', 8189)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [entry])
            self.processes.run_tasks()
            window = self._open_setup_window()
            window.select_row(entry.id)
            window.backend_page().launch_settings().extra_args_field.setText('--lowvram')
            window.backend_page().launch_settings().extra_args_field.editingFinished.emit()
            self.assertEqual(window.backend_page().status_text()[1], 'Restart to apply the new launch settings.')
            self.loaded.clear()
            window.restart_requested.emit(entry.id)
            self.processes.run_tasks()
            self.assertEqual(self.processes.runners['managed'].launch_command, ['python', 'main.py', '--lowvram'])
            self.assertEqual(self.loaded, [generators.sd_comfyui])
            self.assertEqual(window.backend_page().status_text()[1], '')
            self.manager.load_image_generator(generators.null)

    def test_stop_in_use_disconnects(self) -> None:
        """Stopping the install in use switches to the null generator and stops its process once."""
        entry = launchable_entry('managed', 8189)
        generators = self.manager.generators
        with self._connect_offline(generators.sd_comfyui):
            self._start_in_mode(GENERATION_MODE_AUTO, [entry])
            self.processes.run_tasks()
            window = self._open_setup_window()
            window.stop_requested.emit(entry.id)
            self.processes.run_tasks()
        self.assertIs(self.manager.generator, generators.null)
        self.assertEqual(self.processes.runners['managed'].stopped, 1)

    # Installing backends:

    def _confirm_install_in_window(self) -> tuple[GeneratorSetupWindow, str]:
        """Opens the setup window, confirms a new install in a temporary folder with the recommended starter model on
        its plan page, and returns the window and the entry id."""
        self.install_root = Path(self._temp_install_path()).parent
        self.app_config.set(AppConfig.BACKEND_INSTALL_DIR, str(self.install_root))
        self.manager.load_image_generator(self.manager.generators.null)
        window = self._open_setup_window()
        with patch('intrapaint.ui.window.generator_setup.add_backend_page.detect_machine_profile',
                   return_value=NVIDIA_PROFILE):
            window.add_page().detect_machine()
            self.processes.run_tasks()
        window.show_plan_page()
        plan_page = window.plan_page()
        assert plan_page is not None
        plan_page.install_button.click()
        return window, window.selected_key

    def test_startup_skips_pending_install(self) -> None:
        """An entry whose install hasn't finished is never launched at startup."""
        entry = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8188')
        entry.install = new_install_dict(PendingInstall(FAKE_ENGINE_ID, Path('/installs/comfyui'), Accelerator.CPU),
                                         8188)
        self._start_in_mode(GENERATION_MODE_AUTO, [entry])
        self.assertIs(self.manager.generator, self.manager.generators.null)
        self.assertEqual(self.processes.queued_tasks, [])

    def test_window_install_runs_then_starts(self) -> None:
        """An install the window confirms runs with the engine that planned it. The finished install starts without
        loading its generator, and the chosen starter model downloads into it."""
        window, entry_id = self._confirm_install_in_window()
        self.assertTrue(self.manager.installer.is_installing(entry_id))
        self.assertEqual(window.backend_page().status_text()[0], 'Installing')
        self.processes.run_tasks()
        self.assertEqual([plan.target_dir for plan in self.install_engine.runs], [self.install_root / 'comfyui'])
        self.assertTrue(self.manager.launcher.is_running(entry_id))
        install_path = str(self.install_root / 'comfyui' / 'ComfyUI')
        self.assertEqual(self.processes.runners[install_path].started, 1)
        self.assertEqual([call['target'] for call in self.download.calls],
                         [Path(install_path) / 'models' / 'checkpoints' / MODEL.file.file_name])
        self.assertTrue(is_downloaded(install_path, MODEL))
        self.assertIs(self.manager.generator, self.manager.generators.null)

    def test_quitting_cancels_install(self) -> None:
        """Quitting cancels a running install, which keeps its pending install for the next session."""
        window, entry_id = self._confirm_install_in_window()
        with patch.object(backend_installer, 'SHUTDOWN_WAIT_SECONDS', 0), \
                self.assertLogs(backend_installer.logger, 'WARNING'):
            self.manager.shutdown()
        self.processes.run_tasks()
        self.assertFalse(self.manager.installer.is_installing(entry_id))
        self.assertEqual(window.backend_page().status_text()[0], 'Install stopped')
        self.assertIsNotNone(pending_install(load_backends(self.cache)[0].install))

    # Downloading starter models:

    def _temp_install_path(self) -> str:
        temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(temp_dir.cleanup)
        return str(Path(temp_dir.name) / 'ComfyUI')

    def test_window_download_reaches_the_install(self) -> None:
        """A starter model the window asks for downloads into the entry's install, and the window shows its progress
        and end."""
        install_path = self._temp_install_path()
        entry = launchable_entry(install_path, 8189)
        self.cache.set(Cache.BACKENDS, [entry.to_json()])
        self.manager.load_image_generator(self.manager.generators.null)
        window = self._open_setup_window()
        finished: list = []
        window.download_model_requested.emit(entry.id, MODEL)
        self.manager.downloader.download_finished.connect(lambda _key, outcome: finished.append(outcome.result))
        self.assertTrue(self.manager.downloader.is_downloading(entry.id))
        self.assertEqual(window.backend_page().models_section().summary(), f'Downloading {MODEL.name}, 0%')
        self.processes.run_tasks()
        self.assertEqual(finished, [DownloadResult.SUCCEEDED])
        self.assertEqual(self.download.calls[0]['url'], MODEL.file.url)
        self.assertTrue(is_downloaded(install_path, MODEL))
        self.assertNotIn('Downloading', window.backend_page().models_section().summary())

    def test_finished_download_refreshes_the_connected_backend(self) -> None:
        """A download that succeeds into the connected backend refreshes its model lists. A failed download, or one
        into another backend, doesn't."""
        generators = self.manager.generators
        connected = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        other = SavedBackend.create(KIND_COMFYUI, 'http://other:8188')
        finished = self.manager.downloader.download_finished
        with self._connect_offline(generators.sd_comfyui), \
                patch.object(generators.sd_comfyui, 'refresh_model_lists') as refresh:
            self.manager.load_backend(connected)
            finished.emit(other.id, DownloadOutcome(MODEL, DownloadResult.SUCCEEDED))
            finished.emit(connected.id, DownloadOutcome(MODEL, DownloadResult.FAILED, 'network error'))
            refresh.assert_not_called()
            finished.emit(connected.id, DownloadOutcome(MODEL, DownloadResult.SUCCEEDED))
            refresh.assert_called_once_with()
            self.manager.load_image_generator(generators.test)

    def test_reopened_window_shows_a_running_download(self) -> None:
        """A download that began before the window was rebuilt shows its progress once the window reopens, and
        quitting cancels it."""
        install_path = self._temp_install_path()
        entry = launchable_entry(install_path, 8189)
        self.cache.set(Cache.BACKENDS, [entry.to_json()])
        self.manager.load_image_generator(self.manager.generators.null)
        self.manager.downloader.download(entry.id, MODEL, install_path)
        window = self._open_setup_window()
        self.assertEqual(window.backend_page().models_section().summary(), f'Downloading {MODEL.name}, 0%')
        with patch.object(model_downloader, 'SHUTDOWN_WAIT_SECONDS', 0), \
                patch.object(backend_installer, 'SHUTDOWN_WAIT_SECONDS', 0), \
                self.assertLogs(model_downloader.logger, 'WARNING'):
            self.manager.shutdown()
        self.processes.run_tasks()
        self.assertFalse(self.manager.downloader.is_downloading(entry.id))
        self.assertFalse(is_downloaded(install_path, MODEL))
