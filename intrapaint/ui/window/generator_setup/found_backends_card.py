"""The add page's "Found on this computer" card: backends that detection found, each with a button that saves it.

The card only shows results and reports clicks. `AddBackendPage` runs detection, and the backend window saves and
selects what the user chooses.
"""
from functools import partial
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, \
    QVBoxLayout, QWidget
from sd_backend_client import FindingSeverity, InstallOwner

from intrapaint.config.saved_backends import KIND_LABELS, KIND_WEBUI
from intrapaint.controller.image_generation.backend_detection import FoundBackend
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.elided_label import ElidedLabel
from intrapaint.ui.widget.status_dot import OK_COLOR, StatusDot, warning_color
from intrapaint.ui.window.generator_setup.backend_checks import FINDING_HINTS, OWNER_LABELS
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.found_backends_card'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


CARD_TITLE = _tr('Found on this computer')
RESULT_COUNT = _tr('{count} results')
ONE_RESULT = _tr('1 result')
SCANNING_TEXT = _tr('Scanning...')
NOTHING_FOUND_TEXT = _tr('No ComfyUI, Forge or A1111 install found.')
CHOOSE_FOLDER_BUTTON = _tr('Choose folder...')
SCAN_AGAIN_BUTTON = _tr('Scan again')
USE_BUTTON = _tr('Use')
ADD_BUTTON = _tr('Add to list')
RUNNING_AT = _tr('running at {address}')
NOT_RUNNING = _tr('not running')
OWNED_BY = _tr('{app} install')
START_FROM_APP = _tr('start it from {app}')
STARTS_WHEN_CHOSEN = _tr('starts when used')
START_WITH_API = _tr('start it yourself with --api')
TITLE_FORMAT = _tr('{kind} · {state}')
FOUND_NAME = _tr('{kind} ({place})')
SEPARATOR = ' · '

VARIANT_LABELS = {'forge': 'Forge', 'a1111': 'A1111'}


def kind_label(found: FoundBackend) -> str:
    """Returns a found backend's kind as the user knows it: ComfyUI, Forge, A1111 or WebUI."""
    variant = found.install.webui_variant if found.install is not None else None
    return VARIANT_LABELS.get(variant or '', KIND_LABELS[found.kind])


def _address(url: str) -> str:
    return url.split('://', 1)[-1].rstrip('/')


def _owner_app(found: FoundBackend) -> str:
    return OWNER_LABELS.get(found.owner.value, '')


def result_title(found: FoundBackend) -> str:
    """Returns a result's first line: its kind, and whether it runs or which app manages it."""
    if found.is_running:
        state = RUNNING_AT.format(address=_address(found.url))
    elif _owner_app(found):
        state = OWNED_BY.format(app=_owner_app(found))
    else:
        state = NOT_RUNNING
    return TITLE_FORMAT.format(kind=kind_label(found), state=state)


def result_subtitle(found: FoundBackend) -> str:
    """Returns a result's second line: its folder, how it starts if it isn't running, and its worst problem."""
    parts = [] if found.install is None else [str(found.install.path)]
    if not found.is_running:
        if _owner_app(found):
            parts.append(START_FROM_APP.format(app=_owner_app(found)))
        elif found.is_launchable:
            parts.append(STARTS_WHEN_CHOSEN)
        elif found.kind == KIND_WEBUI:
            parts.append(START_WITH_API)
    problems = [finding for finding in found.findings if finding.severity != FindingSeverity.INFO]
    problems.sort(key=lambda finding: finding.severity != FindingSeverity.BLOCKER)
    if problems:
        parts.append(FINDING_HINTS[problems[0].code].title)
    return SEPARATOR.join(parts)


def entry_name(found: FoundBackend) -> str:
    """Returns the name a found install is saved with: its kind, and the app managing it or its folder's name."""
    if found.install is None:
        return ''
    place = _owner_app(found) if found.owner != InstallOwner.NONE and _owner_app(found) \
        else Path(found.install.path).name
    return FOUND_NAME.format(kind=kind_label(found), place=place)


