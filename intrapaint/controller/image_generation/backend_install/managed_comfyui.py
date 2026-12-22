"""Runs a ComfyUI install that IntraPaint launches itself, reporting its output and state as Qt signals.

`ManagedComfyUI` wraps one `sd_backend_client.ManagedComfyUI`, which owns the process: it spawns it, checks that it
serves, and stops only a process it started. The library blocks and calls back on its own threads, so this class runs
each blocking call in an `AsyncTask` and hands every callback to the main thread before emitting a signal.
"""
import logging
import os
import threading
import weakref
from dataclasses import dataclass
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Protocol, Sequence

from shiboken6 import isValid
from PySide6.QtCore import QObject, Signal, SignalInstance, Slot
from sd_backend_client import BackendLaunchError, BackendTimeoutError, LaunchCancelledError, ManagedState
from sd_backend_client import ManagedComfyUI as LibraryManagedComfyUI
# The library's own process launcher, so every spawn option it sets still applies to recorded processes:
from sd_backend_client.launch.managed_comfyui import _popen as _library_popen

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstalledBackend
from intrapaint.controller.image_generation.backend_install.process_records import ProcessRecords
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.main_thread import assert_main_thread, run_on_main_thread

logger = logging.getLogger(__name__)

DEFAULT_READY_TIMEOUT_SECONDS = 300.0
DEFAULT_STOP_GRACE_SECONDS = 10.0
# The grace period `stop_blocking` gives the process when IntraPaint quits, before killing it:
QUIT_STOP_GRACE_SECONDS = 3.0

# Keys of the `install` dict a saved backend entry holds for an install on this computer. An install IntraPaint can
# launch has every key. One it can't, such as a WebUI or another app's ComfyUI, has only the path and owner:
INSTALL_PATH_KEY = 'path'
INSTALL_LAUNCH_COMMAND_KEY = 'launch_command'
INSTALL_PORT_KEY = 'port'
INSTALL_OWNER_KEY = 'owner'
"""An `InstallOwner` value, or for an install another app manages, that app's `sd_backend_client.InstallOwner`
value."""
INSTALL_EXTRA_ARGS_KEY = 'extra_args'
"""Optional arguments the user added, passed after the launch command. Detection never writes them."""
# A boolean switch in the same dict. A missing or non-bool value reads as on (`install_switch`):
INSTALL_START_WITH_APP_KEY = 'start_with_intrapaint'
"""Whether IntraPaint starts the install at startup when its backend doesn't answer."""
INSTALL_PENDING_KEY = 'pending_install'
"""An install IntraPaint started and hasn't finished: a dict of the engine id, target folder, accelerator and
starter model (`pending_install_dict`). An entry with it has no launch command, so nothing launches it until the
install succeeds and `completed_install` drops it."""
# The model folders of other installs, `model_folders.INSTALL_MODEL_FOLDERS_KEY`, are the remaining optional key.

_PENDING_ENGINE_KEY = 'engine'
_PENDING_TARGET_KEY = 'target'
_PENDING_ACCELERATOR_KEY = 'accelerator'
# Optional:
_PENDING_STARTER_MODEL_KEY = 'starter_model'

INSTALL_FOLDER_NAME = 'comfyui'
"""The folder under `AppConfig.BACKEND_INSTALL_DIR` a new install goes in. Later ones add `-2`, `-3`..."""
FIRST_INSTALL_PORT = 8188


class InstallOwner(Enum):
    """Who put a launchable install on disk, stored under `INSTALL_OWNER_KEY`."""
    INTRAPAINT = 'intrapaint'
    """IntraPaint installed it, under `AppConfig.BACKEND_INSTALL_DIR`, and may update or remove it."""
    USER = 'user'
    """The user installed it. IntraPaint only launches it."""


