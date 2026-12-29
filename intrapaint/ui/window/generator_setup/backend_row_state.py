"""What the backend window knows about each list row: its status, Log, launch, install, download and checks.

`GeneratorSetupWindow` keeps one `RowStates`, writes it as checks, launches and status rounds report back, and reads it
on each refresh. A row's state outlives the row's list entry only until `RowStates.forget`, so a removed backend
leaves nothing behind. `strip_view` turns a row's state into what the backend page's status strip shows.
"""
import datetime
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, InstallResult
from intrapaint.config.saved_backends import KIND_WEBUI, SavedBackend
from intrapaint.controller.image_generation.backend_install.install_engine import InstallProgress, InstallStepId
from intrapaint.controller.image_generation.backend_install.managed_comfyui import pending_install
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress, DownloadResult
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.ui.button_weight import ButtonWeight
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.ui.window.generator_setup.backend_checks import Check
from intrapaint.ui.window.generator_setup.backend_rows import ListRow, display_address

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_row_state'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STATE_CHECKING = _tr('Checking')
STATE_CONNECTED = _tr('Connected and in use')
STATE_REACHABLE = _tr('Reachable')
STATE_LOGIN_REQUIRED = _tr('Login required')
STATE_UNREACHABLE = _tr('Not reachable')
STATE_STARTING = _tr('Starting...')
STATE_CONNECTING = _tr('Connecting...')
STATE_CONNECTION_FAILED = _tr('Connection failed')
LOG_LINE = _tr('{time}  {message}')
LAUNCH_FAILED_LOG = _tr('Starting failed: {message}')
LAUNCH_STOPPED_LOG = _tr('Start stopped')
STATE_INSTALLING = _tr('Installing')
STATE_INSTALLING_STEP = _tr('Installing, step {number} of {count}')
STATE_INSTALL_FAILED = _tr('Install failed')
STATE_INSTALL_STOPPED = _tr('Install stopped')
STATE_INSTALLED = _tr('Installed')
INSTALL_STARTED_LOG = _tr('Install started')
INSTALL_FAILED_LOG = _tr('Install failed: {message}')
INSTALL_STOPPED_LOG = _tr('Install stopped')
INSTALL_SUCCEEDED_LOG = _tr('Install finished')
STATE_DOWNLOADING = _tr('Downloading a model, {percent}%')
DOWNLOAD_STARTED_LOG = _tr('Downloading {model}')
DOWNLOAD_SUCCEEDED_LOG = _tr('Downloaded {model}')
DOWNLOAD_STOPPED_LOG = _tr('Download of {model} stopped')
DOWNLOAD_FAILED_LOG = _tr('Downloading {model} failed: {message}')
STARTING_DETAIL = _tr('Starting ComfyUI at {url}')
CONNECTING_DETAIL = _tr('Connecting to {url}')
LOGIN_REQUIRED_DETAIL = _tr('Log in under Connection to use it.')
RESTART_DETAIL = _tr('Restart to apply the new launch settings.')
USE_BUTTON = _tr('Use this image generator')
DISCONNECT_BUTTON = _tr('Disconnect')
STOP_BUTTON = _tr('Stop')


def _time_now() -> str:
    return datetime.datetime.now().strftime('%H:%M:%S')


class InstallPhase(Enum):
    """Where an install IntraPaint runs for a row stands."""
    RUNNING = 'running'
    FAILED = 'failed'
    STOPPED = 'stopped'
    """Cancelled, or left unfinished by an earlier session."""
    INSTALLED = 'installed'
    """Succeeded, until the first launch begins."""


@dataclass
class InstallState:
    """A row's install. `step` and `fraction` are the latest progress report's, and `message` is the failure's
    untranslated message."""
    phase: InstallPhase
    step: Optional[InstallStepId] = None
    fraction: Optional[float] = None
    message: str = ''

    @property
    def step_number(self) -> int:
        """Returns the current step's position in `InstallStepId`, counted from 1, or 1 before the first report."""
        return 1 if self.step is None else list(InstallStepId).index(self.step) + 1


