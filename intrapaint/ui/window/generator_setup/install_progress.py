"""The install parts of a backend page: the status strip's install state and buttons, and the list of install steps.

`BackendPage` builds one `InstallControls` on its status strip, and calls `InstallControls.show_row` on each refresh.
While a row has an install state, the controls own the strip, and the page hides its other strip buttons
(`backend_row_state.strip_view`).
Each `InstallStepId` has its label and its failure sentence here.
"""
from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QGridLayout, QLabel, QProgressBar, QPushButton, QWidget

from intrapaint.controller.image_generation.backend_install.install_engine import InstallStepId
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_exempt, set_help_id
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.window.generator_setup.backend_list_widgets import GUIDE_LINK, StatusStrip
from intrapaint.ui.window.generator_setup.backend_row_state import InstallPhase, InstallState, RowState

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.install_progress'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STEP_LABELS = {
    InstallStepId.DOWNLOAD_UV: _tr('Download the uv installer'),
    InstallStepId.INSTALL_PYTHON: _tr('Install a private Python'),
    InstallStepId.INSTALL_COMFY_CLI: _tr('Install comfy-cli'),
    InstallStepId.INSTALL_COMFYUI: _tr('Install ComfyUI and PyTorch'),
}
STEP_FAILURES = {
    InstallStepId.DOWNLOAD_UV: _tr('The uv installer could not be downloaded. Check the internet connection, then '
                                   'retry.'),
    InstallStepId.INSTALL_PYTHON: _tr('A private Python could not be installed in the install folder.'),
    InstallStepId.INSTALL_COMFY_CLI: _tr('comfy-cli could not be installed in the install folder.'),
    InstallStepId.INSTALL_COMFYUI: _tr('ComfyUI or PyTorch could not be installed. The Log shows what went wrong.'),
}
UNKNOWN_FAILURE = _tr('The install stopped with an error.')
STEP_DETAIL = _tr('Step {number} of {count}: {step}')
STOPPED_DETAIL = _tr('Resume continues where the install stopped.')
INSTALLED_DETAIL = _tr('Starting ComfyUI for the first time. It needs a model before it can generate images.')
CANCEL_BUTTON = _tr('Cancel')
RESUME_BUTTON = _tr('Resume')
RETRY_BUTTON = _tr('Retry')
CHANGE_LOCATION_BUTTON = _tr('Change location...')
STEPS_NAME = _tr('Install steps')

STEP_DONE = '✓'
STEP_CURRENT = '\u25cf'
STEP_FAILED = '\u2715'
STEP_TODO = '○'
# The step bar's width, in average character widths:
BAR_WIDTH_CHARS = 16


def failure_text(install: InstallState) -> str:
    """Returns the strip detail of a failed install: its step's sentence, then the engine's message."""
    sentence = UNKNOWN_FAILURE if install.step is None else STEP_FAILURES[install.step]
    return f'{sentence}\n{install.message}' if install.message else sentence


class InstallStepsView(QWidget):
    """Lists every `InstallStepId`: done, the current one with its bar, and those still to do.

    The bar shows the step's fraction where it reports one, and a busy bar where it doesn't.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName(STEPS_NAME)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(2)
        self._icons: list[QLabel] = []
        self._names: list[QLabel] = []
        for row, step in enumerate(InstallStepId):
            icon = QLabel()
            name = QLabel(STEP_LABELS[step])
            layout.addWidget(icon, row, 0)
            layout.addWidget(name, row, 1)
            self._icons.append(icon)
            self._names.append(name)
        self.step_bar = QProgressBar()
        self.step_bar.setTextVisible(False)
        self.step_bar.setFixedWidth(self.fontMetrics().averageCharWidth() * BAR_WIDTH_CHARS)
        layout.setColumnStretch(1, 1)
        self._layout = layout

    def show_install(self, install: InstallState) -> None:
        """Marks the steps before `install.step` done, and that step as current, failed, or running with a bar. A
        stopped or failed install with no step, such as one an earlier session left, marks every step to do."""
        running = install.phase == InstallPhase.RUNNING
        current = install.step_number - 1 if running or install.step is not None else -1
        current_mark = STEP_FAILED if install.phase == InstallPhase.FAILED else STEP_CURRENT
        for index, (icon, name) in enumerate(zip(self._icons, self._names)):
            icon.setText(STEP_DONE if index < current else current_mark if index == current else STEP_TODO)
            name.setForegroundRole(QPalette.ColorRole.PlaceholderText if index > current
                                   else QPalette.ColorRole.WindowText)
        self._layout.addWidget(self.step_bar, max(current, 0), 2)
        self.step_bar.setVisible(running)
        if install.fraction is None:
            self.step_bar.setRange(0, 0)
        else:
            self.step_bar.setRange(0, 100)
            self.step_bar.setValue(round(install.fraction * 100))

    def step_marks(self) -> list[str]:
        """Returns each step's mark, in order."""
        return [icon.text() for icon in self._icons]