class WaitResult(Enum):
    """How a `ManagedComfyUI.start` or `ManagedComfyUI.wait_until_ready` call ended."""
    READY = 'ready'
    FAILED = 'failed'
    """The process exited or failed to launch, wasn't running, or another ComfyUI already answers on the port."""
    TIMED_OUT = 'timed_out'
    """The process is still running, in the `STARTING` state."""
    CANCELLED = 'cancelled'
    """`ManagedComfyUI.cancel_wait` or `ManagedComfyUI.stop` ended the wait."""


class ManagedRunner(Protocol):
    """The part of the library's `ManagedComfyUI` this class uses. Tests replace it through `runner_factory`."""

    @property
    def url(self) -> str:
        """The URL the server answers at once ready."""

    def start(self) -> None:
        """Launch the process without waiting for it to serve. Blocks for a health check."""

    def wait_until_ready(self, timeout: float = ..., cancel: Optional[threading.Event] = None) -> None:
        """Block until the process serves, raising the library's launch, timeout or cancellation error."""

    def stop(self, grace_seconds: float = ...) -> None:
        """Stop the process, blocking until it ends."""


# Takes the launch command, working directory, port, the `on_log` and `on_state` keyword callbacks and the
# `extra_model_paths_configs` keyword list, and the `process_factory` keyword when the process is recorded:
RunnerFactory = Callable[..., ManagedRunner]

_EXITED_STATES = (ManagedState.STOPPED, ManagedState.EXITED, ManagedState.CRASHED)


class _RecordingProcessFactory:
    """The library runner's `process_factory`: launches the process with the library's launcher and records it in
    `ProcessRecords`, so a later IntraPaint can stop it if this one dies. Runs on the launch task's thread."""

    def __init__(self, records: ProcessRecords, port: int) -> None:
        self._records = records
        self._port = port
        self.pid: Optional[int] = None
        """The pid of the latest process launched, until `ManagedComfyUI` deletes its record."""

    def __call__(self, command: list[str], cwd: str, env: dict[str, str]) -> Any:
        process = _library_popen(command, cwd, env)
        pid = getattr(process, 'pid', None)
        if isinstance(pid, int):
            self.pid = pid
            self._records.add(pid, self._port)
        return process


def install_dict(path: str, launch_command: Sequence[str], port: int, owner: InstallOwner,
                 start_with_app: bool = True) -> dict[str, Any]:
    """Return the `install` dict a saved backend entry stores for a launchable install."""
    return {
        INSTALL_PATH_KEY: path,
        INSTALL_LAUNCH_COMMAND_KEY: list(launch_command),
        INSTALL_PORT_KEY: port,
        INSTALL_OWNER_KEY: owner.value,
        INSTALL_START_WITH_APP_KEY: start_with_app
    }


def install_extra_args(install: Mapping[str, Any]) -> list[str]:
    """Return an `install` dict's extra arguments, or [] if it has none or they aren't a list of strings."""
    extra_args = install.get(INSTALL_EXTRA_ARGS_KEY, [])
    if not isinstance(extra_args, list) or not all(isinstance(arg, str) for arg in extra_args):
        logger.warning(f'Ignoring malformed extra arguments of a ComfyUI install: {extra_args}')
        return []
    return list(extra_args)


def install_switch(install: Mapping[str, Any], key: str) -> bool:
    """Return a boolean switch of an `install` dict, which is on unless stored as `False`."""
    return install.get(key) is not False


@dataclass(frozen=True)
class PendingInstall:
    """What `INSTALL_PENDING_KEY` records: enough to plan the install again and resume it."""
    engine_id: str
    target_dir: Path
    accelerator: Accelerator
    starter_model_id: Optional[str] = None
    """The ID of the starter model to download once the install succeeds, or None for no model."""


def pending_install_dict(pending: PendingInstall) -> dict[str, str]:
    """Returns the value `INSTALL_PENDING_KEY` stores for an install, which `pending_install` reads back."""
    stored = {_PENDING_ENGINE_KEY: pending.engine_id, _PENDING_TARGET_KEY: str(pending.target_dir),
              _PENDING_ACCELERATOR_KEY: pending.accelerator.value}
    if pending.starter_model_id is not None:
        stored[_PENDING_STARTER_MODEL_KEY] = pending.starter_model_id
    return stored


