"""The backend page's Launch section body: how IntraPaint runs a saved ComfyUI install it can start.

The widget only shows an `install` dict and reports edits. The backend window saves each change to the entry and
opens the install folder.
"""
from typing import Any, Mapping, Optional

from PySide6.QtCore import QProcess, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, \
    QWidget
from sd_backend_client import FindingCode

from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_EXTRA_ARGS_KEY, \
    INSTALL_PATH_KEY, INSTALL_START_WITH_APP_KEY, INSTALL_STOP_ON_EXIT_KEY, install_extra_args, install_switch

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.launch_settings'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


INSTALL_LABEL = _tr('Install')
OPEN_FOLDER_BUTTON = _tr('Open')
ACCELERATOR_LABEL = _tr('Accelerator')
ACCELERATOR_TOOLTIP = _tr('Whether ComfyUI runs on a GPU or the CPU depends on the PyTorch build installed with it.')
ACCELERATOR_CHECKING = _tr('Checking...')
ACCELERATOR_UNKNOWN = _tr('Unknown')
ACCELERATOR_FROM_TORCH = _tr('Set by its PyTorch install')
ACCELERATOR_CPU_ONLY = _tr('CPU only (PyTorch {version})')
ACCELERATOR_NO_TORCH = _tr('None: PyTorch is not installed')
EXTRA_ARGS_LABEL = _tr('Extra arguments')
EXTRA_ARGS_PLACEHOLDER = '--lowvram --preview-method auto'
EXTRA_ARGS_TOOLTIP = _tr('Arguments added to the ComfyUI command line. IntraPaint sets --port and --listen itself.')
START_WITH_APP_SWITCH = _tr('Start with IntraPaint')
START_WITH_APP_TOOLTIP = _tr('Start this install when IntraPaint opens and nothing answers at its address')
STOP_ON_EXIT_SWITCH = _tr('Stop on exit')
STOP_ON_EXIT_TOOLTIP = _tr('Stop this install when IntraPaint quits, if IntraPaint started it')


def join_args(args: list[str]) -> str:
    """Returns arguments as one line that `QProcess.splitCommand` splits back into them."""
    return ' '.join(arg if arg != '' and not any(char.isspace() or char == '"' for char in arg)
                    else '"' + arg.replace('"', '"""') + '"' for arg in args)


def accelerator_text(check: CheckResult) -> str:
    """Returns what a check found about the hardware an install's PyTorch build runs on."""
    if check.install is None:
        return ACCELERATOR_UNKNOWN
    for finding in check.install.findings:
        if finding.code == FindingCode.TORCH_MISSING:
            return ACCELERATOR_NO_TORCH
        if finding.code == FindingCode.CPU_ONLY_TORCH:
            return ACCELERATOR_CPU_ONLY.format(version=finding.details.get('torch_version', ''))
    return ACCELERATOR_FROM_TORCH


class LaunchSettings(QWidget):
    """Shows an install's folder, accelerator, extra arguments and switches, and reports each edit."""

    value_changed = Signal(str, object)
    """An `install` dict key and the value the user chose for it."""
    open_folder_requested = Signal(str)
    """The install folder, when the user clicks "Open"."""

    def __init__(self) -> None:
        super().__init__()
        self._install: Mapping[str, Any] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setColumnStretch(1, 1)
        grid.addWidget(QLabel(INSTALL_LABEL), 0, 0)
        folder_row = QHBoxLayout()
        self.install_field = QLineEdit()
        self.install_field.setReadOnly(True)
        self.open_button = QPushButton(OPEN_FOLDER_BUTTON)
        self.open_button.clicked.connect(self._open_folder)
        folder_row.addWidget(self.install_field, stretch=1)
        folder_row.addWidget(self.open_button)
        grid.addLayout(folder_row, 0, 1)
        accelerator_label = QLabel(ACCELERATOR_LABEL)
        self.accelerator_value = QLabel()
        self.accelerator_value.setWordWrap(True)
        for label in (accelerator_label, self.accelerator_value):
            label.setToolTip(ACCELERATOR_TOOLTIP)
        grid.addWidget(accelerator_label, 1, 0)
        grid.addWidget(self.accelerator_value, 1, 1)
        grid.addWidget(QLabel(EXTRA_ARGS_LABEL), 2, 0)
        self.extra_args_field = QLineEdit()
        self.extra_args_field.setPlaceholderText(EXTRA_ARGS_PLACEHOLDER)
        self.extra_args_field.setToolTip(EXTRA_ARGS_TOOLTIP)
        self.extra_args_field.editingFinished.connect(self._change_extra_args)
        grid.addWidget(self.extra_args_field, 2, 1)
        switch_row = QHBoxLayout()
        self.start_with_app_box = QCheckBox(START_WITH_APP_SWITCH)
        self.start_with_app_box.setToolTip(START_WITH_APP_TOOLTIP)
        self.start_with_app_box.clicked.connect(self._set_start_with_app)
        self.stop_on_exit_box = QCheckBox(STOP_ON_EXIT_SWITCH)
        self.stop_on_exit_box.setToolTip(STOP_ON_EXIT_TOOLTIP)
        self.stop_on_exit_box.clicked.connect(self._set_stop_on_exit)
        switch_row.addWidget(self.start_with_app_box)
        switch_row.addWidget(self.stop_on_exit_box)
        switch_row.addStretch(1)
        grid.addLayout(switch_row, 3, 1)

    def show_install(self, install: Mapping[str, Any], accelerator: str) -> None:
        """Shows an `install` dict, and the accelerator text its last check found. Leaves arguments being edited."""
        self._install = install
        path = install.get(INSTALL_PATH_KEY)
        path = path if isinstance(path, str) else ''
        self.install_field.setText(path)
        self.install_field.setCursorPosition(0)
        self.open_button.setEnabled(path != '')
        self.accelerator_value.setText(accelerator)
        if not self.extra_args_field.hasFocus():
            self.extra_args_field.setText(join_args(install_extra_args(install)))
        self.start_with_app_box.setChecked(install_switch(install, INSTALL_START_WITH_APP_KEY))
        self.stop_on_exit_box.setChecked(install_switch(install, INSTALL_STOP_ON_EXIT_KEY))

    def _open_folder(self) -> None:
        if self.install_field.text() != '':
            self.open_folder_requested.emit(self.install_field.text())

    def _change_extra_args(self) -> None:
        args = QProcess.splitCommand(self.extra_args_field.text())
        self.extra_args_field.setText(join_args(args))
        if args != install_extra_args(self._install):
            self.value_changed.emit(INSTALL_EXTRA_ARGS_KEY, args)

    def _set_start_with_app(self, checked: bool) -> None:
        self.value_changed.emit(INSTALL_START_WITH_APP_KEY, checked)

    def _set_stop_on_exit(self, checked: bool) -> None:
        self.value_changed.emit(INSTALL_STOP_ON_EXIT_KEY, checked)
