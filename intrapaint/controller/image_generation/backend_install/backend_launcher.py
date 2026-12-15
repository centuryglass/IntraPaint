"""Starts and stops the ComfyUI installs that saved backends describe, one `ManagedComfyUI` per saved entry.

`GeneratorManager` decides when to launch and loads the generator once a launch reports `READY`. This class only runs
the processes and reports on them by entry id. Every process it stops is one its `ManagedComfyUI` started, so a
backend the user started is never stopped.
"""
import logging
from collections import deque
from functools import partial
from typing import Any, Callable, Mapping, Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from sd_backend_client import ManagedState, write_extra_model_paths

from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
from intrapaint.controller.image_generation.backend_install.managed_comfyui import DEFAULT_READY_TIMEOUT_SECONDS, \
    INSTALL_LAUNCH_COMMAND_KEY, INSTALL_START_WITH_APP_KEY, INSTALL_STOP_ON_EXIT_KEY, ManagedComfyUI, WaitResult, \
    install_switch
from intrapaint.controller.image_generation.backend_install.model_folders import MODEL_PATHS_DIR, \
    delete_model_paths_file, install_model_sources, model_paths_file
from intrapaint.controller.image_generation.backend_install.process_records import ProcessRecords
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.util.main_thread import assert_main_thread

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.image_generation.backend_install.backend_launcher'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


MODEL_PATHS_ERROR = _tr('IntraPaint could not write the model folder list, so ComfyUI starts without those folders: '
                        '{error}')

# How many of a launch's last output lines `launch_finished` carries:
LOG_TAIL_LINES = 5
# How many output lines `output` keeps per entry, for a backend window opened after the launch began:
LOG_KEEP_LINES = 1000

# The `install` keys that change what quitting or startup does, not how the process runs:
_SWITCH_KEYS = (INSTALL_START_WITH_APP_KEY, INSTALL_STOP_ON_EXIT_KEY)

# Builds the `ManagedComfyUI` for an `install` dict, parented to the given object, passing ComfyUI the given extra
# model paths files and recording its processes in the given records, or returns None if it can't be launched:
ManagedFactory = Callable[[Mapping[str, Any], QObject, list[str], ProcessRecords], Optional[ManagedComfyUI]]


