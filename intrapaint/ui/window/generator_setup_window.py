"""The backend window: saved Stable Diffusion servers, their live status, and a page for adding a server.

The list on the left holds every saved backend (`Cache.BACKENDS`), each kind's unsaved local default server while it
is in use or answering, and an "Other" section for the legacy and development generators. The right side shows the
selected row's page, with its setup checks (`backend_checks`), its Models section (`models_section`) and, for
an install IntraPaint can start, its launch settings, or the add page (`AddBackendPage`), which finds backends to add,
or the install plan page (`InstallPlanPage`). The window saves what those pages report, so every `Cache.BACKENDS`
write happens here. What the window knows about each row, such as its status, Log, launch and install state, is kept
in a `RowStates` (`backend_row_state`).

The window never loads a generator, starts a process or runs an install itself: it emits `use_backend_requested`,
`use_generator_requested`, `disconnect_requested`, `start_requested`, `stop_requested`, `restart_requested`,
`install_requested`, `cancel_install_requested`, `download_model_requested` and `cancel_download_requested`, and
`GeneratorManager` reports back with `mark_active_generator`, `show_connection_error`, `show_process_state`, and the
`show_launch_*`, `show_install_*` and `show_download_*` methods. Launch settings
and model folders save to the entry at once, and `launch_settings_changed` reports each change. An entry an install
runs for is saved with `INSTALL_PENDING_KEY` and no launch command, and gets its launch command once the install
succeeds.

Network checks and detection run through a task runner, a `ResultTaskHolder` unless the owner passes another. They
start only while the window is visible: a timer starts a status round whenever none is running, selecting a backend
checks it, showing the add page scans this computer, and opening a launchable install's Models section scans it for
model folders to suggest, once per window show.
"""
from functools import partial
from typing import Any, Optional, Sequence

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QHideEvent, QIcon, QPalette, QShowEvent
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, \
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_LABELS, KIND_WEBUI, \
    LOCAL_DEFAULT_ID_PREFIX, load_backends, remove_backend, save_backend
from intrapaint.controller.image_generation.backend_detection import CheckResult, FoundBackend, check_backend, \
    entry_environments, entry_install_path, save_found, save_server
from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, InstallResult
from intrapaint.controller.image_generation.backend_install.install_engine import InstallEngine, InstallPlan, \
    InstallProgress
from intrapaint.controller.image_generation.backend_install.install_manifest import StarterModel
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_OWNER_KEY, completed_install, pending_install
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress, DownloadResult
from intrapaint.controller.image_generation.backend_install.model_folders import INSTALL_MODEL_FOLDERS_KEY, \
    delete_model_paths_file, install_model_sources
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus, probe_backend
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.log_view import LogView
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.status_dot import OK_COLOR
from intrapaint.ui.window.add_backend_page import AddBackendPage
from intrapaint.ui.window.backend_checks import SETUP_GUIDE_URL, Check, CheckAction, ChecksView, build_checks
from intrapaint.ui.window.backend_list_widgets import Badge, BackendRow, STRIP_MARGIN, StatusStrip, dim_label, \
    guide_link, heading_label
from intrapaint.ui.window.backend_rows import ListRow, display_address, local_default_rows, row_key_for_target, \
    shown_row_key
from intrapaint.ui.window.backend_row_state import STATE_CONNECTED, InstallPhase, InstallState, RowStates
from intrapaint.ui.window.found_backends_card import VARIANT_LABELS, entry_name
from intrapaint.ui.window.install_plan_page import InstallPlanPage, engine_for, planned_entry, resume_plan
from intrapaint.ui.window.install_progress import InstallControls
from intrapaint.ui.window.launch_settings import ACCELERATOR_CHECKING, LaunchSettings, accelerator_text
from intrapaint.ui.window.model_folders_section import ModelFolders
from intrapaint.ui.window.models_section import ModelsSection
from intrapaint.util.layout import add_layout
from intrapaint.util.result_task import ResultTaskHolder, TaskRunner
from intrapaint.util.shared_constants import APP_ICON_PATH

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup_window'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GEN_SETUP_WINDOW_TITLE = _tr('Image Generators')
LIST_HEADER = _tr('Image generators')
EMPTY_LIST_TEXT = _tr('No image generators yet. Manual editing works without one.')
NO_BACKEND_IN_USE_TEXT = _tr('No image generator in use')
OTHER_SECTION_TITLE = _tr('Other')
ADD_BACKEND_BUTTON = _tr('+ Add image generator...')
IN_USE_BADGE = _tr('In use')
LEGACY_BADGE = _tr('Legacy')
DEV_BADGE = _tr('Dev')
ROW_SUBTITLE = _tr('{address} · {state}')

STATE_NOT_IN_USE = _tr('Not in use')
STARTING_DETAIL = _tr('Starting ComfyUI at {url}')
LOGIN_REQUIRED_DETAIL = _tr('"Use this image generator" asks for the login.')

USE_BUTTON = _tr('Use this image generator')
DISCONNECT_BUTTON = _tr('Disconnect')
STOP_BUTTON = _tr('Stop')
START_BUTTON = _tr('Start')
START_TOOLTIP = _tr('Start this install without switching to it')
RESTART_BUTTON = _tr('Restart')
STOP_TOOLTIP = _tr('Stop the ComfyUI IntraPaint started')
RESTART_DETAIL = _tr('Restart to apply the new launch settings.')
REMOVE_BUTTON = _tr('Remove from list')
NAME_TOOLTIP = _tr('Rename this image generator')
CONNECTION_SECTION_TITLE = _tr('Connection')
ADDRESS_LABEL = _tr('Address')
LAUNCH_SECTION_TITLE = _tr('Launch')
MODELS_SECTION_TITLE = _tr('Models')
LOG_SECTION_TITLE = _tr('Log')
CHECKS_SECTION_TITLE = _tr('Checks')

