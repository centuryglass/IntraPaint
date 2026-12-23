"""The backend window's add page: backends found on this computer, a ComfyUI install, and a server by address.

The page saves nothing. It reports a found backend the user chose with `found_chosen`, and the kind of server that
answered at the entered address with `server_detected`, and `GeneratorSetupWindow` saves and selects it, so every
`Cache.BACKENDS` write stays in the window. "Set up..." on the "Install ComfyUI" card emits `install_setup_requested`,
which the window answers with its plan page. Detection runs through the window's task runner. A scan of this computer
starts each time the page is shown, and the window has the page detect the machine profile once per window show. If
the computer doesn't have enough memory for a local install, "Install ComfyUI" says so and moves below "Connect to a
server".

When the window opens at startup, `set_startup_footer` adds "Don't show at startup" and "Continue without an image
generator" to the footer, which report through `skip_at_startup_changed` and `continue_requested`. The window closes
on `continue_requested`, and hides the startup controls again when it closes.
"""
from functools import partial
from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QPalette, QShowEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, \
    QPushButton, QVBoxLayout, QWidget

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.backend_detection import FoundBackend, find_in_folder, \
    find_local_backends, probe_local_servers
from intrapaint.controller.image_generation.backend_install.install_engine import InstallEngine, InstallPlan, \
    offered_engines
from intrapaint.controller.image_generation.backend_install.install_manifest import ModelBase
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile, \
    detect_machine_profile
from intrapaint.controller.image_generation.backend_status import DetectedBackend, detect_backend
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_exempt, set_help_id
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.widget.status_dot import DOT_SIZE, StatusDot, warning_color
from intrapaint.ui.window.generator_setup.backend_list_widgets import STRIP_MARGIN, dim_label, guide_link, heading_label
from intrapaint.ui.window.generator_setup.fit_messages import add_page_message
from intrapaint.ui.window.generator_setup.found_backends_card import FoundBackendsCard
from intrapaint.util.layout import add_layout
from intrapaint.util.result_task import TaskRunner

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.add_backend_page'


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
INSTALL_CARD_TITLE = _tr('Install ComfyUI')
INSTALL_CARD_TEXT = _tr('Downloads ComfyUI and a matching PyTorch into a folder you choose. About {size} GB, plus a '
                        'model.')
INSTALL_BUTTON = _tr('Set up...')
SKIP_AT_STARTUP_LABEL = _tr("Don't show at startup")
CONTINUE_BUTTON = _tr('Continue without an image generator')


def choose_folder(parent: QWidget) -> str:
    """Asks for a folder to look for an install in, returning '' if the user cancels. Tests replace it."""
    return QFileDialog.getExistingDirectory(parent, CHOOSE_FOLDER_TITLE)


