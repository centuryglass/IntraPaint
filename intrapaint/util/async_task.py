"""Perform an async task in another thread."""
from functools import cache
from typing import Callable, Optional, TypeAlias

from PySide6.QtCore import QObject, Signal, QRunnable, QThreadPool, SignalInstance, Slot

from intrapaint.util.application_state import AppStateTracker, APP_STATE_LOADING
from intrapaint.util.main_thread import assert_main_thread

ThreadAction: TypeAlias = Callable[..., None]


class _TaskRunner(QRunnable):
    """Runs an AsyncTask in the global thread pool.

    Defined at module level: a class created inside `AsyncTask.start` is a reference cycle that keeps the task alive.
    """

    def __init__(self, task: 'AsyncTask') -> None:
        super().__init__()
        self._task = task

    def run(self) -> None:
        """Run the AsyncTask on the pool's thread."""
        self._task.run()


class _RunningTasks(QObject):
    """Holds each started `AsyncTask` until its `_released_signal` reaches the main thread.

    The task's queued `finish_signal` calls carry it as their sender, and Qt still delivers them after the sender is
    deleted, so a task freed before then crashes a slot that calls `sender()`.
    """

    def __init__(self) -> None:
        super().__init__()
        self._tasks: set[AsyncTask] = set()

    def hold(self, task: 'AsyncTask') -> None:
        """Keeps `task` alive until `release` receives its `_released_signal`."""
        self._tasks.add(task)

    @Slot()
    def release(self) -> None:
        """Drops the task that sent the signal being delivered."""
        task = self.sender()
        if isinstance(task, AsyncTask):
            self._tasks.discard(task)


@cache
def _running_tasks() -> _RunningTasks:
    """Returns the holder for started tasks, created on the first `AsyncTask.start` so it lives on the main thread."""
    return _RunningTasks()


class AsyncTask(QObject):
    """Run an async task in another thread.

    Must be constructed on the main thread; __init__ raises RuntimeError otherwise. Closures connected to its signals
    run on the main thread only because the AsyncTask object lives there. A started task stays alive until all its
    signals have been delivered, so its owner may drop it at any time.
    """
    finish_signal = Signal()
    _released_signal = Signal()
    """Emitted after `finish_signal`. Queued calls from one thread arrive in order, so `_RunningTasks.release` drops
    the task only after every `finish_signal` call has been delivered."""

    def __init__(self, action: ThreadAction, loading_state: Optional[AppStateTracker] = None) -> None:
        """Prepares `action` to run on a worker thread, first putting `loading_state` in `APP_STATE_LOADING`."""
        assert_main_thread('AsyncTask construction')
        super().__init__()
        self._action = action
        if QThreadPool.globalInstance().maxThreadCount() < 3:
            QThreadPool.globalInstance().setMaxThreadCount(3)
        if loading_state is not None:
            loading_state.set_app_state(APP_STATE_LOADING)

    def signals(self) -> list[SignalInstance]:
        """Return a list of Qt signals that will be passed to the worker."""
        return []

    def start(self):
        """Start the thread, holding the AsyncTask until its signals have all been delivered."""
        assert_main_thread('AsyncTask.start')
        running_tasks = _running_tasks()
        running_tasks.hold(self)
        self._released_signal.connect(running_tasks.release)
        QThreadPool.globalInstance().start(_TaskRunner(self))

    def run(self) -> None:
        """Run the action, passing in available signals and sending a finish signal on exit."""
        try:
            self._action(*self.signals())
            self.finish_signal.emit()
        finally:
            self._released_signal.emit()
