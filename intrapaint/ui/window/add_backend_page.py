"""The backend window's add page: the backends detection finds on this computer, and a server to connect to by address.

The page saves nothing. It reports a found backend the user chose with `found_chosen`, and the kind of server that
answered at the entered address with `server_detected`, and `GeneratorSetupWindow` saves and selects it, so every
`Cache.BACKENDS` write stays in the window. Detection runs through the window's task runner, and a scan of this
computer starts each time the page is shown.
"""
from functools import partial
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QPalette, QShowEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, \
    QVBoxLayout, QWidget

from intrapaint.controller.image_generation.backend_detection import FoundBackend, find_in_folder, \
    find_local_backends, probe_local_servers
from intrapaint.controller.image_generation.backend_status import DetectedBackend, detect_backend
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.window.backend_list_widgets import STRIP_MARGIN, dim_label, guide_link, heading_label
from intrapaint.ui.window.found_backends_card import FoundBackendsCard
from intrapaint.util.layout import add_layout
from intrapaint.util.result_task import TaskRunner

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.add_backend_page'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ADD_PAGE_TITLE = _tr('Set up AI image generation')
ADD_PAGE_TEXT = _tr('IntraPaint generates images with ComfyUI or Forge/A1111 running on this computer or another one.')
CONNECT_CARD_TITLE = _tr('Connect to a server')
CONNECT_BUTTON = _tr('Connect')
CONNECT_HINT = _tr('The kind is detected from the address.')
CONNECTING_TEXT = _tr('Connecting to {url}...')
CHOOSE_FOLDER_TITLE = _tr('Choose a ComfyUI, Forge or A1111 folder')
FOLDER_EMPTY_TEXT = _tr('No ComfyUI, Forge or A1111 install in {folder}.')
ADDRESS_PLACEHOLDER = 'http://192.168.1.20:8188'


def choose_folder(parent: QWidget) -> str:
    """Asks for a folder to look for an install in, returning '' if the user cancels. Tests replace it."""
    return QFileDialog.getExistingDirectory(parent, CHOOSE_FOLDER_TITLE)


class AddBackendPage(QWidget):
    """Lists the backends on this computer, and detects the kind of server at an address."""

    found_chosen = Signal(object)
    """A `FoundBackend` the user chose from the "Found on this computer" card."""
    server_detected = Signal(str, str)
    """The kind and URL of a server that answered at the address the user entered."""

    def __init__(self, task_runner: TaskRunner) -> None:
        """Builds the page, which runs detection through `task_runner`."""
        super().__init__()
        self._run = task_runner
        self._scanning = False
        self._connecting = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        layout.addWidget(heading_label(ADD_PAGE_TITLE))
        layout.addWidget(dim_label(ADD_PAGE_TEXT))
        self._found_card = FoundBackendsCard()
        self._found_card.chosen.connect(self.found_chosen)
        self._found_card.scan_requested.connect(self.scan_for_backends)
        self._found_card.choose_folder_requested.connect(self._choose_folder)
        layout.addWidget(self._found_card)
        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setAutoFillBackground(True)
        card.setBackgroundRole(QPalette.ColorRole.AlternateBase)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(STRIP_MARGIN + 4, STRIP_MARGIN + 2, STRIP_MARGIN + 4, STRIP_MARGIN + 2)
        title = QLabel(CONNECT_CARD_TITLE)
        title_font = title.font()
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        card_layout.addWidget(title)
        url_row = QHBoxLayout()
        self.url_field = QLineEdit()
        self.url_field.setPlaceholderText(ADDRESS_PLACEHOLDER)
        self.url_field.returnPressed.connect(self.connect_to_url)
        self._connect_button = QPushButton(CONNECT_BUTTON)
        set_button_weight(self._connect_button, ButtonWeight.PRIMARY)
        self._connect_button.clicked.connect(self.connect_to_url)
        url_row.addWidget(self.url_field, stretch=1)
        url_row.addWidget(self._connect_button)
        add_layout(card_layout, url_row)
        self._connect_message = dim_label(CONNECT_HINT)
        self._connect_message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(self._connect_message)
        layout.addWidget(card)
        layout.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(guide_link())
        footer.addStretch(1)
        add_layout(layout, footer)

    def found_card(self) -> FoundBackendsCard:
        """Returns the "Found on this computer" card."""
        return self._found_card

    def connect_message(self) -> str:
        """Returns the text under the address field: a hint, progress, or why the last connection failed."""
        return self._connect_message.text()

    def scan_for_backends(self) -> None:
        """Lists the backends on this computer, unless a scan is running.

        Servers at the default local URLs are listed first, then everything a full scan finds replaces them.
        """
        if self._scanning:
            return
        self._scanning = True
        self._found_card.set_scanning(True)
        self._run(probe_local_servers, self._apply_quick_scan)

    def connect_to_url(self) -> None:
        """Detects the kind of server at the entered URL, and reports it with `server_detected` if one answers."""
        url = self.url_field.text().strip()
        if self._connecting:
            return
        self._connecting = True
        self._connect_button.setEnabled(False)
        self._connect_message.setText(CONNECTING_TEXT.format(url=url))
        self._run(partial(_detect, url), self._apply_detected)

    def showEvent(self, event: Optional[QShowEvent]) -> None:  # pylint: disable=invalid-name
        """Scans this computer each time the page is shown."""
        super().showEvent(event)
        self.scan_for_backends()

    def _apply_quick_scan(self, results: list[FoundBackend]) -> None:
        self._found_card.set_results(results)
        self._run(find_local_backends, self._apply_scan)

    def _apply_scan(self, results: list[FoundBackend]) -> None:
        self._scanning = False
        self._found_card.set_results(results)
        self._found_card.set_scanning(False)

    def _choose_folder(self) -> None:
        folder = choose_folder(self)
        if folder == '' or self._scanning:
            return
        self._scanning = True
        self._found_card.set_scanning(True)
        self._run(partial(_find_in_folder, folder), self._apply_folder_scan)

    def _apply_folder_scan(self, result: tuple[str, list[FoundBackend]]) -> None:
        folder, found = result
        self._scanning = False
        paths = {str(backend.install.path) for backend in found if backend.install is not None}
        others = [backend for backend in self._found_card.results
                  if backend.install is None or str(backend.install.path) not in paths]
        self._found_card.set_results(found + others)
        self._found_card.set_scanning(False)
        if len(found) == 0:
            self._found_card.set_message(FOLDER_EMPTY_TEXT.format(folder=folder))

    def _apply_detected(self, result: tuple[str, DetectedBackend]) -> None:
        url, detected = result
        self._connecting = False
        self._connect_button.setEnabled(True)
        if detected.kind == '':
            self._connect_message.setText(detected.reason)
            return
        self._connect_message.setText(CONNECT_HINT)
        self.url_field.clear()
        self.server_detected.emit(detected.kind, url)


def _find_in_folder(folder: str) -> tuple[str, list[FoundBackend]]:
    """Finds the installs in a chosen folder, returning the folder with them. Runs off the main thread."""
    return folder, find_in_folder(folder)


def _detect(url: str) -> tuple[str, DetectedBackend]:
    """Detects the kind of server at a URL, returning the URL with the result. Runs off the main thread."""
    return url, detect_backend(url)
