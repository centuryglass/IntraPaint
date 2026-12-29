"""Tests `GeneratorSetupWindow`'s list and backend page, and how it saves what its add page reports, with network checks
run in place."""
import sys
from typing import Any, Callable
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize, QUrl
from PySide6.QtWidgets import QApplication
from sd_backend_client import Finding, FindingCode, InstallOwner

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_WEBUI, SavedBackend, find_by_url, \
    load_backends
from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.controller.image_generation.backend_install.backend_launcher import BackendLauncher
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry
from test.controller.image_generation.detection_fixtures import comfyui_install, forge_install, found, server
from test.ui.window.generator_setup.add_backend_page_test import run_in_place

app = QApplication.instance() or QApplication(sys.argv)

WINDOW_MODULE = 'intrapaint.ui.window.generator_setup.generator_setup_window'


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

    def _window(self, backends: tuple[SavedBackend, ...] = (), dev: bool = False,
                runner: Callable[[Callable[[], Any], Callable[[Any], None]], None] = run_in_place) \
            -> GeneratorSetupWindow:
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        window = GeneratorSetupWindow(self.cache, [], [], [self.test_generator] if dev else [], runner)
        window.mark_active_generator(self.null_generator)
        return window

    def _poll(self, window: GeneratorSetupWindow) -> None:
        """Runs a status round in which each URL in `self.statuses` answers with its status, and others don't."""
        def _probe(_kind: str, url: str) -> BackendStatus:
            return self.statuses.get(url, BackendStatus(BackendState.UNREACHABLE, f'Nothing answered at {url}.'))
        with patch(f'{WINDOW_MODULE}.probe_backend', _probe):
            window.poll_status()

    def test_empty_state_opens_add_page(self) -> None:
        """With no saved backends, the window opens on the add page, and the list says editing works without one."""
        window = self._window()
        self.assertTrue(window.is_add_page_shown())
        self.assertIn('Manual editing works without one', window.backend_list().message_text())

    def test_saved_backends_open_first_page(self) -> None:
        """With saved backends, the window lists them in order and shows the first one's page."""
        window = self._window((self.comfyui, self.webui))
        self.assertEqual(window.row_keys(), [self.comfyui.id, self.webui.id])
        self.assertEqual(window.selected_key, self.comfyui.id)
        self.assertEqual(window.backend_page().status_text()[0], 'Checking')

    def test_detected_server_saved(self) -> None:
        """A server the add page detects is saved once, by kind and URL, and its page shows without using it."""
        window = self._window()
        requests: list[Any] = []
        window.use_backend_requested.connect(requests.append)
        for url, kind in (('http://box:8188', KIND_COMFYUI), ('http://other:7861', KIND_WEBUI),
                          ('http://box:8188/', KIND_COMFYUI)):
            with self.subTest(url=url):
                window.show_add_page()
                window.add_page().server_detected.emit(kind, url)
                saved = find_by_url(load_backends(self.cache), kind, url)
                assert saved is not None
                self.assertEqual(window.selected_key, saved.id)
                self.assertEqual(window.backend_page().status_text()[0], 'Reachable')
        self.assertEqual([(backend.kind, backend.url) for backend in load_backends(self.cache)],
                         [(KIND_COMFYUI, 'http://box:8188'), (KIND_WEBUI, 'http://other:7861')])
        self.assertEqual(requests, [])

    def test_detected_local_default_saves_nothing(self) -> None:
        """A detected local server at its kind's default port isn't saved, and its unsaved row shows."""
        window = self._window()
        window.add_page().server_detected.emit(KIND_COMFYUI, 'http://localhost:8188')
        self.assertEqual(load_backends(self.cache), [])
        self.assertEqual(window.selected_key, 'local:comfyui')
        self.assertEqual(window.backend_page().status_text()[0], 'Reachable')

    def test_strip_states(self) -> None:
        """The strip shows each status a check reports, and Connected for the backend in use."""
        window = self._window((self.webui,))
        cases = ((BackendStatus(BackendState.REACHABLE), ('Reachable', '')),
                 (BackendStatus(BackendState.LOGIN_REQUIRED), ('Login required', 'Log in under Connection to use it.')),
                 (BackendStatus(BackendState.UNREACHABLE, 'Nothing answered.'), ('Not reachable', 'Nothing answered.')))
        for status, expected in cases:
            with self.subTest(state=status.state):
                self.statuses = {self.webui.url: status}
                self._poll(window)
                self.assertEqual(window.backend_page().status_text(), expected)
                self.assertEqual(window.backend_page().strip_button().text(), 'Use this image generator')
        self.statuses = {self.webui.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.webui)))
        self.assertEqual(window.backend_page().status_text(), ('Connected and in use', ''))
        self.assertEqual(window.backend_page().strip_button().text(), 'Disconnect')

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

    def test_saved_local_install_replaces_local_default_row(self) -> None:
        """An entry saved at a kind's local default URL stands for that server: the local default row stays hidden
        while it answers or is in use, the entry's row shows the in-use badge, and the add page selects the entry."""
        install = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8188')
        window = self._window((install,))
        self.statuses = {'http://localhost:8188': BackendStatus(BackendState.REACHABLE),
                         install.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        self.assertEqual(window.row_keys(), [install.id])
        window.mark_active_generator(_sd_generator(BackendTarget.local_default(KIND_COMFYUI)))
        self.assertEqual(window.row_keys(), [install.id])
        self.assertEqual(window.backend_page().status_text(), ('Connected and in use', ''))
        window.show_add_page()
        window.add_page().server_detected.emit(KIND_COMFYUI, 'http://localhost:8188')
        self.assertEqual((window.selected_key, load_backends(self.cache)), (install.id, [install]))

    def test_strip_button_requests(self) -> None:
        """The strip's button asks to use a backend not in use, and to disconnect the one in use."""
        window = self._window((self.comfyui,))
        used: list[Any] = []
        disconnects: list[bool] = []
        window.use_backend_requested.connect(used.append)
        window.disconnect_requested.connect(lambda: disconnects.append(True))
        window.backend_page().strip_button().click()
        self.assertEqual(used, [BackendTarget.for_entry(self.comfyui)])
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        window.backend_page().strip_button().click()
        self.assertEqual(disconnects, [True])
        self.assertEqual(len(used), 1)

    def _login_window(self, runner: Callable[[Callable[[], Any], Callable[[Any], None]], None] = run_in_place) \
            -> tuple[GeneratorSetupWindow, list[tuple[Any, ...]]]:
        """Returns a window on a WebUI's page that shows its login row, and the list its accepted logins go to."""
        window = self._window((self.webui, self.comfyui), runner=runner)
        window.show_login_required(self.webui.id)
        accepted: list[tuple[Any, ...]] = []
        window.login_accepted.connect(lambda *args: accepted.append(args))
        return window, accepted

    def test_login_row_shows_for_webui_that_needs_it(self) -> None:
        """The login row shows only on the page of a WebUI not in use that answered that it needs a login."""
        window = self._window((self.webui, self.comfyui))
        page = window.backend_page()
        self.assertFalse(page.is_login_row_shown())
        self.statuses = {backend.url: BackendStatus(BackendState.LOGIN_REQUIRED)
                         for backend in (self.webui, self.comfyui)}
        self._poll(window)
        self.assertTrue(page.is_login_row_shown())
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.webui)))
        self.assertFalse(page.is_login_row_shown())
        window.select_row(self.comfyui.id)
        self.assertFalse(page.is_login_row_shown())

    def test_check_finding_shows_login_row(self) -> None:
        """A setup check that finds a login is required shows the login row, even before a status round."""
        window = self._window((self.webui,))
        window._apply_check((self.webui.id, self.webui.url,  # pylint: disable=protected-access
                             CheckResult(True, [Finding(FindingCode.AUTH_REQUIRED)])))
        self.assertTrue(window.backend_page().is_login_row_shown())

    def test_use_button_focuses_login(self) -> None:
        """"Use this image generator" on a WebUI that needs a login asks for the login and doesn't connect."""
        window, accepted = self._login_window()
        used: list[Any] = []
        window.use_backend_requested.connect(used.append)
        row = window.backend_page().login_row()
        with patch.object(row.username_field, 'setFocus') as focus:
            window.backend_page().strip_button().click()
        focus.assert_called_once()
        self.assertEqual((used, accepted), ([], []))

    def test_rejected_login_keeps_row(self) -> None:
        """A rejected login shows why, clears the password and keeps the username."""
        window, accepted = self._login_window()
        row = window.backend_page().login_row()
        row.username_field.setText('user')
        row.login_button.click()
        self.assertEqual(row.error_label.text(), 'Enter a username and password.')
        row.password_field.setText('wrong')
        with patch(f'{WINDOW_MODULE}.check_login',
                   return_value=BackendStatus(BackendState.LOGIN_REQUIRED, 'rejected')) as check:
            row.login_button.click()
        check.assert_called_once_with(self.webui.url, 'user', 'wrong')
        self.assertTrue(window.backend_page().is_login_row_shown())
        self.assertEqual((row.error_label.text(), row.username_field.text(), row.password_field.text()),
                         ('rejected', 'user', ''))
        self.assertTrue(row.login_button.isEnabled())
        self.assertEqual(accepted, [])

    def test_accepted_login_requests_backend(self) -> None:
        """An accepted login asks to use the backend with it, and leaves nothing in the fields or the cache."""
        window, accepted = self._login_window()
        row = window.backend_page().login_row()
        row.username_field.setText('some_user')
        row.password_field.setText('some_secret')
        with patch(f'{WINDOW_MODULE}.check_login', return_value=BackendStatus(BackendState.REACHABLE)):
            row.password_field.returnPressed.emit()
        self.assertEqual(accepted, [(BackendTarget.for_entry(self.webui), 'some_user', 'some_secret')])
        self.assertFalse(window.backend_page().is_login_row_shown())
        self.assertEqual((row.username_field.text(), row.password_field.text()), ('', ''))
        self.assertNotIn('some_', str(self.cache.get(Cache.BACKENDS)))

    def test_login_result_after_leaving_page_is_dropped(self) -> None:
        """The row is disabled while a login is checked, and a login accepted after the user selects another backend
        doesn't connect."""
        pending: list[tuple[Any, Any]] = []
        window, accepted = self._login_window(lambda work, done: pending.append((work, done)))
        row = window.backend_page().login_row()
        row.username_field.setText('user')
        row.password_field.setText('secret')
        row.login_button.click()
        self.assertFalse(row.login_button.isEnabled())
        window.select_row(self.comfyui.id)
        pending.pop()[1](BackendStatus(BackendState.REACHABLE))
        # The remaining callbacks would keep the window in a reference cycle:
        pending.clear()
        self.assertEqual(accepted, [])
        window.select_row(self.webui.id)
        self.assertTrue(row.login_button.isEnabled())
        self.assertEqual(row.password_field.text(), '')

    def test_environment_login_fills_row(self) -> None:
        """The environment's login fills in the row, and "Use this image generator" then submits it."""
        with patch.dict('os.environ', {'SD_UNAME': 'env_user', 'SD_PASS': 'env_secret'}):
            window, accepted = self._login_window(lambda _work, _done: None)
        row = window.backend_page().login_row()
        self.assertEqual((row.username_field.text(), row.password_field.text()), ('env_user', 'env_secret'))
        self.assertFalse(row.login_button.isEnabled())
        self.assertEqual(accepted, [])

    def test_connection_error_shows_in_strip_and_log(self) -> None:
        """A failed "Use this image generator" shows its reason in the strip and the Log."""
        window = self._window((self.comfyui,))
        window.show_connection_error(self.comfyui.id, 'Failed to connect: refused')
        self.assertEqual(window.backend_page().status_text(), ('Connection failed', 'Failed to connect: refused'))
        self.assertTrue(window.backend_page().log_section().summary().endswith('Failed to connect: refused'))

    def test_connection_failure_follows_polls(self) -> None:
        """A failed connection stays shown while the server answers, and gives way to a status round that finds it
        down or in need of a login."""
        window = self._window((self.webui,))
        for status, expected in ((BackendStatus(BackendState.REACHABLE), ('Connection failed', 'refused')),
                                 (BackendStatus(BackendState.UNREACHABLE, 'No answer'), ('Not reachable', 'No answer')),
                                 (BackendStatus(BackendState.LOGIN_REQUIRED),
                                  ('Login required', 'Log in under Connection to use it.'))):
            with self.subTest(state=status.state):
                window.show_connection_error(self.webui.id, 'refused')
                self.statuses = {self.webui.url: status}
                self._poll(window)
                self.assertEqual(window.backend_page().status_text(), expected)
        self.statuses = {self.webui.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        self.assertEqual(window.backend_page().status_text(), ('Reachable', ''))

    def test_connecting_shows_for_one_row(self) -> None:
        """Connecting shows for the last row it started for, survives polls, and disables the strip's button. Removing
        the row asks to stop."""
        window = self._window((self.comfyui, self.webui))
        window.show_connecting(self.webui.id)
        window.show_connecting(self.comfyui.id)
        self._poll(window)
        self.assertEqual(window.backend_page().status_text(), ('Connecting...', 'Connecting to box:8188'))
        self.assertFalse(window.backend_page().strip_button().isEnabled())
        self.assertIn('not reachable', window.backend_list().row_widget(self.webui.id).subtitle.full_text)
        window.show_connecting_ended()
        self.assertTrue(window.backend_page().strip_button().isEnabled())
        window.show_connecting(self.comfyui.id)
        stops: list[str] = []
        window.stop_requested.connect(stops.append)
        window.backend_page().remove_clicked.emit()
        self.assertEqual(stops, [self.comfyui.id])

    def test_failed_other_generator_shows_reason(self) -> None:
        """A generator under Other that fails to load shows why until it loads."""
        window = self._window(dev=True)
        key = window.row_key_for_generator(self.test_generator)
        window.select_row(key)
        window.show_connection_error(key, 'missing')
        self.assertEqual(window.backend_page().status_text(), ('Connection failed', 'missing'))
        window.mark_active_generator(self.test_generator)
        self.assertEqual(window.backend_page().status_text(), ('Connected and in use', ''))

    def test_launch_states(self) -> None:
        """A starting install shows in the row and strip, and survives polls. Its button stops it, and its output goes
        to the Log."""
        window = self._window((self.comfyui,))
        stops: list[str] = []
        window.stop_requested.connect(stops.append)
        window.show_launch_started(self.comfyui.id)
        self._poll(window)
        self.assertEqual(window.backend_page().status_text(), ('Starting...', 'Starting ComfyUI at box:8188'))
        self.assertIn('starting', window.backend_list().row_widget(self.comfyui.id).subtitle.full_text)
        window.show_launch_output(self.comfyui.id, 'Starting server')
        self.assertTrue(window.backend_page().log_section().summary().endswith('Starting server'))
        self.assertEqual(window.backend_page().strip_button().text(), 'Stop')
        window.backend_page().strip_button().click()
        self.assertEqual(stops, [self.comfyui.id])
        window.show_launch_ended(self.comfyui.id, stopped=True)
        self.assertFalse(window.is_starting(self.comfyui.id))
        self.assertEqual(window.backend_page().strip_button().text(), 'Use this image generator')

    def test_successful_launch_drops_failed_polls(self) -> None:
        """Status rounds that fail while an install starts leave no trace once it serves and is in use. The launch
        checks the row, since no status round sees its state change."""
        window = self._window((self.comfyui,))
        window.show_launch_started(self.comfyui.id)
        self._poll(window)
        self.assertNotIn('Nothing answered', window.backend_page().log_section().summary())
        with patch.object(window, 'isVisible', return_value=True), patch.object(window, 'check_selected') as check:
            window.show_launch_ended(self.comfyui.id)
            self.assertEqual(window.backend_page().status_text(), ('Reachable', ''))
            window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
            check.assert_called_once_with()
        self.assertEqual(window.backend_page().status_text(), ('Connected and in use', ''))
        self._poll(window)
        self.assertEqual(window.backend_page().status_text()[0], 'Not reachable')

    def test_outdated_poll_is_dropped(self) -> None:
        """A status round that began before a launch succeeded, or before a connection, doesn't replace the status
        either one set."""
        pending: list[tuple[Any, Any]] = []
        window = self._window((self.comfyui,), runner=lambda work, done: pending.append((work, done)))
        unreachable = BackendStatus(BackendState.UNREACHABLE, 'Nothing answered.')

        def _launch() -> None:
            window.show_launch_started(self.comfyui.id)
            window.poll_status()
            window.show_launch_ended(self.comfyui.id)

        def _connect() -> None:
            window.show_connection_error(self.comfyui.id, 'refused')
            window.poll_status()
            window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        for name, action, expected in (('launch', _launch, 'Reachable'),
                                       ('connection', _connect, 'Connected and in use')):
            with self.subTest(name):
                pending.clear()
                action()
                pending.pop()[1]([(self.comfyui.id, unreachable)])
                self.assertEqual(window.backend_page().status_text(), (expected, ''))
        # The remaining callbacks would keep the window in a reference cycle:
        pending.clear()

    def test_launch_failure_shows_message_and_tail(self) -> None:
        """A failed launch shows its message and output tail in the strip until the backend answers."""
        window = self._window((self.comfyui,))
        window.show_launch_started(self.comfyui.id)
        window.show_launch_failed(self.comfyui.id, 'exited with code 1', ['Port 8188 is already in use'])
        self.assertEqual(window.backend_page().status_text(),
                         ('Not reachable', 'exited with code 1\nPort 8188 is already in use'))
        self._poll(window)
        self.assertEqual(window.backend_page().status_text()[1], 'exited with code 1\nPort 8188 is already in use')
        self.statuses[self.comfyui.url] = BackendStatus(BackendState.REACHABLE)
        self._poll(window)
        self.assertEqual(window.backend_page().status_text(), ('Reachable', ''))

    def test_rename_edit_address_and_remove(self) -> None:
        """Renaming, editing the address and removing a backend update the saved list."""
        window = self._window((self.comfyui, self.webui))
        window.backend_page().name_field().setText('Studio PC')
        window.backend_page().name_field().editingFinished.emit()
        window.backend_page().address_field().setText('http://studio:8189')
        window.backend_page().address_field().editingFinished.emit()
        saved = load_backends(self.cache)[0]
        self.assertEqual((saved.name, saved.url), ('Studio PC', 'http://studio:8189'))
        window.backend_page().remove_button().click()
        self.assertEqual(load_backends(self.cache), [self.webui])
        self.assertEqual(window.selected_key, self.webui.id)
        window.backend_page().remove_button().click()
        self.assertTrue(window.is_add_page_shown())

    def test_editing_address_in_use_reconnects(self) -> None:
        """Changing the address of the backend in use asks to use it again at the new address."""
        window = self._window((self.comfyui,))
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        used: list[BackendTarget] = []
        window.use_backend_requested.connect(used.append)
        window.backend_page().address_field().setText('http://studio:8189')
        window.backend_page().address_field().editingFinished.emit()
        self.assertEqual([target.url for target in used], ['http://studio:8189'])

    def test_removing_backend_in_use_disconnects(self) -> None:
        """Removing the backend in use disconnects it first."""
        window = self._window((self.comfyui,))
        window.mark_active_generator(_sd_generator(BackendTarget.for_entry(self.comfyui)))
        disconnects: list[bool] = []
        window.disconnect_requested.connect(lambda: disconnects.append(True))
        window.backend_page().remove_button().click()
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
        self.assertEqual(window.backend_page().status_text()[0], 'Not in use')
        window.backend_page().strip_button().click()
        self.assertEqual(used, [self.test_generator])
        self.assertEqual(self._window().row_key_for_generator(self.test_generator), '')

    def test_polls_only_while_visible(self) -> None:
        """Showing the window starts a status round, the polling timer and the selected backend's check, and hiding it
        stops the timer."""
        rounds: list[bool] = []
        window = self._window((self.comfyui,), runner=lambda _work, _done: rounds.append(True))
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
        self.assertEqual(rounds, [True], 'Showing the window on its add page started no scan')

    def test_startup_footer(self) -> None:
        """The add page's startup footer closes the window on "Continue without an image generator", and is gone when
        the window opens again."""
        window = self._window((self.comfyui,), runner=lambda _work, _done: None)
        page = window.add_page()
        self.assertFalse(page.is_startup_footer_shown())
        window.show_add_page()
        page.set_startup_footer(True)
        window.show()
        self.assertTrue(page.is_startup_footer_shown())
        page.continue_button.click()
        self.assertFalse(window.isVisible())
        window.show()
        self.assertFalse(page.is_startup_footer_shown())
        window.hide()

    def _check(self, window: GeneratorSetupWindow, result: CheckResult) -> None:
        """Checks the selected backend, finding `result`."""
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=result):
            window.check_selected()

    def test_choosing_results_saves_entries(self) -> None:
        """Choosing a running server on the add page uses it, and choosing an install saves it and shows its page."""
        window = self._window()
        used: list[BackendTarget] = []
        window.use_backend_requested.connect(used.append)
        results = found(forge_install(), comfyui_install(), servers=(server('http://localhost:8188'),))
        window.add_page().found_chosen.emit(results[0])
        self.assertEqual((window.selected_key, load_backends(self.cache)), ('local:comfyui', []))
        self.assertEqual(used, [BackendTarget.local_default(KIND_COMFYUI)])
        names = []
        for result in results[1:]:
            window.show_add_page()
            window.add_page().found_chosen.emit(result)
            names.append(self._rows_entry(window).name)
        self.assertEqual(names, ['Forge (stable-diffusion-webui-forge)', 'ComfyUI (ComfyUI)'])
        launcher = BackendLauncher()
        self.assertEqual([launcher.is_launchable(entry) for entry in load_backends(self.cache)], [False, True])
        self.assertEqual(len(used), 1)
        launcher.deleteLater()

    def _rows_entry(self, window: GeneratorSetupWindow) -> SavedBackend:
        return next(entry for entry in load_backends(self.cache) if entry.id == window.selected_key)

    def test_owned_install_is_connect_only(self) -> None:
        """Another app's install is saved named for that app, without a launch command."""
        window = self._window()
        window.add_page().found_chosen.emit(
            found(comfyui_install('/sm/Packages/ComfyUI', InstallOwner.STABILITY_MATRIX))[0])
        entry = self._rows_entry(window)
        self.assertEqual(entry.name, 'ComfyUI (Stability Matrix)')
        self.assertNotIn('launch_command', entry.install or {})

    def test_unreachable_remote_shows_listen_hint(self) -> None:
        """A remote backend where nothing answers asks whether it was started with --listen, with a Retry that
        checks again."""
        window = self._window((self.comfyui,))
        self._check(window, CheckResult(False))
        checks = window.backend_page().shown_checks()
        self.assertEqual(checks[0].title, 'Nothing answers at box:8188')
        self.assertIn('--listen', checks[0].detail)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(True)) as check, \
                patch(f'{WINDOW_MODULE}.probe_backend', return_value=BackendStatus(BackendState.REACHABLE)):
            window.backend_page().check_action_buttons()[0].click()
        check.assert_called_once_with(self.comfyui.url, None, False, [])
        self.assertEqual(window.backend_page().shown_checks(), [])

    def test_check_actions(self) -> None:
        """A check's buttons copy the launch line, and open the install folder or the guide."""
        forge = found(forge_install('/drive/forge', ['--listen']))[0]
        window = self._window()
        window.add_page().found_chosen.emit(forge)
        install = forge.install
        assert install is not None
        result = CheckResult(True, [*install.findings, Finding(FindingCode.CPU_ONLY_TORCH, {'torch_version': '2'})],
                             install)
        with patch(f'{WINDOW_MODULE}.check_backend', return_value=result) as check, \
                patch('intrapaint.ui.window.generator_setup.backend_checks.Path.is_dir', return_value=True):
            window.check_selected()
        check.assert_called_once_with('http://127.0.0.1:7860', '/drive/forge', False, [])
        self.assertEqual([check.title for check in window.backend_page().shown_checks()],
                         ['The API is turned off', 'Generation will be very slow',
                          "The install's files are in place"])
        opened: list[QUrl] = []
        with patch(f'{WINDOW_MODULE}.open_url', opened.append):
            for button in window.backend_page().check_action_buttons():
                button.click()
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        self.assertIn('--listen --api', clipboard.text())
        self.assertEqual([url.toString() for url in opened], [
            'https://github.com/centuryglass/IntraPaint/blob/main/doc/stable_diffusion_setup.md'])

    def test_checks_follow_selection(self) -> None:
        """Each backend's page shows its own checks, and a starting install shows none."""
        window = self._window((self.comfyui, self.webui))
        self._check(window, CheckResult(False))
        window.select_row(self.webui.id)
        self.assertEqual(window.backend_page().shown_checks(), [])
        window.select_row(self.comfyui.id)
        self.assertEqual(len(window.backend_page().shown_checks()), 1)
        window.show_launch_started(self.comfyui.id)
        self.assertEqual(window.backend_page().shown_checks(), [])

    def _button_texts(self, window: GeneratorSetupWindow) -> list[str]:
        return [button.text() for button in window.backend_page().strip_buttons()]

    def test_launch_section_only_for_launchable(self) -> None:
        """Only a ComfyUI entry with a launch command shows launch settings, filled from its install."""
        launchable = launchable_entry('/home/user/ComfyUI', 8189, start_with_app=False)
        assert launchable.install is not None
        launchable.install['extra_args'] = ['--output-directory', '/my images']
        folder_only = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8190')
        folder_only.install = {'path': '/sm/ComfyUI', 'owner': 'stability_matrix'}
        window = self._window((launchable, folder_only, self.webui))
        settings = window.backend_page().launch_settings()
        self.assertTrue(window.backend_page().is_launch_section_shown())
        self.assertEqual(settings.install_field.text(), '/home/user/ComfyUI')
        self.assertEqual(settings.extra_args_field.text(), '--output-directory "/my images"')
        self.assertFalse(settings.start_with_app_box.isChecked())
        self.assertEqual(settings.accelerator_value.text(), 'Checking...')
        for key in (folder_only.id, self.webui.id):
            with self.subTest(key=key):
                window.select_row(key)
                self.assertFalse(window.backend_page().is_launch_section_shown())

    def test_launch_settings_save(self) -> None:
        """Each launch setting saves to the entry and reports the change, and "Open" opens the install folder."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        changes: list[str] = []
        window.launch_settings_changed.connect(changes.append)
        settings = window.backend_page().launch_settings()
        settings.start_with_app_box.click()
        settings.extra_args_field.setText('--lowvram  --output-directory "/my images"')
        settings.extra_args_field.editingFinished.emit()
        settings.extra_args_field.editingFinished.emit()
        install = load_backends(self.cache)[0].install
        assert install is not None
        self.assertEqual((install['start_with_intrapaint'], install['extra_args']),
                         (False, ['--lowvram', '--output-directory', '/my images']))
        self.assertEqual(changes, [entry.id] * 2)
        self.assertEqual(settings.extra_args_field.text(), '--lowvram --output-directory "/my images"')
        opened: list[QUrl] = []
        with patch(f'{WINDOW_MODULE}.open_url', opened.append):
            settings.open_button.click()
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
                self.assertEqual(window.backend_page().launch_settings().accelerator_value.text(), expected)

    def test_strip_launch_buttons(self) -> None:
        """Start shows while the install isn't running, starting or answering, and Restart and Stop while the
        process IntraPaint started runs. Each asks for its action."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry, self.webui))
        requests: list[tuple[str, str]] = []
        for name in ('start', 'restart', 'stop'):
            getattr(window, f'{name}_requested').connect(lambda key, action=name: requests.append((action, key)))
        self.assertEqual(self._button_texts(window), ['Start', 'Use this image generator'])
        window.backend_page().strip_buttons()[0].click()
        window.show_launch_started(entry.id)
        window.show_process_state(entry.id, True, False)
        self.assertEqual(self._button_texts(window), ['Stop'])
        window.show_launch_ended(entry.id)
        self.assertEqual(self._button_texts(window), ['Restart', 'Stop', 'Use this image generator'])
        for button in window.backend_page().strip_buttons()[:2]:
            button.click()
        window.show_process_state(entry.id, False, False)
        self.statuses = {entry.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        self.assertEqual(self._button_texts(window), ['Use this image generator'])
        self.assertEqual(requests, [('start', entry.id), ('restart', entry.id), ('stop', entry.id)])
        window.select_row(self.webui.id)
        self.assertEqual(self._button_texts(window), ['Use this image generator'])

    def test_restart_hint(self) -> None:
        """A running install with older launch settings says a restart applies them."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        self.statuses = {entry.url: BackendStatus(BackendState.REACHABLE)}
        self._poll(window)
        window.show_process_state(entry.id, True, True)
        self.assertEqual(window.backend_page().status_text(),
                         ('Reachable', 'Restart to apply the new launch settings.'))
        window.show_process_state(entry.id, False, True)
        self.assertEqual(window.backend_page().status_text(), ('Reachable', ''))

    def test_removing_running_install_stops_it(self) -> None:
        """Removing a backend whose install IntraPaint runs stops it."""
        entry = launchable_entry('/home/user/ComfyUI', 8189)
        window = self._window((entry,))
        stops: list[str] = []
        window.stop_requested.connect(stops.append)
        window.show_process_state(entry.id, True, False)
        window.backend_page().remove_button().click()
        self.assertEqual(stops, [entry.id])
