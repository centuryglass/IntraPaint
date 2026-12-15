"""Keyed worker tasks for backend installs and downloads: their cancel and done flags, outcomes, and stopping at quit.

`BackendInstaller` and `ModelDownloader` each run at most one `AsyncTask` per saved entry and keep them in a
`WorkerSet`. The main thread sets a task's `cancel` flag, the worker polls it, and `run_worker` sets `done` once the
work returns, before it emits the outcome, so `WorkerSet.cancel_all_and_wait` can wait for workers to stop.
"""
import logging
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional, TypeVar

from PySide6.QtCore import SignalInstance

from intrapaint.util.async_task import AsyncTask

logger = logging.getLogger(__name__)

_Outcome = TypeVar('_Outcome')


@dataclass(frozen=True)
class WorkerFlags:
    """One worker task's flags: `cancel` asks it to stop, and `done` is set once it has."""
    cancel: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)


def run_worker(work: Callable[[], _Outcome], unexpected: Callable[[str], _Outcome], flags: WorkerFlags,
               outcome_signal: SignalInstance) -> None:
    """Runs `work` on the worker thread and emits its outcome, setting `flags.done` first.

    `work` handles the errors it expects. Any other error is logged, and `unexpected` turns its description into a
    failed outcome, since an uncaught error would end the worker silently and leave the task shown as running.
    """
    try:
        outcome = work()
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.exception('Worker task failed unexpectedly')
        outcome = unexpected(f'{type(err).__name__}: {err}')
    finally:
        flags.done.set()
    outcome_signal.emit(outcome)


@dataclass
class _Worker:
    """A running task, which this holds so it isn't collected, and its flags."""
    task: AsyncTask
    flags: WorkerFlags


class WorkerSet:
    """The running worker tasks, at most one per key. Used on the main thread."""

    def __init__(self) -> None:
        self._workers: dict[str, _Worker] = {}

    def __contains__(self, key: str) -> bool:
        return key in self._workers

    def add(self, key: str, task: AsyncTask, flags: WorkerFlags) -> None:
        """Records a task that is about to start for `key`."""
        assert key not in self._workers, f'A worker already runs for {key}'
        self._workers[key] = _Worker(task, flags)

    def remove(self, key: str) -> None:
        """Forgets the task for `key` once its outcome arrives."""
        self._workers.pop(key, None)

    def cancel(self, key: str) -> None:
        """Asks the task for `key` to stop, if one runs."""
        worker: Optional[_Worker] = self._workers.get(key)
        if worker is not None:
            worker.flags.cancel.set()

    def cancel_all_and_wait(self, wait_seconds: float, on_timeout: Callable[[str], None]) -> None:
        """Cancels every task, then waits up to `wait_seconds` apiece for each to stop, calling `on_timeout` with the
        key of each that doesn't."""
        for worker in self._workers.values():
            worker.flags.cancel.set()
        for key, worker in self._workers.items():
            if not worker.flags.done.wait(wait_seconds):
                on_timeout(key)