class InstallControls(QObject):
    """The strip buttons and steps view of a row IntraPaint installs. The buttons sit on the window's strip, before
    its primary button."""

    cancel_clicked = Signal()
    resume_clicked = Signal()
    """Resume after a stop, or Retry after a failure."""
    change_location_clicked = Signal()
    guide_clicked = Signal()

    def __init__(self, strip: StatusStrip) -> None:
        super().__init__(strip)
        self._strip = strip
        self.steps_view = InstallStepsView()
        self.steps_view.setVisible(False)
        self.cancel_button = strip.add_button(CANCEL_BUTTON)
        set_help_exempt(self.cancel_button)
        self.cancel_button.clicked.connect(self.cancel_clicked)
        self.change_location_button = strip.add_button(CHANGE_LOCATION_BUTTON)
        set_help_id(self.change_location_button, HelpIds.WINDOW_IMAGE_GENERATORS_INSTALL_LOCATION)
        self.change_location_button.clicked.connect(self.change_location_clicked)
        self.guide_button = strip.add_button(GUIDE_LINK)
        set_help_exempt(self.guide_button)
        self.guide_button.clicked.connect(self.guide_clicked)
        self.resume_button = strip.add_button(RESUME_BUTTON)
        set_help_id(self.resume_button, HelpIds.WINDOW_IMAGE_GENERATORS_STATUS)
        set_button_weight(self.resume_button, ButtonWeight.PRIMARY)
        self.resume_button.clicked.connect(self.resume_clicked)
        self._buttons = (self.cancel_button, self.change_location_button, self.guide_button, self.resume_button)
        for button in self._buttons:
            button.setVisible(False)

    def buttons(self) -> list[QPushButton]:
        """Returns the shown install buttons, in strip order."""
        return [button for button in self._buttons if button.isVisibleTo(self._strip)]

    def show_row(self, row: RowState, can_resume: bool, palette: QPalette) -> bool:
        """Shows a row's install on the strip and steps view, returning whether it has one. With none, hides every
        install control. `can_resume` enables Resume and Retry."""
        install = row.install
        phase = None if install is None or row.starting else install.phase
        self.steps_view.setVisible(phase in (InstallPhase.RUNNING, InstallPhase.FAILED, InstallPhase.STOPPED))
        self.cancel_button.setVisible(phase == InstallPhase.RUNNING)
        self.resume_button.setVisible(phase in (InstallPhase.FAILED, InstallPhase.STOPPED))
        self.resume_button.setText(RETRY_BUTTON if phase == InstallPhase.FAILED else RESUME_BUTTON)
        self.resume_button.setEnabled(can_resume)
        self.change_location_button.setVisible(phase == InstallPhase.FAILED)
        self.guide_button.setVisible(phase == InstallPhase.FAILED)
        if install is None or phase is None:
            return False
        self.steps_view.show_install(install)
        if phase == InstallPhase.RUNNING:
            step = STEP_LABELS[list(InstallStepId)[install.step_number - 1]]
            detail = STEP_DETAIL.format(number=install.step_number, count=len(InstallStepId), step=step)
        elif phase == InstallPhase.FAILED:
            detail = failure_text(install)
        else:
            detail = STOPPED_DETAIL if phase == InstallPhase.STOPPED else INSTALLED_DETAIL
        self._strip.set_state(row.state_text(False), detail, row.state_color(False, palette))
        return True
