"""The backend window: saved Stable Diffusion servers, their live status, and a page for adding a server.

The list on the left (`BackendList`) holds every saved backend (`Cache.BACKENDS`), each kind's unsaved local default
server while it is in use or answering, and an "Other" section for the legacy and development generators
(`backend_rows.list_rows`). The right side shows the selected row's page (`BackendPage`), the add page
(`AddBackendPage`), which finds backends to add, or the install plan page (`InstallPlanPage`). The window saves what
those pages report, so every `Cache.BACKENDS` write happens here. What the window knows about each row, such as its
status, Log, launch and install state, is kept in a `RowStates` (`backend_row_state`).

The window never loads a generator, starts a process or runs an install itself: it emits `use_backend_requested`,
`login_accepted`, `use_generator_requested`, `disconnect_requested`, `start_requested`, `stop_requested`,
`restart_requested`, `install_requested`, `cancel_install_requested`, `download_model_requested` and
`cancel_download_requested`, and `GeneratorManager` reports back with `mark_active_generator`, `show_connecting`,
`show_connection_error`, `show_login_required`, `show_process_state`, and the `show_launch_*`, `show_install_*` and
`show_download_*` methods. Launch settings and model folders save to the entry at once, and
`launch_settings_changed` reports each change. An entry an install runs for is saved with `INSTALL_PENDING_KEY` and no
launch command, and gets its launch command once the install succeeds.

Network checks and detection run through a task runner, a `ResultTaskHolder` unless the owner passes another. They
start only while the window is visible: a timer starts a status round whenever none is running, selecting a backend
checks it, showing the add page scans this computer, and opening a launchable install's Models section scans it for
model folders to suggest, once per window show.
"""
import logging
from functools import partial
from typing import Any, Mapping, Optional, Sequence

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal, SignalInstance
from PySide6.QtGui import QDesktopServices, QHideEvent, QIcon, QShowEvent
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLayout, QScrollArea, QStackedWidget, QWidget
from sd_backend_client import FindingCode

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_LABELS, KIND_WEBUI, SavedBackend, \
    load_backends, remove_backend, save_backend
from intrapaint.controller.image_generation.backend_detection import CheckResult, FoundBackend, check_backend, \
    entry_environments, entry_install_path, save_found, save_server
from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, InstallResult
from intrapaint.controller.image_generation.backend_install.install_engine import InstallEngine, InstallPlan, \
    InstallProgress
from intrapaint.controller.image_generation.backend_install.install_manifest import BaseRequirements, \
    ModelBase, StarterModel
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_OWNER_KEY, completed_install, pending_install
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress
from intrapaint.controller.image_generation.backend_install.model_folders import INSTALL_MODEL_FOLDERS_KEY, \
    delete_model_paths_file, install_model_sources
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus, check_login, \
    probe_backend
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.sd_generator import SDGenerator
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.window.generator_setup.add_backend_page import AddBackendPage
from intrapaint.ui.window.generator_setup.backend_checks import CheckAction, build_checks
from intrapaint.ui.window.generator_setup.backend_list import BackendList, LIST_WIDTH_CHARS
from intrapaint.ui.window.generator_setup.backend_page import BackendPage
from intrapaint.ui.window.generator_setup.backend_rows import ListRow, display_address, list_rows, local_default_rows, \
    row_key_for_target, shown_row_key
from intrapaint.ui.window.generator_setup.backend_row_state import InstallPhase, RowStates, needs_login
from intrapaint.ui.window.generator_setup.found_backends_card import VARIANT_LABELS, entry_name
from intrapaint.ui.window.generator_setup.install_plan_page import (InstallPlanPage, engine_for, planned_entry,
                                                                    resume_plan, starter_model_for_id)
from intrapaint.ui.window.generator_setup.launch_settings import accelerator_text
from intrapaint.util.result_task import ResultTaskHolder, TaskRunner
from intrapaint.util.shared_constants import APP_ICON_PATH

