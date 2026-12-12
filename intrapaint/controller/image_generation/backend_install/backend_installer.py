"""Runs backend installs off the main thread, one per saved entry, reporting their progress and output as Qt signals.

`GeneratorManager` owns it beside `BackendLauncher`, so an install keeps running while the backend window is closed,
and the window replays `output` and `progress` when it opens. Each install runs `InstallEngine.run` in an `AsyncTask`,
whose signals carry the engine's worker-thread callbacks to the main thread before this class emits anything.
"""
import logging
import threading
from collections import deque
from dataclasses import dataclass
from enum import Enum
from functools import partial
from typing import Optional

from PySide6.QtCore import QObject, Signal, SignalInstance

from intrapaint.controller.image_generation.backend_install.install_engine import InstallCancelledError, \
    InstallEngine, InstalledBackend, InstallError, InstallPlan, InstallProgress, InstallStepId
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.main_thread import assert_main_thread

logger = logging.getLogger(__name__)

# How many output lines `output` keeps per entry, for a backend window opened after the install began:
LOG_KEEP_LINES = 1000
# How long `shutdown` waits for each cancelled install to stop its process tree:
SHUTDOWN_WAIT_SECONDS = 15.0


class InstallResult(Enum):
    """How an install ended."""
    SUCCEEDED = 'succeeded'
    FAILED = 'failed'
    CANCELLED = 'cancelled'
    """`cancel` or `shutdown` stopped it. Running the same plan again resumes it."""


@dataclass(frozen=True)
class InstallOutcome:
    """How an install ended. `installed` is set on success. `step` and `message` say where and why an install
    failed or was cancelled, and the message is untranslated."""
    result: InstallResult
    installed: Optional[InstalledBackend] = None
    step: Optional[InstallStepId] = None
    message: str = ''


class _InstallTask(AsyncTask):
    """Runs one plan, emitting each progress report and then the outcome from the worker thread."""

    progress_signal = Signal(object)
    outcome_signal = Signal(object)

    def __init__(self, engine: InstallEngine, plan: InstallPlan, cancel: threading.Event,
                 done: threading.Event) -> None:
        super().__init__(partial(_run_install, engine, plan, cancel, done))

    def signals(self) -> list[SignalInstance]:
        """Passes the progress and outcome signals to the worker."""
        return [self.progress_signal, self.outcome_signal]


def _run_install(engine: InstallEngine, plan: InstallPlan, cancel: threading.Event, done: threading.Event,
                 progress_signal: SignalInstance, outcome_signal: SignalInstance) -> None:
    """Runs `plan` and emits its outcome. Runs on the worker thread, and sets `done` once the engine returns."""
    try:
        installed = engine.run(plan, progress_signal.emit, cancel.is_set)
        outcome = InstallOutcome(InstallResult.SUCCEEDED, installed)
    except InstallCancelledError as err:
        outcome = InstallOutcome(InstallResult.CANCELLED, step=err.step, message=str(err))
    except InstallError as err:
        outcome = InstallOutcome(InstallResult.FAILED, step=err.step, message=str(err))
    except Exception as err:  # pylint: disable=broad-exception-caught
        # Any other error would end the worker silently, leaving the install shown as running forever:
        logger.exception('Install failed unexpectedly')
        outcome = InstallOutcome(InstallResult.FAILED, message=f'{type(err).__name__}: {err}')
    finally:
        done.set()
    outcome_signal.emit(outcome)


@dataclass
class _Running:
    """One running install's task and its cancel and done flags."""
    task: _InstallTask
    cancel: threading.Event
    done: threading.Event


class BackendInstaller(QObject):
    """Runs installs keyed by saved entry id, at most one per entry. Public methods run on the main thread.

    `install` emits `install_started`, then `install_progress` for each report, then one `install_finished`.
    """

    install_started = Signal(str)
    """The entry id of an install that began."""
    install_progress = Signal(str, object)
    """The entry id and an `InstallProgress`."""
    install_finished = Signal(str, object)
    """The entry id and an `InstallOutcome`."""

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._running: dict[str, _Running] = {}
        self._output: dict[str, deque[str]] = {}
        self._progress: dict[str, InstallProgress] = {}

    def is_installing(self, entry_id: str) -> bool:
        """Returns whether an entry's install has yet to emit `install_finished`."""
        return entry_id in self._running

    def output(self, entry_id: str) -> list[str]:
        """Returns the last `LOG_KEEP_LINES` output lines of an entry's latest install."""
        return list(self._output.get(entry_id, []))

    def progress(self, entry_id: str) -> Optional[InstallProgress]:
        """Returns the latest progress report of an entry's running install, or None if it isn't running or hasn't
        reported."""
        return self._progress.get(entry_id) if entry_id in self._running else None

    def install(self, entry_id: str, engine: InstallEngine, plan: InstallPlan) -> bool:
        """Starts running `plan` for an entry, returning whether it began. Does nothing while the entry's last install
        still runs."""
        assert_main_thread('BackendInstaller.install')
        if entry_id in self._running:
            return False
        cancel = threading.Event()
        done = threading.Event()
        task = _InstallTask(engine, plan, cancel, done)
        task.progress_signal.connect(held_weakly(partial(self._on_progress, entry_id)))
        task.outcome_signal.connect(held_weakly(partial(self._on_outcome, entry_id)))
        self._running[entry_id] = _Running(task, cancel, done)
        self._output[entry_id] = deque(maxlen=LOG_KEEP_LINES)
        self._progress.pop(entry_id, None)
        self.install_started.emit(entry_id)
        task.start()
        return True

    def cancel(self, entry_id: str) -> None:
        """Asks an entry's running install to stop. It ends with `InstallResult.CANCELLED` once the engine notices."""
        running = self._running.get(entry_id)
        if running is not None:
            running.cancel.set()

    def shutdown(self) -> None:
        """Cancels every running install and waits for each engine to stop, up to `SHUTDOWN_WAIT_SECONDS` apiece. For
        app quit. The entries keep their pending install, so the next session offers to resume it."""
        assert_main_thread('BackendInstaller.shutdown')
        for running in self._running.values():
            running.cancel.set()
        for entry_id, running in self._running.items():
            if not running.done.wait(SHUTDOWN_WAIT_SECONDS):
                logger.warning(f'The install of backend {entry_id} did not stop in time')

    def _on_progress(self, entry_id: str, progress: InstallProgress) -> None:
        if entry_id not in self._running:
            return
        self._progress[entry_id] = progress
        if progress.line is not None:
            self._output[entry_id].append(progress.line)
        self.install_progress.emit(entry_id, progress)

    def _on_outcome(self, entry_id: str, outcome: InstallOutcome) -> None:
        self._running.pop(entry_id, None)
        self._progress.pop(entry_id, None)
        if outcome.result == InstallResult.FAILED:
            logger.warning(f'Installing backend {entry_id} failed: {outcome.message}')
        self.install_finished.emit(entry_id, outcome)
