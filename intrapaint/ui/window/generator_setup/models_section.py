"""The backend page's Models section: model folders, starter model downloads, and the scan for other installs' folders.

`BackendPage` builds one and calls `ModelsSection.show_row` on each refresh. Opening the section for a launchable
install scans this computer with `detect_local`, at most once until `forget_scan`, which runs when the window hides.
Folder changes go out through `folders_changed`, and the window saves them to the entry. Download requests go out
through `download_requested` and `cancel_download_requested`.
"""
from typing import Optional, Sequence

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
from sd_backend_client import DetectionResult

from intrapaint.controller.image_generation.backend_detection import detect_local, entry_install_path
from intrapaint.controller.image_generation.backend_install.install_manifest import StarterModel
from intrapaint.controller.image_generation.backend_install.model_folders import install_model_sources, \
    suggested_sources
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.window.generator_setup.backend_rows import ListRow
from intrapaint.ui.window.generator_setup.backend_row_state import RowState
from intrapaint.ui.window.generator_setup.model_folders_section import ModelFolders, models_summary
from intrapaint.ui.window.generator_setup.starter_model_downloads import StarterModelDownloads
from intrapaint.util.result_task import TaskRunner

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.models_section'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


DOWNLOADING_SUMMARY = _tr('Downloading {model}, {percent}%')


class ModelsSection(QObject):
    """Shows the selected row's model folders, checkpoint count and starter models, and scans for folders to
    suggest."""

    folders_changed = Signal(list)
    """The `model_folders` items the user chose, in order."""
    download_requested = Signal(object)
    """The `StarterModel` the user chose to download into the shown install."""
    cancel_download_requested = Signal()
    """The user cancelled the shown install's download."""

    def __init__(self, title: str, run: TaskRunner, starter_models: Sequence[StarterModel] = (),
                 parent: Optional[QObject] = None) -> None:
        """Builds the section, collapsed. `run` runs the folder scan off the main thread. A launchable install's
        section lists `starter_models` to download."""
        super().__init__(parent)
        self._run = run
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.folders = ModelFolders()
        self.folders.folders_changed.connect(self.folders_changed)
        layout.addWidget(self.folders)
        self.downloads = StarterModelDownloads(starter_models)
        self.downloads.download_requested.connect(self.download_requested)
        self.downloads.cancel_requested.connect(self.cancel_download_requested)
        layout.addWidget(self.downloads)
        self.section = PanelSection(title, body, expanded=False)
        self.section.expanded_changed.connect(held_weakly(self._expanded))
        self._row: Optional[ListRow] = None
        self._state = RowState()
        # What this computer's scan for model folders found since `forget_scan`, and whether it runs:
        self._scan: Optional[DetectionResult] = None
        self._scanning = False

    def show_row(self, row: ListRow, state: RowState) -> None:
        """Shows a row's folders, count and downloads, or hides the section for a row it doesn't apply to. Scans
        for folders if the section is open on a launchable install."""
        self._row = row
        self._state = state
        self.section.setVisible(row.generator is None and not row.is_pending)
        if row.generator is not None:
            return
        launchable = row.is_launchable
        install = None if row.entry is None else row.entry.install
        install_path = entry_install_path(row.entry) if launchable and row.entry is not None else None
        suggestions = None
        if launchable and self._scan is not None:
            assert install is not None
            suggestions = suggested_sources(self._scan, install_path, install_model_sources(install))
        count = state.checkpoint_count
        self.folders.show_backend(install, launchable, count, suggestions)
        self.downloads.show_install(install_path, state.download, state.download_failure)
        folder_count = 1 + len(install_model_sources(install)) if launchable and install is not None else None
        download = state.download
        self.section.set_summary(models_summary(count, folder_count) if download is None else
                                 DOWNLOADING_SUMMARY.format(model=download.model.name, percent=download.percent))
        if launchable and self.section.is_expanded():
            self._start_scan()

    def forget_scan(self) -> None:
        """Drops the scan's result, so the section scans again the next time it opens."""
        self._scan = None

    def _expanded(self, expanded: bool) -> None:
        if expanded:
            self._start_scan()

    def _start_scan(self) -> None:
        """Scans this computer for model folders to suggest, unless a scan ran since `forget_scan` or the shown row
        isn't launchable."""
        if self._row is None or not self._row.is_launchable or self._scan is not None or self._scanning:
            return
        self._scanning = True
        self._run(detect_local, held_weakly(self._apply_scan))

    def _apply_scan(self, result: DetectionResult) -> None:
        self._scanning = False
        self._scan = result
        if self._row is not None:
            self.show_row(self._row, self._state)
