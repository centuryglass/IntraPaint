"""The backend window: saved Stable Diffusion servers, their live status, and a page for adding a server.

The list on the left holds every saved backend (`Cache.BACKENDS`), each kind's unsaved local default server while it
is in use or answering, and an "Other" section for the legacy and development generators. The right side shows the
selected row's page, with its setup checks (`backend_checks`) and, for an install IntraPaint can start, its launch
settings, or the add page, which lists the backends detection finds on this computer. The window never loads a
generator or runs an install itself: it emits `use_backend_requested`, `use_generator_requested`,
`disconnect_requested`, `start_requested`, `stop_requested` and `restart_requested`, and `GeneratorManager` reports
back with `mark_active_generator`, `show_connection_error`, `show_process_state` and the `show_launch_*` methods. Launch
settings save to the entry at once, and `launch_settings_changed` reports each change.

Network checks and detection run through a task runner, an `AsyncTask` per call unless the owner passes another. They
start only while the window is visible: a timer starts a status round whenever none is running, selecting a backend
checks it, and opening the add page scans this computer.
"""
import datetime
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QProcess, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QHideEvent, QIcon, QPalette, QShowEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, \
    QLayout, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget
from sd_backend_client import FindingCode

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_LABELS, KIND_WEBUI, \
    LOCAL_DEFAULT_ID_PREFIX, SavedBackend, find_by_url, is_local_default_url, load_backends, remove_backend, \
    save_backend
from intrapaint.controller.image_generation.backend_detection import CheckResult, FoundBackend, check_backend, \
    entry_install_path, find_in_folder, find_local_backends, probe_local_servers, save_found
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_EXTRA_ARGS_KEY, \
    INSTALL_LAUNCH_COMMAND_KEY, INSTALL_OWNER_KEY, INSTALL_START_WITH_APP_KEY, INSTALL_STOP_ON_EXIT_KEY, \
    install_extra_args, install_switch
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus, DetectedBackend, \
    detect_backend, probe_backend
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.ui.window.backend_checks import Check, CheckAction, ChecksView, SETUP_GUIDE_URL, build_checks
from intrapaint.ui.window.backend_list_widgets import Badge, BackendRow, STRIP_MARGIN, StatusStrip, dim_label
from intrapaint.ui.window.found_backends_card import FoundBackendsCard, VARIANT_LABELS, entry_name
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import APP_ICON_PATH

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup_window'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GEN_SETUP_WINDOW_TITLE = _tr('Image Generator Selection')
LIST_HEADER = _tr('Backends')
EMPTY_LIST_TEXT = _tr('No backends yet. Manual editing works without one.')
NO_BACKEND_IN_USE_TEXT = _tr('No backend in use')
OTHER_SECTION_TITLE = _tr('Other')
ADD_BACKEND_BUTTON = _tr('+ Add backend...')
IN_USE_BADGE = _tr('In use')
LEGACY_BADGE = _tr('Legacy')
DEV_BADGE = _tr('Dev')
LOCAL_DEFAULT_NAME = _tr('{kind} on this computer')
ROW_SUBTITLE = _tr('{address} · {state}')

STATE_CHECKING = _tr('Checking')
STATE_CONNECTED = _tr('Connected and in use')
STATE_REACHABLE = _tr('Reachable')
STATE_LOGIN_REQUIRED = _tr('Login required')
STATE_UNREACHABLE = _tr('Not reachable')
STATE_NOT_IN_USE = _tr('Not in use')
STATE_STARTING = _tr('Starting...')
STARTING_DETAIL = _tr('Starting ComfyUI at {url}')
LAUNCH_FAILED_LOG = _tr('Starting failed: {message}')
LAUNCH_STOPPED_LOG = _tr('Start stopped')
LOGIN_REQUIRED_DETAIL = _tr('"Use this backend" asks for the login.')

USE_BUTTON = _tr('Use this backend')
DISCONNECT_BUTTON = _tr('Disconnect')
STOP_BUTTON = _tr('Stop')
START_BUTTON = _tr('Start')
START_TOOLTIP = _tr('Start this install without switching to it')
RESTART_BUTTON = _tr('Restart')
STOP_TOOLTIP = _tr('Stop the ComfyUI IntraPaint started')
RESTART_DETAIL = _tr('Restart to apply the new launch settings.')
REMOVE_BUTTON = _tr('Remove from list')
NAME_TOOLTIP = _tr('Rename this backend')
CONNECTION_SECTION_TITLE = _tr('Connection')
ADDRESS_LABEL = _tr('Address')
LAUNCH_SECTION_TITLE = _tr('Launch')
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
LOG_SECTION_TITLE = _tr('Log')
CHECKS_SECTION_TITLE = _tr('Checks')
GUIDE_LINK = _tr('Manual setup guide')
CHOOSE_FOLDER_TITLE = _tr('Choose a ComfyUI, Forge or A1111 folder')
FOLDER_EMPTY_TEXT = _tr('No ComfyUI, Forge or A1111 install in {folder}.')
LOG_LINE = _tr('{time}  {message}')

