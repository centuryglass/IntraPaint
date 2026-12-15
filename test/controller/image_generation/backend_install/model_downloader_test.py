"""Tests `ModelDownloader` with an injected download function: what it downloads, what reaches its signals, and how
downloads end."""
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Optional
from unittest.mock import patch

import requests
from PySide6.QtCore import QCoreApplication, QThreadPool
from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.backend_install import worker_tasks
from intrapaint.controller.image_generation.backend_install.download import ChecksumMismatchError, \
    DownloadCancelledError, InsufficientDiskSpaceError
from intrapaint.controller.image_generation.backend_install.install_manifest import load_install_manifest
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress, DownloadResult, ModelDownloader, is_downloaded, starter_model_path
from intrapaint.util.async_task import AsyncTask
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

MODEL = load_install_manifest().models[0]


class FakeDownload:
    """Records each call, reports progress in quarters of the file, then raises `error` or writes the target."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.threads: list[threading.Thread] = []
        self.error: Optional[Callable[[], Exception]] = None
        self.block_until_cancelled = False
        self.running = threading.Event()

    def __call__(self, url: str, target: Path, sha256: str, *, expected_size: int,
                 progress: Callable[[int, Optional[int]], None], is_cancelled: Callable[[], bool]) -> Path:
        self.calls.append({'url': url, 'target': target, 'sha256': sha256, 'expected_size': expected_size})
        self.threads.append(threading.current_thread())
        self.running.set()
        if self.block_until_cancelled:
            while not is_cancelled():
                threading.Event().wait(0.01)
        for quarter in range(1, 5):
            if is_cancelled():
                raise DownloadCancelledError('cancelled')
            progress(expected_size * quarter // 4, expected_size)
            progress(expected_size * quarter // 4, expected_size)
        if self.error is not None:
            raise self.error()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'model')
        return target


class ModelDownloaderTest(IntraPaintTestCase):
    """Runs downloads with a fake download function. Most tests queue each task and run it on this thread."""

    def setUp(self) -> None:
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self._temp_dir.cleanup)
        self.install_path = str(Path(self._temp_dir.name) / 'ComfyUI')
        self.fake = FakeDownload()
        self.downloader = ModelDownloader(download=self.fake)
        self.events: list[tuple[Any, ...]] = []
        self.downloader.download_started.connect(lambda entry_id, model: self.events.append(('started', entry_id)))
        self.downloader.download_progress.connect(
            lambda entry_id, progress: self.events.append(('progress', entry_id, progress,
                                                           threading.current_thread() is threading.main_thread())))
        self.downloader.download_finished.connect(
            lambda entry_id, outcome: self.events.append(('finished', entry_id, outcome,
                                                          threading.current_thread() is threading.main_thread())))
        self.queued: list[AsyncTask] = []

    def tearDown(self) -> None:
        self.downloader.deleteLater()
        super().tearDown()

    def _queue_tasks(self) -> Any:
        return patch.object(AsyncTask, 'start', lambda task: self.queued.append(task))

    def _run_queued(self) -> None:
        while self.queued:
            self.queued.pop(0).run()

    def _download_queued(self) -> DownloadOutcome:
        with self._queue_tasks():
            self.assertTrue(self.downloader.download('entry', MODEL, self.install_path))
        self._run_queued()
        finished = [event for event in self.events if event[0] == 'finished']
        self.assertEqual(len(finished), 1)
        return finished[0][2]

    def test_downloads_into_the_install_checkpoints_folder(self) -> None:
        """The manifest's URL, checksum and size go to the download function, with a target in the install's own
        `models/checkpoints`."""
        self.assertFalse(is_downloaded(self.install_path, MODEL))
        outcome = self._download_queued()
        self.assertEqual(outcome, DownloadOutcome(MODEL, DownloadResult.SUCCEEDED))
        target = Path(self.install_path) / 'models' / 'checkpoints' / MODEL.file.file_name
        self.assertEqual(starter_model_path(self.install_path, MODEL), target)
        self.assertEqual(self.fake.calls, [{'url': MODEL.file.url, 'target': target, 'sha256': MODEL.file.sha256,
                                            'expected_size': MODEL.file.size}])
        self.assertTrue(is_downloaded(self.install_path, MODEL))
        self.assertFalse(self.downloader.is_downloading('entry'))

    def test_progress_once_per_percent(self) -> None:
        """Progress is emitted once per whole percent, however often the download reports, and `progress` follows
        it."""
        seen: list[Optional[DownloadProgress]] = []
        self.downloader.download_progress.connect(lambda entry_id, _progress: seen.append(
            self.downloader.progress(entry_id)))
        self._download_queued()
        reports = [event[2] for event in self.events if event[0] == 'progress']
        self.assertEqual([report.percent for report in reports], [25, 50, 75, 100])
        self.assertEqual(seen, reports)
        self.assertIsNone(self.downloader.progress('entry'))

    def test_signals_reach_the_main_thread(self) -> None:
        """The download runs on a worker thread, and its progress and outcome are emitted on the main thread."""
        self.assertTrue(self.downloader.download('entry', MODEL, self.install_path))
        QThreadPool.globalInstance().waitForDone()
        QCoreApplication.sendPostedEvents()
        self.assertIsNot(self.fake.threads[0], threading.main_thread())
        self.assertEqual([event[0] for event in self.events], ['started'] + ['progress'] * 4 + ['finished'])
        self.assertTrue(all(event[-1] for event in self.events[1:]))

    def test_one_download_per_entry(self) -> None:
        """A second download for an entry is refused while its first runs. Another entry's may start."""
        with self._queue_tasks():
            self.assertTrue(self.downloader.download('entry', MODEL, self.install_path))
            self.assertFalse(self.downloader.download('entry', MODEL, self.install_path))
            self.assertTrue(self.downloader.download('other', MODEL, self.install_path))
            self.assertEqual(self.downloader.progress('entry'), DownloadProgress(MODEL, 0, MODEL.file.size))
        self.assertEqual(len(self.queued), 2)

    def test_cancel(self) -> None:
        """A cancelled download ends as cancelled, and the entry can download again."""
        with self._queue_tasks():
            self.downloader.download('entry', MODEL, self.install_path)
            self.downloader.cancel('entry')
            self.downloader.cancel('other')
            self._run_queued()
            self.assertEqual(self.events[-1][2].result, DownloadResult.CANCELLED)
            self.assertTrue(self.downloader.download('entry', MODEL, self.install_path))

    def test_failures(self) -> None:
        """Each kind of download error ends with its own result and untranslated message."""
        cases: list[tuple[Callable[[], Exception], DownloadResult]] = [
            (lambda: ChecksumMismatchError('bad checksum'), DownloadResult.CHECKSUM_MISMATCH),
            (lambda: requests.HTTPError('404 Not Found'), DownloadResult.FAILED),
            (lambda: OSError('read-only'), DownloadResult.FAILED),
        ]
        for error, result in cases:
            with self.subTest(result=result):
                self.events.clear()
                self.fake.error = error
                outcome = self._download_queued()
                self.assertEqual((outcome.result, outcome.message), (result, str(error())))
                self.assertFalse(is_downloaded(self.install_path, MODEL))

    def test_unexpected_error_fails(self) -> None:
        """An error the download function doesn't raise on purpose still ends the download, as a failure naming
        it."""
        self.fake.error = lambda: RuntimeError('boom')
        with patch.object(worker_tasks.logger, 'exception'):
            outcome = self._download_queued()
        self.assertEqual((outcome.result, outcome.message), (DownloadResult.FAILED, 'RuntimeError: boom'))

    def test_no_space(self) -> None:
        """A full drive reports the bytes needed and free."""
        self.fake.error = lambda: InsufficientDiskSpaceError(2000, 1000)
        outcome = self._download_queued()
        self.assertEqual((outcome.result, outcome.required, outcome.available), (DownloadResult.NO_SPACE, 2000, 1000))

    def test_shutdown_cancels_and_waits(self) -> None:
        """Quitting cancels a running download and returns once it has stopped."""
        self.fake.block_until_cancelled = True
        self.downloader.download('entry', MODEL, self.install_path)
        self.assertTrue(self.fake.running.wait(5))
        self.downloader.shutdown()
        QThreadPool.globalInstance().waitForDone()
        QCoreApplication.sendPostedEvents()
        self.assertEqual(self.events[-1][2].result, DownloadResult.CANCELLED)
