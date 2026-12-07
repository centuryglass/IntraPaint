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
from sd_backend_client import ManagedState

from intrapaint.config.saved_backends import KIND_COMFYUI, SavedBackend
from intrapaint.controller.image_generation.backend_install.managed_comfyui import DEFAULT_READY_TIMEOUT_SECONDS, \
    INSTALL_LAUNCH_COMMAND_KEY, INSTALL_START_WITH_APP_KEY, INSTALL_STOP_ON_EXIT_KEY, ManagedComfyUI, WaitResult, \
    install_switch
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.util.main_thread import assert_main_thread

logger = logging.getLogger(__name__)

# How many of a launch's last output lines `launch_finished` carries:
LOG_TAIL_LINES = 5
# How many output lines `output` keeps per entry, for a backend window opened after the launch began:
LOG_KEEP_LINES = 1000

# Builds the `ManagedComfyUI` for an `install` dict, parented to the given object, or returns None if it can't be
# launched:
ManagedFactory = Callable[[Mapping[str, Any], QObject], Optional[ManagedComfyUI]]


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

    def __init__(self, parent: Optional[QObject] = None, managed_factory: ManagedFactory = ManagedComfyUI.from_install,
                 ready_timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS) -> None:
        """Holds no process until the first `launch`. Tests pass a `managed_factory` with a fake runner."""
        super().__init__(parent)
        self._managed_factory = managed_factory
        self._ready_timeout_seconds = ready_timeout_seconds
        self._managed: dict[str, ManagedComfyUI] = {}
        self._installs: dict[str, dict[str, Any]] = {}
        self._output: dict[str, deque[str]] = {}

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
        managed.start(self._ready_timeout_seconds)
        self.launch_started.emit(entry.id)
        return True

    def stop(self, entry_id: str) -> None:
        """Stops an entry's process if this class started it, ending its launch with `CANCELLED` if one is in
        progress."""
        assert_main_thread('BackendLauncher.stop')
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
                managed.stop()

    def shutdown(self) -> None:
        """Stops, before returning, each process this class started whose install has "Stop on exit" on. For app
        quit."""
        assert_main_thread('BackendLauncher.shutdown')
        for entry_id, managed in self._managed.items():
            if (managed.is_running or managed.is_waiting) \
                    and install_switch(self._installs[entry_id], INSTALL_STOP_ON_EXIT_KEY):
                managed.stop_blocking()

    def _managed_for(self, entry: SavedBackend) -> Optional[ManagedComfyUI]:
        """Returns the entry's `ManagedComfyUI`, built on first use. A changed install rebuilds it unless it runs."""
        if entry.kind != KIND_COMFYUI or entry.install is None or INSTALL_LAUNCH_COMMAND_KEY not in entry.install:
            return None
        managed = self._managed.get(entry.id)
        if managed is not None and (self._installs[entry.id] == entry.install or managed.is_running
                                    or managed.is_waiting):
            return managed
        if managed is not None:
            self._discard(entry.id)
        managed = self._managed_factory(entry.install, self)
        if managed is None:
            return None
        self._managed[entry.id] = managed
        self._installs[entry.id] = dict(entry.install)
        managed.log_signal.connect(held_weakly(partial(self._on_log, entry.id)))
        managed.wait_result_signal.connect(held_weakly(partial(self._on_result, entry.id)))
        managed.state_signal.connect(held_weakly(partial(self._on_state, entry.id)))
        return managed

    def _discard(self, entry_id: str) -> None:
        managed = self._managed.pop(entry_id)
        self._installs.pop(entry_id)
        self._output.pop(entry_id, None)
        managed.setParent(None)
        managed.deleteLater()

    def _on_log(self, entry_id: str, line: str) -> None:
        self._output.setdefault(entry_id, deque(maxlen=LOG_KEEP_LINES)).append(line)
        self.log_line.emit(entry_id, line)

    def _on_state(self, entry_id: str, state: ManagedState) -> None:
        if state in (ManagedState.CRASHED, ManagedState.EXITED):
            logger.warning(f'Managed ComfyUI for backend {entry_id} ended: {state.name}')

    def _on_result(self, entry_id: str, result: WaitResult, message: str) -> None:
        if result == WaitResult.TIMED_OUT:
            self._managed[entry_id].stop()
        tail = self.output(entry_id)[-LOG_TAIL_LINES:]
        self.launch_finished.emit(entry_id, result, message, tail)
