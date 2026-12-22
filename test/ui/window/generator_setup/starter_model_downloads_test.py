"""Tests the starter model list in the backend window's Models section: what it offers, what it asks for, and how it
shows a download's progress and end."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.controller.image_generation.backend_install.install_manifest import load_install_manifest
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress, DownloadResult, starter_model_path
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from intrapaint.ui.window.generator_setup.starter_model_downloads import (StarterModelDownloads, failure_text,
                                                                          recommended_text)
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry
from test.ui.window.generator_setup.add_backend_page_test import run_in_place

app = QApplication.instance() or QApplication(sys.argv)

WINDOW_MODULE = 'intrapaint.ui.window.generator_setup.generator_setup_window'
SCAN_MODULE = 'intrapaint.ui.window.generator_setup.models_section'
MODELS = load_install_manifest().models
FIRST, SECOND = MODELS[0], MODELS[1]


def _downloads(window: GeneratorSetupWindow) -> StarterModelDownloads:
    return window.backend_page().models().downloads


def _log(window: GeneratorSetupWindow) -> str:
    return window.backend_page().log_view().toPlainText()


class StarterModelDownloadsTest(IntraPaintTestCase):
    """Drives the starter model list of a GeneratorSetupWindow showing a launchable install."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(64, 64)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        self.null_generator = NullGenerator(MagicMock(), image_stack, self.app_state, self.cache, self.app_config,
                                            self.key_config)
        self.temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.temp_dir.cleanup)
        self.install_path = str(Path(self.temp_dir.name).resolve() / 'ComfyUI')
        self.entry = launchable_entry(self.install_path, 8189)
        self.requests: list[tuple[str, object]] = []
        self.cancels: list[str] = []

    def _window(self, *backends: SavedBackend) -> GeneratorSetupWindow:
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        window = GeneratorSetupWindow(self.cache, [], [], [], run_in_place, starter_models=MODELS)
        window.mark_active_generator(self.null_generator)
        window.download_model_requested.connect(lambda key, model: self.requests.append((key, model)))
        window.cancel_download_requested.connect(self.cancels.append)
        return window

    def _visible(self, window: GeneratorSetupWindow, widget) -> bool:
        """Returns whether `widget` shows once the collapsed Models section opens."""
        downloads = _downloads(window)
        return not downloads.isHidden() and (widget is downloads or widget.isVisibleTo(downloads))

    def test_lists_models_for_a_launchable_install(self) -> None:
        """Each manifest model is listed with its recommended settings, and Download asks for it for the selected
        entry."""
        window = self._window(self.entry)
        downloads = _downloads(window)
        self.assertTrue(self._visible(window, downloads))
        for model in MODELS:
            row = downloads.model_row(model.id)
            self.assertEqual(row.name_label.text(), model.name)
            self.assertTrue(self._visible(window, row.download_button))
            self.assertFalse(self._visible(window, row.progress_bar))
        self.assertIn(f'{FIRST.recommended.width}x{FIRST.recommended.height}', recommended_text(FIRST))
        downloads.model_row(SECOND.id).download_button.click()
        self.assertEqual(self.requests, [(self.entry.id, SECOND)])

    def test_downloaded_model_is_marked(self) -> None:
        """A model whose file is in the install's checkpoints folder shows as downloaded, without a Download
        button."""
        target = starter_model_path(self.install_path, FIRST)
        target.parent.mkdir(parents=True)
        target.write_bytes(b'model')
        window = self._window(self.entry)
        row = _downloads(window).model_row(FIRST.id)
        self.assertFalse(self._visible(window, row.download_button))
        self.assertEqual(row.downloaded_badge.text(), 'Downloaded')

    def test_other_backend_lists_no_models(self) -> None:
        """A backend IntraPaint can't launch offers no downloads."""
        window = self._window(SavedBackend.create(KIND_COMFYUI, 'http://box:8188'))
        self.assertFalse(self._visible(window, _downloads(window)))

    def test_progress_shows_on_row_section_and_list(self) -> None:
        """A running download shows its progress bar and Cancel, disables the other Download buttons, and shows its
        percent in the row's list text and the section summary. Cancel asks to stop it."""
        window = self._window(self.entry)
        window.show_download_progress(self.entry.id, DownloadProgress(FIRST, FIRST.file.size // 2,
                                                                      FIRST.file.size))
        downloads = _downloads(window)
        row = downloads.model_row(FIRST.id)
        self.assertTrue(self._visible(window, row.progress_bar))
        self.assertEqual(row.progress_bar.value(), 50)
        self.assertFalse(downloads.model_row(SECOND.id).download_button.isEnabled())
        self.assertEqual(window.backend_page().models_section().summary(), f'Downloading {FIRST.name}, 50%')
        subtitle = window.backend_list().row_widget(self.entry.id).subtitle
        self.assertIn('downloading a model, 50%', subtitle.full_text)
        row.cancel_button.click()
        self.assertEqual(self.cancels, [self.entry.id])

    def test_success_checks_again(self) -> None:
        """A finished download checks the backend again, so its checkpoint count updates, and logs the download."""
        window = self._window(self.entry)
        window.show_download_progress(self.entry.id, DownloadProgress(FIRST, 0, FIRST.file.size))
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True, checkpoint_count=1)) as check:
            window.show_download_finished(self.entry.id, DownloadOutcome(FIRST, DownloadResult.SUCCEEDED))
        check.assert_called_once()
        self.assertEqual(window.backend_page().models_section().summary(), '1 checkpoint in 1 folder')
        log = _log(window)
        self.assertIn(f'Downloading {FIRST.name}', log)
        self.assertIn(f'Downloaded {FIRST.name}', log)

    def test_failure_is_shown_until_the_next_download(self) -> None:
        """A failed download shows why under the list and in the Log, until another download starts."""
        window = self._window(self.entry)
        outcome = DownloadOutcome(FIRST, DownloadResult.NO_SPACE, 'no space', required=3_000_000_000,
                                  available=1_000_000_000)
        window.show_download_progress(self.entry.id, DownloadProgress(FIRST, 0, FIRST.file.size))
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True)):
            window.show_download_finished(self.entry.id, outcome)
        downloads = _downloads(window)
        self.assertEqual(downloads.failure_label.text(), failure_text(outcome))
        self.assertIn('3.0 GB', failure_text(outcome))
        self.assertIn('no space', _log(window))
        window.show_download_progress(self.entry.id, DownloadProgress(FIRST, 0, FIRST.file.size))
        self.assertFalse(self._visible(window, downloads.failure_label))

    def test_removing_a_downloading_entry_cancels(self) -> None:
        """Removing an entry while its model downloads cancels the download."""
        window = self._window(self.entry)
        window.show_download_progress(self.entry.id, DownloadProgress(FIRST, 0, FIRST.file.size))
        with patch(f'{WINDOW_MODULE}.delete_model_paths_file'):
            window.backend_page().remove_button().click()
        self.assertEqual(self.cancels, [self.entry.id])

    def test_no_checkpoints_check_points_to_downloads(self) -> None:
        """A launchable install with no checkpoints gets a check that suggests a starter model, and its Models
        button opens the section."""
        window = self._window(self.entry)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True, checkpoint_count=0)):
            window.check_selected()
        check = window.backend_page().shown_checks()[0]
        self.assertIn('starter model', check.detail)
        button = window.backend_page().check_action_buttons()[0]
        self.assertEqual(button.text(), 'Models')
        with patch(f'{SCAN_MODULE}.detect_local', MagicMock()):
            button.click()
        self.assertTrue(window.backend_page().models_section().is_expanded())

    def test_no_checkpoints_check_waits_for_download(self) -> None:
        """The no-checkpoints check is left out while a model downloads, and returns after a download that added
        none."""
        window = self._window(self.entry)
        empty = CheckResult(True, checkpoint_count=0)
        for result in (DownloadResult.CANCELLED, DownloadResult.FAILED):
            with self.subTest(result=result), patch(f'{WINDOW_MODULE}.check_backend', return_value=empty):
                window.show_download_progress(self.entry.id, DownloadProgress(FIRST, 0, FIRST.file.size))
                window.check_selected()
                self.assertEqual(window.backend_page().shown_checks(), [])
                window.show_download_finished(self.entry.id, DownloadOutcome(FIRST, result))
                self.assertEqual([check.title for check in window.backend_page().shown_checks()],
                                 ['No checkpoints found', 'The server answers'])