def pending_install(install: Optional[Mapping[str, Any]]) -> Optional[PendingInstall]:
    """Returns an `install` dict's unfinished install, or None if it has none or it is malformed, logging a warning
    for a malformed one. A malformed starter model ID only reads as None, with a warning."""
    if install is None or INSTALL_PENDING_KEY not in install:
        return None
    pending = install[INSTALL_PENDING_KEY]
    values = [pending.get(key) for key in (_PENDING_ENGINE_KEY, _PENDING_TARGET_KEY, _PENDING_ACCELERATOR_KEY)] \
        if isinstance(pending, dict) else []
    if len(values) == 0 or not all(isinstance(value, str) and value for value in values) \
            or values[2] not in {accelerator.value for accelerator in Accelerator}:
        logger.warning(f'Ignoring malformed pending install: {pending!r}')
        return None
    starter_model_id = pending.get(_PENDING_STARTER_MODEL_KEY)
    if starter_model_id is not None and (not isinstance(starter_model_id, str) or starter_model_id == ''):
        logger.warning(f'Ignoring malformed starter model of a pending install: {starter_model_id!r}')
        starter_model_id = None
    return PendingInstall(values[0], Path(values[1]), Accelerator(values[2]), starter_model_id)


def new_install_dict(pending: PendingInstall, port: int) -> dict[str, Any]:
    """Returns the `install` dict of an entry whose install IntraPaint is starting: its folder, owner, port and
    `INSTALL_PENDING_KEY`, with no launch command."""
    return {
        INSTALL_PATH_KEY: str(pending.target_dir),
        INSTALL_PORT_KEY: port,
        INSTALL_OWNER_KEY: InstallOwner.INTRAPAINT.value,
        INSTALL_PENDING_KEY: pending_install_dict(pending)
    }


def completed_install(install: Mapping[str, Any], installed: InstalledBackend) -> dict[str, Any]:
    """Returns a pending entry's `install` dict once its install succeeded: `install_dict`'s keys for what was
    installed, the entry's other values such as model folders, and no `INSTALL_PENDING_KEY`."""
    port = install.get(INSTALL_PORT_KEY)
    completed = {key: value for key, value in install.items() if key != INSTALL_PENDING_KEY}
    completed.update(install_dict(str(installed.path), installed.launch_command,
                                  port if isinstance(port, int) else FIRST_INSTALL_PORT, InstallOwner.INTRAPAINT))
    if INSTALL_START_WITH_APP_KEY in install:
        completed[INSTALL_START_WITH_APP_KEY] = install[INSTALL_START_WITH_APP_KEY]
    return completed


