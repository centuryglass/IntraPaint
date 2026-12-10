"""Runs blocking work on a worker thread and passes what it returns to a callback on the main thread.

Code that takes a `TaskRunner` lets tests pass one that runs the work in place.
"""
from functools import partial
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from intrapaint.util.async_task import AsyncTask

# Runs `work` off the main thread, then passes its result to the callback on the main thread:
TaskRunner = Callable[[Callable[[], Any], Callable[[Any], None]], None]


class _ResultTask(AsyncTask):
    """An `AsyncTask` that emits the value its work returns."""

    result_ready = Signal(object)

    def __init__(self, work: Callable[[], Any]) -> None:
        super().__init__(partial(_emit_result, work))

    def signals(self) -> list:
        """Passes `result_ready` to the work's wrapper."""
        return [self.result_ready]


def _emit_result(work: Callable[[], Any], result_signal) -> None:
    result_signal.emit(work())


class ResultTaskHolder(QObject):
    """Runs work in `AsyncTask`s, keeping each alive until it finishes. Its `run` method is a `TaskRunner`."""

    def __init__(self) -> None:
        super().__init__()
        self._tasks: set[_ResultTask] = set()

    def run(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        """Runs `work` on a worker thread, and `on_done` with its result on the main thread."""
        task = _ResultTask(work)
        self._tasks.add(task)
        task.result_ready.connect(on_done)
        task.finish_signal.connect(self._forget)
        task.start()

    def _forget(self) -> None:
        task = self.sender()
        if isinstance(task, _ResultTask):
            self._tasks.discard(task)