class BackendLauncher(QObject):
    """Runs the launchable installs of saved ComfyUI backends, keyed by saved entry id.

    `launch` emits `launch_started`, then one `launch_finished`. Public methods run on the main thread.
    """

    launch_started = Signal(str)
    """The entry id of a launch that began."""
    launch_finished = Signal(str, WaitResult, str, list)
    """The entry id, how the launch ended, the library's message for any result but `READY`, and the last
    `LOG_TAIL_LINES` output lines."""
    log_line = Signal(str, str)
    """The entry id and one line of its process's output."""
    running_changed = Signal(str, bool)
    """The entry id and whether its process now runs, when a process this class started begins or stops running."""

    def __init__(self, parent: Optional[QObject] = None, managed_factory: ManagedFactory = ManagedComfyUI.from_install,
                 ready_timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS,
                 model_paths_dir: str = MODEL_PATHS_DIR, process_records: Optional[ProcessRecords] = None) -> None:
        """Holds no process until the first `launch`. Tests pass a `managed_factory` with a fake runner.

        Each entry's model folders are written to its file in `model_paths_dir` when its process is built. Each
        process launched is recorded in `process_records`, by default the shared records folder.
        """
        super().__init__(parent)
        self._records = ProcessRecords() if process_records is None else process_records
        self._managed_factory = managed_factory
        self._model_paths_dir = model_paths_dir
        # Why an entry's model paths file couldn't be written, shown at the start of its next launch's output:
        self._model_paths_errors: dict[str, str] = {}
        self._ready_timeout_seconds = ready_timeout_seconds
        self._managed: dict[str, ManagedComfyUI] = {}
        self._installs: dict[str, dict[str, Any]] = {}
        self._output: dict[str, deque[str]] = {}
        self._running: dict[str, bool] = {}
        # Entries `restart` stopped, launched again once their process stops running:
        self._restarts: dict[str, SavedBackend] = {}

    @staticmethod
    def starts_with_app(entry: SavedBackend) -> bool:
        """Returns whether an entry's install has "Start with IntraPaint" on. An entry with no install has it off."""
        return entry.install is not None and install_switch(entry.install, INSTALL_START_WITH_APP_KEY)

    def is_launchable(self, entry: SavedBackend) -> bool:
        """Returns whether an entry is ComfyUI with an install this class can run, one with a launch command."""
        return self._managed_for(entry) is not None

    def is_starting(self, entry_id: str) -> bool:
        """Returns whether an entry's launch has yet to emit `launch_finished`."""
        managed = self._managed.get(entry_id)
        return managed is not None and managed.is_waiting

    def is_running(self, entry_id: str) -> bool:
        """Returns whether an entry's process, started by this class, is starting or serving."""
        managed = self._managed.get(entry_id)
        return managed is not None and managed.is_running

    def needs_restart(self, entry: SavedBackend) -> bool:
        """Returns whether an entry's process runs with other launch settings than its install has now. The "Start
        with IntraPaint" and "Stop on exit" switches are not launch settings."""
        managed = self._managed.get(entry.id)
        return managed is not None and managed.is_running and entry.install is not None \
            and _launch_settings(self._installs[entry.id]) != _launch_settings(entry.install)

    def update_install(self, entry: SavedBackend) -> None:
        """Takes the switches of an entry whose install changed, so quitting follows its "Stop on exit" even while
        its process runs. Launch settings apply at the next launch."""
        if entry.id in self._installs and entry.install is not None:
            self._installs[entry.id] = _with_switches(self._installs[entry.id], entry.install)

    def output(self, entry_id: str) -> list[str]:
        """Returns the last `LOG_KEEP_LINES` output lines of an entry's latest launch."""
        return list(self._output.get(entry_id, []))

    def launch(self, entry: SavedBackend) -> bool:
        """Starts an entry's install and waits for it to serve, returning whether a launch began.

        Does nothing and returns False if the entry can't be launched, or its process is already running or starting.
        """
        assert_main_thread('BackendLauncher.launch')
        managed = self._managed_for(entry)
        if managed is None or managed.is_running or managed.is_waiting:
            return False
        self._output[entry.id] = deque(maxlen=LOG_KEEP_LINES)
        if entry.id in self._model_paths_errors:
            self._on_log(entry.id, MODEL_PATHS_ERROR.format(error=self._model_paths_errors[entry.id]))
        managed.start(self._ready_timeout_seconds)
        self.launch_started.emit(entry.id)
        return True

    def restart(self, entry: SavedBackend) -> bool:
        """Stops an entry's running process, then launches it with the entry's install once it has stopped,
        returning whether a restart began. Does nothing while a launch is in progress."""
        assert_main_thread('BackendLauncher.restart')
        managed = self._managed.get(entry.id)
        if managed is None or not managed.is_running or managed.is_waiting:
            return False
        self._restarts[entry.id] = entry
        managed.stop()
        return True

    def stop(self, entry_id: str) -> None:
        """Stops an entry's process if this class started it, ending its launch with `CANCELLED` if one is in
        progress."""
        assert_main_thread('BackendLauncher.stop')
        self._restarts.pop(entry_id, None)
        managed = self._managed.get(entry_id)
        if managed is not None:
            managed.stop()

    def stop_other_launches(self, keep_id: str) -> None:
        """Stops every launch in progress except `keep_id`'s, leaving processes that already serve running."""
        assert_main_thread('BackendLauncher.stop_other_launches')
        for entry_id, managed in self._managed.items():
            if entry_id != keep_id and managed.is_waiting:
                managed.stop()

    def stop_others(self, keep_id: str = '') -> None:
        """Stops every process this class started except `keep_id`'s, ending any launch in progress with
        `CANCELLED`."""
        assert_main_thread('BackendLauncher.stop_others')
        for entry_id, managed in self._managed.items():
            if entry_id != keep_id:
                self._restarts.pop(entry_id, None)
                managed.stop()

    def stop_leftover_processes(self) -> None:
        """Stops each ComfyUI process an IntraPaint that has since exited launched and left running, before
        returning. For startup, before any backend is checked or launched.

        Such a process is never reused: its output pipe has no reader, so every generation it runs fails.
        """
        assert_main_thread('BackendLauncher.stop_leftover_processes')
        self._records.stop_leftovers()

    def shutdown(self) -> None:
        """Stops, before returning, each process this class started whose install has "Stop on exit" on. For app
        quit."""
        assert_main_thread('BackendLauncher.shutdown')
        self._restarts.clear()
        for entry_id, managed in self._managed.items():
            if (managed.is_running or managed.is_waiting) \
                    and install_switch(self._installs[entry_id], INSTALL_STOP_ON_EXIT_KEY):
                managed.stop_blocking()

    def _managed_for(self, entry: SavedBackend) -> Optional[ManagedComfyUI]:
        """Returns the entry's `ManagedComfyUI`, built on first use. A changed install rebuilds it unless it runs."""
        if entry.kind != KIND_COMFYUI or entry.install is None or INSTALL_LAUNCH_COMMAND_KEY not in entry.install:
            return None
        managed = self._managed.get(entry.id)
        if managed is not None and (_launch_settings(self._installs[entry.id]) == _launch_settings(entry.install)
                                    or managed.is_running or managed.is_waiting):
            self.update_install(entry)
            return managed
        if managed is not None:
            self._discard(entry.id)
        managed = self._managed_factory(entry.install, self, self._write_model_paths(entry.id, entry.install),
                                        self._records)
        if managed is None:
            return None
        self._managed[entry.id] = managed
        self._installs[entry.id] = dict(entry.install)
        managed.log_signal.connect(held_weakly(partial(self._on_log, entry.id)))
        managed.wait_result_signal.connect(held_weakly(partial(self._on_result, entry.id)))
        managed.state_signal.connect(held_weakly(partial(self._on_state, entry.id)))
        return managed

    def _write_model_paths(self, entry_id: str, install: Mapping[str, Any]) -> list[str]:
        """Writes an entry's model folders to its model paths file and returns the files to pass ComfyUI. With no
        folders, deletes the file and returns none."""
        self._model_paths_errors.pop(entry_id, None)
        sources = install_model_sources(install)
        if len(sources) == 0:
            delete_model_paths_file(entry_id, self._model_paths_dir)
            return []
        path = model_paths_file(entry_id, self._model_paths_dir)
        try:
            write_extra_model_paths(path, sources)
        except (OSError, ValueError) as err:
            logger.warning(f'Could not write the model paths file of backend {entry_id}: {err}')
            self._model_paths_errors[entry_id] = str(err)
            return []
        return [path]

    def _discard(self, entry_id: str) -> None:
        managed = self._managed.pop(entry_id)
        self._installs.pop(entry_id)
        self._output.pop(entry_id, None)
        self._running.pop(entry_id, None)
        managed.setParent(None)
        managed.deleteLater()

    def _on_log(self, entry_id: str, line: str) -> None:
        self._output.setdefault(entry_id, deque(maxlen=LOG_KEEP_LINES)).append(line)
        self.log_line.emit(entry_id, line)

    def _on_state(self, entry_id: str, state: ManagedState) -> None:
        if state in (ManagedState.CRASHED, ManagedState.EXITED):
            logger.warning(f'Managed ComfyUI for backend {entry_id} ended: {state.name}')
        managed = self._managed.get(entry_id)
        if managed is None:
            return
        running = managed.is_running
        if running != self._running.get(entry_id, False):
            self._running[entry_id] = running
            self.running_changed.emit(entry_id, running)
        if not running and not managed.is_waiting and entry_id in self._restarts:
            self.launch(self._restarts.pop(entry_id))

    def _on_result(self, entry_id: str, result: WaitResult, message: str) -> None:
        if result == WaitResult.TIMED_OUT:
            self._managed[entry_id].stop()
        tail = self.output(entry_id)[-LOG_TAIL_LINES:]
        self.launch_finished.emit(entry_id, result, message, tail)


def _launch_settings(install: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the parts of an `install` dict that change how its process runs."""
    return {key: value for key, value in install.items() if key not in _SWITCH_KEYS}


def _with_switches(install: Mapping[str, Any], switches_from: Mapping[str, Any]) -> dict[str, Any]:
    """Returns `install` with the switches of `switches_from`."""
    updated = _launch_settings(install)
    updated.update({key: switches_from[key] for key in _SWITCH_KEYS if key in switches_from})
    return updated
