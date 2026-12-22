"""The backend window's install plan page: an install's folder, accelerator and sizes, before anything runs.

The page plans with `InstallEngine.plan`, which runs no command, each time the location or accelerator changes, and
again on Install to measure free space. It saves no backend: Install emits `install_confirmed` with the plan, and
`GeneratorSetupWindow` saves the entry `planned_entry` returns and asks `GeneratorManager` to run it. "Change..." writes
the chosen folder to `AppConfig.BACKEND_INSTALL_DIR`, the root later installs go under too.

When the plan's verdict for `ModelBase.SD15` isn't fine, a strip below the sizes says why, with a link that emits
`connect_requested`. The strip is only a warning: Install stays enabled.
"""
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, \
    QLineEdit, QPushButton, QVBoxLayout, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_LABELS, SavedBackend, load_backends
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstallEngine, \
    InstallPlan, default_accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import ModelBase
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_FOLDER_NAME, \
    INSTALL_PORT_KEY, PendingInstall, new_install_dict, next_install_dir, next_install_port, pending_install
from intrapaint.help.help_id import set_help_exempt
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.widget.status_dot import warning_color
from intrapaint.ui.window.generator_setup.backend_list_widgets import STRIP_MARGIN, StatusStrip, dim_label, \
    heading_label
from intrapaint.ui.window.generator_setup.fit_messages import plan_page_message
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.install_plan_page'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


PLAN_TITLE = _tr('Install ComfyUI')
LOCATION_LABEL = _tr('Location')
CHANGE_BUTTON = _tr('Change...')
CHOOSE_ROOT_TITLE = _tr('Choose where IntraPaint installs image generators')
ACCELERATOR_LABEL = _tr('Accelerator')
DETECTED_ACCELERATOR = _tr('{accelerator} (detected)')
DOWNLOAD_LABEL = _tr('Download')
DISK_LABEL = _tr('Space needed')
FREE_LABEL = _tr('Free on this drive')
ABOUT_SIZE = _tr('about {size}')
SIZE_GB = _tr('{size} GB')
SIZE_MB = _tr('{size} MB')
PLAN_NOTE = _tr('Installs a private Python, ComfyUI and PyTorch in this folder, with uv and comfy-cli. Nothing outside '
                'this folder changes.')
NOT_ENOUGH_SPACE = _tr('This drive needs {needed} free for the install, and has {free}. Choose another location, or '
                       'free some space.')
PLAN_FAILED = _tr('IntraPaint could not plan an install here: {error}')
CONNECT_LINK = _tr('Connect to a server instead')
BACK_BUTTON = _tr('Back')
INSTALL_BUTTON = _tr('Install')

ACCELERATOR_LABELS = {
    Accelerator.NVIDIA: _tr('NVIDIA CUDA'),
    Accelerator.AMD: _tr('AMD ROCm'),
    Accelerator.INTEL_ARC: _tr('Intel Arc'),
    Accelerator.APPLE_SILICON: _tr('Apple Silicon'),
    Accelerator.CPU: _tr('CPU only, very slow'),
}


def choose_install_root(parent: QWidget, current: str) -> str:
    """Asks for the folder backends install under, returning '' if the user cancels. Tests replace it."""
    return QFileDialog.getExistingDirectory(parent, CHOOSE_ROOT_TITLE, current)


def format_size(byte_count: int) -> str:
    """Returns a byte count in GB with one decimal, or in whole MB below a GB."""
    if byte_count >= 1000 ** 3:
        return SIZE_GB.format(size=f'{byte_count / 1000 ** 3:.1f}')
    return SIZE_MB.format(size=max(1, round(byte_count / 1000 ** 2)))


def engine_for(engines: Sequence[InstallEngine], install: Optional[Mapping[str, Any]]) -> Optional[InstallEngine]:
    """Returns the engine of an `install` dict's pending install, or with no pending install the first engine, or
    None if `engines` lacks it."""
    pending = pending_install(install)
    if pending is None:
        return engines[0] if len(engines) > 0 else None
    return next((engine for engine in engines if engine.engine_id == pending.engine_id), None)


def resume_plan(engines: Sequence[InstallEngine], profile: Optional[MachineProfile],
                entry: SavedBackend) -> Optional[InstallPlan]:
    """Plans a saved entry's pending install again, in its folder and for its accelerator. Returns None if it can't
    start: with no pending install, profile or engine, a planning error, or a drive without room."""
    pending = pending_install(entry.install)
    engine = engine_for(engines, entry.install)
    if pending is None or engine is None or profile is None:
        return None
    try:
        plan = engine.plan(profile, pending.target_dir, pending.accelerator)
    except (OSError, ValueError):
        return None
    return plan if plan.has_enough_disk else None


