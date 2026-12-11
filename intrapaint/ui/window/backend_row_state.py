"""What the backend window knows about each list row: its status, Log, launch state and checks, and its state text.

`GeneratorSetupWindow` keeps one `RowStates`, writes it as checks, launches and status rounds report back, and reads it
on each refresh. A row's state outlives the row's list entry only until `RowStates.forget`, so a removed backend
leaves nothing behind.
"""
import datetime
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.ui.window.backend_checks import Check

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.backend_row_state'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STATE_CHECKING = _tr('Checking')
STATE_CONNECTED = _tr('Connected and in use')
STATE_REACHABLE = _tr('Reachable')
STATE_LOGIN_REQUIRED = _tr('Login required')
STATE_UNREACHABLE = _tr('Not reachable')
STATE_STARTING = _tr('Starting...')
LOG_LINE = _tr('{time}  {message}')
LAUNCH_FAILED_LOG = _tr('Starting failed: {message}')
LAUNCH_STOPPED_LOG = _tr('Start stopped')


def _time_now() -> str:
    return datetime.datetime.now().strftime('%H:%M:%S')


@dataclass
class RowState:
    """One Stable Diffusion row's state. Every field starts empty, as for a row the window hasn't checked."""
    status: Optional[BackendStatus] = None
    """The last status round's or check's result, or None while unknown."""
    log: list[str] = field(default_factory=list)
    """The Log's lines, each with its time."""
    starting: bool = False
    """Whether IntraPaint is starting the row's install."""
    running: bool = False
    """Whether the row's install runs, started by IntraPaint."""
    restart_needed: bool = False
    """Whether the running install runs with older launch settings."""
    accelerator: Optional[str] = None
    """What the last check found about a launchable install's PyTorch build, or None before one finishes."""
    launch_failure: Optional[str] = None
    """The last launch failure's message and output tail, shown while the row stays unreachable."""
    checks: list[Check] = field(default_factory=list)
    """The last check's setup checks."""
    checking: bool = False
    """Whether a check of the row runs."""
    checkpoint_count: Optional[int] = None
    """How many checkpoints the server listed at the last check, or None if it didn't answer."""

    def add_log(self, message: str) -> None:
        """Adds a line to the Log, with the current time."""
        self.log.append(LOG_LINE.format(time=_time_now(), message=message))

    def launch_started(self) -> None:
        """Marks the row's install as starting, dropping its last status and launch failure."""
        self.starting = True
        self.launch_failure = None
        self.status = None

    def launch_failed(self, message: str, log_tail: list[str]) -> None:
        """Ends the starting state with a failure, keeping the message and the output's last lines for the strip."""
        self.starting = False
        self.launch_failure = '\n'.join([message, *log_tail])
        self.status = BackendStatus(BackendState.UNREACHABLE, message)
        self.add_log(LAUNCH_FAILED_LOG.format(message=message))

    def launch_ended(self, stopped: bool) -> None:
        """Ends the starting state after a launch that succeeded, or was stopped if `stopped` is set."""
        self.starting = False
        if stopped:
            self.status = None
            self.add_log(LAUNCH_STOPPED_LOG)

    def set_process_state(self, running: bool, restart_needed: bool) -> None:
        """Records whether the install IntraPaint started runs, and whether with older launch settings."""
        self.running = running
        self.restart_needed = running and restart_needed

    def state_text(self, active: bool) -> str:
        """Returns the row's state as the status strip and list show it. `active` is whether IntraPaint uses the
        row's backend."""
        if self.starting:
            return STATE_STARTING
        if active:
            if self.status is not None and self.status.state == BackendState.UNREACHABLE:
                return STATE_UNREACHABLE
            return STATE_CONNECTED
        if self.status is None:
            return STATE_CHECKING
        return {BackendState.REACHABLE: STATE_REACHABLE, BackendState.LOGIN_REQUIRED: STATE_LOGIN_REQUIRED,
                BackendState.UNREACHABLE: STATE_UNREACHABLE}[self.status.state]

    def state_color(self, active: bool, palette: QPalette) -> QColor:
        """Returns the row's status dot color: the highlight while starting or unknown, else the status's color."""
        if self.starting:
            return palette.color(QPalette.ColorRole.Highlight)
        if active and (self.status is None or self.status.state != BackendState.UNREACHABLE):
            return OK_COLOR
        if self.status is None:
            return palette.color(QPalette.ColorRole.Highlight)
        return status_color(self.status.state, palette)


def status_color(state: Optional[BackendState], palette: QPalette) -> QColor:
    """Returns the dot color for a status, or the dim color with no status."""
    if state == BackendState.REACHABLE:
        return OK_COLOR
    if state == BackendState.LOGIN_REQUIRED:
        return warning_color()
    if state == BackendState.UNREACHABLE:
        return failure_color()
    return palette.color(QPalette.ColorRole.Mid)


class RowStates:
    """Each row's `RowState`, by row key. A key's state is created empty on first use."""

    def __init__(self) -> None:
        self._states: dict[str, RowState] = {}

    def __getitem__(self, key: str) -> RowState:
        """Returns a row's state, creating it empty if the key has none."""
        state = self._states.get(key)
        if state is None:
            state = RowState()
            self._states[key] = state
        return state

    def forget(self, key: str) -> None:
        """Drops everything known about a row, for a removed backend."""
        self._states.pop(key, None)
