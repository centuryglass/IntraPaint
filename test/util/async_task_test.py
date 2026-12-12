"""Tests that a started `AsyncTask` stays alive until its signals have been delivered."""
import weakref

from PySide6.QtCore import QCoreApplication, QObject, QThreadPool, Slot
from shiboken6 import isValid

from intrapaint.util.async_task import AsyncTask
from test.base_test_case import IntraPaintTestCase


class _FinishRecorder(QObject):
    """Records whether each `finish_signal` call it receives has a live sender."""

    def __init__(self) -> None:
        super().__init__()
        self.sender_valid: list[bool] = []

    @Slot()
    def record(self) -> None:
        """Records the sender's validity, which `sender()` reads from freed memory if the task was deleted."""
        sender = self.sender()
        self.sender_valid.append(sender is not None and isValid(sender))


class AsyncTaskTest(IntraPaintTestCase):
    """Tests `AsyncTask`'s lifetime once started."""

    def test_task_dropped_by_owner_lives_until_finish_delivered(self) -> None:
        """A task its owner drops right after `start` survives its worker, delivers `finish_signal` with a live
        sender, and is released afterwards."""
        recorder = _FinishRecorder()
        task = AsyncTask(lambda: None)
        task.finish_signal.connect(recorder.record)
        task_ref = weakref.ref(task)
        task.start()
        del task

        # waitForDone returns after the pool has deleted the task's runner, dropping the runner's reference.
        self.assertTrue(QThreadPool.globalInstance().waitForDone(10000))
        task = task_ref()
        self.assertIsNotNone(task)
        assert task is not None
        self.assertTrue(isValid(task))
        del task

        QCoreApplication.sendPostedEvents()
        self.assertEqual([True], recorder.sender_valid)
        self.assertIsNone(task_ref())