ADD_PAGE_TITLE = _tr('Set up AI image generation')
ADD_PAGE_TEXT = _tr('IntraPaint generates images with ComfyUI or Forge/A1111 running on this computer or another one.')
CONNECT_CARD_TITLE = _tr('Connect to a server')
CONNECT_BUTTON = _tr('Connect')
CONNECT_HINT = _tr('The kind is detected from the address.')
CONNECTING_TEXT = _tr('Connecting to {url}...')
ADDRESS_PLACEHOLDER = 'http://192.168.1.20:8188'

# How often a visible window checks every backend's status:
POLL_INTERVAL_MS = 10000
# The list's width, in average character widths of its font:
LIST_WIDTH_CHARS = 34
# Lines of text the open Log section shows at least:
LOG_MIN_LINES = 6
# The window's minimum height, in lines of text, which leaves room for the list's rows and buttons:
MIN_HEIGHT_LINES = 16
# The heading font's size, relative to the window's:
HEADING_SCALE = 1.4

# Runs `work` off the main thread, then passes its result to the callback on the main thread:
TaskRunner = Callable[[Callable[[], Any], Callable[[Any], None]], None]


def open_url(url: QUrl) -> None:
    """Opens a folder or web page in the system's handler for it. Tests replace it."""
    QDesktopServices.openUrl(url)


def choose_folder(parent: QWidget) -> str:
    """Asks for a folder to look for an install in, returning '' if the user cancels. Tests replace it."""
    return QFileDialog.getExistingDirectory(parent, CHOOSE_FOLDER_TITLE)


class _ResultTask(AsyncTask):
    """An `AsyncTask` that emits the value its work returns."""

    result_ready = Signal(object)

    def __init__(self, work: Callable[[], Any]) -> None:
        super().__init__(partial(_emit_result, work))

    def signals(self) -> list:
        """Passes `result_ready` to the work's wrapper."""
        return [self.result_ready]


def _emit_result(work: Callable[[], Any], result_signal) -> None:
    result_signal.emit(work())


class _TaskHolder(QObject):
    """Keeps running `_ResultTask`s alive until they finish."""

    def __init__(self) -> None:
        super().__init__()
        self._tasks: set[_ResultTask] = set()

    def run(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        """Runs `work` on a worker thread, and `on_done` with its result on the main thread."""
        task = _ResultTask(work)
        self._tasks.add(task)
        task.result_ready.connect(on_done)
        task.finish_signal.connect(self._forget)
        task.start()

    def _forget(self) -> None:
        task = self.sender()
        if isinstance(task, _ResultTask):
            self._tasks.discard(task)


def row_key_for_target(target: BackendTarget) -> str:
    """Returns the key of the list row a Stable Diffusion server belongs to, or '' if it has none, such as a
    `--server_url` URL with no saved entry."""
    if target.entry is not None:
        return target.entry.id
    if is_local_default_url(target.kind, target.url):
        return f'{LOCAL_DEFAULT_ID_PREFIX}{target.kind}'
    return ''


def _display_address(url: str) -> str:
    """Returns a URL without its scheme, as the list shows it."""
    return url.split('://', 1)[-1].rstrip('/')


def _time_now() -> str:
    return datetime.datetime.now().strftime('%H:%M:%S')


@dataclass
class _Row:
    """One list entry. A Stable Diffusion row has a kind and URL, and `entry` if it is saved. An Other row has a
    generator instead."""
    key: str
    name: str
    kind: str = ''
    url: str = ''
    entry: Optional[SavedBackend] = None
    generator: Optional[ImageGenerator] = None
    badge: str = ''

    @property
    def target(self) -> BackendTarget:
        """Returns the server this row connects to. Only Stable Diffusion rows have one."""
        assert self.kind != ''
        return BackendTarget.for_entry(self.entry) if self.entry is not None else BackendTarget.local_default(self.kind)


def _join_args(args: list[str]) -> str:
    """Returns arguments as one line that `QProcess.splitCommand` splits back into them."""
    return ' '.join(arg if arg != '' and not any(char.isspace() or char == '"' for char in arg)
                    else '"' + arg.replace('"', '"""') + '"' for arg in args)


def _is_launchable(row: '_Row') -> bool:
    """Returns whether a row's saved install is one IntraPaint can start."""
    install = None if row.entry is None else row.entry.install
    return row.kind == KIND_COMFYUI and install is not None and INSTALL_LAUNCH_COMMAND_KEY in install


def _accelerator_text(check: CheckResult) -> str:
    """Returns what a check found about the hardware an install's PyTorch build runs on."""
    if check.install is None:
        return ACCELERATOR_UNKNOWN
    for finding in check.install.findings:
        if finding.code == FindingCode.TORCH_MISSING:
            return ACCELERATOR_NO_TORCH
        if finding.code == FindingCode.CPU_ONLY_TORCH:
            return ACCELERATOR_CPU_ONLY.format(version=finding.details.get('torch_version', ''))
    return ACCELERATOR_FROM_TORCH


def _status_color(state: Optional[BackendState], widget: QWidget) -> QColor:
    """Returns the dot color for a status, or the dim color with no status."""
    if state == BackendState.REACHABLE:
        return OK_COLOR
    if state == BackendState.LOGIN_REQUIRED:
        return warning_color()
    if state == BackendState.UNREACHABLE:
        return failure_color()
    return widget.palette().color(QPalette.ColorRole.Mid)


def _heading_label(text: str = '') -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * HEADING_SCALE)
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)
    return label


