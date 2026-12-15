"""Downloads starter models into managed installs off the main thread, one per saved entry, reporting progress as Qt
signals.

`GeneratorManager` owns it beside `BackendInstaller`, so a download keeps running while the backend window is closed,
and the window shows `progress` when it opens. Each download runs `download_file` in an `AsyncTask`, whose signals
carry the worker thread's reports to the main thread before this class emits anything.
"""
import logging
import threading
from dataclasses import dataclass
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Callable, Optional

import requests
from PySide6.QtCore import QObject, Signal, SignalInstance

from intrapaint.controller.image_generation.backend_install.download import ChecksumMismatchError, \
    DownloadCancelledError, DownloadError, InsufficientDiskSpaceError, download_file
from intrapaint.controller.image_generation.backend_install.install_manifest import StarterModel
from intrapaint.controller.image_generation.backend_install.model_folders import own_models_folder
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.main_thread import assert_main_thread

logger = logging.getLogger(__name__)

CHECKPOINTS_FOLDER = 'checkpoints'
# How long `shutdown` waits for each cancelled download to stop:
SHUTDOWN_WAIT_SECONDS = 15.0

DownloadFunction = Callable[..., Path]
"""Called like `download_file` with a URL, target and SHA-256 and the keywords `expected_size`, `progress` and
`is_cancelled`. `download_file` is the default; tests inject a fake."""


def starter_model_path(install_path: str, model: StarterModel) -> Path:
    """Returns where a starter model is saved in a managed install: its own `models/checkpoints` folder."""
    return own_models_folder(install_path) / CHECKPOINTS_FOLDER / model.file.file_name


def is_downloaded(install_path: str, model: StarterModel) -> bool:
    """Returns whether a starter model's file is in an install's checkpoints folder. Its checksum isn't read:
    `download_file` only puts a verified file there."""
    return starter_model_path(install_path, model).is_file()