class AddBackendPage(QWidget):
    """Lists the backends on this computer, and detects the kind of server at an address."""

    found_chosen = Signal(object)
    """A `FoundBackend` the user chose from the "Found on this computer" card."""
    skip_at_startup_changed = Signal(bool)
    """The user checked or cleared the startup footer's "Don't show at startup"."""
    continue_requested = Signal()
    """The startup footer's "Continue without an image generator"."""
    server_detected = Signal(str, str)
    """The kind and URL of a server that answered at the address the user entered."""
    install_setup_requested = Signal()
    """"Set up..." on the "Install ComfyUI" card."""
    machine_detected = Signal()
    """`detect_machine` finished, and `machine_profile` and `offered_engines` are current."""

    def __init__(self, task_runner: TaskRunner, install_engines: Sequence[InstallEngine] = ()) -> None:
        """Builds the page, which runs detection through `task_runner`. `install_engines` are the engines the
        "Install ComfyUI" card may offer. Without any, the card never shows."""
        super().__init__()
        self._run = task_runner
        self._scanning = False
        self._connecting = False
        self._install_engines = list(install_engines)
        self._detecting_machine = False
        self._profile: Optional[MachineProfile] = None
        self._offered: list[InstallEngine] = []
        layout = QVBoxLayout(self)
        self._layout = layout
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        layout.addWidget(heading_label(ADD_PAGE_TITLE))
        layout.addWidget(dim_label(ADD_PAGE_TEXT))
        self._found_card = FoundBackendsCard()
        self._found_card.chosen.connect(self.found_chosen)
        self._found_card.scan_requested.connect(self.scan_for_backends)
        self._found_card.choose_folder_requested.connect(self._choose_folder)
        layout.addWidget(self._found_card)
        self._install_card, install_layout = _card(INSTALL_CARD_TITLE)
        self._install_text = dim_label()
        install_layout.addWidget(self._install_text)
        self._fit_warning, self._fit_label = _warning_row()
        self._fit_warning.setVisible(False)
        install_layout.addWidget(self._fit_warning)
        install_row = QHBoxLayout()
        self.install_button = QPushButton(INSTALL_BUTTON)
        set_help_id(self.install_button, HelpIds.WINDOW_IMAGE_GENERATORS_ADD)
        self.install_button.clicked.connect(self.install_setup_requested)
        install_row.addWidget(self.install_button)
        install_row.addStretch(1)
        add_layout(install_layout, install_row)
        self._install_card.setVisible(False)
        layout.addWidget(self._install_card)
        self._connect_card, card_layout = _card(CONNECT_CARD_TITLE)
        url_row = QHBoxLayout()
        self.url_field = QLineEdit()
        set_help_id(self.url_field, HelpIds.WINDOW_IMAGE_GENERATORS_ADDRESS)
        self.url_field.setPlaceholderText(ADDRESS_PLACEHOLDER)
        self.url_field.returnPressed.connect(self.connect_to_url)
        self._connect_button = QPushButton(CONNECT_BUTTON)
        set_help_id(self._connect_button, HelpIds.WINDOW_IMAGE_GENERATORS_ADDRESS)
        set_button_weight(self._connect_button, ButtonWeight.PRIMARY)
        self._connect_button.clicked.connect(self.connect_to_url)
        url_row.addWidget(self.url_field, stretch=1)
        url_row.addWidget(self._connect_button)
        add_layout(card_layout, url_row)
        self._connect_message = dim_label(CONNECT_HINT)
        self._connect_message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(self._connect_message)
        layout.addWidget(self._connect_card)
        layout.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(guide_link())
        footer.addStretch(1)
        self.skip_at_startup_box = QCheckBox(SKIP_AT_STARTUP_LABEL)
        set_help_id(self.skip_at_startup_box, help_id_for_config_key(Cache.SKIP_GENERATOR_SETUP_AT_STARTUP))
        self.skip_at_startup_box.toggled.connect(self.skip_at_startup_changed)
        footer.addWidget(self.skip_at_startup_box)
        self.continue_button = QPushButton(CONTINUE_BUTTON)
        set_help_exempt(self.continue_button)
        self.continue_button.clicked.connect(self.continue_requested)
        footer.addWidget(self.continue_button)
        add_layout(layout, footer)
        self.set_startup_footer(False)

    def set_startup_footer(self, shown: bool, skip_at_startup: bool = False) -> None:
        """Shows or hides the footer's startup controls, with "Don't show at startup" set to `skip_at_startup`
        without emitting `skip_at_startup_changed`."""
        self.skip_at_startup_box.blockSignals(True)
        self.skip_at_startup_box.setChecked(skip_at_startup)
        self.skip_at_startup_box.blockSignals(False)
        self.skip_at_startup_box.setVisible(shown)
        self.continue_button.setVisible(shown)

    def is_startup_footer_shown(self) -> bool:
        """Returns whether the footer shows its startup controls."""
        return self.continue_button.isVisibleTo(self)

    def found_card(self) -> FoundBackendsCard:
        """Returns the "Found on this computer" card."""
        return self._found_card

    def is_install_card_shown(self) -> bool:
        """Returns whether the page offers "Install ComfyUI"."""
        return self._install_card.isVisibleTo(self)

    def is_install_card_last(self) -> bool:
        """Returns whether "Install ComfyUI" is below "Connect to a server"."""
        return self._layout.indexOf(self._install_card) > self._layout.indexOf(self._connect_card)

    def fit_warning(self) -> str:
        """Returns the "Install ComfyUI" card's warning that this computer lacks the memory, or ''."""
        return self._fit_label.text() if self._fit_warning.isVisibleTo(self) else ''

    @property
    def machine_profile(self) -> Optional[MachineProfile]:
        """This computer's profile, or None before `detect_machine` first finishes."""
        return self._profile

    @property
    def offered_engines(self) -> list[InstallEngine]:
        """The engines that support this computer, the default first, or [] before `detect_machine` finishes."""
        return list(self._offered)

    def detect_machine(self) -> None:
        """Detects this computer's profile, then shows the "Install ComfyUI" card if an engine supports it. Does
        nothing without engines, or while detection runs. The last profile stays in use until the new one is known."""
        if len(self._install_engines) == 0 or self._detecting_machine:
            return
        self._detecting_machine = True
        self._run(partial(_detect_machine, self._install_engines), self._apply_machine)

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

    def _apply_machine(self, result: tuple[MachineProfile, list[InstallEngine], Optional[InstallPlan]]) -> None:
        self._detecting_machine = False
        self._profile, self._offered, plan = result
        download_bytes = 0 if plan is None else plan.download_bytes
        self._show_fit_warning('' if plan is None else add_page_message(plan.fit[ModelBase.SD15]))
        self._install_text.setText(INSTALL_CARD_TEXT.format(size=max(1, round(download_bytes / 1000 ** 3))))
        self._install_card.setVisible(len(self._offered) > 0)
        self.machine_detected.emit()

    def _show_fit_warning(self, message: str) -> None:
        """Shows the install card's memory warning and moves the card last, or with '' restores both.

        Only the install card moves, so the address field keeps its focus while the user types in it.
        """
        self._fit_label.setText(message)
        self._fit_warning.setVisible(message != '')
        self._layout.removeWidget(self._install_card)
        connect_index = self._layout.indexOf(self._connect_card)
        if message != '':
            self._layout.insertWidget(connect_index + 1, self._install_card)
            QWidget.setTabOrder(self._connect_button, self.install_button)
        else:
            self._layout.insertWidget(connect_index, self._install_card)
            QWidget.setTabOrder(self.install_button, self.url_field)
            QWidget.setTabOrder(self.url_field, self._connect_button)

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


