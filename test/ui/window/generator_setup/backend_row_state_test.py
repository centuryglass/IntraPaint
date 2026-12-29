"""Tests `backend_row_state`: each state's text and dot color, the launch and install transitions, the status strip's
view, marking unfinished installs, and forgetting a row."""
import sys
from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI, SavedBackend
from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, InstallResult
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstallProgress, \
    InstallStepId
from intrapaint.controller.image_generation.backend_install.managed_comfyui import PendingInstall, new_install_dict
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.ui.button_weight import ButtonWeight
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.ui.window.generator_setup.backend_rows import ListRow
from intrapaint.ui.window.generator_setup.backend_row_state import (DISCONNECT_BUTTON, LOGIN_REQUIRED_DETAIL,
                                                                    RESTART_DETAIL, STATE_CHECKING, STATE_CONNECTED,
                                                                    STATE_CONNECTING, STATE_CONNECTION_FAILED,
                                                                    STATE_INSTALL_FAILED, STATE_INSTALL_STOPPED,
                                                                    STATE_INSTALLED, STATE_INSTALLING,
                                                                    STATE_LOGIN_REQUIRED, STATE_REACHABLE,
                                                                    STATE_STARTING, STATE_UNREACHABLE, STOP_BUTTON,
                                                                    USE_BUTTON, InstallPhase, InstallState, RowState,
                                                                    RowStates, StripView, strip_view)
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import launchable_entry

app = QApplication.instance() or QApplication(sys.argv)


