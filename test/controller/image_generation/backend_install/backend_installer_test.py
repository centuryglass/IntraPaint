"""Tests `BackendInstaller` with a fake engine: what reaches its signals, on which thread, and how installs end."""
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QThreadPool
from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.backend_install import backend_installer
from intrapaint.controller.image_generation.backend_install.backend_installer import BackendInstaller, \
    InstallOutcome, InstallResult
from intrapaint.controller.image_generation.backend_install.install_engine import InstallError, InstallProgress, \
    InstallStepId
from intrapaint.util.async_task import AsyncTask
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_install_engine import NVIDIA_PROFILE, FakeInstallEngine

app = QApplication.instance() or QApplication(sys.argv)


class BackendInstallerTest(IntraPaintTestCase):
    """Runs installs with a fake engine. Most tests queue each task and run it on this thread."""

    def setUp(self) -> None:
        super().setUp()
        self.engine = FakeInstallEngine()
        self.installer = BackendInstaller()
        self.plan = self.engine.plan(NVIDIA_PROFILE, Path('/installs/comfyui'))
        self.events: list[tuple[Any, ...]] = []
        self.installer.install_started.connect(lambda entry_id: self.events.append(('started', entry_id)))
        self.installer.install_progress.connect(
            lambda entry_id, progress: self.events.append(('progress', entry_id, progress,
                                                           threading.current_thread() is threading.main_thread())))
        self.installer.install_finished.connect(
            lambda entry_id, outcome: self.events.append(('finished', entry_id, outcome,
                                                          threading.current_thread() is threading.main_thread())))
        self.queued: list[AsyncTask] = []

    def tearDown(self) -> None:
        self.installer.deleteLater()
        super().tearDown()

    def _queue_tasks(self) -> Any:
        return patch.object(AsyncTask, 'start', lambda task: self.queued.append(task))

    def _run_queued(self) -> None:
        while self.queued:
            self.queued.pop(0).run()

    def _finished_outcome(self) -> InstallOutcome:
        finished = [event for event in self.events if event[0] == 'finished']
        self.assertEqual(len(finished), 1)
        return finished[0][2]

    def test_signals_reach_the_main_thread(self) -> None:
        """The engine runs on a worker thread, and every progress report and the outcome are emitted on the main
        thread."""
        self.assertTrue(self.installer.install('entry', self.engine, self.plan))
        QThreadPool.globalInstance().waitForDone()
        QCoreApplication.sendPostedEvents()
        self.assertIsNot(self.engine.run_threads[0], threading.main_thread())
        self.assertEqual([event[0] for event in self.events], ['started', 'progress', 'progress', 'finished'])
        self.assertTrue(all(event[-1] for event in self.events[1:]))
        self.assertEqual([event[2] for event in self.events[1:3]], self.engine.reports)

    def test_success(self) -> None:
        """A finished install reports what it installed, keeps its output lines, and no longer counts as running."""
        with self._queue_tasks():
            self.installer.install('entry', self.engine, self.plan)
        self.assertTrue(self.installer.is_installing('entry'))
        self.assertFalse(self.installer.install('entry', self.engine, self.plan))
        self._run_queued()
        outcome = self._finished_outcome()
        self.assertEqual(outcome.result, InstallResult.SUCCEEDED)
        assert outcome.installed is not None
        self.assertEqual(outcome.installed.path, Path('/installs/comfyui/ComfyUI'))
        self.assertFalse(self.installer.is_installing('entry'))
        self.assertEqual(self.installer.output('entry'), ['Resolved torch'])
        self.assertIsNone(self.installer.progress('entry'))

    def test_progress_while_running(self) -> None:
        """While an install runs, `progress` is its latest report."""
        progress: list[Any] = []
        self.installer.install_progress.connect(lambda entry_id, _report: progress.append(
            self.installer.progress(entry_id)))
        with self._queue_tasks():
            self.installer.install('entry', self.engine, self.plan)
        self._run_queued()
        self.assertEqual(progress, self.engine.reports)

    def test_failure(self) -> None:
        """An engine error ends the install with its step and untranslated message."""
        self.engine.error = lambda: InstallError(InstallStepId.INSTALL_COMFYUI, 'comfy exited with code 1')
        with self._queue_tasks():
            self.installer.install('entry', self.engine, self.plan)
        self._run_queued()
        self.assertEqual(self._finished_outcome(), InstallOutcome(InstallResult.FAILED, step=InstallStepId.INSTALL_COMFYUI,
                                                         message='comfy exited with code 1'))

    def test_unexpected_error_fails(self) -> None:
        """An error the engine doesn't wrap still ends the install, as a failure naming it."""
        self.engine.error = lambda: RuntimeError('boom')  # type: ignore[assignment,return-value]
        with self._queue_tasks(), patch.object(backend_installer.logger, 'exception'):
            self.installer.install('entry', self.engine, self.plan)
            self._run_queued()
        outcome = self._finished_outcome()
        self.assertEqual((outcome.result, outcome.message), (InstallResult.FAILED, 'RuntimeError: boom'))

    def test_cancel(self) -> None:
        """A cancelled install ends as cancelled, at the step it stopped in, and can run again."""
        with self._queue_tasks():
            self.installer.install('entry', self.engine, self.plan)
            self.installer.cancel('entry')
            self._run_queued()
            outcome = self._finished_outcome()
            self.assertEqual((outcome.result, outcome.step), (InstallResult.CANCELLED, InstallStepId.DOWNLOAD_UV))
            self.assertTrue(self.installer.install('entry', self.engine, self.plan))
            self.installer.cancel('other')

    def test_shutdown_cancels_and_waits(self) -> None:
        """Quitting cancels a running install and returns once the engine has stopped."""
        self.engine.block_until_cancelled = True
        self.installer.install('entry', self.engine, self.plan)
        self.assertTrue(self.engine.running.wait(5))
        self.installer.shutdown()
        QThreadPool.globalInstance().waitForDone()
        QCoreApplication.sendPostedEvents()
        self.assertEqual(self._finished_outcome().result, InstallResult.CANCELLED)

    def test_progress_after_finish_is_dropped(self) -> None:
        """A report delivered after its install ended emits nothing."""
        with self._queue_tasks():
            self.installer.install('entry', self.engine, self.plan)
        self._run_queued()
        count = len(self.events)
        self.installer._on_progress('entry', InstallProgress(InstallStepId.DOWNLOAD_UV, 1.0, None))  # pylint: disable=W0212
        self.assertEqual(len(self.events), count)