def _card(title_text: str) -> tuple[QFrame, QVBoxLayout]:
    """Returns one of the page's cards with its bold title, and the card's layout."""
    card = QFrame()
    card.setFrameShape(QFrame.Shape.StyledPanel)
    card.setAutoFillBackground(True)
    card.setBackgroundRole(QPalette.ColorRole.AlternateBase)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(STRIP_MARGIN + 4, STRIP_MARGIN + 2, STRIP_MARGIN + 4, STRIP_MARGIN + 2)
    title = QLabel(title_text)
    title_font = title.font()
    title_font.setWeight(QFont.Weight.DemiBold)
    title.setFont(title_font)
    card_layout.addWidget(title)
    return card, card_layout


def _warning_row() -> tuple[QWidget, QLabel]:
    """Returns a warning dot beside a wrapping label, and the label. The dot is centered on the label's first line."""
    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(0, 0, 0, 0)
    row_layout.setSpacing(STRIP_MARGIN)
    label = QLabel()
    label.setWordWrap(True)
    dot = StatusDot()
    dot.set_color(warning_color())
    dot_layout = QVBoxLayout()
    dot_layout.setContentsMargins(0, max(0, (label.fontMetrics().height() - DOT_SIZE) // 2), 0, 0)
    dot_layout.addWidget(dot)
    dot_layout.addStretch(1)
    add_layout(row_layout, dot_layout)
    row_layout.addWidget(label, stretch=1)
    return row, label


def _detect_machine(engines: list[InstallEngine]
                    ) -> tuple[MachineProfile, list[InstallEngine], Optional[InstallPlan]]:
    """Detects this computer's profile, and returns it with the engines that support it and the default engine's plan
    for the detected accelerator, or None without an engine. Runs off the main thread.

    The page reads only the plan's download size and verdicts, which don't depend on the target folder, so the target
    is the home folder.
    """
    profile = detect_machine_profile()
    offered = offered_engines(engines, profile)
    plan = None if len(offered) == 0 else offered[0].plan(profile, Path.home())
    return profile, offered, plan


def _find_in_folder(folder: str) -> tuple[str, list[FoundBackend]]:
    """Finds the installs in a chosen folder, returning the folder with them. Runs off the main thread."""
    return folder, find_in_folder(folder)


def _detect(url: str) -> tuple[str, DetectedBackend]:
    """Detects the kind of server at a URL, returning the URL with the result. Runs off the main thread."""
    return url, detect_backend(url)