# How often a visible window checks every backend's status:
POLL_INTERVAL_MS = 10000
# The list's width, in average character widths of its font:
LIST_WIDTH_CHARS = 34
# Lines of text the open Log section shows at least:
LOG_MIN_LINES = 6
# The window's minimum height, in lines of text, which leaves room for the list's rows and buttons:
MIN_HEIGHT_LINES = 16


def open_url(url: QUrl) -> None:
    """Opens a folder or web page in the system's handler for it. Tests replace it."""
    QDesktopServices.openUrl(url)


def _open_folder(path: str) -> None:
    open_url(QUrl.fromLocalFile(path))


class GeneratorSetupWindow(QWidget):
    """Lists saved backends with their status, and shows a backend's page or the add page."""

    use_backend_requested = Signal(object)
    use_generator_requested = Signal(object)
    disconnect_requested = Signal()
    start_requested = Signal(str)
    """The key of a row whose install the user starts without using it."""
    stop_requested = Signal(str)
    """The key of a row whose install IntraPaint started, starting or running, when the user stops it."""
    restart_requested = Signal(str)
    """The key of a row whose running install the user restarts."""
    launch_settings_changed = Signal(str)
    """The key of a row whose launch settings the user changed and the window saved."""
    install_requested = Signal(str, object)
    """The key of a saved entry with a pending install, and the `InstallPlan` to run for it."""
    cancel_install_requested = Signal(str)
    """The key of a row whose running install the user cancels or removes."""
    download_model_requested = Signal(str, object)
    """The key of a launchable row, and the `StarterModel` to download into its install."""
    cancel_download_requested = Signal(str)
    """The key of a row whose running download the user cancels or removes."""

    def __init__(self, cache: Cache, sd_generators: list[SDGenerator], other_generators: list[ImageGenerator],
                 dev_generators: Optional[list[ImageGenerator]] = None, task_runner: Optional[TaskRunner] = None,
                 app_config: Optional[AppConfig] = None, install_engines: Sequence[InstallEngine] = (),
                 starter_models: Sequence[StarterModel] = ()) -> None:
        """Builds the window. It reads and writes `Cache.BACKENDS`, and lists generators without saved entries.

        Parameters
        ----------
        cache: Cache
            Holds the saved backends.
        sd_generators: list[SDGenerator]
            The Stable Diffusion generators, whose status messages go to the Log of the row for their server.
        other_generators: list[ImageGenerator]
            Legacy generators, listed under "Other".
        dev_generators: list[ImageGenerator], optional
            Development generators, listed under "Other" after the legacy ones.
        task_runner: TaskRunner, optional
            Runs network checks and detection off the main thread. Defaults to a `ResultTaskHolder`'s.
        app_config: AppConfig, optional
            Holds the folder installs go under. Required with `install_engines`.
        install_engines: Sequence[InstallEngine], optional
            The engines the add page may offer to install with. Without any, it offers no install.
        starter_models: Sequence[StarterModel], optional
            The models a launchable install's Models section offers to download.
        """
        super().__init__()
        self.setWindowTitle(GEN_SETUP_WINDOW_TITLE)
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self._cache = cache
        self._sd_generators = list(sd_generators)
        self._other_rows: list[ListRow] = []
        for index, generator in enumerate(list(other_generators) + list(dev_generators or [])):
            badge = LEGACY_BADGE if generator in other_generators else DEV_BADGE
            self._other_rows.append(ListRow(f'other:{index}', generator.get_display_name(), generator=generator,
                                         badge=badge))
        # A bound method keeps its holder alive:
        self._run: TaskRunner = ResultTaskHolder().run if task_runner is None else task_runner
        self._row_states = RowStates()
        self._starter_models = starter_models
        # The in-use generator's own row key. `_active_key` is the key of the row the list shows for it:
        self._active_target_key = ''
        self._active_key = ''
        self._has_active_generator = False
        self._selected_key = ''
        # The row whose Log the Log view shows, so that switching rows starts the view at the end:
        self._log_key: Optional[str] = None
        self._polling = False
        self._row_widgets: dict[str, BackendRow] = {}
        self._rows: dict[str, ListRow] = {}
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self.poll_status)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_list())
        self._pages = QStackedWidget()
        self._backend_page = self._build_backend_page()
        self._add_page = AddBackendPage(self._run, install_engines)
        self._add_page.found_chosen.connect(self._choose_found)
        self._add_page.server_detected.connect(self._add_server)
        self._add_page.install_setup_requested.connect(self.show_plan_page)
        self._add_page.machine_detected.connect(self._refresh_page)
        self._add_page.continue_requested.connect(self.close)
        self._pages.addWidget(self._backend_page)
        self._pages.addWidget(self._add_page)
        assert app_config is not None or len(install_engines) == 0, 'Installs need the AppConfig'
        self._plan_page = InstallPlanPage(app_config, cache) if app_config is not None else None
        if self._plan_page is not None:
            self._plan_page.back_requested.connect(self._leave_plan_page)
            self._plan_page.install_confirmed.connect(self._confirm_install)
            self._pages.addWidget(self._plan_page)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setWidget(self._pages)
        self._scroll_area = scroll_area
        self._fit_minimum_width()
        layout.addWidget(scroll_area, stretch=1)
        self.setMinimumHeight(self.fontMetrics().lineSpacing() * MIN_HEIGHT_LINES)

        for index, generator in enumerate(self._sd_generators + [row.generator for row in self._other_rows]):
            assert generator is not None
            generator.status_signal.connect(held_weakly(partial(self._on_generator_status, index)))
        self._rebuild_list()
        if len(load_backends(cache)) == 0:
            self.show_add_page()
        else:
            self.select_row(next(iter(self._rows)))

    # Construction:

    def _build_list(self) -> QWidget:
        panel = QFrame()
        panel.setAutoFillBackground(True)
        panel.setBackgroundRole(QPalette.ColorRole.AlternateBase)
        panel.setFixedWidth(panel.fontMetrics().averageCharWidth() * LIST_WIDTH_CHARS)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(STRIP_MARGIN, STRIP_MARGIN, STRIP_MARGIN, STRIP_MARGIN)
        layout.setSpacing(4)
        header = QLabel(LIST_HEADER)
        header_font = header.font()
        header_font.setWeight(QFont.Weight.DemiBold)
        header.setFont(header_font)
        layout.addWidget(header)
        self._list_message = dim_label()
        layout.addWidget(self._list_message)
        self._row_layout = QVBoxLayout()
        self._row_layout.setContentsMargins(0, 0, 0, 0)
        self._row_layout.setSpacing(2)
        add_layout(layout, self._row_layout)
        layout.addStretch(1)
        other_body = QWidget()
        self._other_layout = QVBoxLayout(other_body)
        self._other_layout.setContentsMargins(0, 0, 0, 0)
        self._other_layout.setSpacing(2)
        self._other_section = PanelSection(OTHER_SECTION_TITLE, other_body, expanded=False)
        self._other_section.set_summary(', '.join(row.name for row in self._other_rows))
        self._other_section.setVisible(len(self._other_rows) > 0)
        layout.addWidget(self._other_section)
        self._add_button = QPushButton(ADD_BACKEND_BUTTON)
        self._add_button.setCheckable(True)
        self._add_button.clicked.connect(self.show_add_page)
        layout.addWidget(self._add_button)
        return panel

    def _build_backend_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        header = QHBoxLayout()
        header.setSpacing(STRIP_MARGIN)
        self._name_field = QLineEdit()
        self._name_field.setFrame(False)
        self._name_field.setFont(heading_label().font())
        self._name_field.setToolTip(NAME_TOOLTIP)
        self._name_field.editingFinished.connect(self._rename_selected)
        self._kind_badge = Badge()
        self._in_use_badge = Badge('', accent=True)
        header.addWidget(self._name_field, stretch=1)
        header.addWidget(self._kind_badge)
        header.addWidget(self._in_use_badge)
        add_layout(layout, header)
        self._description = dim_label()
        layout.addWidget(self._description)

        self._strip = StatusStrip()
        self._strip.button.clicked.connect(self._strip_button_clicked)
        self._start_button = self._strip.add_button(START_BUTTON)
        self._start_button.setToolTip(START_TOOLTIP)
        self._start_button.clicked.connect(self._start_selected)
        self._restart_button = self._strip.add_button(RESTART_BUTTON)
        self._restart_button.clicked.connect(self._restart_selected)
        self._stop_button = self._strip.add_button(STOP_BUTTON)
        self._stop_button.setToolTip(STOP_TOOLTIP)
        self._stop_button.clicked.connect(self._stop_selected)
        for button in (self._start_button, self._restart_button, self._stop_button):
            button.setVisible(False)
        self._install_controls = InstallControls(self._strip)
        self._install_controls.cancel_clicked.connect(self._cancel_selected_install)
        self._install_controls.resume_clicked.connect(self._resume_selected_install)
        self._install_controls.change_location_clicked.connect(self._change_install_location)
        self._install_controls.guide_clicked.connect(
            held_weakly(partial(self._run_check_action, CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL)))
        layout.addWidget(self._strip)
        layout.addWidget(self._install_controls.steps_view)

        self._checks_view = ChecksView()
        self._checks_view.action_triggered.connect(self._run_check_action)
        self._checks_section = PanelSection(CHECKS_SECTION_TITLE, self._checks_view)
        self._checks_section.setVisible(False)
        layout.addWidget(self._checks_section)

        connection_body = QWidget()
        connection_layout = QHBoxLayout(connection_body)
        connection_layout.setContentsMargins(0, 4, 0, 4)
        connection_layout.addWidget(QLabel(ADDRESS_LABEL))
        self._address_field = QLineEdit()
        self._address_field.editingFinished.connect(self._change_selected_address)
        connection_layout.addWidget(self._address_field, stretch=1)
        self._connection_section = PanelSection(CONNECTION_SECTION_TITLE, connection_body)
        layout.addWidget(self._connection_section)
        self._launch_settings = LaunchSettings()
        self._launch_settings.value_changed.connect(self._save_install_value)
        self._launch_settings.open_folder_requested.connect(_open_folder)
        self._launch_section = PanelSection(LAUNCH_SECTION_TITLE, self._launch_settings)
        self._launch_section.setVisible(False)
        layout.addWidget(self._launch_section)
        self._models = ModelsSection(MODELS_SECTION_TITLE, self._run, self._starter_models, self)
        self._models.folders_changed.connect(self._save_model_folders)
        self._models.download_requested.connect(self._download_model)
        self._models.cancel_download_requested.connect(self._cancel_download)
        self._models_section = self._models.section
        layout.addWidget(self._models_section)

        self._log_view = LogView()
        self._log_view.setMinimumHeight(self._log_view.fontMetrics().lineSpacing() * LOG_MIN_LINES)
        self._log_section = PanelSection(LOG_SECTION_TITLE, self._log_view, expanded=False)
        layout.addWidget(self._log_section)
        layout.addStretch(1)

        footer = QHBoxLayout()
        footer.addWidget(guide_link())
        footer.addStretch(1)
        self._remove_button = QPushButton(REMOVE_BUTTON)
        set_button_weight(self._remove_button, ButtonWeight.DANGER)
        self._remove_button.clicked.connect(self._remove_selected)
        footer.addWidget(self._remove_button)
        add_layout(layout, footer)
        return page

    # Public interface:

    @property
    def selected_key(self) -> str:
        """The key of the row whose page shows, or '' while the add page shows."""
        return self._selected_key

    def row_keys(self) -> list[str]:
        """Returns the keys of the listed rows, Stable Diffusion rows first, then Other's."""
        return list(self._rows)

    def is_add_page_shown(self) -> bool:
        """Returns whether the add page shows instead of a backend's page."""
        return self._pages.currentWidget() is self._add_page

    def status_text(self) -> tuple[str, str]:
        """Returns the selected page's status strip state and detail."""
        return self._strip.state_label.text(), self._strip.detail_label.text()

    def strip_button(self) -> QPushButton:
        """Returns the status strip's action button."""
        return self._strip.button

    def strip_buttons(self) -> list[QPushButton]:
        """Returns the status strip's shown buttons, in order: Start, Restart and Stop where they apply, an install's
        buttons, then the action button."""
        buttons = [self._start_button, self._restart_button, self._stop_button, *self._install_controls.buttons(),
                   self._strip.button]
        return [button for button in buttons if button.isVisibleTo(self._strip)]

    def install_controls(self) -> InstallControls:
        """Returns the strip's install buttons and the steps view."""
        return self._install_controls

    def plan_page(self) -> Optional[InstallPlanPage]:
        """Returns the install plan page, or None without an `AppConfig`."""
        return self._plan_page

    def is_plan_page_shown(self) -> bool:
        """Returns whether the install plan page shows."""
        return self._plan_page is not None and self._pages.currentWidget() is self._plan_page

    def log_section(self) -> PanelSection:
        """Returns the Log section."""
        return self._log_section

    def launch_settings(self) -> LaunchSettings:
        """Returns the Launch section's settings widget."""
        return self._launch_settings

    def is_launch_section_shown(self) -> bool:
        """Returns whether the selected page shows its launch settings."""
        return self._launch_section.isVisibleTo(self._backend_page)

    def model_folders(self) -> ModelFolders:
        """Returns the Models section's body."""
        return self._models.folders

    def models_section(self) -> PanelSection:
        """Returns the Models section."""
        return self._models_section

    def add_page(self) -> AddBackendPage:
        """Returns the add page."""
        return self._add_page

    def shown_checks(self) -> list[Check]:
        """Returns the checks the selected page shows, or [] while it shows none."""
        return self._checks_view.checks if self._checks_section.isVisibleTo(self._backend_page) else []

    def check_action_buttons(self) -> list[QPushButton]:
        """Returns the buttons of the selected page's checks, in order."""
        return self._checks_view.action_buttons()

    def mark_active_generator(self, generator: ImageGenerator) -> None:
        """Shows which generator IntraPaint is using. A generator with no row, such as the null generator, marks
        none."""
        self._has_active_generator = True
        self._active_target_key = self.row_key_for_generator(generator)
        self._rebuild_list()
        self._refresh()

    def show_connection_error(self, key: str, reason: str) -> None:
        """Shows that using a row's backend failed, with the reason, in its status and Log."""
        state = self._row_states[shown_row_key(key, load_backends(self._cache))]
        state.status = BackendStatus(BackendState.UNREACHABLE, reason)
        state.add_log(reason)
        self._refresh()

    def is_starting(self, key: str) -> bool:
        """Returns whether a row's install is shown as starting."""
        return self._row_states[key].starting

    def show_launch_started(self, key: str) -> None:
        """Shows that IntraPaint is starting a row's install, until `show_launch_failed` or `show_launch_ended`."""
        self._row_states[key].launch_started()
        self._refresh()

    def show_launch_output(self, key: str, line: str) -> None:
        """Adds a line of a started install's output to its row's Log."""
        self._row_states[key].add_log(line)
        if key == self._selected_key:
            self._refresh_log()

    def show_launch_failed(self, key: str, message: str, log_tail: list[str]) -> None:
        """Shows why starting a row's install failed, with its last output lines, in the status strip and Log."""
        self._row_states[key].launch_failed(message, log_tail)
        self._refresh()

    def show_launch_ended(self, key: str, stopped: bool = False) -> None:
        """Ends a row's starting state after a launch that succeeded, or was stopped if `stopped` is set."""
        self._row_states[key].launch_ended(stopped)
        self._refresh()

    def show_process_state(self, key: str, running: bool, restart_needed: bool) -> None:
        """Shows whether a row's install that IntraPaint started runs, and whether it runs with older launch
        settings."""
        self._row_states[key].set_process_state(running, restart_needed)
        self._refresh()

    def show_install_started(self, key: str) -> None:
        """Shows that IntraPaint is installing a saved entry, until `show_install_finished`."""
        self._row_states[key].install_started()
        self._refresh()

    def show_install_progress(self, key: str, progress: InstallProgress) -> None:
        """Shows an install's step on its row and page, and adds its output line to the row's Log."""
        if self._row_states[key].install_progress(progress):
            self._refresh()
        elif key == self._selected_key:
            self._refresh_log()

    def show_install_finished(self, key: str, outcome: InstallOutcome) -> None:
        """Shows how an install ended. Success gives the entry its launch command and asks to start it, opening the
        Models section if it has no model folders. Failure opens the Log. An entry removed since is ignored."""
        row = self._rows.get(key)
        if row is None:
            return
        self._row_states[key].install_finished(outcome)
        entry = row.entry
        if outcome.result == InstallResult.SUCCEEDED and entry is not None and entry.install is not None \
                and outcome.installed is not None:
            entry.install = completed_install(entry.install, outcome.installed)
            save_backend(self._cache, entry)
            self._rebuild_list()
            if key == self._selected_key and len(install_model_sources(entry.install)) == 0:
                self._models_section.set_expanded(True)
            self.start_requested.emit(key)
        elif outcome.result == InstallResult.FAILED and key == self._selected_key:
            self._log_section.set_expanded(True)
        self._refresh()

    def show_download_progress(self, key: str, progress: DownloadProgress) -> None:
        """Shows a starter model download's progress on its row and in its Models section."""
        if key in self._rows:
            self._row_states[key].download_progress(progress)
            self._refresh()

    def show_download_finished(self, key: str, outcome: DownloadOutcome) -> None:
        """Shows how a starter model download ended. After success, checks the row again so its checkpoint count
        updates."""
        if key not in self._rows:
            return
        self._row_states[key].download_finished(outcome)
        self._refresh()
        if outcome.result == DownloadResult.SUCCEEDED and key == self._selected_key:
            self.check_selected()

    def show_plan_page(self, entry_id: str = '') -> None:
        """Shows the install plan page for a new install, or for a saved entry's pending install. Does nothing until
        the add page knows this computer and an engine supports it."""
        if self._plan_page is None or not self._plan_page.open_plan(self._add_page.offered_engines,
                                                                    self._add_page.machine_profile, entry_id):
            return
        self._selected_key = entry_id
        self._pages.setCurrentWidget(self._plan_page)
        self._add_button.setChecked(entry_id == '')
        self._refresh()

    def select_row(self, key: str) -> None:
        """Shows a listed row's page."""
        assert key in self._rows, f'No row {key}'
        self._selected_key = key
        self._pages.setCurrentWidget(self._backend_page)
        self._add_button.setChecked(False)
        if key.startswith('other:'):
            self._other_section.set_expanded(True)
        self._refresh()
        if self.isVisible():
            self.check_selected()

    def show_add_page(self) -> None:
        """Shows the add page in place of a backend's page. The page scans this computer when it shows."""
        self._selected_key = ''
        self._pages.setCurrentWidget(self._add_page)
        self._add_button.setChecked(True)
        self._refresh()

    def check_selected(self) -> None:
        """Checks the selected Stable Diffusion backend's server and install, unless its check is running."""
        row = self._rows.get(self._selected_key)
        if row is None or row.generator is not None or self._row_states[row.key].checking:
            return
        self._row_states[row.key].checking = True
        install_path = None if row.entry is None else entry_install_path(row.entry)
        install = None if row.entry is None else row.entry.install
        has_model_folders = install is not None and len(install_model_sources(install)) > 0
        environments = [] if row.entry is None else entry_environments(row.entry)
        self._run(partial(_check, row.key, row.url, install_path, has_model_folders, environments), self._apply_check)

    def poll_status(self) -> None:
        """Starts a status check of every saved backend and both local default servers, unless one is running."""
        if self._polling:
            return
        targets = [(key, row.kind, row.url) for key, row in local_default_rows().items()]
        targets += [(entry.id, entry.kind, entry.url) for entry in load_backends(self._cache)]
        self._polling = True
        self._run(partial(_probe_all, targets), self._apply_poll_results)

    # Status results:

    def _apply_poll_results(self, results: list[tuple[str, BackendStatus]]) -> None:
        self._polling = False
        selected_status = self._row_states[self._selected_key].status
        for key, status in results:
            state = self._row_states[key]
            changed = state.status != status and state.install is None
            state.status = status
            if changed and (key in self._rows or status.state != BackendState.UNREACHABLE):
                state.add_log(state.state_text(key == self._active_key)
                              + (f': {status.reason}' if status.reason else ''))
            if status.state != BackendState.UNREACHABLE:
                state.launch_failure = None
        self._rebuild_list()
        self._refresh()
        status = self._row_states[self._selected_key].status
        if self.isVisible() and status is not None and (selected_status is None
                                                        or status.state != selected_status.state):
            self.check_selected()

    def _apply_check(self, result: tuple[str, str, CheckResult]) -> None:
        key, url, check = result
        state = self._row_states[key]
        state.checking = False
        row = self._rows.get(key)
        if row is None or row.url != url:
            return
        install = {} if row.entry is None or row.entry.install is None else row.entry.install
        install_path = None if row.entry is None else entry_install_path(row.entry)
        variant = None if check.install is None else check.install.webui_variant
        kind_label = VARIANT_LABELS.get(variant or '', KIND_LABELS[row.kind])
        owner = install.get(INSTALL_OWNER_KEY)
        state.accelerator = accelerator_text(check)
        state.checkpoint_count = check.checkpoint_count
        state.checks = build_checks(check, url, display_address(url), kind_label, install_path,
                                         launchable=row.kind == KIND_COMFYUI and INSTALL_LAUNCH_COMMAND_KEY in install,
                                         is_webui=row.kind == KIND_WEBUI, owner=owner if isinstance(owner, str) else '')
        if key == self._selected_key:
            self._refresh_page()

    def _choose_found(self, found: FoundBackend) -> None:
        """Saves a backend the add page found and shows its page. "Use" on a running server also asks to use it."""
        key = save_found(self._cache, found, entry_name(found))
        self._show_added(key, found.is_running)
        if found.is_running and key != self._active_key:
            self.use_backend_requested.emit(self._rows[key].target)

    def _add_server(self, kind: str, url: str) -> None:
        """Saves a server the add page detected and shows its page, without using it."""
        self._show_added(save_server(self._cache, kind, url), True)

    def _show_added(self, key: str, running: bool) -> None:
        """Lists a row the add page added, and shows its page."""
        if running:
            self._row_states[key].status = BackendStatus(BackendState.REACHABLE)
        self._rebuild_list()
        self.select_row(key)

    def _on_generator_status(self, index: int, message: str) -> None:
        generators: list[ImageGenerator] = [*self._sd_generators]
        generators += [row.generator for row in self._other_rows if row.generator is not None]
        key = shown_row_key(self.row_key_for_generator(generators[index]), load_backends(self._cache))
        if key != '':
            self._row_states[key].add_log(message)
            if key == self._selected_key:
                self._refresh_log()

    # Page actions:

    def _run_check_action(self, action: CheckAction, value: str) -> None:
        if action == CheckAction.COPY_LINE:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(value)
        elif action == CheckAction.OPEN_FOLDER:
            open_url(QUrl.fromLocalFile(value))
        elif action == CheckAction.OPEN_GUIDE:
            open_url(QUrl(value))
        elif action == CheckAction.SHOW_MODELS:
            self._models_section.set_expanded(True)
            self._scroll_area.ensureWidgetVisible(self._models_section)
        else:
            assert action == CheckAction.RETRY
            self.poll_status()
            self.check_selected()

    def _strip_button_clicked(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None:
            return
        if self._row_states[row.key].starting:
            self.stop_requested.emit(row.key)
        elif row.key == self._active_key:
            self.disconnect_requested.emit()
        elif row.generator is not None:
            self.use_generator_requested.emit(row.generator)
        else:
            self._row_states[row.key].status = None
            self._row_states[row.key].launch_failure = None
            self.use_backend_requested.emit(row.target)

    def _rename_selected(self) -> None:
        row = self._rows.get(self._selected_key)
        name = self._name_field.text().strip()
        if row is None or row.entry is None or name == '' or name == row.entry.name:
            if row is not None:
                self._name_field.setText(row.name)
            return
        row.entry.name = name
        save_backend(self._cache, row.entry)
        self._rebuild_list()
        self._refresh()

    def _change_selected_address(self) -> None:
        row = self._rows.get(self._selected_key)
        url = self._address_field.text().strip()
        if row is None or row.entry is None or url == '' or url == row.entry.url:
            if row is not None:
                self._address_field.setText(row.url)
            return
        row.entry.url = url
        save_backend(self._cache, row.entry)
        self._row_states[row.key].status = None
        self._rebuild_list()
        self._refresh()
        if row.key == self._active_key:
            self.use_backend_requested.emit(BackendTarget.for_entry(row.entry))

    def _remove_selected(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        install = self._row_states[row.key].install
        if install is not None and install.phase == InstallPhase.RUNNING:
            self.cancel_install_requested.emit(row.key)
        if self._row_states[row.key].download is not None:
            self.cancel_download_requested.emit(row.key)
        if row.key == self._active_key:
            self.disconnect_requested.emit()
        elif self._row_states[row.key].starting or self._row_states[row.key].running:
            self.stop_requested.emit(row.key)
        remove_backend(self._cache, row.key)
        delete_model_paths_file(row.key)
        self._row_states.forget(row.key)
        self._rebuild_list()
        if len(self._rows) == 0 or all(key.startswith('other:') for key in self._rows):
            self.show_add_page()
        else:
            self.select_row(next(iter(self._rows)))

    def _start_selected(self) -> None:
        if self._selected_key in self._rows:
            self.start_requested.emit(self._selected_key)

    def _restart_selected(self) -> None:
        if self._selected_key in self._rows:
            self.restart_requested.emit(self._selected_key)

    def _stop_selected(self) -> None:
        if self._selected_key in self._rows:
            self.stop_requested.emit(self._selected_key)

    def _cancel_selected_install(self) -> None:
        if self._selected_key in self._rows:
            self.cancel_install_requested.emit(self._selected_key)

    def _change_install_location(self) -> None:
        self.show_plan_page(self._selected_key)

    def _resume_selected_install(self) -> None:
        """Plans the selected entry's pending install again and asks to run it, or shows its plan page when it can't
        start, such as on a drive without room."""
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        plan = resume_plan(self._add_page.offered_engines, self._add_page.machine_profile, row.entry)
        if plan is None:
            self.show_plan_page(row.key)
        else:
            self.install_requested.emit(row.key, plan)

    def _leave_plan_page(self) -> None:
        assert self._plan_page is not None
        if self._plan_page.entry_id in self._rows:
            self.select_row(self._plan_page.entry_id)
        else:
            self.show_add_page()

    def _confirm_install(self, plan: InstallPlan) -> None:
        """Saves the entry a confirmed install runs for, with its pending install, shows its page, and asks to run
        it. A new install gets the next free port."""
        assert self._plan_page is not None
        row = self._rows.get(self._plan_page.entry_id)
        entry = planned_entry(plan, None if row is None else row.entry, load_backends(self._cache))
        save_backend(self._cache, entry)
        self._rebuild_list()
        self.select_row(entry.id)
        self.install_requested.emit(entry.id, plan)

    def _save_install_value(self, key: str, value: Any) -> None:
        """Saves one value of the selected row's `install` dict, and reports the change."""
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None or row.entry.install is None:
            return
        install = dict(row.entry.install)
        install[key] = value
        row.entry.install = install
        save_backend(self._cache, row.entry)
        self.launch_settings_changed.emit(row.key)
        self._refresh()

    def _save_model_folders(self, items: list) -> None:
        self._save_install_value(INSTALL_MODEL_FOLDERS_KEY, items)

    def _download_model(self, model: StarterModel) -> None:
        if self._selected_key in self._rows:
            self.download_model_requested.emit(self._selected_key, model)

    def _cancel_download(self) -> None:
        self.cancel_download_requested.emit(self._selected_key)

    # Window events:

    def showEvent(self, event: Optional[QShowEvent]) -> None:  # pylint: disable=invalid-name
        """Fits the minimum width to the polished page, starts status polling, and checks the selected backend."""
        super().showEvent(event)
        self._fit_minimum_width()
        self._add_page.detect_machine()
        self.poll_status()
        self._poll_timer.start()
        self.check_selected()

    def hideEvent(self, event: Optional[QHideEvent]) -> None:  # pylint: disable=invalid-name
        """Stops status polling, drops the model folder scan so the next show scans again, and hides the add page's
        startup footer unless the window was only minimized."""
        super().hideEvent(event)
        if event is None or not event.spontaneous():
            self._add_page.set_startup_footer(False)
        self._poll_timer.stop()
        self._models.forget_scan()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Leaves room for the list and a page with a long status detail."""
        metrics = self.fontMetrics()
        return QSize(metrics.averageCharWidth() * LIST_WIDTH_CHARS * 3, metrics.height() * 30)

    # Helpers:

    def row_key_for_generator(self, generator: ImageGenerator) -> str:
        """Returns the key of the row a generator is using, or '' if it has none, such as the null generator."""
        if isinstance(generator, SDGenerator):
            return row_key_for_target(generator.backend_target)
        return next((row.key for row in self._other_rows if row.generator is generator), '')

    def _rebuild_list(self) -> None:
        """Rebuilds the rows when the set of rows or their names change, then refreshes them."""
        rows: dict[str, ListRow] = {}
        backends = load_backends(self._cache)
        self._active_key = shown_row_key(self._active_target_key, backends)
        self._selected_key = shown_row_key(self._selected_key, backends)
        for key, row in local_default_rows().items():
            status = self._row_states[key].status
            if shown_row_key(key, backends) == key and (key == self._active_key or key == self._selected_key or (
                    status is not None and status.state != BackendState.UNREACHABLE)):
                rows[key] = row
        for entry in backends:
            rows[entry.id] = ListRow(entry.id, entry.name, entry.kind, entry.url, entry, badge=KIND_LABELS[entry.kind])
            state = self._row_states[entry.id]
            if state.install is None and not state.starting and pending_install(entry.install) is not None:
                state.install = InstallState(InstallPhase.STOPPED)
        sd_order = [key for key in rows if not key.startswith(LOCAL_DEFAULT_ID_PREFIX)] \
            + [key for key in rows if key.startswith(LOCAL_DEFAULT_ID_PREFIX)]
        rows = {key: rows[key] for key in sd_order}
        for row in self._other_rows:
            rows[row.key] = row
        if [(key, row.name) for key, row in rows.items()] != [(key, row.name) for key, row in self._rows.items()]:
            for widget in self._row_widgets.values():
                widget.setParent(None)
                widget.deleteLater()
            self._row_widgets = {}
            for key, row in rows.items():
                widget = BackendRow(row.key, row.name, row.badge)
                widget.selected.connect(self.select_row)
                (self._other_layout if row.generator is not None else self._row_layout).addWidget(widget)
                self._row_widgets[key] = widget
        self._rows = rows
        if self._selected_key != '' and self._selected_key not in rows:
            self.show_add_page()

    def _refresh(self) -> None:
        """Updates the rows, the list message and the selected page from the current state."""
        for key, widget in self._row_widgets.items():
            row = self._rows[key]
            state = self._row_states[key]
            widget.set_selected(key == self._selected_key)
            widget.in_use_badge.set_badge_text(IN_USE_BADGE if key == self._active_key else '')
            if row.generator is not None:
                widget.dot.set_color(OK_COLOR if key == self._active_key else None)
                widget.subtitle.set_full_text(row.generator.get_description())
            else:
                active = key == self._active_key
                widget.dot.set_color(state.state_color(active, self.palette()))
                widget.subtitle.set_full_text(ROW_SUBTITLE.format(address=display_address(row.url),
                                                                  state=state.list_text(active).lower()))
        sd_rows = [key for key in self._rows if not key.startswith('other:')]
        if len(sd_rows) == 0:
            self._list_message.setText(EMPTY_LIST_TEXT)
        elif self._has_active_generator and self._active_key == '':
            self._list_message.setText(NO_BACKEND_IN_USE_TEXT)
        else:
            self._list_message.setText('')
        self._list_message.setVisible(self._list_message.text() != '')
        self._refresh_page()
        self._fit_minimum_width()

    def _refresh_page(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None:
            return
        active = row.key == self._active_key
        state = self._row_states[row.key]
        status = state.status
        if not self._name_field.hasFocus():
            self._name_field.setText(row.name)
            self._name_field.setCursorPosition(0)
        self._name_field.setReadOnly(row.entry is None)
        self._name_field.setToolTip(NAME_TOOLTIP if row.entry is not None else '')
        self._kind_badge.set_badge_text(row.badge)
        self._in_use_badge.set_badge_text(IN_USE_BADGE if active else '')
        self._remove_button.setVisible(row.entry is not None)
        pending = row.is_pending
        self._connection_section.setVisible(row.generator is None and not pending)
        if not self._address_field.hasFocus():
            self._address_field.setText(row.url)
            self._address_field.setCursorPosition(0)
        self._address_field.setReadOnly(row.entry is None)
        launchable = row.is_launchable
        self._launch_section.setVisible(launchable)
        if launchable:
            assert row.entry is not None and row.entry.install is not None
            accelerator = ACCELERATOR_CHECKING if state.accelerator is None else state.accelerator
            self._launch_settings.show_install(row.entry.install, accelerator)
        self._models.show_row(row, state)
        if row.generator is not None:
            self._description.setText(row.generator.get_description())
            self._description.setVisible(True)
            self._strip.set_state(STATE_CONNECTED if active else STATE_NOT_IN_USE, '',
                                  OK_COLOR if active else None)
        else:
            self._description.setVisible(False)
            detail = ''
            if state.starting:
                detail = STARTING_DETAIL.format(url=display_address(row.url))
            elif status is not None and status.state == BackendState.UNREACHABLE:
                detail = state.launch_failure if state.launch_failure is not None else status.reason
            elif state.restart_needed:
                detail = RESTART_DETAIL
            elif status is not None and status.state == BackendState.LOGIN_REQUIRED and not active:
                detail = LOGIN_REQUIRED_DETAIL
            self._strip.set_state(state.state_text(active), detail, state.state_color(active, self.palette()))
        checks = [] if row.generator is not None or state.starting or pending else state.checks
        self._checks_view.set_checks(checks)
        self._checks_section.setVisible(len(checks) > 0)
        starting = state.starting
        self._strip.button.setText(STOP_BUTTON if starting else DISCONNECT_BUTTON if active else USE_BUTTON)
        set_button_weight(self._strip.button, ButtonWeight.STANDARD if active or starting else ButtonWeight.PRIMARY)
        running = state.running and not starting
        answering = status is not None and status.state != BackendState.UNREACHABLE
        can_resume = self._add_page.machine_profile is not None and row.entry is not None \
            and engine_for(self._add_page.offered_engines, row.entry.install) is not None
        installing = self._install_controls.show_row(state, can_resume, self.palette())
        self._strip.button.setVisible(not installing)
        self._start_button.setVisible(launchable and not starting and not running and not active and not answering
                                      and not installing)
        self._restart_button.setVisible(running and not installing)
        self._stop_button.setVisible(running and not installing)
        self._refresh_log()

    def _fit_minimum_width(self) -> None:
        """Keeps the window wide enough for the pages' content, and for the vertical scroll bar that a tall page shows
        at the window's minimum height.

        The pages' width depends on the backend page's badges, sections and strip buttons, and on their style, which
        applies only once the window is shown, so this runs on each refresh and on show. Before the window is first
        shown, hiding a widget leaves stale sizes cached both in its own layout and in its parent's, so every layout
        under the pages is invalidated and every widget updates its geometry first.
        """
        for layout in self._pages.findChildren(QLayout):
            layout.invalidate()
        for widget in self._pages.findChildren(QWidget):
            widget.updateGeometry()
        scroll_bar = self._scroll_area.verticalScrollBar()
        self._scroll_area.setMinimumWidth(self._pages.minimumSizeHint().width()
                                          + (0 if scroll_bar is None else scroll_bar.sizeHint().width()))

    def _refresh_log(self) -> None:
        lines = self._row_states[self._selected_key].log
        self._log_view.set_log('\n'.join(lines), scroll_to_end=self._log_key != self._selected_key)
        self._log_key = self._selected_key
        self._log_section.set_summary(lines[-1] if lines else '')


def _probe_all(targets: list[tuple[str, str, str]]) -> list[tuple[str, BackendStatus]]:
    """Checks each `(key, kind, url)` target in turn. Runs off the main thread."""
    return [(key, probe_backend(kind, url)) for key, kind, url in targets]


def _check(key: str, url: str, install_path: Optional[str], has_model_folders: bool, environments: list[str]) \
        -> tuple[str, str, CheckResult]:
    """Checks a row's backend, returning its key and URL with the result. Runs off the main thread."""
    return key, url, check_backend(url, install_path, has_model_folders, environments)