def planned_entry(plan: InstallPlan, entry: Optional[SavedBackend], backends: list[SavedBackend]) -> SavedBackend:
    """Returns `entry`, or a new ComfyUI entry, with its install pending for `plan`. A new entry takes the next port no
    saved install uses, and is named after its folder unless that is `INSTALL_FOLDER_NAME`."""
    port = None if entry is None or entry.install is None else entry.install.get(INSTALL_PORT_KEY)
    if not isinstance(port, int):
        port = next_install_port([backend.install for backend in backends if backend.install is not None])
    if entry is None:
        entry = SavedBackend.create(KIND_COMFYUI, f'http://127.0.0.1:{port}')
        folder = plan.target_dir.name
        entry.name = KIND_LABELS[KIND_COMFYUI] + ('' if folder == INSTALL_FOLDER_NAME else f' ({folder})')
    pending = PendingInstall(plan.engine_id, plan.target_dir, plan.accelerator)
    entry.install = {**(entry.install or {}), **new_install_dict(pending, port)}
    return entry


class InstallPlanPage(QWidget):
    """Shows an install's plan, lets the user change its location and accelerator, and confirms it."""

    back_requested = Signal()
    connect_requested = Signal()
    """The hardware warning's "Connect to a server instead"."""
    install_confirmed = Signal(object)
    """The `InstallPlan` the user confirmed, planned again just before."""

    def __init__(self, app_config: AppConfig, cache: Cache) -> None:
        """Builds the page. It reads saved backends from `cache` to choose a free folder, and writes the install root
        to `app_config`."""
        super().__init__()
        self._app_config = app_config
        self._cache = cache
        self._engine: Optional[InstallEngine] = None
        self._profile: Optional[MachineProfile] = None
        self._entry_id = ''
        self._target_dir = Path()
        self._plan: Optional[InstallPlan] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        layout.addWidget(heading_label(PLAN_TITLE))
        form = QFormLayout()
        location_row = QHBoxLayout()
        self.location_field = QLineEdit()
        self.location_field.setReadOnly(True)
        self.change_button = QPushButton(CHANGE_BUTTON)
        self.change_button.clicked.connect(self._change_root)
        location_row.addWidget(self.location_field, stretch=1)
        location_row.addWidget(self.change_button)
        form.addRow(LOCATION_LABEL, location_row)
        self.accelerator_combo = QComboBox()
        for accelerator in Accelerator:
            self.accelerator_combo.addItem(ACCELERATOR_LABELS[accelerator], accelerator)
        self.accelerator_combo.currentIndexChanged.connect(self._replan)
        form.addRow(ACCELERATOR_LABEL, self.accelerator_combo)
        add_layout(layout, form)

        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setAutoFillBackground(True)
        card.setBackgroundRole(QPalette.ColorRole.AlternateBase)
        card_layout = QFormLayout(card)
        card_layout.setContentsMargins(STRIP_MARGIN + 4, STRIP_MARGIN + 2, STRIP_MARGIN + 4, STRIP_MARGIN + 2)
        self._size_labels: dict[str, QLabel] = {}
        for label in (DOWNLOAD_LABEL, DISK_LABEL, FREE_LABEL):
            value = QLabel()
            value.setAlignment(Qt.AlignmentFlag.AlignRight)
            card_layout.addRow(label, value)
            self._size_labels[label] = value
        card_layout.addRow(dim_label(PLAN_NOTE))
        layout.addWidget(card)
        self.fit_strip = StatusStrip()
        # The strip only shows a message, so its button never appears:
        self.fit_strip.button.setVisible(False)
        set_help_exempt(self.fit_strip.button)
        self.connect_link = QLabel(f'<a href="#">{CONNECT_LINK}</a>')
        self.connect_link.setTextFormat(Qt.TextFormat.RichText)
        self.connect_link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                                  | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.connect_link.linkActivated.connect(self.connect_requested)
        strip_layout = self.fit_strip.layout()
        assert strip_layout is not None
        strip_layout.addWidget(self.connect_link)
        self.fit_strip.setVisible(False)
        layout.addWidget(self.fit_strip)
        self._message = dim_label()
        self._message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._message)
        layout.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.back_button = QPushButton(BACK_BUTTON)
        set_button_weight(self.back_button, ButtonWeight.FLAT)
        self.back_button.clicked.connect(self.back_requested)
        self.install_button = QPushButton(INSTALL_BUTTON)
        set_button_weight(self.install_button, ButtonWeight.PRIMARY)
        self.install_button.clicked.connect(self._confirm)
        footer.addWidget(self.back_button)
        footer.addWidget(self.install_button)
        add_layout(layout, footer)

    @property
    def entry_id(self) -> str:
        """The saved entry whose install the page changes, or '' for a new install."""
        return self._entry_id

    @property
    def plan(self) -> Optional[InstallPlan]:
        """The plan the page shows, or None if planning failed."""
        return self._plan

    def message(self) -> str:
        """Returns the text under the sizes: why Install is disabled, or ''."""
        return self._message.text()

    def size_text(self, label: str) -> str:
        """Returns the shown value of one of `DOWNLOAD_LABEL`, `DISK_LABEL` and `FREE_LABEL`."""
        return self._size_labels[label].text()

    def open_plan(self, engines: Sequence[InstallEngine], profile: Optional[MachineProfile],
                  entry_id: str = '') -> bool:
        """Plans an install for this computer, returning False without a profile or an engine for it. With
        `entry_id`, it plans again the pending install of that saved entry, in its folder and for its accelerator.
        Without it, it plans a new install with the first engine, in the next free folder under
        `AppConfig.BACKEND_INSTALL_DIR`, for the detected accelerator."""
        entry = next((backend for backend in load_backends(self._cache) if backend.id == entry_id), None)
        pending = None if entry is None else pending_install(entry.install)
        engine = engine_for(engines, None if pending is None or entry is None else entry.install)
        if profile is None or engine is None or (entry_id != '' and pending is None):
            return False
        self._engine = engine
        self._profile = profile
        self._entry_id = entry_id
        detected = default_accelerator(profile)
        self.accelerator_combo.blockSignals(True)
        for index, accelerator in enumerate(Accelerator):
            label = ACCELERATOR_LABELS[accelerator]
            self.accelerator_combo.setItemText(index, DETECTED_ACCELERATOR.format(accelerator=label)
                                               if accelerator == detected else label)
        chosen = detected if pending is None else pending.accelerator
        self.accelerator_combo.setCurrentIndex(list(Accelerator).index(chosen))
        self.accelerator_combo.blockSignals(False)
        self._target_dir = self._free_folder(Path(self._app_config.get(AppConfig.BACKEND_INSTALL_DIR))) \
            if pending is None else pending.target_dir
        self._replan()
        return True

    def _free_folder(self, root: Path) -> Path:
        installs = [backend.install for backend in load_backends(self._cache)
                    if backend.install is not None and backend.id != self._entry_id]
        return next_install_dir(installs, root)

    def _change_root(self) -> None:
        folder = choose_install_root(self, self._app_config.get(AppConfig.BACKEND_INSTALL_DIR))
        if folder == '':
            return
        self._app_config.set(AppConfig.BACKEND_INSTALL_DIR, folder)
        self._target_dir = self._free_folder(Path(folder))
        self._replan()

    def _replan(self) -> None:
        """Plans the install for the shown location and accelerator, and shows its sizes and hardware warning, or why
        it can't start."""
        if self._engine is None or self._profile is None:
            return
        self.location_field.setText(str(self._target_dir))
        self.location_field.setCursorPosition(0)
        accelerator = self.accelerator_combo.currentData()
        try:
            self._plan = self._engine.plan(self._profile, self._target_dir, accelerator)
        except (OSError, ValueError) as err:
            self._plan = None
            self._message.setText(PLAN_FAILED.format(error=err))
            self._message.setVisible(True)
            self.fit_strip.setVisible(False)
            self.install_button.setEnabled(False)
            for value in self._size_labels.values():
                value.setText('')
            return
        plan = self._plan
        self._size_labels[DOWNLOAD_LABEL].setText(ABOUT_SIZE.format(size=format_size(plan.download_bytes)))
        self._size_labels[DISK_LABEL].setText(ABOUT_SIZE.format(size=format_size(plan.disk_bytes)))
        self._size_labels[FREE_LABEL].setText(format_size(plan.free_bytes))
        warning = plan_page_message(plan.fit[ModelBase.SD15])
        if warning is not None:
            self.fit_strip.set_state(warning.title, warning.detail, warning_color())
        self.fit_strip.setVisible(warning is not None)
        self._message.setText('' if plan.has_enough_disk else NOT_ENOUGH_SPACE.format(
            needed=format_size(plan.disk_bytes), free=format_size(plan.free_bytes)))
        self._message.setVisible(self._message.text() != '')
        self.install_button.setEnabled(plan.has_enough_disk)

    def _confirm(self) -> None:
        """Plans again to measure free space, then emits `install_confirmed` if the drive has room."""
        self._replan()
        if self._plan is not None and self._plan.has_enough_disk:
            self.install_confirmed.emit(self._plan)