@dataclass(frozen=True)
class DownloadProgress:
    """One progress report: the model, the bytes downloaded so far including resumed bytes, and the file's size."""
    model: StarterModel
    done: int
    total: int

    @property
    def percent(self) -> int:
        """Returns the downloaded share, in whole percent."""
        return min(100, self.done * 100 // max(1, self.total))


class DownloadResult(Enum):
    """How a download ended."""
    SUCCEEDED = 'succeeded'
    CANCELLED = 'cancelled'
    """`cancel` or `shutdown` stopped it. Its `.part` file is kept, so downloading the model again resumes it."""
    NO_SPACE = 'no_space'
    CHECKSUM_MISMATCH = 'checksum_mismatch'
    """The finished file didn't match the manifest's SHA-256, and was deleted."""
    FAILED = 'failed'
    """A network error, an HTTP error status, or a file error. `message` says which."""


@dataclass(frozen=True)
class DownloadOutcome:
    """How a download ended. `required` and `available` are set for `NO_SPACE`, and `message` is the untranslated
    error for anything but success."""
    model: StarterModel
    result: DownloadResult
    message: str = ''
    required: int = 0
    available: int = 0


class _DownloadTask(AsyncTask):
    """Runs one download, emitting progress at each whole percent and then the outcome from the worker thread."""

    progress_signal = Signal(object)
    outcome_signal = Signal(object)

    def __init__(self, download: DownloadFunction, model: StarterModel, target: Path,
                 cancel: threading.Event, done: threading.Event) -> None:
        super().__init__(partial(_run_download, download, model, target, cancel, done))

    def signals(self) -> list[SignalInstance]:
        """Passes the progress and outcome signals to the worker."""
        return [self.progress_signal, self.outcome_signal]


def _run_download(download: DownloadFunction, model: StarterModel, target: Path, cancel: threading.Event,
                  done: threading.Event, progress_signal: SignalInstance, outcome_signal: SignalInstance) -> None:
    """Downloads `model` to `target` and emits its outcome. Runs on the worker thread, and sets `done` once the
    download returns."""
    last_percent = -1

    def report(downloaded: int, _total: Optional[int]) -> None:
        nonlocal last_percent
        progress = DownloadProgress(model, downloaded, model.file.size)
        if progress.percent != last_percent:
            last_percent = progress.percent
            progress_signal.emit(progress)

    try:
        download(model.file.url, target, model.file.sha256, expected_size=model.file.size, progress=report,
                 is_cancelled=cancel.is_set)
        outcome = DownloadOutcome(model, DownloadResult.SUCCEEDED)
    except DownloadCancelledError as err:
        outcome = DownloadOutcome(model, DownloadResult.CANCELLED, str(err))
    except InsufficientDiskSpaceError as err:
        outcome = DownloadOutcome(model, DownloadResult.NO_SPACE, str(err), err.required, err.available)
    except ChecksumMismatchError as err:
        outcome = DownloadOutcome(model, DownloadResult.CHECKSUM_MISMATCH, str(err))
    except (DownloadError, requests.RequestException, OSError) as err:
        outcome = DownloadOutcome(model, DownloadResult.FAILED, str(err))
    except Exception as err:  # pylint: disable=broad-exception-caught
        # Any other error would end the worker silently, leaving the download shown as running forever:
        logger.exception('Model download failed unexpectedly')
        outcome = DownloadOutcome(model, DownloadResult.FAILED, f'{type(err).__name__}: {err}')
    finally:
        done.set()
    outcome_signal.emit(outcome)


@dataclass
class _Running:
    """One running download's task, its latest progress, and its cancel and done flags."""
    task: _DownloadTask
    cancel: threading.Event
    done: threading.Event
    progress: DownloadProgress


class ModelDownloader(QObject):
    """Runs starter model downloads keyed by saved entry id, at most one per entry. Public methods run on the main
    thread.

    `download` emits `download_started`, then `download_progress` at each whole percent, then one
    `download_finished`.
    """

    download_started = Signal(str, object)
    """The entry id and the `StarterModel` whose download began."""
    download_progress = Signal(str, object)
    """The entry id and a `DownloadProgress`."""
    download_finished = Signal(str, object)
    """The entry id and a `DownloadOutcome`."""

    def __init__(self, parent: Optional[QObject] = None, download: DownloadFunction = download_file) -> None:
        super().__init__(parent)
        self._download = download
        self._running: dict[str, _Running] = {}

    def is_downloading(self, entry_id: str) -> bool:
        """Returns whether an entry's download has yet to emit `download_finished`."""
        return entry_id in self._running

    def progress(self, entry_id: str) -> Optional[DownloadProgress]:
        """Returns the latest progress of an entry's running download, or None if none runs."""
        running = self._running.get(entry_id)
        return None if running is None else running.progress

    def download(self, entry_id: str, model: StarterModel, install_path: str) -> bool:
        """Starts downloading `model` into the checkpoints folder of the install at `install_path`, returning whether
        it began. Does nothing while the entry's last download still runs."""
        assert_main_thread('ModelDownloader.download')
        if entry_id in self._running:
            return False
        cancel = threading.Event()
        done = threading.Event()
        task = _DownloadTask(self._download, model, starter_model_path(install_path, model), cancel, done)
        task.progress_signal.connect(held_weakly(partial(self._on_progress, entry_id)))
        task.outcome_signal.connect(held_weakly(partial(self._on_outcome, entry_id)))
        self._running[entry_id] = _Running(task, cancel, done, DownloadProgress(model, 0, model.file.size))
        self.download_started.emit(entry_id, model)
        task.start()
        return True

    def cancel(self, entry_id: str) -> None:
        """Asks an entry's running download to stop. It ends with `DownloadResult.CANCELLED` after its next chunk."""
        running = self._running.get(entry_id)
        if running is not None:
            running.cancel.set()

    def shutdown(self) -> None:
        """Cancels every running download and waits for each to stop, up to `SHUTDOWN_WAIT_SECONDS` apiece. For app
        quit. Each keeps its `.part` file, so downloading the model again resumes it."""
        assert_main_thread('ModelDownloader.shutdown')
        for running in self._running.values():
            running.cancel.set()
        for entry_id, running in self._running.items():
            if not running.done.wait(SHUTDOWN_WAIT_SECONDS):
                logger.warning(f'The model download for backend {entry_id} did not stop in time')

    def _on_progress(self, entry_id: str, progress: DownloadProgress) -> None:
        running = self._running.get(entry_id)
        if running is None:
            return
        running.progress = progress
        self.download_progress.emit(entry_id, progress)

    def _on_outcome(self, entry_id: str, outcome: DownloadOutcome) -> None:
        self._running.pop(entry_id, None)
        if outcome.result not in (DownloadResult.SUCCEEDED, DownloadResult.CANCELLED):
            logger.warning(f'Downloading {outcome.model.id} for backend {entry_id} failed: {outcome.message}')
        self.download_finished.emit(entry_id, outcome)