class _ResultRow(QWidget):
    """One result: a status dot, a title, a subtitle and its button."""

    def __init__(self, found: FoundBackend) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(1)
        self.dot = StatusDot()
        problems = any(finding.severity != FindingSeverity.INFO for finding in found.findings)
        if problems:
            self.dot.set_color(warning_color())
        elif found.is_running:
            self.dot.set_color(OK_COLOR)
        else:
            self.dot.set_color(self.palette().color(QPalette.ColorRole.Mid))
        self.title = ElidedLabel(result_title(found))
        title_font = self.title.font()
        title_font.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(title_font)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.subtitle = ElidedLabel(result_subtitle(found))
        self.subtitle.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.button = QPushButton(USE_BUTTON if found.is_running else ADD_BUTTON)
        set_help_id(self.button, HelpIds.WINDOW_IMAGE_GENERATORS_ADD)
        grid.addWidget(self.dot, 0, 0)
        grid.addWidget(self.title, 0, 1)
        grid.addWidget(self.subtitle, 1, 1)
        grid.addWidget(self.button, 0, 2, 2, 1)
        grid.setColumnStretch(1, 1)
        self.setAccessibleName(f'{self.title.full_text}. {self.subtitle.full_text}')


class FoundBackendsCard(QFrame):
    """The card listing detection results, with "Choose folder..." and "Scan again" buttons."""

    chosen = Signal(object)
    """The `FoundBackend` whose button was clicked."""
    choose_folder_requested = Signal()
    scan_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._results: list[FoundBackend] = []
        self._rows: list[_ResultRow] = []
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        self.setBackgroundRole(QPalette.ColorRole.AlternateBase)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)
        header = QHBoxLayout()
        title = QLabel(CARD_TITLE)
        title_font = title.font()
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        self._count_label = QLabel()
        self._count_label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        header.addWidget(title)
        header.addWidget(self._count_label, stretch=1)
        add_layout(layout, header)
        self._row_layout = QVBoxLayout()
        self._row_layout.setContentsMargins(0, 0, 0, 0)
        self._row_layout.setSpacing(0)
        add_layout(layout, self._row_layout)
        self._message = QLabel()
        self._message.setWordWrap(True)
        self._message.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self._message)
        buttons = QHBoxLayout()
        self._folder_button = QPushButton(CHOOSE_FOLDER_BUTTON)
        set_help_id(self._folder_button, HelpIds.WINDOW_IMAGE_GENERATORS_ADD)
        set_button_weight(self._folder_button, ButtonWeight.FLAT)
        self._folder_button.clicked.connect(self.choose_folder_requested)
        self._scan_button = QPushButton(SCAN_AGAIN_BUTTON)
        set_help_id(self._scan_button, HelpIds.WINDOW_IMAGE_GENERATORS_ADD)
        set_button_weight(self._scan_button, ButtonWeight.FLAT)
        self._scan_button.clicked.connect(self.scan_requested)
        buttons.addWidget(self._folder_button)
        buttons.addWidget(self._scan_button)
        buttons.addStretch(1)
        add_layout(layout, buttons)
        self._scanning = False
        self._refresh_message()

    @property
    def results(self) -> list[FoundBackend]:
        """The results listed, in order."""
        return list(self._results)

    def result_buttons(self) -> list[QPushButton]:
        """Returns each result's button, in order."""
        return [row.button for row in self._rows]

    def message(self) -> str:
        """Returns the text under the results: "Scanning...", a note that nothing was found, or ''."""
        return self._message.text()

    def set_scanning(self, scanning: bool) -> None:
        """Shows "Scanning..." under the results, and disables the buttons, while a scan runs."""
        self._scanning = scanning
        self._scan_button.setEnabled(not scanning)
        self._folder_button.setEnabled(not scanning)
        self._refresh_message()

    def set_results(self, results: list[FoundBackend]) -> None:
        """Replaces the listed results."""
        self._results = list(results)
        for row in self._rows:
            row.setParent(None)
            row.deleteLater()
        self._rows = []
        for found in self._results:
            row = _ResultRow(found)
            row.button.clicked.connect(held_weakly(partial(self._choose, found)))
            self._row_layout.addWidget(row)
            self._rows.append(row)
        if self._rows:
            set_button_weight(self._rows[0].button, ButtonWeight.PRIMARY if self._results[0].is_running
                              else ButtonWeight.STANDARD)
        count = len(self._results)
        self._count_label.setText('' if count == 0 else ONE_RESULT if count == 1
                                  else RESULT_COUNT.format(count=count))
        self._refresh_message()

    def set_message(self, message: str) -> None:
        """Shows a message under the results until the next scan, such as why a chosen folder held nothing."""
        self._message.setText(message)
        self._message.setVisible(message != '')

    def _refresh_message(self) -> None:
        if self._scanning:
            self.set_message(SCANNING_TEXT)
        else:
            self.set_message(NOTHING_FOUND_TEXT if len(self._results) == 0 else '')

    def _choose(self, found: FoundBackend, *_args) -> None:
        self.chosen.emit(found)
