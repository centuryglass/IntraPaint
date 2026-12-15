"""The backend page's Models section: its body, its summary, and the scan for other installs' model folders.

`GeneratorSetupWindow` builds one and calls `ModelsSection.show_row` on each refresh of the backend page. Opening the
section for a launchable install scans this computer with `detect_local`, at most once until `forget_scan`, which the
window calls when it hides. Folder changes go out through `folders_changed`, and the window saves them to the entry.
"""
from typing import Optional

from PySide6.QtCore import QObject, Signal
from sd_backend_client import DetectionResult

from intrapaint.controller.image_generation.backend_detection import detect_local, entry_install_path
from intrapaint.controller.image_generation.backend_install.model_folders import install_model_sources, \
    suggested_sources
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.window.backend_rows import ListRow
from intrapaint.ui.window.model_folders_section import ModelFolders, models_summary
from intrapaint.util.result_task import TaskRunner


class ModelsSection(QObject):
    """Shows the selected row's model folders and checkpoint count, and scans for folders to suggest."""

    folders_changed = Signal(list)
    """The `model_folders` items the user chose, in order."""

    def __init__(self, title: str, run: TaskRunner, parent: Optional[QObject] = None) -> None:
        """Builds the section, collapsed. `run` runs the folder scan off the main thread."""
        super().__init__(parent)
        self._run = run
        self.folders = ModelFolders()
        self.folders.folders_changed.connect(self.folders_changed)
        self.section = PanelSection(title, self.folders, expanded=False)
        self.section.expanded_changed.connect(held_weakly(self._expanded))
        self._row: Optional[ListRow] = None
        self._checkpoint_count: Optional[int] = None
        # What this computer's scan for model folders found since `forget_scan`, and whether it runs:
        self._scan: Optional[DetectionResult] = None
        self._scanning = False

    def show_row(self, row: ListRow, checkpoint_count: Optional[int]) -> None:
        """Shows a row's folders and count, or hides the section for a row it doesn't apply to. Scans for folders
        if the section is open on a launchable install."""
        self._row = row
        self._checkpoint_count = checkpoint_count
        self.section.setVisible(row.generator is None and not row.is_pending)
        if row.generator is not None:
            return
        launchable = row.is_launchable
        install = None if row.entry is None else row.entry.install
        suggestions = None
        if launchable and self._scan is not None:
            assert install is not None
            suggestions = suggested_sources(self._scan, entry_install_path(row.entry), install_model_sources(install))
        self.folders.show_backend(install, launchable, checkpoint_count, suggestions)
        folder_count = 1 + len(install_model_sources(install)) if launchable and install is not None else None
        self.section.set_summary(models_summary(checkpoint_count, folder_count))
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
            self.show_row(self._row, self._checkpoint_count)