@dataclass
class RowState:
    """One Stable Diffusion row's state. Every field starts empty, as for a row the window hasn't checked."""
    status: Optional[BackendStatus] = None
    """What a status round, check, launch or connection last found, or None while unknown. Set it with `set_status`,
    except from a status round."""
    revision: int = 0
    """How many times `set_status` ran. A status round drops its result for a row whose revision changed since the
    round began, since that result may be older than the row's status."""
    logging_in: bool = False
    """Whether a login the user entered is being checked."""
    login_error: str = ''
    """Why the last login failed, or '' after a success or before one."""
    log: list[str] = field(default_factory=list)
    """The Log's lines, each with its time."""
    starting: bool = False
    """Whether IntraPaint is starting the row's install."""
    connecting: bool = False
    """Whether IntraPaint is connecting to the row's backend, or about to."""
    connect_failure: Optional[str] = None
    """Why the last attempt to use the row failed, until another attempt, or until a status round finds that the server
    doesn't answer or needs a login."""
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
    install: Optional[InstallState] = None
    """The row's install, or None if IntraPaint isn't installing it."""
    download: Optional[DownloadProgress] = None
    """The latest progress of the row's running starter model download, or None if none runs."""
    download_failure: Optional[DownloadOutcome] = None
    """How the row's last starter model download failed, until another starts. None after success or a cancel."""

    def add_log(self, message: str) -> None:
        """Adds a line to the Log, with the current time."""
        self.log.append(LOG_LINE.format(time=_time_now(), message=message))

    def set_status(self, status: Optional[BackendStatus]) -> None:
        """Sets the status from anything but a status round, so a round in progress can't replace it."""
        self.status = status
        self.revision += 1

    def launch_started(self) -> None:
        """Marks the row's install as starting, dropping its last status and failures."""
        self.starting = True
        self.connecting = False
        self.launch_failure = None
        self.connect_failure = None
        self.set_status(None)
        self.install = None

    def launch_failed(self, message: str, log_tail: list[str]) -> None:
        """Ends the starting state with a failure, keeping the message and the output's last lines for the strip."""
        self.starting = False
        self.launch_failure = '\n'.join([message, *log_tail])
        self.set_status(BackendStatus(BackendState.UNREACHABLE, message))
        self.add_log(LAUNCH_FAILED_LOG.format(message=message))

    def launch_ended(self, stopped: bool) -> None:
        """Ends the starting state after a launch that succeeded, or was stopped if `stopped` is set. A launch succeeds
        once the server answers, so the row is then reachable."""
        self.starting = False
        self.set_status(None if stopped else BackendStatus(BackendState.REACHABLE))
        self.add_log(LAUNCH_STOPPED_LOG if stopped else STATE_REACHABLE)

    def connect_started(self) -> None:
        """Marks the row as connecting, dropping its last failures."""
        self.connecting = True
        self.launch_failure = None
        self.connect_failure = None

    def connection_failed(self, reason: str) -> None:
        """Records why using the row failed. The status is then unknown until the next status round."""
        self.connecting = False
        self.connect_failure = reason
        self.set_status(None)
        self.add_log(reason)

    def connected(self) -> bool:
        """Records that IntraPaint connected to the row's backend. Returns whether that replaced an unreachable
        status."""
        self.connecting = False
        self.connect_failure = None
        if self.status is None or self.status.state != BackendState.UNREACHABLE:
            self.set_status(self.status)
            return False
        self.launch_failure = None
        self.set_status(BackendStatus(BackendState.REACHABLE))
        self.add_log(STATE_CONNECTED)
        return True

    def set_process_state(self, running: bool, restart_needed: bool) -> None:
        """Records whether the install IntraPaint started runs, and whether with older launch settings."""
        self.running = running
        self.restart_needed = running and restart_needed

    def install_started(self) -> None:
        """Marks the row's install as running from its first step."""
        self.install = InstallState(InstallPhase.RUNNING)
        self.add_log(INSTALL_STARTED_LOG)

    def install_progress(self, progress: InstallProgress) -> bool:
        """Records an install's progress report, adding its output line to the Log. Returns whether the install's
        phase, step or fraction changed, which an output line alone doesn't."""
        before = None if self.install is None else (self.install.phase, self.install.step, self.install.fraction)
        if self.install is None or self.install.phase != InstallPhase.RUNNING:
            self.install = InstallState(InstallPhase.RUNNING)
        self.install.step = progress.step
        if progress.fraction is not None or progress.line is None:
            self.install.fraction = progress.fraction
        if progress.line is not None:
            self.add_log(progress.line)
        return before != (self.install.phase, self.install.step, self.install.fraction)

    def install_finished(self, outcome: InstallOutcome) -> None:
        """Ends a running install, keeping the failed step and its message."""
        step = outcome.step
        if step is None and self.install is not None:
            step = self.install.step
        if outcome.result == InstallResult.SUCCEEDED:
            self.install = InstallState(InstallPhase.INSTALLED)
            self.add_log(INSTALL_SUCCEEDED_LOG)
        elif outcome.result == InstallResult.CANCELLED:
            self.install = InstallState(InstallPhase.STOPPED, step)
            self.add_log(INSTALL_STOPPED_LOG)
        else:
            self.install = InstallState(InstallPhase.FAILED, step, message=outcome.message)
            self.add_log(INSTALL_FAILED_LOG.format(message=outcome.message))

    def download_progress(self, progress: DownloadProgress) -> None:
        """Records a starter model download's progress, logging its start."""
        if self.download is None:
            self.add_log(DOWNLOAD_STARTED_LOG.format(model=progress.model.name))
        self.download = progress
        self.download_failure = None

    def download_finished(self, outcome: DownloadOutcome) -> None:
        """Ends a starter model download, keeping a failure to show."""
        self.download = None
        name = outcome.model.name
        if outcome.result == DownloadResult.SUCCEEDED:
            self.download_failure = None
            self.add_log(DOWNLOAD_SUCCEEDED_LOG.format(model=name))
        elif outcome.result == DownloadResult.CANCELLED:
            self.download_failure = None
            self.add_log(DOWNLOAD_STOPPED_LOG.format(model=name))
        else:
            self.download_failure = outcome
            self.add_log(DOWNLOAD_FAILED_LOG.format(model=name, message=outcome.message))

    def list_text(self, active: bool) -> str:
        """Returns the row's state as its list row shows it: `state_text`, with a running install's step or a
        running download's progress."""
        if self.install is not None and self.install.phase == InstallPhase.RUNNING:
            return STATE_INSTALLING_STEP.format(number=self.install.step_number, count=len(InstallStepId))
        if self.download is not None:
            return STATE_DOWNLOADING.format(percent=self.download.percent)
        return self.state_text(active)

    def state_text(self, active: bool) -> str:
        """Returns the row's state as the status strip shows it. `active` is whether IntraPaint uses the row's
        backend."""
        if self.starting:
            return STATE_STARTING
        if self.install is not None:
            return {InstallPhase.RUNNING: STATE_INSTALLING, InstallPhase.FAILED: STATE_INSTALL_FAILED,
                    InstallPhase.STOPPED: STATE_INSTALL_STOPPED, InstallPhase.INSTALLED: STATE_INSTALLED}[
                self.install.phase]
        if self.connecting:
            return STATE_CONNECTING
        if self.connect_failure is not None:
            return STATE_CONNECTION_FAILED
        return self.status_text(active)

    def status_text(self, active: bool) -> str:
        """Returns what `status` alone says of the row. `active` is whether IntraPaint uses the row's backend."""
        if active:
            if self.status is not None and self.status.state == BackendState.UNREACHABLE:
                return STATE_UNREACHABLE
            return STATE_CONNECTED
        if self.status is None:
            return STATE_CHECKING
        return {BackendState.REACHABLE: STATE_REACHABLE, BackendState.LOGIN_REQUIRED: STATE_LOGIN_REQUIRED,
                BackendState.UNREACHABLE: STATE_UNREACHABLE}[self.status.state]

    def state_color(self, active: bool, palette: QPalette) -> QColor:
        """Returns the row's status dot color: the highlight while starting, installing, connecting or unknown, the
        install's color after an install, else the connection failure's or status's color."""
        if self.starting or (self.install is not None and self.install.phase == InstallPhase.RUNNING):
            return palette.color(QPalette.ColorRole.Highlight)
        if self.install is not None:
            return {InstallPhase.FAILED: failure_color(), InstallPhase.INSTALLED: OK_COLOR}.get(
                self.install.phase, palette.color(QPalette.ColorRole.Mid))
        if self.connecting:
            return palette.color(QPalette.ColorRole.Highlight)
        if self.connect_failure is not None:
            return failure_color()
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


