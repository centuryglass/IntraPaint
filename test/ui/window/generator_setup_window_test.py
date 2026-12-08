"""Tests `GeneratorSetupWindow`'s list, backend page and add page, with network checks and detection run in place."""
import sys
from typing import Any, Callable
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize, QUrl
from PySide6.QtWidgets import QApplication
from sd_backend_client import Finding, FindingCode, InstallOwner

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_WEBUI, SavedBackend, find_by_url, \
    load_backends
from intrapaint.controller.image_generation.backend_detection import CheckResult, FoundBackend
from intrapaint.controller.image_generation.backend_install.backend_launcher import BackendLauncher
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus, DetectedBackend
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.generator_setup_window import GeneratorSetupWindow
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry
from test.controller.image_generation.detection_fixtures import comfyui_install, forge_install, found, server

app = QApplication.instance() or QApplication(sys.argv)

WINDOW_MODULE = 'intrapaint.ui.window.generator_setup_window'


def _run_in_place(work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
    on_done(work())


def _sd_generator(target: BackendTarget) -> MagicMock:
    """Returns a stand-in Stable Diffusion generator connected to `target`."""
    generator = MagicMock(spec=SDGenerator)
    generator.backend_target = target
    return generator


class GeneratorSetupWindowTest(IntraPaintTestCase):
    """Drives a GeneratorSetupWindow built without GeneratorManager."""

    def setUp(self) -> None:
        super().setUp()
        size = QSize(64, 64)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        main_window = MagicMock()
        self.null_generator = NullGenerator(main_window, image_stack, self.app_state, self.cache, self.app_config,
                                            self.key_config)
        self.test_generator = TestGenerator(main_window, image_stack, self.app_state, self.cache, self.app_config,
                                            self.key_config)
        self.comfyui = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        self.webui = SavedBackend.create(KIND_WEBUI, 'http://other:7861')
        self.statuses: dict[str, BackendStatus] = {}

    def _window(self, backends: tuple[SavedBackend, ...] = (), dev: bool = False) -> GeneratorSetupWindow:
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        window = GeneratorSetupWindow(self.cache, [], [], [self.test_generator] if dev else [], _run_in_place)
        window.mark_active_generator(self.null_generator)
        return window

    def _poll(self, window: GeneratorSetupWindow) -> None:
        """Runs a status round in which each URL in `self.statuses` answers with its status, and others don't."""
        def _probe(_kind: str, url: str) -> BackendStatus:
            return self.statuses.get(url, BackendStatus(BackendState.UNREACHABLE, f'Nothing answered at {url}.'))
        with patch(f'{WINDOW_MODULE}.probe_backend', _probe):
            window.poll_status()

    def _connect(self, window: GeneratorSetupWindow, url: str, detected: DetectedBackend) -> None:
        window.show_add_page()
        window._url_field.setText(url)  # pylint: disable=protected-access
        with patch(f'{WINDOW_MODULE}.detect_backend', return_value=detected):
            window.connect_to_url()

    def test_empty_state_opens_add_page(self) -> None:
        """With no saved backends, the window opens on the add page, and the list says editing works without one."""
        window = self._window()
        self.assertTrue(window.is_add_page_shown())
        self.assertIn('Manual editing works without one', window._list_message.text())  # pylint: disable=W0212

    def test_saved_backends_open_first_page(self) -> None:
        """With saved backends, the window lists them in order and shows the first one's page."""
        window = self._window((self.comfyui, self.webui))
        self.assertEqual(window.row_keys(), [self.comfyui.id, self.webui.id])
        self.assertEqual(window.selected_key, self.comfyui.id)
        self.assertEqual(window.status_text()[0], 'Checking')

    def test_connect_saves_detected_kind(self) -> None:
        """Connecting to a URL saves an entry of the detected kind, once, and shows its page without using it."""
        window = self._window()
        requests: list[Any] = []
        window.use_backend_requested.connect(requests.append)
        for url, kind in (('http://box:8188', KIND_COMFYUI), ('http://other:7861', KIND_WEBUI),
                          ('http://box:8188/', KIND_COMFYUI)):
            with self.subTest(url=url):
                self._connect(window, url, DetectedBackend(kind))
                saved = find_by_url(load_backends(self.cache), kind, url)
                assert saved is not None
                self.assertEqual(window.selected_key, saved.id)
                self.assertEqual(saved.kind, kind)
        self.assertEqual([(backend.kind, backend.url) for backend in load_backends(self.cache)],
                         [(KIND_COMFYUI, 'http://box:8188'), (KIND_WEBUI, 'http://other:7861')])
        self.assertEqual(requests, [])

    def test_connect_to_local_default_saves_nothing(self) -> None:
        """A local server at its kind's default port isn't saved, and its unsaved row shows."""
        window = self._window()
        self._connect(window, 'http://localhost:8188', DetectedBackend(KIND_COMFYUI))
        self.assertEqual(load_backends(self.cache), [])
        self.assertEqual(window.selected_key, 'local:comfyui')
        self.assertEqual(window.status_text()[0], 'Reachable')

    def test_failed_connect_shows_reason(self) -> None:
        """An address where nothing answers saves nothing, and shows the reason on the add page."""
        window = self._window()
        self._connect(window, 'http://down:8188', DetectedBackend('', 'Nothing answered at http://down:8188.'))
        self.assertEqual(load_backends(self.cache), [])
        self.assertTrue(window.is_add_page_shown())
        self.assertEqual(window._connect_message.text(),  # pylint: disable=protected-access
                         'Nothing answered at http://down:8188.')

    def test_strip_states(self) -> None:
        """The strip shows each status a check reports, and Connected for the backend in use."""
        window = self._window((self.comfyui,))
        cases = ((BackendStatus(BackendState.REACHABLE), ('Reachable', '')),
                 (BackendStatus(BackendState.LOGIN_REQUIRED), ('Login required',
                                                               '"Use this backend" asks for the login.')),
                 (BackendStatus(BackendState.UNREACHABLE, 'Nothing answered.'), ('Not reachable', 'Nothing answered.')))
        for status, expected in cases:
            with self.subTest(state=status.state):
                self.statuses = {self.comfyui.url: status}
                self._poll(window)
                self.assertEqual(window.status_text(), expected)
                self.assertEqual(window.strip_button().text(), 'Use this backend')
        self.statuses = {self.comfyui.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        self.assertEqual(window.status_text(), ('Connected and in use', ''))
        self.assertEqual(window.strip_button().text(), 'Disconnect')

    def test_local_default_rows_follow_status(self) -> None:
        """A local default server's row shows while it answers, and while it is in use."""
        window = self._window((self.comfyui,))
        self._poll(window)
        self.assertEqual(window.row_keys(), [self.comfyui.id])
        self.statuses = {'http://localhost:7860': BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        self.assertEqual(window.row_keys(), [self.comfyui.id, 'local:webui'])
        window.mark_active_generator(_sd_generator(BackendTarget.local_default(KIND_COMFYUI)))
        self.assertEqual(window.row_keys(), [self.comfyui.id, 'local:comfyui', 'local:webui'])

    def test_strip_button_requests(self) -> None:
        """The strip's button asks to use a backend not in use, and to disconnect the one in use."""
        window = self._window((self.comfyui,))
        used: list[Any] = []
        disconnects: list[bool] = []
        window.use_backend_requested.connect(used.append)
        window.disconnect_requested.connect(lambda: disconnects.append(True))
        window.strip_button().click()
        self.assertEqual(used, [BackendTarget.for_entry(self.comfyui)])
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        window.strip_button().click()
        self.assertEqual(disconnects, [True])
        self.assertEqual(len(used), 1)

    def test_connection_error_shows_in_strip_and_log(self) -> None:
        """A failed "Use this backend" shows its reason in the strip and the Log."""
        window = self._window((self.comfyui,))
        window.show_connection_error(self.comfyui.id, 'Failed to connect: refused')
        self.assertEqual(window.status_text(), ('Not reachable', 'Failed to connect: refused'))
        self.assertTrue(window._log_section.summary().endswith('Failed to connect: refused'))  # pylint: disable=W0212

    def test_launch_states(self) -> None:
        """A starting install shows in the row and strip, and survives polls. Its button stops it, and its output goes
        to the Log."""
        window = self._window((self.comfyui,))
        stops: list[str] = []
        window.stop_requested.connect(stops.append)
        window.show_launch_started(self.comfyui.id)
        self._poll(window)
        self.assertEqual(window.status_text(), ('Starting...', 'Starting ComfyUI at box:8188'))
        self.assertIn('starting', window._row_widgets[self.comfyui.id].subtitle.full_text)  # pylint: disable=W0212
        window.show_launch_output(self.comfyui.id, 'Starting server')
        self.assertTrue(window._log_section.summary().endswith('Starting server'))  # pylint: disable=W0212
        self.assertEqual(window.strip_button().text(), 'Stop')
        window.strip_button().click()
        self.assertEqual(stops, [self.comfyui.id])
        window.show_launch_ended(self.comfyui.id, stopped=True)
        self.assertFalse(window.is_starting(self.comfyui.id))
        self.assertEqual(window.strip_button().text(), 'Use this backend')

    def test_launch_failure_shows_message_and_tail(self) -> None:
        """A failed launch shows its message and output tail in the strip until the backend answers."""
        window = self._window((self.comfyui,))
        window.show_launch_started(self.comfyui.id)
        window.show_launch_failed(self.comfyui.id, 'exited with code 1', ['Port 8188 is already in use'])
        self.assertEqual(window.status_text(), ('Not reachable', 'exited with code 1\nPort 8188 is already in use'))
        self._poll(window)
        self.assertEqual(window.status_text()[1], 'exited with code 1\nPort 8188 is already in use')
        self.statuses[self.comfyui.url] = BackendStatus(BackendState.REACHABLE)
        self._poll(window)
        self.assertEqual(window.status_text(), ('Reachable', ''))

    def test_rename_edit_address_and_remove(self) -> None:
        """Renaming, editing the address and removing a backend update the saved list."""
        window = self._window((self.comfyui, self.webui))
        # pylint: disable=protected-access
        window._name_field.setText('Studio PC')
        window._name_field.editingFinished.emit()
        window._address_field.setText('http://studio:8189')
        window._address_field.editingFinished.emit()
        saved = load_backends(self.cache)[0]
        self.assertEqual((saved.name, saved.url), ('Studio PC', 'http://studio:8189'))
        window._remove_button.click()
        self.assertEqual(load_backends(self.cache), [self.webui])
        self.assertEqual(window.selected_key, self.webui.id)
        window._remove_button.click()
        self.assertTrue(window.is_add_page_shown())

    def test_editing_address_in_use_reconnects(self) -> None:
        """Changing the address of the backend in use asks to use it again at the new address."""
        window = self._window((self.comfyui,))
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        used: list[BackendTarget] = []
        window.use_backend_requested.connect(used.append)
        window._address_field.setText('http://studio:8189')  # pylint: disable=protected-access
        window._address_field.editingFinished.emit()  # pylint: disable=protected-access
        self.assertEqual([target.url for target in used], ['http://studio:8189'])

    def test_removing_backend_in_use_disconnects(self) -> None:
        """Removing the backend in use disconnects it first."""
        window = self._window((self.comfyui,))
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        disconnects: list[bool] = []
        window.disconnect_requested.connect(lambda: disconnects.append(True))
        window._remove_button.click()  # pylint: disable=protected-access
        self.assertEqual(disconnects, [True])
        self.assertEqual(load_backends(self.cache), [])

    def test_other_generators(self) -> None:
        """Dev generators are listed under Other, with a page that uses them."""
        window = self._window((self.comfyui,), dev=True)
        key = window.row_key_for_generator(self.test_generator)
        self.assertEqual(window.row_keys(), [self.comfyui.id, key])
        used: list[Any] = []
        window.use_generator_requested.connect(used.append)
        window.select_row(key)
        self.assertEqual(window.status_text()[0], 'Not in use')
        window.strip_button().click()
        self.assertEqual(used, [self.test_generator])
        self.assertEqual(self._window().row_key_for_generator(self.test_generator), '')

    def test_polls_only_while_visible(self) -> None:
        """Showing the window starts a status round, the polling timer and the selected backend's check, and hiding it
        stops the timer."""
        window = self._window((self.comfyui,))
        rounds: list[bool] = []
        window._task_runner = lambda _work, _done: rounds.append(True)  # pylint: disable=protected-access
        window.show()
        self.assertEqual(rounds, [True, True])
        self.assertTrue(window._poll_timer.isActive())  # pylint: disable=protected-access
        window.poll_status()
        window.check_selected()
        self.assertEqual(rounds, [True, True], 'A round or check started while one was running')
        window.hide()
        self.assertFalse(window._poll_timer.isActive())  # pylint: disable=protected-access
        rounds.clear()
        window.show_add_page()
        window.show()
        self.assertEqual(rounds, [True], 'Showing the add page started no scan, beside the unfinished status round')

    def _scan(self, window: GeneratorSetupWindow, quick: list[FoundBackend], full: list[FoundBackend]) -> None:
        """Runs a scan in which the default URLs return `quick` and the full scan `full`."""
        window.show_add_page()
        with patch(f'{WINDOW_MODULE}.probe_local_servers', return_value=quick), \
                patch(f'{WINDOW_MODULE}.find_local_backends', return_value=full):
            window.scan_for_backends()

    def _check(self, window: GeneratorSetupWindow, result: CheckResult) -> None:
        """Checks the selected backend, finding `result`."""
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=result):
            window.check_selected()

    def test_scan_shows_quick_results_then_all(self) -> None:
        """A scan lists the default URLs' servers under "Scanning...", then every result, running ones first."""
        window = self._window()
        card = window.found_card()
        running = found(servers=(server('http://localhost:8188'),))
        shown_while_scanning = []

        def _find_local_backends() -> list[FoundBackend]:
            shown_while_scanning.append((card.results, card.message()))
            return found(forge_install(), comfyui_install(), servers=(server('http://localhost:8188'),))
        with patch(f'{WINDOW_MODULE}.probe_local_servers', return_value=running), \
                patch(f'{WINDOW_MODULE}.find_local_backends', new=_find_local_backends):
            window.scan_for_backends()
        self.assertEqual(shown_while_scanning, [(running, 'Scanning...')])
        self.assertEqual([button.text() for button in card.result_buttons()], ['Use', 'Add to list', 'Add to list'])
        self.assertEqual([result.kind for result in card.results], [KIND_COMFYUI, KIND_WEBUI, KIND_COMFYUI])
        self.assertEqual(card.message(), '')
        self._scan(window, [], [])
        self.assertEqual(card.message(), 'No ComfyUI, Forge or A1111 install found.')

    def test_choosing_results_saves_entries(self) -> None:
        """Choosing a running server uses it, and choosing an install saves it and shows its page."""
        window = self._window()
        used: list[BackendTarget] = []
        window.use_backend_requested.connect(used.append)
        results = found(forge_install(), comfyui_install(), servers=(server('http://localhost:8188'),))
        self._scan(window, [], results)
        buttons = window.found_card().result_buttons()
        buttons[0].click()
        self.assertEqual((window.selected_key, load_backends(self.cache)), ('local:comfyui', []))
        self.assertEqual(used, [BackendTarget.local_default(KIND_COMFYUI)])
        names = []
        for button in buttons[1:]:
            window.show_add_page()
            button.click()
            names.append(self._rows_entry(window).name)
        self.assertEqual(names, ['Forge (stable-diffusion-webui-forge)', 'ComfyUI (ComfyUI)'])
        launcher = BackendLauncher()
        self.assertEqual([launcher.is_launchable(entry) for entry in load_backends(self.cache)], [False, True])
        self.assertEqual(len(used), 1)
        launcher.deleteLater()

    def _rows_entry(self, window: GeneratorSetupWindow) -> SavedBackend:
        return next(entry for entry in load_backends(self.cache) if entry.id == window.selected_key)

    def test_owned_install_is_connect_only(self) -> None:
        """Another app's install says to start it from that app, and is saved without a launch command."""
        window = self._window()
        self._scan(window, [], found(comfyui_install('/sm/Packages/ComfyUI', InstallOwner.STABILITY_MATRIX)))
        card = window.found_card()
        row = card._rows[0]  # pylint: disable=protected-access
        self.assertEqual(row.title.full_text, 'ComfyUI · Stability Matrix install')
        self.assertIn('start it from Stability Matrix', row.subtitle.full_text)
        card.result_buttons()[0].click()
        entry = self._rows_entry(window)
        self.assertEqual(entry.name, 'ComfyUI (Stability Matrix)')
        self.assertNotIn('launch_command', entry.install or {})

    def test_choose_folder(self) -> None:
        """"Choose folder..." lists what the folder holds first, or says it holds nothing.

        `choose_folder` is replaced by plain functions: a mock would keep the window it is passed in a cycle."""
        window = self._window()
        self._scan(window, [], found(comfyui_install()))
        card = window.found_card()
        with patch(f'{WINDOW_MODULE}.choose_folder', new=lambda _parent: '/drive/forge'), \
                patch(f'{WINDOW_MODULE}.find_in_folder', return_value=found(forge_install('/drive/forge'))):
            card._folder_button.click()  # pylint: disable=protected-access
        self.assertEqual([result.kind for result in card.results], [KIND_WEBUI, KIND_COMFYUI])
        with patch(f'{WINDOW_MODULE}.choose_folder', new=lambda _parent: '/empty'), \
                patch(f'{WINDOW_MODULE}.find_in_folder', return_value=[]):
            card._folder_button.click()  # pylint: disable=protected-access
        self.assertEqual(card.message(), 'No ComfyUI, Forge or A1111 install in /empty.')
        with patch(f'{WINDOW_MODULE}.choose_folder', new=lambda _parent: ''), \
                patch(f'{WINDOW_MODULE}.find_in_folder') as find:
            card._folder_button.click()  # pylint: disable=protected-access
        find.assert_not_called()

    def test_unreachable_remote_shows_listen_hint(self) -> None:
        """A remote backend where nothing answers asks whether it was started with --listen, with a Retry that
        checks again."""
        window = self._window((self.comfyui,))
        self._check(window, CheckResult(False))
        checks = window.shown_checks()
        self.assertEqual(checks[0].title, 'Nothing answers at box:8188')
        self.assertIn('--listen', checks[0].detail)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True)) as check, \
                patch(f'{WINDOW_MODULE}.probe_backend', return_value=BackendStatus(BackendState.REACHABLE)):
            window.check_action_buttons()[0].click()
        check.assert_called_once_with(self.comfyui.url, None)
        self.assertEqual(window.shown_checks(), [])

    def test_check_actions(self) -> None:
        """A check's buttons copy the launch line, and open the install folder or the guide."""
        forge = found(forge_install('/drive/forge', ['--listen']))[0]
        window = self._window()
        self._scan(window, [], [forge])
        window.found_card().result_buttons()[0].click()
        install = forge.install
        assert install is not None
        result = CheckResult(True, [*install.findings, Finding(FindingCode.CPU_ONLY_TORCH, {'torch_version': '2'})],
                             install)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=result) as check, \
                patch('intrapaint.ui.window.backend_checks.Path.is_dir', return_value=True):
            window.check_selected()
        check.assert_called_once_with('http://127.0.0.1:7860', '/drive/forge')
        self.assertEqual([check.title for check in window.shown_checks()],
                         ['The API is turned off', 'Generation will be very slow',
                          "The install's files are in place"])
        opened: list[QUrl] = []
        with patch(f'{WINDOW_MODULE}.open_url', opened.append):
            for button in window.check_action_buttons():
                button.click()
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        self.assertIn('--listen --api', clipboard.text())
        self.assertEqual([url.toString() for url in opened], [
            'https://github.com/centuryglass/IntraPaint/blob/master/doc/stable_diffusion_setup.md'])

    def test_checks_follow_selection(self) -> None:
        """Each backend's page shows its own checks, and a starting install shows none."""
        window = self._window((self.comfyui, self.webui))
        self._check(window, CheckResult(False))
        window.select_row(self.webui.id)
        self.assertEqual(window.shown_checks(), [])
        window.select_row(self.comfyui.id)
        self.assertEqual(len(window.shown_checks()), 1)
        window.show_launch_started(self.comfyui.id)
        self.assertEqual(window.shown_checks(), [])

    def _button_texts(self, window: GeneratorSetupWindow) -> list[str]:
        return [button.text() for button in window.strip_buttons()]

    def test_launch_section_only_for_launchable(self) -> None:
        """Only a ComfyUI entry with a launch command shows launch settings, filled from its install."""
        launchable = launchable_entry('/home/user/ComfyUI', 8189, start_with_app=False)
        assert launchable.install is not None
        launchable.install['extra_args'] = ['--output-directory', '/my images']
        folder_only = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8190')
        folder_only.install = {'path': '/sm/ComfyUI', 'owner': 'stability_matrix'}
        window = self._window((launchable, folder_only, self.webui))
        # pylint: disable=protected-access
        self.assertTrue(window.is_launch_section_shown())
        self.assertEqual(window._install_field.text(), '/home/user/ComfyUI')
        self.assertEqual(window._extra_args_field.text(), '--output-directory "/my images"')
        self.assertFalse(window._start_with_app_box.isChecked())
        self.assertTrue(window._stop_on_exit_box.isChecked())
        self.assertEqual(window._accelerator_value.text(), 'Checking...')
        for key in (folder_only.id, self.webui.id):
            with self.subTest(key=key):
                window.select_row(key)
                self.assertFalse(window.is_launch_section_shown())

    def test_launch_settings_save(self) -> None:
        """Each launch setting saves to the entry and reports the change, and "Open" opens the install folder."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        changes: list[str] = []
        window.launch_settings_changed.connect(changes.append)
        # pylint: disable=protected-access
        window._start_with_app_box.click()
        window._stop_on_exit_box.click()
        window._extra_args_field.setText('--lowvram  --output-directory "/my images"')
        window._extra_args_field.editingFinished.emit()
        window._extra_args_field.editingFinished.emit()
        install = load_backends(self.cache)[0].install
        assert install is not None
        self.assertEqual((install['start_with_intrapaint'], install['stop_on_exit'], install['extra_args']),
                         (False, False, ['--lowvram', '--output-directory', '/my images']))
        self.assertEqual(changes, [entry.id] * 3)
        self.assertEqual(window._extra_args_field.text(), '--lowvram --output-directory "/my images"')
        opened: list[QUrl] = []
        with patch(f'{WINDOW_MODULE}.open_url', opened.append):
            window._open_folder_button.click()
        self.assertEqual([url.toLocalFile() for url in opened], ['/home/user/ComfyUI'])

    def test_accelerator_from_check(self) -> None:
        """The accelerator row shows what the install check found about its PyTorch build."""
        window = self._window((launchable_entry('/home/user/ComfyUI', 8189),))
        cpu_only = Finding(FindingCode.CPU_ONLY_TORCH, {'torch_version': '2.5.1+cpu'})
        cases = ((None, 'Unknown'), ([], 'Set by its PyTorch install'),
                 ([cpu_only], 'CPU only (PyTorch 2.5.1+cpu)'),
                 ([Finding(FindingCode.TORCH_MISSING)], 'None: PyTorch is not installed'))
        for findings, expected in cases:
            with self.subTest(expected=expected):
                install = None if findings is None else comfyui_install(findings=findings)
                self._check(window, CheckResult(False, [], install))
                self.assertEqual(window._accelerator_value.text(), expected)  # pylint: disable=W0212

    def test_strip_launch_buttons(self) -> None:
        """Start shows while the install isn't running, starting or answering, and Restart and Stop while the
        process IntraPaint started runs. Each asks for its action."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry, self.webui))
        requests: list[tuple[str, str]] = []
        for name in ('start', 'restart', 'stop'):
            getattr(window, f'{name}_requested').connect(lambda key, action=name: requests.append((action, key)))
        self.assertEqual(self._button_texts(window), ['Start', 'Use this backend'])
        window.strip_buttons()[0].click()
        window.show_launch_started(entry.id)
        window.show_process_state(entry.id, True, False)
        self.assertEqual(self._button_texts(window), ['Stop'])
        window.show_launch_ended(entry.id)
        self.assertEqual(self._button_texts(window), ['Restart', 'Stop', 'Use this backend'])
        for button in window.strip_buttons()[:2]:
            button.click()
        window.show_process_state(entry.id, False, False)
        self.statuses = {entry.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        self.assertEqual(self._button_texts(window), ['Use this backend'])
        self.assertEqual(requests, [('start', entry.id), ('restart', entry.id), ('stop', entry.id)])
        window.select_row(self.webui.id)
        self.assertEqual(self._button_texts(window), ['Use this backend'])

    def test_restart_hint(self) -> None:
        """A running install with older launch settings says a restart applies them."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        self.statuses = {entry.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        window.show_process_state(entry.id, True, True)
        self.assertEqual(window.status_text(), ('Reachable', 'Restart to apply the new launch settings.'))
        window.show_process_state(entry.id, False, True)
        self.assertEqual(window.status_text(), ('Reachable', ''))

    def test_removing_running_install_stops_it(self) -> None:
        """Removing a backend whose install IntraPaint runs stops it."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        stops: list[str] = []
        window.stop_requested.connect(stops.append)
        window.show_process_state(entry.id, True, False)
        window._remove_button.click()  # pylint: disable=protected-access
        self.assertEqual(stops, [entry.id])
