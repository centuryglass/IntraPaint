"""Fake ComfyUI processes for tests of code that launches saved backends' installs, with no process or wait."""
import threading
from typing import Any, Callable, Mapping, Optional, Sequence
from unittest.mock import patch

from PySide6.QtCore import QObject
from sd_backend_client import BackendLaunchError, LaunchCancelledError, ManagedState

from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
from intrapaint.controller.image_generation.backend_install import managed_comfyui
from intrapaint.controller.image_generation.backend_install.managed_comfyui import InstallOwner, ManagedComfyUI, \
    install_dict
from intrapaint.controller.image_generation.backend_install.process_records import ProcessRecords
from intrapaint.util.async_task import AsyncTask


class FakeRunner:
    """Stands in for the library's `ManagedComfyUI`. Tests set `wait_error` to make the wait fail. A launch error
    crashes the process, and any other error leaves it starting. `process_factory` is kept but never called, since it
    launches a real process."""

    def __init__(self, launch_command: list[str], cwd: str, port: int,
                 on_log: Callable[[str], None], on_state: Callable[[ManagedState], None],
                 extra_model_paths_configs: Sequence[str] = (),
                 process_factory: Optional[Callable[[list[str], str, dict[str, str]], Any]] = None) -> None:
        self.launch_command = launch_command
        self.process_factory = process_factory
        self.extra_model_paths_configs = list(extra_model_paths_configs)
        self.cwd = cwd
        self.port = port
        self.on_log = on_log
        self.on_state = on_state
        self.url = f'http://127.0.0.1:{port}'
        self.output: list[str] = []
        # A factory, so a raised error's traceback doesn't keep a finished task alive through the runner:
        self.wait_error: Optional[Callable[[], Exception]] = None
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        """Report `STARTING`, then each line of `output`."""
        self.started += 1
        self.on_state(ManagedState.STARTING)
        for line in self.output:
            self.on_log(line)

    def wait_until_ready(self, timeout: float = 0.0, cancel: Optional[threading.Event] = None) -> None:
        """Raise as the library does once `cancel` is set, raise `wait_error`, or report `READY`."""
        del timeout
        if cancel is not None and cancel.is_set():
            raise LaunchCancelledError('cancelled')
        if self.wait_error is not None:
            # Raised without binding a name, so the traceback's frame doesn't hold the error in a cycle:
            try:
                raise self.wait_error()
            except BackendLaunchError:
                self.on_state(ManagedState.CRASHED)
                raise
        self.on_state(ManagedState.READY)

    def stop(self, grace_seconds: float = 0.0) -> None:
        """Report `STOPPED`."""
        del grace_seconds
        self.stopped += 1
        self.on_state(ManagedState.STOPPED)


def launchable_entry(name: str, port: int, start_with_app: bool = True, stop_on_exit: bool = True) -> SavedBackend:
    """Returns a saved ComfyUI entry at a local port, with an install whose folder is `name`."""
    entry = SavedBackend.create(KIND_COMFYUI, f'http://127.0.0.1:{port}')
    entry.install = install_dict(name, ['python', 'main.py'], port, InstallOwner.INTRAPAINT, start_with_app,
                                 stop_on_exit)
    return entry


class FakeManagedProcesses:
    """Builds `ManagedComfyUI` instances with `FakeRunner`s, keyed by install folder, and runs their tasks on demand.

    `start` patches `AsyncTask.start` to queue every task, so tests run them with `run_tasks`, and runs main-thread
    handoffs at once. Call `stop` in `tearDown`.
    """

    def __init__(self) -> None:
        self.runners: dict[str, FakeRunner] = {}
        self.queued_tasks: list[AsyncTask] = []
        self._patches = [patch.object(AsyncTask, 'start', lambda task: self.queued_tasks.append(task)),
                         patch.object(managed_comfyui, 'run_on_main_thread', lambda fn: fn())]

    def start(self) -> None:
        """Applies the patches."""
        for active_patch in self._patches:
            active_patch.start()

    def stop(self) -> None:
        """Removes the patches and drops queued tasks."""
        for active_patch in self._patches:
            active_patch.stop()
        self.queued_tasks.clear()
        self.runners.clear()

    def factory(self, install: Mapping[str, Any], parent: QObject, extra_model_paths_configs: Sequence[str] = (),
                process_records: Optional[ProcessRecords] = None) -> Optional[ManagedComfyUI]:
        """A `BackendLauncher` managed factory that builds each install with a `FakeRunner`."""
        return ManagedComfyUI.from_install(install, parent, runner_factory=self._create_runner,
                                           extra_model_paths_configs=extra_model_paths_configs,
                                           process_records=process_records)

    def _create_runner(self, launch_command: list[str], cwd: str, port: int, **callbacks: Any) -> FakeRunner:
        runner = FakeRunner(launch_command, cwd, port, **callbacks)
        self.runners[cwd] = runner
        return runner

    def run_tasks(self) -> None:
        """Runs every queued task on this thread, in order, including tasks they queue."""
        while self.queued_tasks:
            self.queued_tasks.pop(0).run()


class FakeProcessTable:
    """Live processes by pid, each with an identity. Ending a process removes it unless it ignores the request."""

    def __init__(self, own_pid: int) -> None:
        self.own = own_pid
        self.processes: dict[int, str] = {own_pid: f'owner-{own_pid}'}
        self.ignores_request: set[int] = set()
        self.refuses_signal: set[int] = set()
        self.signals: list[tuple[int, bool]] = []
        self.time = 0.0

    def own_pid(self) -> int:
        """Returns the pid set as this process's."""
        return self.own

    def identity(self, pid: int) -> Optional[str]:
        """Returns a live process's identity."""
        return self.processes.get(pid)

    def end(self, pid: int, force: bool) -> None:
        """Records the signal, and removes the process unless it ignores a request to exit."""
        self.signals.append((pid, force))
        if pid in self.refuses_signal:
            raise PermissionError(f'cannot signal {pid}')
        if pid not in self.processes:
            raise ProcessLookupError(pid)
        if force or pid not in self.ignores_request:
            del self.processes[pid]

    def sleep(self, seconds: float) -> None:
        """Advances the fake clock."""
        self.time += seconds

    def clock(self) -> float:
        """Returns the fake clock."""
        return self.time

    def restart_owner(self, new_pid: int) -> None:
        """Ends this IntraPaint without stopping its children, and starts another one as `new_pid`."""
        del self.processes[self.own]
        self.own = new_pid
        self.processes[new_pid] = f'owner-{new_pid}'