@dataclass(frozen=True)
class StripView:
    """What the backend page's status strip shows for a row, apart from the state text and color an install's controls
    set."""
    detail: str
    """The status detail of a row. An Other row has one only after it failed to load."""
    button_text: str
    button_weight: ButtonWeight
    show_button: bool
    """Whether the main button shows. It hides while an install shows its own buttons."""
    show_start: bool
    show_restart_stop: bool
    button_enabled: bool = True
    """Whether the main button takes clicks. It doesn't while connecting."""


def needs_login(row: ListRow, state: RowState, active: bool) -> bool:
    """Returns whether a row's page shows the login row: for a WebUI not in use that answered that it requires a login.

    Status checks never log in, so the WebUI in use can report `LOGIN_REQUIRED` while logged in. ComfyUI has no login.
    """
    return row.kind == KIND_WEBUI and not active and state.status is not None \
        and state.status.state == BackendState.LOGIN_REQUIRED


def strip_view(row: ListRow, state: RowState, active: bool) -> StripView:
    """Returns what the status strip shows for a row. `active` is whether IntraPaint uses the row's generator.

    A row's install shows on the strip, in place of the main button, under the same condition `InstallControls.show_row`
    shows it.
    """
    status = state.status
    starting = state.starting
    connecting = state.connecting
    installing = state.install is not None and not starting
    running = state.running and not starting
    answering = status is not None and status.state != BackendState.UNREACHABLE
    return StripView(detail=_strip_detail(row, state, active),
                     button_text=STOP_BUTTON if starting else DISCONNECT_BUTTON if active else USE_BUTTON,
                     button_weight=ButtonWeight.STANDARD if active or starting else ButtonWeight.PRIMARY,
                     show_button=not installing,
                     show_start=row.is_launchable and not (starting or connecting or running or active or answering
                                                           or installing),
                     show_restart_stop=running and not (installing or connecting),
                     button_enabled=not connecting)


