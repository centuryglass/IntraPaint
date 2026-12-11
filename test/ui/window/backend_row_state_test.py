"""Tests `backend_row_state`: each state's text and dot color, the launch transitions, and forgetting a row."""
import sys

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.ui.window.backend_row_state import STATE_CHECKING, STATE_CONNECTED, STATE_LOGIN_REQUIRED, \
    STATE_REACHABLE, STATE_STARTING, STATE_UNREACHABLE, RowState, RowStates
from test.base_test_case import IntraPaintTestCase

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
        state.set_process_state(False, True)
        self.assertFalse(state.restart_needed)

    def test_forget(self) -> None:
        """A state is created on first use and dropped by `forget`."""
        states = RowStates()
        states['a'].add_log('hello')
        self.assertIs(states['a'], states['a'])
        states.forget('a')
        self.assertEqual(states['a'].log, [])
        states.forget('missing')