class BackendRowStateTest(IntraPaintTestCase):
    """Row states, without a window."""

    def test_state_text_and_color(self) -> None:
        """Each status, with and without the row in use, gives its text and dot color."""
        palette = QPalette()
        highlight = palette.color(QPalette.ColorRole.Highlight)
        reachable = BackendStatus(BackendState.REACHABLE)
        login = BackendStatus(BackendState.LOGIN_REQUIRED)
        unreachable = BackendStatus(BackendState.UNREACHABLE, 'refused')
        cases = [
            (RowState(), False, STATE_CHECKING, highlight),
            (RowState(), True, STATE_CONNECTED, OK_COLOR),
            (RowState(status=reachable), False, STATE_REACHABLE, OK_COLOR),
            (RowState(status=reachable), True, STATE_CONNECTED, OK_COLOR),
            (RowState(status=login), False, STATE_LOGIN_REQUIRED, warning_color()),
            (RowState(status=unreachable), False, STATE_UNREACHABLE, failure_color()),
            (RowState(status=unreachable), True, STATE_UNREACHABLE, failure_color()),
            (RowState(status=reachable, starting=True), True, STATE_STARTING, highlight),
            (RowState(status=unreachable, connecting=True), False, STATE_CONNECTING, highlight),
            (RowState(status=reachable, connecting=True), True, STATE_CONNECTING, highlight),
            (RowState(connect_failure='refused'), False, STATE_CONNECTION_FAILED, failure_color()),
            (RowState(status=reachable, connect_failure='refused'), True, STATE_CONNECTION_FAILED, failure_color()),
        ]
        for state, active, text, color in cases:
            with self.subTest(status=state.status, active=active, starting=state.starting):
                self.assertEqual(state.state_text(active), text)
                self.assertEqual(state.state_color(active, palette), color)

    def test_launch_transitions(self) -> None:
        """A launch clears the last status and failure, a failure keeps the message and output tail, and a stopped
        launch is logged."""
        state = RowState(status=BackendStatus(BackendState.REACHABLE), launch_failure='old')
        state.launch_started()
        self.assertTrue(state.starting)
        self.assertIsNone(state.status)
        self.assertIsNone(state.launch_failure)
        state.launch_failed('Exited', ['line 1', 'line 2'])
        self.assertFalse(state.starting)
        self.assertEqual(state.launch_failure, 'Exited\nline 1\nline 2')
        self.assertEqual(state.status, BackendStatus(BackendState.UNREACHABLE, 'Exited'))
        self.assertTrue(state.log[-1].endswith('Exited'))
        state.launch_started()
        state.launch_ended(stopped=True)
        self.assertFalse(state.starting)
        self.assertEqual(len(state.log), 2)
        self.assertIsNone(state.status)
        state.launch_started()
        state.launch_ended(stopped=False)
        self.assertEqual(state.status, BackendStatus(BackendState.REACHABLE))
        state.set_process_state(False, True)
        self.assertFalse(state.restart_needed)

    def test_connecting_replaces_unreachable_status(self) -> None:
        """Connecting to a backend replaces only an unreachable status, and always changes the revision."""
        for status, replaced in ((None, False), (BackendStatus(BackendState.LOGIN_REQUIRED), False),
                                 (BackendStatus(BackendState.UNREACHABLE, 'refused'), True)):
            with self.subTest(status=status):
                state = RowState(status=status)
                self.assertEqual(state.connected(), replaced)
                self.assertEqual(state.status, BackendStatus(BackendState.REACHABLE) if replaced else status)
                self.assertEqual(state.revision, 1)
                self.assertEqual(state.state_text(True), STATE_CONNECTED)

    def test_connection_transitions(self) -> None:
        """A failed connection is kept with its reason until another attempt, a launch or a connection."""
        state = RowState(status=BackendStatus(BackendState.UNREACHABLE, 'old'), launch_failure='old')
        for name, clear in (('attempt', state.connect_started), ('launch', state.launch_started),
                            ('connection', state.connected)):
            with self.subTest(name):
                state.starting = False
                state.connect_started()
                self.assertTrue(state.connecting)
                self.assertIsNone(state.launch_failure)
                state.connection_failed('refused')
                self.assertFalse(state.connecting)
                self.assertEqual((state.connect_failure, state.status), ('refused', None))
                self.assertTrue(state.log[-1].endswith('refused'))
                clear()
                self.assertIsNone(state.connect_failure)
        self.assertFalse(state.connecting)

    def test_forget(self) -> None:
        """A state is created on first use and dropped by `forget`."""
        states = RowStates()
        states['a'].add_log('hello')
        self.assertIs(states['a'], states['a'])
        states.forget('a')
        self.assertEqual(states['a'].log, [])
        states.forget('missing')

    def test_install_transitions(self) -> None:
        """An install shows its step in the list and its phase on the strip, logs its output and end, and a launch
        clears it."""
        palette = QPalette()
        state = RowState(status=BackendStatus(BackendState.UNREACHABLE, 'refused'))
        state.install_started()
        self.assertEqual((state.state_text(False), state.list_text(False)),
                         (STATE_INSTALLING, 'Installing, step 1 of 4'))
        self.assertEqual(state.state_color(False, palette), palette.color(QPalette.ColorRole.Highlight))
        self.assertTrue(state.install_progress(InstallProgress(InstallStepId.INSTALL_PYTHON, 0.0, None)))
        self.assertFalse(state.install_progress(InstallProgress(InstallStepId.INSTALL_PYTHON, None, 'Using Python')))
        self.assertEqual(state.list_text(False), 'Installing, step 2 of 4')
        self.assertTrue(state.log[-1].endswith('Using Python'))
        cases = ((InstallOutcome(InstallResult.FAILED, step=InstallStepId.INSTALL_COMFYUI, message='exit 1'),
                  STATE_INSTALL_FAILED, failure_color(), InstallStepId.INSTALL_COMFYUI),
                 (InstallOutcome(InstallResult.CANCELLED), STATE_INSTALL_STOPPED,
                  palette.color(QPalette.ColorRole.Mid), InstallStepId.INSTALL_PYTHON),
                 (InstallOutcome(InstallResult.SUCCEEDED), STATE_INSTALLED, OK_COLOR, None))
        for outcome, text, color, step in cases:
            with self.subTest(result=outcome.result):
                state.install_started()
                state.install_progress(InstallProgress(InstallStepId.INSTALL_PYTHON, None, None))
                state.install_finished(outcome)
                assert state.install is not None
                self.assertEqual((state.state_text(False), state.list_text(False)), (text, text))
                self.assertEqual(state.state_color(False, palette), color)
                self.assertEqual(state.install.step, step)
        self.assertEqual(state.install.phase, InstallPhase.INSTALLED)
        state.launch_started()
        self.assertIsNone(state.install)
        self.assertEqual(state.state_text(False), STATE_STARTING)

    def test_strip_view(self) -> None:
        """The strip's detail, main button and Start, Restart and Stop buttons follow the row's state."""
        remote = ListRow('remote', 'Remote', KIND_COMFYUI, 'http://box:8188')
        webui = ListRow('webui', 'WebUI', KIND_WEBUI, 'http://box:7860')
        entry = launchable_entry('comfyui', 8189)
        launchable = ListRow(entry.id, entry.name, entry.kind, entry.url, entry)
        other = ListRow('other:0', 'Legacy', generator=MagicMock(spec=ImageGenerator))
        reachable = BackendStatus(BackendState.REACHABLE)
        unreachable = BackendStatus(BackendState.UNREACHABLE, 'refused')
        login = BackendStatus(BackendState.LOGIN_REQUIRED)

        def _view(detail: str = '', button: str = USE_BUTTON, start: bool = False, restart_stop: bool = False,
                  show_button: bool = True, enabled: bool = True) -> StripView:
            weight = ButtonWeight.PRIMARY if button == USE_BUTTON else ButtonWeight.STANDARD
            return StripView(detail, button, weight, show_button, start, restart_stop, enabled)
        cases = [
            ('unknown', remote, RowState(), False, _view()),
            ('in use', remote, RowState(status=reachable), True, _view(button=DISCONNECT_BUTTON)),
            ('unreachable', remote, RowState(status=unreachable), False, _view('refused')),
            ('launch failed', remote, RowState(status=unreachable, launch_failure='Exited\ntail'), False,
             _view('Exited\ntail')),
            ('login', webui, RowState(status=login), False, _view(LOGIN_REQUIRED_DETAIL)),
            ('ComfyUI login', remote, RowState(status=login), False, _view()),
            ('login in use', webui, RowState(status=login), True, _view(button=DISCONNECT_BUTTON)),
            ('stopped install', launchable, RowState(status=unreachable), False, _view('refused', start=True)),
            ('starting', launchable, RowState(starting=True), False,
             _view('Starting ComfyUI at 127.0.0.1:8189', STOP_BUTTON)),
            ('connecting', launchable, RowState(status=unreachable, connecting=True, running=True), False,
             _view('Connecting to 127.0.0.1:8189', enabled=False)),
            ('connection failed', launchable, RowState(status=reachable, connect_failure='refused', running=True),
             False, _view('refused', restart_stop=True)),
            ('running', launchable, RowState(status=reachable, running=True), False, _view(restart_stop=True)),
            ('restart needed', launchable, RowState(status=reachable, running=True, restart_needed=True), False,
             _view(RESTART_DETAIL, restart_stop=True)),
            ('installing', launchable, RowState(install=InstallState(InstallPhase.RUNNING)), False,
             _view(show_button=False)),
            ('other', other, RowState(status=unreachable), False, _view()),
            ('other failed', other, RowState(connect_failure='missing'), False, _view('missing')),
            ('other in use', other, RowState(), True, _view(button=DISCONNECT_BUTTON)),
        ]
        for name, row, state, active, view in cases:
            with self.subTest(name):
                self.assertEqual(strip_view(row, state, active), view)

    def test_mark_pending_installs(self) -> None:
        """An unfinished install shows as stopped, unless it is installing or starting, and a finished install shows
        nothing."""
        pending = PendingInstall('engine', Path('comfyui'), Accelerator.CPU)
        entries = [SavedBackend.create(KIND_COMFYUI, f'http://127.0.0.1:{port}') for port in (8188, 8189, 8190)]
        for entry in entries:
            entry.install = new_install_dict(pending, 8188)
        finished = launchable_entry('done', 8191)
        states = RowStates()
        states[entries[1].id].install_started()
        states[entries[2].id].launch_started()
        states.mark_pending_installs([*entries, finished])
        self.assertEqual(states[entries[0].id].install, InstallState(InstallPhase.STOPPED))
        self.assertEqual(states[entries[1].id].install, InstallState(InstallPhase.RUNNING))
        self.assertIsNone(states[entries[2].id].install)
        self.assertIsNone(states[finished.id].install)