def _strip_detail(row: ListRow, state: RowState, active: bool) -> str:
    status = state.status
    if row.generator is not None:
        return state.connect_failure or ''
    if state.starting:
        return STARTING_DETAIL.format(url=display_address(row.url))
    if state.connecting:
        return CONNECTING_DETAIL.format(url=display_address(row.url))
    if state.connect_failure is not None:
        return state.connect_failure
    if status is not None and status.state == BackendState.UNREACHABLE:
        return state.launch_failure if state.launch_failure is not None else status.reason
    if state.restart_needed:
        return RESTART_DETAIL
    if needs_login(row, state, active):
        return LOGIN_REQUIRED_DETAIL
    return ''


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

    def end_connecting(self) -> None:
        """Ends every row's connecting state."""
        for state in self._states.values():
            state.connecting = False

    def mark_pending_installs(self, backends: list[SavedBackend]) -> None:
        """Shows each saved entry's unfinished install as stopped, unless IntraPaint is installing or starting it."""
        for entry in backends:
            state = self[entry.id]
            if state.install is None and not state.starting and pending_install(entry.install) is not None:
                state.install = InstallState(InstallPhase.STOPPED)

    def forget(self, key: str) -> None:
        """Drops everything known about a row, for a removed backend."""
        self._states.pop(key, None)
