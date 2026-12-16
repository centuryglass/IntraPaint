"""Tests `AddBackendPage`'s scans, folder choice and connection by address, with detection run in place."""
import sys
from typing import Any, Callable
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from sd_backend_client import InstallOwner

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI
from intrapaint.controller.image_generation.backend_detection import FoundBackend
from intrapaint.controller.image_generation.backend_status import DetectedBackend
from intrapaint.ui.window.generator_setup.add_backend_page import AddBackendPage
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.detection_fixtures import comfyui_install, forge_install, found, server

app = QApplication.instance() or QApplication(sys.argv)

PAGE_MODULE = 'intrapaint.ui.window.generator_setup.add_backend_page'


def run_in_place(work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
    """A `TaskRunner` that runs the work on the calling thread."""
    on_done(work())


class AddBackendPageTest(IntraPaintTestCase):
    """Drives an AddBackendPage outside the backend window."""

    def setUp(self) -> None:
        super().setUp()
        self.page = AddBackendPage(run_in_place)
        self.chosen: list[FoundBackend] = []
        self.detected: list[tuple[str, str]] = []
        self.page.found_chosen.connect(self.chosen.append)
        self.page.server_detected.connect(lambda kind, url: self.detected.append((kind, url)))

    def _scan(self, quick: list[FoundBackend], full: list[FoundBackend]) -> None:
        """Runs a scan in which the default URLs return `quick` and the full scan `full`."""
        with patch(f'{PAGE_MODULE}.probe_local_servers', return_value=quick), \
                patch(f'{PAGE_MODULE}.find_local_backends', return_value=full):
            self.page.scan_for_backends()

    def _connect(self, url: str, detected: DetectedBackend) -> None:
        self.page.url_field.setText(url)
        with patch(f'{PAGE_MODULE}.detect_backend', return_value=detected):
            self.page.connect_to_url()

    def test_scan_shows_quick_results_then_all(self) -> None:
        """A scan lists the default URLs' servers under "Scanning...", then every result, running ones first."""
        card = self.page.found_card()
        running = found(servers=(server('http://localhost:8188'),))
        shown_while_scanning = []

        def _find_local_backends() -> list[FoundBackend]:
            shown_while_scanning.append((card.results, card.message()))
            return found(forge_install(), comfyui_install(), servers=(server('http://localhost:8188'),))
        with patch(f'{PAGE_MODULE}.probe_local_servers', return_value=running), \
                patch(f'{PAGE_MODULE}.find_local_backends', new=_find_local_backends):
            self.page.scan_for_backends()
        self.assertEqual(shown_while_scanning, [(running, 'Scanning...')])
        self.assertEqual([button.text() for button in card.result_buttons()], ['Use', 'Add to list', 'Add to list'])
        self.assertEqual([result.kind for result in card.results], [KIND_COMFYUI, KIND_WEBUI, KIND_COMFYUI])
        self.assertEqual(card.message(), '')
        self._scan([], [])
        self.assertEqual(card.message(), 'No ComfyUI, Forge or A1111 install found.')

    def test_showing_scans(self) -> None:
        """Showing the page starts a scan, and showing it again while that scan runs starts none."""
        scans: list[bool] = []
        page = AddBackendPage(lambda _work, _done: scans.append(True))
        page.show()
        page.hide()
        page.show()
        self.assertEqual(scans, [True])

    def test_choosing_a_result_reports_it(self) -> None:
        """Each result's button reports that result."""
        results = found(forge_install(), comfyui_install(), servers=(server('http://localhost:8188'),))
        self._scan([], results)
        for button in self.page.found_card().result_buttons():
            button.click()
        self.assertEqual(self.chosen, results)

    def test_owned_install_says_where_to_start_it(self) -> None:
        """Another app's install is listed as that app's, and says to start it from there."""
        self._scan([], found(comfyui_install('/sm/Packages/ComfyUI', InstallOwner.STABILITY_MATRIX)))
        row = self.page.found_card()._rows[0]  # pylint: disable=protected-access
        self.assertEqual(row.title.full_text, 'ComfyUI · Stability Matrix install')
        self.assertIn('start it from Stability Matrix', row.subtitle.full_text)

    def test_choose_folder(self) -> None:
        """"Choose folder..." lists what the folder holds first, or says it holds nothing.

        `choose_folder` is replaced by plain functions: a mock would keep the page it is passed in a cycle."""
        self._scan([], found(comfyui_install()))
        card = self.page.found_card()
        with patch(f'{PAGE_MODULE}.choose_folder', new=lambda _parent: '/drive/forge'), \
                patch(f'{PAGE_MODULE}.find_in_folder', return_value=found(forge_install('/drive/forge'))):
            card._folder_button.click()  # pylint: disable=protected-access
        self.assertEqual([result.kind for result in card.results], [KIND_WEBUI, KIND_COMFYUI])
        with patch(f'{PAGE_MODULE}.choose_folder', new=lambda _parent: '/empty'), \
                patch(f'{PAGE_MODULE}.find_in_folder', return_value=[]):
            card._folder_button.click()  # pylint: disable=protected-access
        self.assertEqual(card.message(), 'No ComfyUI, Forge or A1111 install in /empty.')
        with patch(f'{PAGE_MODULE}.choose_folder', new=lambda _parent: ''), \
                patch(f'{PAGE_MODULE}.find_in_folder') as find:
            card._folder_button.click()  # pylint: disable=protected-access
        find.assert_not_called()

    def test_connect_reports_detected_kind(self) -> None:
        """A server that answers at the entered address is reported with its kind, and the field clears."""
        self._connect(' http://box:8188 ', DetectedBackend(KIND_COMFYUI))
        self.assertEqual(self.detected, [(KIND_COMFYUI, 'http://box:8188')])
        self.assertEqual(self.page.url_field.text(), '')
        self.assertEqual(self.page.connect_message(), 'The kind is detected from the address.')

    def test_failed_connect_shows_reason(self) -> None:
        """An address where nothing answers reports nothing, keeps the address, and shows the reason."""
        self._connect('http://down:8188', DetectedBackend('', 'Nothing answered at http://down:8188.'))
        self.assertEqual(self.detected, [])
        self.assertEqual(self.page.url_field.text(), 'http://down:8188')
        self.assertEqual(self.page.connect_message(), 'Nothing answered at http://down:8188.')
