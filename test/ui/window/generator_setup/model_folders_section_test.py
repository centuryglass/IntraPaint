"""Tests the backend window's Models section: suggested and chosen model folders, and the checkpoint check."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication
from sd_backend_client import BackendKind, DetectedInstall, DetectionResult, InstallOwner

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend, load_backends
from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY
from intrapaint.controller.image_generation.backend_install.model_folders import INSTALL_MODEL_FOLDERS_KEY
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry
from test.ui.window.generator_setup.add_backend_page_test import run_in_place

app = QApplication.instance() or QApplication(sys.argv)

WINDOW_MODULE = 'intrapaint.ui.window.generator_setup.generator_setup_window'
SECTION_MODULE = 'intrapaint.ui.window.generator_setup.model_folders_section'
SCAN_MODULE = 'intrapaint.ui.window.generator_setup.models_section'


class ModelFoldersSectionTest(IntraPaintTestCase):
    """Drives the Models section of a GeneratorSetupWindow, with detection and the folder dialog replaced."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(64, 64)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        self.null_generator = NullGenerator(MagicMock(), image_stack, self.app_state, self.cache, self.app_config,
                                            self.key_config)
        self.temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.root = Path(self.temp_dir.name).resolve()
        self.comfyui_path = self.root / 'ComfyUI'
        (self.comfyui_path / 'models' / 'checkpoints').mkdir(parents=True)
        self.forge_path = self.root / 'forge'
        (self.forge_path / 'models' / 'Stable-diffusion').mkdir(parents=True)
        self.entry = launchable_entry(str(self.comfyui_path), 8189)
        # Detection finds this install and Forge, so only Forge's folder is suggested:
        self.detection = DetectionResult([
            DetectedInstall(BackendKind.COMFYUI, InstallOwner.NONE, self.comfyui_path, self.comfyui_path / 'main.py'),
            DetectedInstall(BackendKind.WEBUI, InstallOwner.NONE, self.forge_path, self.forge_path / 'webui.py')])
        self.scans = 0

    def tearDown(self) -> None:
        self.temp_dir.cleanup()
        super().tearDown()

    def _window(self, *backends: SavedBackend) -> GeneratorSetupWindow:
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        window = GeneratorSetupWindow(self.cache, [], [], [], run_in_place)
        window.mark_active_generator(self.null_generator)
        return window

    def _detect(self) -> DetectionResult:
        self.scans += 1
        return self.detection

    def _expand(self, window: GeneratorSetupWindow) -> None:
        with patch(f'{SCAN_MODULE}.detect_local', self._detect):
            window.backend_page().models_section().set_expanded(True)

    def _saved_folders(self) -> list:
        entry = next(entry for entry in load_backends(self.cache) if entry.id == self.entry.id)
        assert entry.install is not None
        return entry.install.get(INSTALL_MODEL_FOLDERS_KEY, [])

    def test_suggestion_added_and_removed(self) -> None:
        """Opening the section scans once and suggests Forge's folder. Adding it saves it and reports a launch
        setting change, and removing it saves the empty list."""
        window = self._window(self.entry)
        changed: list[str] = []
        window.launch_settings_changed.connect(changed.append)
        folders = window.backend_page().model_folders()
        self.assertFalse(window.backend_page().models_section().is_expanded())
        self.assertEqual(self.scans, 0)
        self._expand(window)
        self.assertEqual(self.scans, 1)
        own = str(self.comfyui_path / 'models')
        forge = str(self.forge_path / 'models')
        self.assertEqual(folders.row_texts(), [f'{own} · this install',
                                               f'Forge/A1111 models folder found: {forge}'])
        add_button = folders.row_buttons()[1]
        assert add_button is not None
        add_button.click()
        self.assertEqual(self._saved_folders(), [{'path': forge, 'layout': 'webui'}])
        self.assertEqual(changed, [self.entry.id])
        self.assertEqual(folders.row_texts(), [f'{own} · this install', f'{forge} · Forge/A1111, read in place'])
        self.assertEqual(window.backend_page().models_section().summary(), '2 folders')
        remove_button = folders.row_buttons()[1]
        assert remove_button is not None
        remove_button.click()
        self.assertEqual(self._saved_folders(), [])
        self.assertEqual(self.scans, 1)

    def test_choose_folder(self) -> None:
        """"Add folder..." stores a chosen install's models folder, and explains a folder with no known layout or
        one ComfyUI already reads."""
        window = self._window(self.entry)
        folders = window.backend_page().model_folders()
        for chosen, message in ((self.root, 'No models folder was found'),
                                (self.comfyui_path, 'ComfyUI already reads')):
            with self.subTest(chosen=chosen), patch(f'{SECTION_MODULE}.choose_directory', lambda _parent, folder=str(chosen): folder):
                folders.add_folder_button.click()
                self.assertTrue(folders.message_label.isVisibleTo(folders))
                self.assertIn(message, folders.message_label.text())
        self.assertEqual(self._saved_folders(), [])
        with patch(f'{SECTION_MODULE}.choose_directory', lambda _parent: str(self.forge_path)):
            folders.add_folder_button.click()
        self.assertEqual(self._saved_folders(), [{'path': str(self.forge_path / 'models'), 'layout': 'webui'}])
        self.assertFalse(folders.message_label.isVisibleTo(folders))
        with patch(f'{SECTION_MODULE}.choose_directory', lambda _parent: ''):
            folders.add_folder_button.click()
        self.assertEqual(len(self._saved_folders()), 1)

    def test_no_checkpoints_opens_models(self) -> None:
        """A launchable install whose server lists no checkpoints gets a check whose button opens the Models
        section, and the check knows the install has model folders and the venv beside it."""
        venv = self.comfyui_path.parent / 'venv'
        self.entry.install = {**(self.entry.install or {}),
                              INSTALL_LAUNCH_COMMAND_KEY: [str(venv / 'bin' / 'python'), 'main.py'],
                              INSTALL_MODEL_FOLDERS_KEY: [{'path': str(self.forge_path / 'models'),
                                                           'layout': 'webui'}]}
        window = self._window(self.entry)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True, checkpoint_count=0)) as check:
            window.check_selected()
        check.assert_called_once_with(self.entry.url, str(self.comfyui_path), True, [str(venv)])
        checks = window.backend_page().shown_checks()
        self.assertEqual(checks[0].title, 'No checkpoints found')
        self.assertEqual(window.backend_page().models_section().summary(), '0 checkpoints in 2 folders')
        with patch(f'{SCAN_MODULE}.detect_local', self._detect):
            window.backend_page().check_action_buttons()[0].click()
        self.assertTrue(window.backend_page().models_section().is_expanded())
        self.assertEqual(self.scans, 1)

    def test_other_backend_shows_count(self) -> None:
        """A backend IntraPaint can't launch shows only its checkpoint count, and opening the section scans
        nothing."""
        remote = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        window = self._window(remote)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True, checkpoint_count=5)):
            window.check_selected()
        self.assertEqual(window.backend_page().models_section().summary(), '5 checkpoints')
        self.assertEqual(window.backend_page().model_folders().row_texts(),
                         ['Add models where this image generator runs, then restart it.'])
        folders = window.backend_page().model_folders()
        self.assertFalse(folders.add_folder_button.isVisibleTo(folders))
        self._expand(window)
        self.assertEqual(self.scans, 0)

    def test_scan_repeats_after_hide(self) -> None:
        """Each time the window shows, opening the section scans again."""
        window = self._window(self.entry)
        self._expand(window)
        window.backend_page().models_section().set_expanded(False)
        self._expand(window)
        self.assertEqual(self.scans, 1)
        window.hideEvent(None)
        window.backend_page().models_section().set_expanded(False)
        self._expand(window)
        self.assertEqual(self.scans, 2)