def _guide_link() -> QLabel:
    """Returns the "Manual setup guide" link, which opens the guide in the browser."""
    label = QLabel(f'<a href="{SETUP_GUIDE_URL}">{GUIDE_LINK} \u2197</a>')
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                  | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    label.linkActivated.connect(_open_link)
    return label


def _open_link(link: str) -> None:
    open_url(QUrl(link))


class GeneratorSetupWindow(QWidget):
    """Lists saved backends with their status, shows a backend's page, and adds backends by URL."""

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

    def __init__(self, cache: Cache, sd_generators: list[SDGenerator], other_generators: list[ImageGenerator],
                 dev_generators: Optional[list[ImageGenerator]] = None,
                 task_runner: Optional[TaskRunner] = None) -> None:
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
            Runs network checks off the main thread. Defaults to an `AsyncTask` per check.
        """
        super().__init__()
        self.setWindowTitle(GEN_SETUP_WINDOW_TITLE)
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self._cache = cache
        self._sd_generators = list(sd_generators)
        self._other_rows: list[_Row] = []
        for index, generator in enumerate(list(other_generators) + list(dev_generators or [])):
            badge = LEGACY_BADGE if generator in other_generators else DEV_BADGE
            self._other_rows.append(_Row(f'other:{index}', generator.get_display_name(), generator=generator,
                                         badge=badge))
        self._task_holder: Optional[_TaskHolder] = None
        self._task_runner = task_runner
        self._statuses: dict[str, BackendStatus] = {}
        self._logs: dict[str, list[str]] = {}
        self._starting: set[str] = set()
        # Rows whose install IntraPaint started and still runs, and those of them running with older launch settings:
        self._running: set[str] = set()
        self._restart_needed: set[str] = set()
        # What each launchable row's last check found about its PyTorch build:
        self._accelerators: dict[str, str] = {}
        # Each row's last launch failure, shown while the row stays unreachable:
        self._launch_failures: dict[str, str] = {}
        # Each row's last setup checks, and the rows whose checks are running:
        self._checks: dict[str, list[Check]] = {}
        self._checking: set[str] = set()
        self._scanning = False
        self._active_key = ''
        self._has_active_generator = False
        self._selected_key = ''
        self._polling = False
        self._connecting = False
        self._row_widgets: dict[str, BackendRow] = {}
        self._rows: dict[str, _Row] = {}
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self.poll_status)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_list())
        self._pages = QStackedWidget()
        self._backend_page = self._build_backend_page()
        self._add_page = self._build_add_page()
        self._pages.addWidget(self._backend_page)
        self._pages.addWidget(self._add_page)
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
        self._name_field.setFont(_heading_label().font())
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
        layout.addWidget(self._strip)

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
        self._launch_section = PanelSection(LAUNCH_SECTION_TITLE, self._build_launch_body())
        self._launch_section.setVisible(False)
        layout.addWidget(self._launch_section)

        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._log_view.setMinimumHeight(self._log_view.fontMetrics().lineSpacing() * LOG_MIN_LINES)
        self._log_section = PanelSection(LOG_SECTION_TITLE, self._log_view, expanded=False)
        layout.addWidget(self._log_section)
        layout.addStretch(1)

        footer = QHBoxLayout()
        footer.addWidget(_guide_link())
        footer.addStretch(1)
        self._remove_button = QPushButton(REMOVE_BUTTON)
        set_button_weight(self._remove_button, ButtonWeight.DANGER)
        self._remove_button.clicked.connect(self._remove_selected)
        footer.addWidget(self._remove_button)
        add_layout(layout, footer)
        return page

    def _build_launch_body(self) -> QWidget:
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setColumnStretch(1, 1)
        grid.addWidget(QLabel(INSTALL_LABEL), 0, 0)
        folder_row = QHBoxLayout()
        self._install_field = QLineEdit()
        self._install_field.setReadOnly(True)
        self._open_folder_button = QPushButton(OPEN_FOLDER_BUTTON)
        self._open_folder_button.clicked.connect(self._open_install_folder)
        folder_row.addWidget(self._install_field, stretch=1)
        folder_row.addWidget(self._open_folder_button)
        grid.addLayout(folder_row, 0, 1)
        accelerator_label = QLabel(ACCELERATOR_LABEL)
        self._accelerator_value = QLabel()
        self._accelerator_value.setWordWrap(True)
        for label in (accelerator_label, self._accelerator_value):
            label.setToolTip(ACCELERATOR_TOOLTIP)
        grid.addWidget(accelerator_label, 1, 0)
        grid.addWidget(self._accelerator_value, 1, 1)
        grid.addWidget(QLabel(EXTRA_ARGS_LABEL), 2, 0)
        self._extra_args_field = QLineEdit()
        self._extra_args_field.setPlaceholderText(EXTRA_ARGS_PLACEHOLDER)
        self._extra_args_field.setToolTip(EXTRA_ARGS_TOOLTIP)
        self._extra_args_field.editingFinished.connect(self._change_extra_args)
        grid.addWidget(self._extra_args_field, 2, 1)
        switch_row = QHBoxLayout()
        self._start_with_app_box = QCheckBox(START_WITH_APP_SWITCH)
        self._start_with_app_box.setToolTip(START_WITH_APP_TOOLTIP)
        self._start_with_app_box.clicked.connect(self._set_start_with_app)
        self._stop_on_exit_box = QCheckBox(STOP_ON_EXIT_SWITCH)
        self._stop_on_exit_box.setToolTip(STOP_ON_EXIT_TOOLTIP)
        self._stop_on_exit_box.clicked.connect(self._set_stop_on_exit)
        switch_row.addWidget(self._start_with_app_box)
        switch_row.addWidget(self._stop_on_exit_box)
        switch_row.addStretch(1)
        grid.addLayout(switch_row, 3, 1)
        return body

    def _build_add_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        layout.addWidget(_heading_label(ADD_PAGE_TITLE))
        layout.addWidget(dim_label(ADD_PAGE_TEXT))
        self._found_card = FoundBackendsCard()
        self._found_card.chosen.connect(self._choose_found)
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
        self._url_field = QLineEdit()
        self._url_field.setPlaceholderText(ADDRESS_PLACEHOLDER)
        self._url_field.returnPressed.connect(self.connect_to_url)
        self._connect_button = QPushButton(CONNECT_BUTTON)
        set_button_weight(self._connect_button, ButtonWeight.PRIMARY)
        self._connect_button.clicked.connect(self.connect_to_url)
        url_row.addWidget(self._url_field, stretch=1)
        url_row.addWidget(self._connect_button)
        add_layout(card_layout, url_row)
        self._connect_message = dim_label(CONNECT_HINT)
        self._connect_message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(self._connect_message)
        layout.addWidget(card)
        layout.addStretch(1)
        footer = QHBoxLayout()
        footer.addWidget(_guide_link())
        footer.addStretch(1)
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
        """Returns the status strip's shown buttons, in order: Start, Restart and Stop where they apply, then the
        action button."""
        buttons = [self._start_button, self._restart_button, self._stop_button, self._strip.button]
        return [button for button in buttons if button.isVisibleTo(self._strip)]

    def is_launch_section_shown(self) -> bool:
        """Returns whether the selected page shows its launch settings."""
        return self._launch_section.isVisibleTo(self._backend_page)

    def found_card(self) -> FoundBackendsCard:
        """Returns the add page's "Found on this computer" card."""
        return self._found_card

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
        self._active_key = self.row_key_for_generator(generator)
        self._rebuild_list()
        self._refresh()

    def show_connection_error(self, key: str, reason: str) -> None:
        """Shows that using a row's backend failed, with the reason, in its status and Log."""
        self._statuses[key] = BackendStatus(BackendState.UNREACHABLE, reason)
        self._log(key, reason)
        self._refresh()

    def is_starting(self, key: str) -> bool:
        """Returns whether a row's install is shown as starting."""
        return key in self._starting

    def show_launch_started(self, key: str) -> None:
        """Shows that IntraPaint is starting a row's install, until `show_launch_failed` or `show_launch_ended`."""
        self._starting.add(key)
        self._launch_failures.pop(key, None)
        self._statuses.pop(key, None)
        self._refresh()

    def show_launch_output(self, key: str, line: str) -> None:
        """Adds a line of a started install's output to its row's Log."""
        self._log(key, line)
        if key == self._selected_key:
            self._refresh_log()

    def show_launch_failed(self, key: str, message: str, log_tail: list[str]) -> None:
        """Shows why starting a row's install failed, with its last output lines, in the status strip and Log."""
        self._starting.discard(key)
        self._launch_failures[key] = '\n'.join([message, *log_tail])
        self._statuses[key] = BackendStatus(BackendState.UNREACHABLE, message)
        self._log(key, LAUNCH_FAILED_LOG.format(message=message))
        self._refresh()

    def show_launch_ended(self, key: str, stopped: bool = False) -> None:
        """Ends a row's starting state after a launch that succeeded, or was stopped if `stopped` is set."""
        self._starting.discard(key)
        if stopped:
            self._statuses.pop(key, None)
            self._log(key, LAUNCH_STOPPED_LOG)
        self._refresh()

    def show_process_state(self, key: str, running: bool, restart_needed: bool) -> None:
        """Shows whether a row's install that IntraPaint started runs, and whether it runs with older launch
        settings."""
        for keys, value in ((self._running, running), (self._restart_needed, running and restart_needed)):
            if value:
                keys.add(key)
            else:
                keys.discard(key)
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
        """Shows the add page in place of a backend's page, and scans this computer if the window is visible."""
        self._selected_key = ''
        self._pages.setCurrentWidget(self._add_page)
        self._add_button.setChecked(True)
        self._refresh()
        if self.isVisible():
            self.scan_for_backends()

    def scan_for_backends(self) -> None:
        """Lists the backends on this computer on the add page, unless a scan is running.

        Servers at the default local URLs are listed first, then everything a full scan finds replaces them.
        """
        if self._scanning:
            return
        self._scanning = True
        self._found_card.set_scanning(True)
        self._run(probe_local_servers, self._apply_quick_scan)

    def check_selected(self) -> None:
        """Checks the selected Stable Diffusion backend's server and install, unless its check is running."""
        row = self._rows.get(self._selected_key)
        if row is None or row.generator is not None or row.key in self._checking:
            return
        self._checking.add(row.key)
        install_path = None if row.entry is None else entry_install_path(row.entry)
        self._run(partial(_check, row.key, row.url, install_path), self._apply_check)

    def poll_status(self) -> None:
        """Starts a status check of every saved backend and both local default servers, unless one is running."""
        if self._polling:
            return
        targets = [(key, row.kind, row.url) for key, row in self._local_default_rows().items()]
        targets += [(entry.id, entry.kind, entry.url) for entry in load_backends(self._cache)]
        self._polling = True
        self._run(partial(_probe_all, targets), self._apply_poll_results)

    def connect_to_url(self) -> None:
        """Detects the kind of server at the add page's URL, then saves it and shows its page."""
        url = self._url_field.text().strip()
        if self._connecting:
            return
        self._connecting = True
        self._connect_button.setEnabled(False)
        self._connect_message.setText(CONNECTING_TEXT.format(url=url))
        self._run(partial(_detect, url), self._apply_detected)

    # Status results:

    def _apply_poll_results(self, results: list[tuple[str, BackendStatus]]) -> None:
        self._polling = False
        selected_state = self._statuses.get(self._selected_key)
        for key, status in results:
            if self._statuses.get(key) != status:
                if key in self._rows or status.state != BackendState.UNREACHABLE:
                    self._log(key, self._state_text(key, status) + (f': {status.reason}' if status.reason else ''))
            self._statuses[key] = status
            if status.state != BackendState.UNREACHABLE:
                self._launch_failures.pop(key, None)
        self._rebuild_list()
        self._refresh()
        status = self._statuses.get(self._selected_key)
        if self.isVisible() and status is not None and (selected_state is None or status.state != selected_state.state):
            self.check_selected()

    def _apply_check(self, result: tuple[str, str, CheckResult]) -> None:
        key, url, check = result
        self._checking.discard(key)
        row = self._rows.get(key)
        if row is None or row.url != url:
            return
        install = {} if row.entry is None or row.entry.install is None else row.entry.install
        install_path = None if row.entry is None else entry_install_path(row.entry)
        variant = None if check.install is None else check.install.webui_variant
        kind_label = VARIANT_LABELS.get(variant or '', KIND_LABELS[row.kind])
        owner = install.get(INSTALL_OWNER_KEY)
        self._accelerators[key] = _accelerator_text(check)
        self._checks[key] = build_checks(check, url, _display_address(url), kind_label, install_path,
                                         launchable=row.kind == KIND_COMFYUI and INSTALL_LAUNCH_COMMAND_KEY in install,
                                         is_webui=row.kind == KIND_WEBUI, owner=owner if isinstance(owner, str) else '')
        if key == self._selected_key:
            self._refresh_page()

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

    def _choose_found(self, found: FoundBackend) -> None:
        """Saves a found backend and shows its page. "Use" on a running server also asks to use it."""
        key = save_found(self._cache, found, entry_name(found))
        if found.is_running:
            self._statuses[key] = BackendStatus(BackendState.REACHABLE)
        self._rebuild_list()
        self.select_row(key)
        if found.is_running and key != self._active_key:
            self.use_backend_requested.emit(self._rows[key].target)

    def _apply_detected(self, result: tuple[str, DetectedBackend]) -> None:
        url, detected = result
        self._connecting = False
        self._connect_button.setEnabled(True)
        if detected.kind == '':
            self._connect_message.setText(detected.reason)
            return
        self._connect_message.setText(CONNECT_HINT)
        self._url_field.clear()
        if is_local_default_url(detected.kind, url):
            key = f'{LOCAL_DEFAULT_ID_PREFIX}{detected.kind}'
        else:
            entry = find_by_url(load_backends(self._cache), detected.kind, url)
            if entry is None:
                entry = SavedBackend.create(detected.kind, url)
                save_backend(self._cache, entry)
            key = entry.id
        self._statuses[key] = BackendStatus(BackendState.REACHABLE)
        self._rebuild_list()
        self.select_row(key)

    def _on_generator_status(self, index: int, message: str) -> None:
        generators: list[ImageGenerator] = [*self._sd_generators]
        generators += [row.generator for row in self._other_rows if row.generator is not None]
        key = self.row_key_for_generator(generators[index])
        if key != '':
            self._log(key, message)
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
        else:
            assert action == CheckAction.RETRY
            self.poll_status()
            self.check_selected()

    def _strip_button_clicked(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None:
            return
        if row.key in self._starting:
            self.stop_requested.emit(row.key)
        elif row.key == self._active_key:
            self.disconnect_requested.emit()
        elif row.generator is not None:
            self.use_generator_requested.emit(row.generator)
        else:
            self._statuses.pop(row.key, None)
            self._launch_failures.pop(row.key, None)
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
        self._statuses.pop(row.key, None)
        self._rebuild_list()
        self._refresh()
        if row.key == self._active_key:
            self.use_backend_requested.emit(BackendTarget.for_entry(row.entry))

    def _remove_selected(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        if row.key == self._active_key:
            self.disconnect_requested.emit()
        elif row.key in self._starting or row.key in self._running:
            self.stop_requested.emit(row.key)
        remove_backend(self._cache, row.key)
        self._checks.pop(row.key, None)
        self._statuses.pop(row.key, None)
        self._logs.pop(row.key, None)
        self._starting.discard(row.key)
        self._running.discard(row.key)
        self._restart_needed.discard(row.key)
        self._accelerators.pop(row.key, None)
        self._launch_failures.pop(row.key, None)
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

    def _open_install_folder(self) -> None:
        row = self._rows.get(self._selected_key)
        path = None if row is None or row.entry is None else entry_install_path(row.entry)
        if path is not None:
            open_url(QUrl.fromLocalFile(path))

    def _change_extra_args(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None or row.entry.install is None:
            return
        args = QProcess.splitCommand(self._extra_args_field.text())
        if args != install_extra_args(row.entry.install):
            self._save_install_value(row, INSTALL_EXTRA_ARGS_KEY, args)
        self._extra_args_field.setText(_join_args(args))

    def _set_start_with_app(self, checked: bool) -> None:
        self._set_switch(INSTALL_START_WITH_APP_KEY, checked)

    def _set_stop_on_exit(self, checked: bool) -> None:
        self._set_switch(INSTALL_STOP_ON_EXIT_KEY, checked)

    def _set_switch(self, key: str, checked: bool) -> None:
        row = self._rows.get(self._selected_key)
        if row is not None and row.entry is not None and row.entry.install is not None:
            self._save_install_value(row, key, checked)

    def _save_install_value(self, row: _Row, key: str, value: Any) -> None:
        """Saves one value of a row's `install` dict, and reports the change."""
        assert row.entry is not None and row.entry.install is not None
        install = dict(row.entry.install)
        install[key] = value
        row.entry.install = install
        save_backend(self._cache, row.entry)
        self.launch_settings_changed.emit(row.key)
        self._refresh()

    # Window events:

    def showEvent(self, event: Optional[QShowEvent]) -> None:  # pylint: disable=invalid-name
        """Fits the minimum width to the polished page, starts status polling, and checks the selected backend or
        scans for backends on the add page."""
        super().showEvent(event)
        self._fit_minimum_width()
        self.poll_status()
        self._poll_timer.start()
        if self.is_add_page_shown():
            self.scan_for_backends()
        else:
            self.check_selected()

    def hideEvent(self, event: Optional[QHideEvent]) -> None:  # pylint: disable=invalid-name
        """Stops status polling."""
        super().hideEvent(event)
        self._poll_timer.stop()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Leaves room for the list and a page with a long status detail."""
        metrics = self.fontMetrics()
        return QSize(metrics.averageCharWidth() * LIST_WIDTH_CHARS * 3, metrics.height() * 30)

    # Helpers:

    def _run(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        if self._task_runner is not None:
            self._task_runner(work, on_done)
            return
        if self._task_holder is None:
            self._task_holder = _TaskHolder()
        self._task_holder.run(work, on_done)

    def row_key_for_generator(self, generator: ImageGenerator) -> str:
        """Returns the key of the row a generator is using, or '' if it has none, such as the null generator."""
        if isinstance(generator, SDGenerator):
            return row_key_for_target(generator.backend_target)
        return next((row.key for row in self._other_rows if row.generator is generator), '')

    def _local_default_rows(self) -> dict[str, _Row]:
        rows = {}
        for kind in (KIND_COMFYUI, KIND_WEBUI):
            target = BackendTarget.local_default(kind)
            key = f'{LOCAL_DEFAULT_ID_PREFIX}{kind}'
            rows[key] = _Row(key, LOCAL_DEFAULT_NAME.format(kind=KIND_LABELS[kind]), kind, target.url,
                             badge=KIND_LABELS[kind])
        return rows

    def _log(self, key: str, message: str) -> None:
        self._logs.setdefault(key, []).append(LOG_LINE.format(time=_time_now(), message=message))

    def _state_text(self, key: str, status: Optional[BackendStatus]) -> str:
        if key in self._starting:
            return STATE_STARTING
        if key == self._active_key:
            if status is not None and status.state == BackendState.UNREACHABLE:
                return STATE_UNREACHABLE
            return STATE_CONNECTED
        if status is None:
            return STATE_CHECKING
        return {BackendState.REACHABLE: STATE_REACHABLE, BackendState.LOGIN_REQUIRED: STATE_LOGIN_REQUIRED,
                BackendState.UNREACHABLE: STATE_UNREACHABLE}[status.state]

    def _state_color(self, key: str, status: Optional[BackendStatus]) -> QColor:
        if key in self._starting:
            return self.palette().color(QPalette.ColorRole.Highlight)
        if key == self._active_key and (status is None or status.state != BackendState.UNREACHABLE):
            return OK_COLOR
        if status is None:
            return self.palette().color(QPalette.ColorRole.Highlight)
        return _status_color(status.state, self)

    def _rebuild_list(self) -> None:
        """Rebuilds the rows when the set of rows or their names change, then refreshes them."""
        rows: dict[str, _Row] = {}
        for key, row in self._local_default_rows().items():
            status = self._statuses.get(key)
            if key == self._active_key or key == self._selected_key or (
                    status is not None and status.state != BackendState.UNREACHABLE):
                rows[key] = row
        for entry in load_backends(self._cache):
            rows[entry.id] = _Row(entry.id, entry.name, entry.kind, entry.url, entry, badge=KIND_LABELS[entry.kind])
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
            status = self._statuses.get(key)
            widget.set_selected(key == self._selected_key)
            widget.in_use_badge.set_badge_text(IN_USE_BADGE if key == self._active_key else '')
            if row.generator is not None:
                widget.dot.set_color(OK_COLOR if key == self._active_key else None)
                widget.subtitle.set_full_text(row.generator.get_description())
            else:
                widget.dot.set_color(self._state_color(key, status))
                widget.subtitle.set_full_text(ROW_SUBTITLE.format(address=_display_address(row.url),
                                                            state=self._state_text(key, status).lower()))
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
        status = self._statuses.get(row.key)
        if not self._name_field.hasFocus():
            self._name_field.setText(row.name)
            self._name_field.setCursorPosition(0)
        self._name_field.setReadOnly(row.entry is None)
        self._name_field.setToolTip(NAME_TOOLTIP if row.entry is not None else '')
        self._kind_badge.set_badge_text(row.badge)
        self._in_use_badge.set_badge_text(IN_USE_BADGE if active else '')
        self._remove_button.setVisible(row.entry is not None)
        self._connection_section.setVisible(row.generator is None)
        if not self._address_field.hasFocus():
            self._address_field.setText(row.url)
            self._address_field.setCursorPosition(0)
        self._address_field.setReadOnly(row.entry is None)
        launchable = _is_launchable(row)
        self._launch_section.setVisible(launchable)
        if launchable:
            self._refresh_launch_section(row)
        if row.generator is not None:
            self._description.setText(row.generator.get_description())
            self._description.setVisible(True)
            self._strip.set_state(STATE_CONNECTED if active else STATE_NOT_IN_USE, '',
                                  OK_COLOR if active else None)
        else:
            self._description.setVisible(False)
            detail = ''
            if row.key in self._starting:
                detail = STARTING_DETAIL.format(url=_display_address(row.url))
            elif status is not None and status.state == BackendState.UNREACHABLE:
                detail = self._launch_failures.get(row.key, status.reason)
            elif row.key in self._restart_needed:
                detail = RESTART_DETAIL
            elif status is not None and status.state == BackendState.LOGIN_REQUIRED and not active:
                detail = LOGIN_REQUIRED_DETAIL
            self._strip.set_state(self._state_text(row.key, status), detail, self._state_color(row.key, status))
        checks = [] if row.generator is not None or row.key in self._starting else self._checks.get(row.key, [])
        self._checks_view.set_checks(checks)
        self._checks_section.setVisible(len(checks) > 0)
        starting = row.key in self._starting
        self._strip.button.setText(STOP_BUTTON if starting else DISCONNECT_BUTTON if active else USE_BUTTON)
        set_button_weight(self._strip.button, ButtonWeight.STANDARD if active or starting else ButtonWeight.PRIMARY)
        running = row.key in self._running and not starting
        answering = status is not None and status.state != BackendState.UNREACHABLE
        self._start_button.setVisible(launchable and not starting and not running and not active and not answering)
        self._restart_button.setVisible(running)
        self._stop_button.setVisible(running)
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

    def _refresh_launch_section(self, row: _Row) -> None:
        """Shows a launchable row's install folder, accelerator and launch settings."""
        assert row.entry is not None and row.entry.install is not None
        install = row.entry.install
        path = entry_install_path(row.entry) or ''
        self._install_field.setText(path)
        self._install_field.setCursorPosition(0)
        self._open_folder_button.setEnabled(path != '')
        self._accelerator_value.setText(self._accelerators.get(row.key, ACCELERATOR_CHECKING))
        if not self._extra_args_field.hasFocus():
            self._extra_args_field.setText(_join_args(install_extra_args(install)))
        self._start_with_app_box.setChecked(install_switch(install, INSTALL_START_WITH_APP_KEY))
        self._stop_on_exit_box.setChecked(install_switch(install, INSTALL_STOP_ON_EXIT_KEY))

    def _refresh_log(self) -> None:
        lines = self._logs.get(self._selected_key, [])
        text = '\n'.join(lines)
        if self._log_view.toPlainText() != text:
            self._log_view.setPlainText(text)
        self._log_section.set_summary(lines[-1] if lines else '')


def _probe_all(targets: list[tuple[str, str, str]]) -> list[tuple[str, BackendStatus]]:
    """Checks each `(key, kind, url)` target in turn. Runs off the main thread."""
    return [(key, probe_backend(kind, url)) for key, kind, url in targets]


def _check(key: str, url: str, install_path: Optional[str]) -> tuple[str, str, CheckResult]:
    """Checks a row's backend, returning its key and URL with the result. Runs off the main thread."""
    return key, url, check_backend(url, install_path)


def _find_in_folder(folder: str) -> tuple[str, list[FoundBackend]]:
    """Finds the installs in a chosen folder, returning the folder with them. Runs off the main thread."""
    return folder, find_in_folder(folder)


def _detect(url: str) -> tuple[str, DetectedBackend]:
    """Detects the kind of server at a URL, returning the URL with the result. Runs off the main thread."""
    return url, detect_backend(url)