def _install_folders(installs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Returns the folders saved installs use: each install's path and each pending install's target."""
    folders = []
    for install in installs:
        pending = pending_install(install)
        for path in (install.get(INSTALL_PATH_KEY), None if pending is None else str(pending.target_dir)):
            if isinstance(path, str) and path:
                folders.append(os.path.normcase(os.path.abspath(path)))
    return folders


def next_install_dir(installs: Iterable[Mapping[str, Any]], install_root: Path) -> Path:
    """Returns the folder under `install_root` a new install goes in: `INSTALL_FOLDER_NAME`, or the first of
    `INSTALL_FOLDER_NAME-2`, `-3`... that no saved install uses or lies inside.

    A folder that exists but no saved install uses is returned, and the engine repairs or skips what it holds.
    """
    used = _install_folders(installs)
    number = 1
    while True:
        folder = install_root / (INSTALL_FOLDER_NAME if number == 1 else f'{INSTALL_FOLDER_NAME}-{number}')
        normalized = os.path.normcase(os.path.abspath(folder))
        if not any(path == normalized or path.startswith(normalized + os.sep) for path in used):
            return folder
        number += 1


def next_install_port(installs: Iterable[Mapping[str, Any]]) -> int:
    """Returns `FIRST_INSTALL_PORT`, or the next port above it that no saved install uses."""
    used = {install.get(INSTALL_PORT_KEY) for install in installs}
    port = FIRST_INSTALL_PORT
    while port in used:
        port += 1
    return port


def _forward_log(managed_ref: 'weakref.ref[ManagedComfyUI]', line: str) -> None:
    """Emit `line` on the main thread, unless its `ManagedComfyUI` is gone by then. Runs on any thread."""
    run_on_main_thread(lambda: _deliver(managed_ref, lambda managed: managed.log_signal.emit(line)))


def _forward_state(managed_ref: 'weakref.ref[ManagedComfyUI]', state: ManagedState) -> None:
    """Apply `state` on the main thread, unless its `ManagedComfyUI` is gone by then. Runs on any thread."""
    run_on_main_thread(lambda: _deliver(managed_ref, lambda managed: managed.set_state(state)))


def _deliver(managed_ref: 'weakref.ref[ManagedComfyUI]', action: Callable[['ManagedComfyUI'], None]) -> None:
    managed = managed_ref()
    if managed is not None and isValid(managed):
        action(managed)


def _launch(runner: ManagedRunner, start_first: bool, timeout_seconds: float, cancel: threading.Event,
            stop: threading.Event, stop_grace_seconds: float, result_signal: SignalInstance) -> None:
    """Start the process if `start_first`, wait for it to serve, and emit a `WaitResult` and a message. Blocks.

    A stop requested while `runner.start` was still checking the port finds no process to stop, so the process that
    `start` then launches is stopped here.
    """
    try:
        if start_first:
            runner.start()
        runner.wait_until_ready(timeout_seconds, cancel=cancel)
        result_signal.emit(WaitResult.READY, '')
    except BackendLaunchError as err:
        result_signal.emit(WaitResult.FAILED, str(err))
    except BackendTimeoutError as err:
        result_signal.emit(WaitResult.TIMED_OUT, str(err))
    except LaunchCancelledError as err:
        if stop.is_set():
            runner.stop(stop_grace_seconds)
        result_signal.emit(WaitResult.CANCELLED, str(err))


class _LaunchTask(AsyncTask):
    result_signal = Signal(WaitResult, str)

    def signals(self) -> list[SignalInstance]:
        return [self.result_signal]


class ManagedComfyUI(QObject):
    """One ComfyUI install on disk, run as a child process serving on the local machine.

    `start` launches the process and waits for it to serve, emitting `wait_result_signal` once. The library's
    `ManagedState` describes the process: `STARTING` once launched, `READY` once serving, and `EXITED` or `CRASHED` if
    it ends without `stop`. Public methods run on the main thread, and signals are emitted there. Destroying a running
    instance leaves its process running, so the owner calls `stop_blocking` before quitting.
    """

    log_signal = Signal(str)
    """One line of output, without terminal escape sequences."""
    state_signal = Signal(ManagedState)
    wait_result_signal = Signal(WaitResult, str)
    """How a `start` or `wait_until_ready` call ended, and the library's message for any result but `READY`."""

    def __init__(self, launch_command: Sequence[str], install_path: str, port: int, parent: Optional[QObject] = None,
                 runner_factory: RunnerFactory = LibraryManagedComfyUI,
                 stop_grace_seconds: float = DEFAULT_STOP_GRACE_SECONDS,
                 extra_model_paths_configs: Sequence[str] = (),
                 process_records: Optional[ProcessRecords] = None) -> None:
        """Set up the install to run, without starting it.

        Parameters
        ----------
        launch_command: Sequence[str]
            The interpreter, the entry point and any arguments, such as `DetectedInstall.launch_command`. The library
            replaces any `--port` or `--listen` in it.
        install_path: str
            The install's folder, which is the process's working directory.
        port: int
            The local port the server listens on.
        runner_factory: RunnerFactory
            Creates the process runner. Tests replace the library's `ManagedComfyUI` here.
        extra_model_paths_configs: Sequence[str]
            Extra model paths files ComfyUI reads, such as `BackendLauncher` writes from an entry's model folders.
        process_records: Optional[ProcessRecords]
            Where to record each process launched, until it ends. Without it, the runner launches processes itself
            and nothing records them.

        Raises
        ------
        ValueError
            If `launch_command` is empty or `port` is out of range.
        """
        super().__init__(parent)
        self_ref = weakref.ref(self)
        self._records = process_records
        self._recorder: Optional[_RecordingProcessFactory] = None
        recording: dict[str, Any] = {}
        if process_records is not None:
            self._recorder = _RecordingProcessFactory(process_records, port)
            recording['process_factory'] = self._recorder
        # The callbacks hold only a weak reference, so the runner doesn't keep this QObject in a reference cycle:
        self._runner = runner_factory(launch_command, install_path, port, on_log=partial(_forward_log, self_ref),
                                      on_state=partial(_forward_state, self_ref),
                                      extra_model_paths_configs=list(extra_model_paths_configs), **recording)
        self._stop_grace_seconds = stop_grace_seconds
        self._state = ManagedState.STOPPED
        self._launch_task: Optional[_LaunchTask] = None
        self._cancel: Optional[threading.Event] = None
        self._stop: Optional[threading.Event] = None
        self._stop_tasks: list[AsyncTask] = []

    @staticmethod
    def from_install(install: Mapping[str, Any], parent: Optional[QObject] = None,
                     extra_model_paths_configs: Sequence[str] = (),
                     process_records: Optional[ProcessRecords] = None,
                     runner_factory: RunnerFactory = LibraryManagedComfyUI) -> Optional['ManagedComfyUI']:
        """Return the install a saved backend entry's `install` dict describes, or `None` if it can't be launched.
        `extra_model_paths_configs` are passed to ComfyUI, and each process launched is recorded in
        `process_records`."""
        launch_command = install.get(INSTALL_LAUNCH_COMMAND_KEY)
        path = install.get(INSTALL_PATH_KEY)
        port = install.get(INSTALL_PORT_KEY)
        if not isinstance(launch_command, list) or not all(isinstance(arg, str) for arg in launch_command) \
                or not isinstance(path, str) or not isinstance(port, int) or isinstance(port, bool):
            logger.warning(f'Ignoring a ComfyUI install entry that cannot be launched: {dict(install)}')
            return None
        try:
            return ManagedComfyUI(launch_command + install_extra_args(install), path, port, parent, runner_factory,
                                  extra_model_paths_configs=extra_model_paths_configs,
                                  process_records=process_records)
        except ValueError as err:
            logger.warning(f'Ignoring a ComfyUI install entry that cannot be launched: {err}')
            return None

    @property
    def state(self) -> ManagedState:
        """The process's state, as of the last `state_signal`."""
        return self._state

    @property
    def is_running(self) -> bool:
        """Whether this instance's process is running, in the `STARTING` or `READY` state."""
        return self._state in (ManagedState.STARTING, ManagedState.READY)

    @property
    def is_waiting(self) -> bool:
        """Whether a `start` or `wait_until_ready` call has yet to emit its result."""
        return self._launch_task is not None

    @property
    def url(self) -> str:
        """The URL the server answers at once ready."""
        return self._runner.url

    def start(self, timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS) -> None:
        """Launch the process and wait for it to serve, then emit `wait_result_signal` once.

        Does nothing while the process is running or a wait is in progress.
        """
        assert_main_thread('ManagedComfyUI.start')
        if self.is_running or self.is_waiting:
            return
        self._start_task(True, timeout_seconds)

    def wait_until_ready(self, timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS) -> None:
        """Wait again for a process still `STARTING`, such as after a timeout, then emit `wait_result_signal` once.

        Emits `READY` at once if already ready, and `FAILED` at once if not running. Does nothing while a wait is in
        progress.
        """
        assert_main_thread('ManagedComfyUI.wait_until_ready')
        if self.is_waiting:
            return
        if self._state == ManagedState.READY:
            self.wait_result_signal.emit(WaitResult.READY, '')
        elif self._state != ManagedState.STARTING:
            self.wait_result_signal.emit(WaitResult.FAILED, f'ComfyUI at {self.url} is not running')
        else:
            self._start_task(False, timeout_seconds)

    def cancel_wait(self) -> None:
        """Stop waiting for the process to serve, leaving it running. The wait then emits `CANCELLED`."""
        assert_main_thread('ManagedComfyUI.cancel_wait')
        if self._cancel is not None:
            self._cancel.set()

    def stop(self) -> None:
        """Stop the process in an `AsyncTask`, killing it if it hasn't exited after the grace period.

        Moves to `STOPPED`, and ends any wait in progress with `CANCELLED`. Does nothing if not running or waiting.
        """
        assert_main_thread('ManagedComfyUI.stop')
        if not self.is_running and not self.is_waiting:
            return
        self._request_stop()
        task = AsyncTask(partial(self._runner.stop, self._stop_grace_seconds))
        task.finish_signal.connect(self._stop_finished)
        self._stop_tasks.append(task)
        task.start()

    def stop_blocking(self, grace_seconds: float = QUIT_STOP_GRACE_SECONDS) -> None:
        """Stop the process before returning, killing it if it hasn't exited after `grace_seconds`. For app quit.

        Blocks the main thread for up to `grace_seconds` plus the kill. A `start` still checking the port when this
        runs stops the process it launches from its own task.
        """
        assert_main_thread('ManagedComfyUI.stop_blocking')
        self._request_stop()
        self._runner.stop(grace_seconds)
        # The state change that would delete the record reaches the main thread after the event loop has ended:
        self._remove_record()

    def set_state(self, state: ManagedState) -> None:
        """Record a state the library reported and emit `state_signal`. Only the runner's callbacks call this."""
        assert_main_thread('ManagedComfyUI.set_state')
        if state in _EXITED_STATES:
            self._remove_record()
        if state != self._state:
            self._state = state
            self.state_signal.emit(state)

    def _remove_record(self) -> None:
        if self._records is not None and self._recorder is not None and self._recorder.pid is not None:
            self._records.remove(self._recorder.pid)
            self._recorder.pid = None

    def _request_stop(self) -> None:
        if self._cancel is not None and self._stop is not None:
            self._stop.set()
            self._cancel.set()

    def _start_task(self, start_first: bool, timeout_seconds: float) -> None:
        cancel = threading.Event()
        stop = threading.Event()
        task = _LaunchTask(partial(_launch, self._runner, start_first, timeout_seconds, cancel, stop,
                                   self._stop_grace_seconds))
        task.result_signal.connect(self._launch_result)
        task.finish_signal.connect(self._launch_finished)
        self._launch_task = task
        self._cancel = cancel
        self._stop = stop
        task.start()

    @Slot(WaitResult, str)
    def _launch_result(self, result: WaitResult, message: str) -> None:
        if self.sender() is not self._launch_task:
            return
        self._release_launch()
        self.wait_result_signal.emit(result, message)

    @Slot()
    def _launch_finished(self) -> None:
        sender = self.sender()
        if isinstance(sender, _LaunchTask):
            sender.result_signal.disconnect(self._launch_result)
            sender.finish_signal.disconnect(self._launch_finished)
        if sender is self._launch_task:
            self._release_launch()

    @Slot()
    def _stop_finished(self) -> None:
        sender = self.sender()
        if isinstance(sender, AsyncTask) and sender in self._stop_tasks:
            sender.finish_signal.disconnect(self._stop_finished)
            self._stop_tasks.remove(sender)

    def _release_launch(self) -> None:
        self._launch_task = None
        self._cancel = None
        self._stop = None