logger = logging.getLogger(__name__)

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.generator_setup_window'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GEN_SETUP_WINDOW_TITLE = _tr('Image Generators')
LEGACY_BADGE = _tr('Legacy')
DEV_BADGE = _tr('Dev')

# How often a visible window checks every backend's status:
POLL_INTERVAL_MS = 10000
# The window's minimum height, in lines of text, which leaves room for the list's rows and buttons:
MIN_HEIGHT_LINES = 16


def open_url(url: QUrl) -> None:
    """Opens a folder or web page in the system's handler for it. Tests replace it."""
    QDesktopServices.openUrl(url)


class GeneratorSetupWindow(QWidget):
    """Lists saved backends with their status, and shows a backend's page or the add page."""

    use_backend_requested = Signal(object)
    login_accepted = Signal(object, str, str)
    """The `BackendTarget` of a WebUI to use, and the username and password it accepted."""
    use_generator_requested = Signal(object)
    disconnect_requested = Signal()
    start_requested = Signal(str)
    """The key of a row whose install the user starts without using it."""
    stop_requested = Signal(str)
    """The key of a row whose install IntraPaint started, starting or running, when the user stops it, or of a row the
    user removes while IntraPaint is connecting to it."""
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
                 starter_models: Sequence[StarterModel] = (),
                 model_bases: Optional[Mapping[ModelBase, BaseRequirements]] = None) -> None:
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
            The models a launchable install's Models section and the install plan page offer to download.
        model_bases: Mapping[ModelBase, BaseRequirements], optional
            The memory each model base needs, which the plan page's default model follows. Required for every base in
            `starter_models` when installs are offered.
        """
        super().__init__()
        self.setWindowTitle(GEN_SETUP_WINDOW_TITLE)
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self._cache = cache
        self._starter_models = tuple(starter_models)
        self._sd_generators = list(sd_generators)
        self._other_rows: list[ListRow] = []
        for index, generator in enumerate(list(other_generators) + list(dev_generators or [])):
            badge = LEGACY_BADGE if generator in other_generators else DEV_BADGE
            self._other_rows.append(ListRow(f'other:{index}', generator.get_display_name(), generator=generator,
                                         badge=badge))
        # A bound method keeps its holder alive:
        self._run: TaskRunner = ResultTaskHolder().run if task_runner is None else task_runner
        self._row_states = RowStates()
        # The in-use generator's own row key. `_active_key` is the key of the row the list shows for it:
        self._active_target_key = ''
        self._active_key = ''
        self._has_active_generator = False
        self._selected_key = ''
        self._polling = False
        # Each row's `RowState.revision` when the last status round began:
        self._poll_revisions: dict[str, int] = {}
        self._rows: dict[str, ListRow] = {}
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self.poll_status)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._list = BackendList(self._other_rows)
        self._list.row_selected.connect(self.select_row)
        self._list.add_clicked.connect(self.show_add_page)
        layout.addWidget(self._list)
        self._pages = QStackedWidget()
        self._backend_page = self._build_backend_page(starter_models)
        self._add_page = AddBackendPage(self._run, install_engines)
        self._add_page.found_chosen.connect(self._choose_found)
        self._add_page.server_detected.connect(self._add_server)
        self._add_page.install_setup_requested.connect(self.show_plan_page)
        self._add_page.machine_detected.connect(self._refresh_page)
        self._add_page.continue_requested.connect(self.close)
        self._pages.addWidget(self._backend_page)
        self._pages.addWidget(self._add_page)
        assert app_config is not None or len(install_engines) == 0, 'Installs need the AppConfig'
        self._plan_page = None if app_config is None else InstallPlanPage(app_config, cache, starter_models,
                                                                          model_bases or {})
        if self._plan_page is not None:
            self._plan_page.back_requested.connect(self._leave_plan_page)
            self._plan_page.connect_requested.connect(self._show_connect_card)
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

    def _build_backend_page(self, starter_models: Sequence[StarterModel]) -> BackendPage:
        page = BackendPage(self._run, starter_models)
        page.name_edited.connect(self._rename_selected)
        page.address_edited.connect(self._change_selected_address)
        page.login_requested.connect(self._log_in_selected)
        page.strip_clicked.connect(self._strip_button_clicked)
        page.remove_clicked.connect(self._remove_selected)
        page.check_action.connect(self._run_check_action)
        page.resume_install_clicked.connect(self._resume_selected_install)
        page.change_location_clicked.connect(self._change_install_location)
        page.install_value_changed.connect(self._save_install_value)
        page.model_folders_changed.connect(self._save_model_folders)
        page.download_requested.connect(self._download_model)
        for clicked, request in ((page.start_clicked, self.start_requested),
                                 (page.restart_clicked, self.restart_requested),
                                 (page.stop_clicked, self.stop_requested),
                                 (page.cancel_install_clicked, self.cancel_install_requested),
                                 (page.cancel_download_clicked, self.cancel_download_requested)):
            clicked.connect(held_weakly(partial(self._emit_for_selected, request)))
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

    def backend_list(self) -> BackendList:
        """Returns the list of rows."""
        return self._list

    def backend_page(self) -> BackendPage:
        """Returns the page that shows the selected row."""
        return self._backend_page

    def plan_page(self) -> Optional[InstallPlanPage]:
        """Returns the install plan page, or None without an `AppConfig`."""
        return self._plan_page

    def is_plan_page_shown(self) -> bool:
        """Returns whether the install plan page shows."""
        return self._plan_page is not None and self._pages.currentWidget() is self._plan_page

    def add_page(self) -> AddBackendPage:
        """Returns the add page."""
        return self._add_page

    def mark_active_generator(self, generator: ImageGenerator) -> None:
        """Shows which generator IntraPaint is using. A generator with no row, such as the null generator, marks
        none."""
        self._has_active_generator = True
        self._active_target_key = self.row_key_for_generator(generator)
        was_unreachable = self._active_target_key != '' and self._row_states[
            shown_row_key(self._active_target_key, load_backends(self._cache))].connected()
        self._rebuild_list()
        self._refresh()
        if was_unreachable:
            self._check_if_shown(self._active_key)

    def show_connecting(self, key: str) -> None:
        """Shows that IntraPaint is connecting to a row's backend, and to no other, until `show_connecting_ended`."""
        self._row_states.end_connecting()
        self._row_states[shown_row_key(key, load_backends(self._cache))].connect_started()
        self._refresh()

    def show_connecting_ended(self) -> None:
        """Ends the connecting state, leaving whatever the attempt reported."""
        self._row_states.end_connecting()
        self._refresh()

    def show_connection_error(self, key: str, reason: str) -> None:
        """Shows that using a row's backend failed, with the reason, in its status and Log."""
        self._row_states[shown_row_key(key, load_backends(self._cache))].connection_failed(reason)
        self._refresh()

    def show_login_required(self, key: str) -> None:
        """Shows that using a row's backend needs a login, and asks for it on the row's page if that shows."""
        key = shown_row_key(key, load_backends(self._cache))
        self._row_states[key].set_status(BackendStatus(BackendState.LOGIN_REQUIRED))
        self._refresh()
        if key == self._selected_key and self._backend_page.is_login_row_shown():
            self._backend_page.focus_login()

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
            self._backend_page.refresh_log()

    def show_launch_failed(self, key: str, message: str, log_tail: list[str]) -> None:
        """Shows why starting a row's install failed, with its last output lines, in the status strip and Log."""
        self._row_states[key].launch_failed(message, log_tail)
        self._refresh()

    def show_launch_ended(self, key: str, stopped: bool = False) -> None:
        """Ends a row's starting state after a launch that succeeded, or was stopped if `stopped` is set."""
        self._row_states[key].launch_ended(stopped)
        self._refresh()
        if not stopped:
            self._check_if_shown(key)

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
            self._backend_page.refresh_log()

    def show_install_finished(self, key: str, outcome: InstallOutcome) -> None:
        """Shows how an install ended. Success gives the entry its launch command and asks to start it, then to
        download its starter model. That opens the Models section, as does having no model folders. Failure opens the
        Log. An entry removed since is ignored."""
        row = self._rows.get(key)
        if row is None:
            return
        self._row_states[key].install_finished(outcome)
        entry = row.entry
        if outcome.result == InstallResult.SUCCEEDED and entry is not None and entry.install is not None \
                and outcome.installed is not None:
            # `completed_install` drops the pending install, which holds the starter model's ID:
            model = self._pending_starter_model(entry)
            entry.install = completed_install(entry.install, outcome.installed)
            save_backend(self._cache, entry)
            self._rebuild_list()
            if key == self._selected_key and (model is not None or len(install_model_sources(entry.install)) == 0):
                self._backend_page.models_section().set_expanded(True)
            self.start_requested.emit(key)
            if model is not None:
                self.download_model_requested.emit(key, model)
        elif outcome.result == InstallResult.FAILED and key == self._selected_key:
            self._backend_page.log_section().set_expanded(True)
        self._refresh()

    def show_download_progress(self, key: str, progress: DownloadProgress) -> None:
        """Shows a starter model download's progress on its row and in its Models section."""
        if key in self._rows:
            self._row_states[key].download_progress(progress)
            self._refresh()

    def show_download_finished(self, key: str, outcome: DownloadOutcome) -> None:
        """Shows how a starter model download ended, and checks the row again: a success changes its checkpoint
        count, and any end can bring back the check for no checkpoints."""
        if key not in self._rows:
            return
        self._row_states[key].download_finished(outcome)
        self._refresh()
        if key == self._selected_key:
            self.check_selected()

    def show_plan_page(self, entry_id: str = '') -> None:
        """Shows the install plan page for a new install, or for a saved entry's pending install. Does nothing until
        the add page knows this computer and an engine supports it."""
        if self._plan_page is None or not self._plan_page.open_plan(self._add_page.offered_engines,
                                                                    self._add_page.machine_profile, entry_id):
            return
        self._selected_key = entry_id
        self._pages.setCurrentWidget(self._plan_page)
        self._list.set_add_checked(entry_id == '')
        self._refresh()

    def select_row(self, key: str) -> None:
        """Shows a listed row's page."""
        assert key in self._rows, f'No row {key}'
        self._selected_key = key
        self._row_states[key].login_error = ''
        self._pages.setCurrentWidget(self._backend_page)
        self._list.set_add_checked(False)
        if key.startswith('other:'):
            self._list.expand_other()
        self._refresh()
        if self.isVisible():
            self.check_selected()

    def show_add_page(self) -> None:
        """Shows the add page in place of a backend's page. The page scans this computer when it shows."""
        self._selected_key = ''
        self._pages.setCurrentWidget(self._add_page)
        self._list.set_add_checked(True)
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

    def _check_if_shown(self, key: str) -> None:
        """Checks a row that just became reachable, if it is selected and the window is visible. A status round does
        this only for a state it changes itself."""
        if key == self._selected_key and self.isVisible():
            self.check_selected()

    def poll_status(self) -> None:
        """Starts a status check of every saved backend and both local default servers, unless one is running."""
        if self._polling:
            return
        targets = [(key, row.kind, row.url) for key, row in local_default_rows().items()]
        targets += [(entry.id, entry.kind, entry.url) for entry in load_backends(self._cache)]
        self._poll_revisions = {key: self._row_states[key].revision for key, _, _ in targets}
        self._polling = True
        self._run(partial(_probe_all, targets), self._apply_poll_results)

    # Status results:

    def _apply_poll_results(self, results: list[tuple[str, BackendStatus]]) -> None:
        """Shows a status round's results, except for a row that is starting or connecting, or whose status was set
        since the round began."""
        self._polling = False
        selected_status = self._row_states[self._selected_key].status
        for key, status in results:
            state = self._row_states[key]
            if state.starting or state.connecting \
                    or state.revision != self._poll_revisions.get(key, state.revision):
                continue
            changed = state.status != status and state.install is None
            state.status = status
            if changed and (key in self._rows or status.state != BackendState.UNREACHABLE):
                state.add_log(state.status_text(key == self._active_key)
                              + (f': {status.reason}' if status.reason else ''))
            if status.state != BackendState.UNREACHABLE:
                state.launch_failure = None
            if status.state != BackendState.REACHABLE:
                state.connect_failure = None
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
        if row.kind == KIND_WEBUI and any(finding.code == FindingCode.AUTH_REQUIRED for finding in check.findings):
            state.set_status(BackendStatus(BackendState.LOGIN_REQUIRED))
        state.accelerator = accelerator_text(check)
        state.checkpoint_count = check.checkpoint_count
        state.checks = build_checks(check, url, display_address(url), kind_label, install_path,
                                         launchable=row.kind == KIND_COMFYUI and INSTALL_LAUNCH_COMMAND_KEY in install,
                                         is_webui=row.kind == KIND_WEBUI, owner=owner if isinstance(owner, str) else '',
                                         downloading=state.download is not None)
        if key == self._selected_key:
            self._refresh()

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
            self._row_states[key].set_status(BackendStatus(BackendState.REACHABLE))
        self._rebuild_list()
        self.select_row(key)

    def _on_generator_status(self, index: int, message: str) -> None:
        generators: list[ImageGenerator] = [*self._sd_generators]
        generators += [row.generator for row in self._other_rows if row.generator is not None]
        key = shown_row_key(self.row_key_for_generator(generators[index]), load_backends(self._cache))
        if key != '':
            self._row_states[key].add_log(message)
            if key == self._selected_key:
                self._backend_page.refresh_log()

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
            self._backend_page.models_section().set_expanded(True)
            self._scroll_area.ensureWidgetVisible(self._backend_page.models_section())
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
        elif needs_login(row, self._row_states[row.key], False):
            self._backend_page.focus_login()
        else:
            self._row_states[row.key].set_status(None)
            self._row_states[row.key].launch_failure = None
            self.use_backend_requested.emit(row.target)

    def _log_in_selected(self, username: str, password: str) -> None:
        """Checks a login for the selected backend, then asks to use the backend with it if the server accepts it."""
        row = self._rows.get(self._selected_key)
        if row is None or self._row_states[row.key].logging_in:
            return
        state = self._row_states[row.key]
        state.logging_in = True
        state.login_error = ''
        self._refresh()
        self._run(partial(check_login, row.url, username, password),
                  partial(self._apply_login, row.target, row.key, username, password))

    def _apply_login(self, target: BackendTarget, key: str, username: str, password: str,
                     result: BackendStatus) -> None:
        """Shows a rejected login's reason, or asks to use the backend with an accepted one. The result is dropped if
        the user has since left the backend's page or changed its address."""
        state = self._row_states[key]
        state.logging_in = False
        row = self._rows.get(key)
        if row is None or row.url != target.url or key != self._selected_key:
            return
        if result.state != BackendState.REACHABLE:
            state.login_error = result.reason
            self._refresh()
            return
        state.set_status(None)
        self._refresh()
        self.login_accepted.emit(target, username, password)

    def _rename_selected(self, name: str) -> None:
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        row.entry.name = name
        save_backend(self._cache, row.entry)
        self._rebuild_list()
        self._refresh()

    def _change_selected_address(self, url: str) -> None:
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        row.entry.url = url
        save_backend(self._cache, row.entry)
        self._row_states[row.key].set_status(None)
        self._row_states[row.key].login_error = ''
        self._row_states[row.key].connect_failure = None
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
        elif self._row_states[row.key].starting or self._row_states[row.key].running \
                or self._row_states[row.key].connecting:
            self.stop_requested.emit(row.key)
        remove_backend(self._cache, row.key)
        delete_model_paths_file(row.key)
        self._row_states.forget(row.key)
        self._rebuild_list()
        if len(self._rows) == 0 or all(key.startswith('other:') for key in self._rows):
            self.show_add_page()
        else:
            self.select_row(next(iter(self._rows)))

    def _emit_for_selected(self, signal: SignalInstance) -> None:
        """Emits a signal that takes a row key with the selected row's, while a row is selected."""
        if self._selected_key in self._rows:
            signal.emit(self._selected_key)

    def _change_install_location(self) -> None:
        self.show_plan_page(self._selected_key)

    def _resume_selected_install(self) -> None:
        """Plans the selected entry's pending install again and asks to run it, or shows its plan page when it can't
        start, such as on a drive without room."""
        row = self._rows.get(self._selected_key)
        if row is None or row.entry is None:
            return
        plan = resume_plan(self._add_page.offered_engines, self._add_page.machine_profile, row.entry,
                           self._starter_models)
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

    def _show_connect_card(self) -> None:
        """Shows the add page, ready to enter a server's address."""
        self.show_add_page()
        self._add_page.url_field.setFocus()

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
        self._backend_page.forget_model_scan()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Leaves room for the list and a page with a long status detail."""
        metrics = self.fontMetrics()
        return QSize(metrics.averageCharWidth() * LIST_WIDTH_CHARS * 3, metrics.height() * 30)

    # Helpers:

    def _pending_starter_model(self, entry: SavedBackend) -> Optional[StarterModel]:
        """Returns the starter model an entry's pending install downloads once it succeeds, or None. Logs a warning
        for one that is no longer offered."""
        pending = pending_install(entry.install)
        if pending is None or pending.starter_model_id is None:
            return None
        model = starter_model_for_id(self._starter_models, pending.starter_model_id)
        if model is None:
            logger.warning(f'Starter model {pending.starter_model_id} is no longer offered, so it is not downloaded')
        return model

    def row_key_for_generator(self, generator: ImageGenerator) -> str:
        """Returns the key of the row a generator is using, or '' if it has none, such as the null generator."""
        if isinstance(generator, SDGenerator):
            return row_key_for_target(generator.backend_target)
        return next((row.key for row in self._other_rows if row.generator is generator), '')

    def _rebuild_list(self) -> None:
        """Lists the rows `Cache.BACKENDS` and the row states call for, then shows the add page if the selected row is
        gone."""
        backends = load_backends(self._cache)
        self._active_key = shown_row_key(self._active_target_key, backends)
        self._selected_key = shown_row_key(self._selected_key, backends)
        self._rows = list_rows(backends, self._other_rows, (self._active_key, self._selected_key),
                               lambda key: self._row_states[key].status)
        self._row_states.mark_pending_installs(backends)
        self._list.show_rows(self._rows)
        if self._selected_key != '' and self._selected_key not in self._rows:
            self.show_add_page()

    def _refresh(self) -> None:
        """Updates the list and the selected page from the current state."""
        self._list.refresh(self._row_states, self._selected_key, self._active_key, self._has_active_generator)
        self._refresh_page()
        self._fit_minimum_width()

    def _refresh_page(self) -> None:
        row = self._rows.get(self._selected_key)
        if row is None:
            return
        can_resume = self._add_page.machine_profile is not None and row.entry is not None \
            and engine_for(self._add_page.offered_engines, row.entry.install) is not None
        self._backend_page.show_row(row, self._row_states[row.key], row.key == self._active_key, can_resume)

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


def _probe_all(targets: list[tuple[str, str, str]]) -> list[tuple[str, BackendStatus]]:
    """Checks each `(key, kind, url)` target in turn. Runs off the main thread."""
    return [(key, probe_backend(kind, url)) for key, kind, url in targets]


def _check(key: str, url: str, install_path: Optional[str], has_model_folders: bool, environments: list[str]) \
        -> tuple[str, str, CheckResult]:
    """Checks a row's backend, returning its key and URL with the result. Runs off the main thread."""
    return key, url, check_backend(url, install_path, has_model_folders, environments)
