"""The backend window's page for one listed row: its status strip, setup checks, settings, Models section and Log.

`GeneratorSetupWindow` calls `BackendPage.show_row` whenever the selected row or its state changes, and
`BackendPage.refresh_log` when only its Log grows. The page saves nothing and starts nothing: it emits what the user
did, and the window saves edits to `Cache.BACKENDS` or asks `GeneratorManager` to act. A name or address edit that is
empty or unchanged restores the field instead of being emitted.
"""
from typing import Optional, Sequence

from PySide6.QtCore import Signal, SignalInstance
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from intrapaint.controller.image_generation.backend_install.install_manifest import StarterModel
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_exempt, set_help_id
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.log_view import LogView
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color
from intrapaint.ui.window.generator_setup.backend_checks import SETUP_GUIDE_URL, Check, CheckAction, ChecksView
from intrapaint.ui.window.generator_setup.backend_list import IN_USE_BADGE
from intrapaint.ui.window.generator_setup.backend_list_widgets import (Badge, STRIP_MARGIN, StatusStrip, dim_label,
                                                                       guide_link, heading_label)
from intrapaint.ui.window.generator_setup.backend_rows import ListRow
from intrapaint.ui.window.generator_setup.backend_row_state import STATE_CONNECTED, \
    STATE_CONNECTION_FAILED, STOP_BUTTON, RowState, needs_login, strip_view
from intrapaint.ui.window.generator_setup.install_progress import InstallControls
from intrapaint.ui.window.generator_setup.launch_settings import ACCELERATOR_CHECKING, LaunchSettings
from intrapaint.ui.window.generator_setup.login_row import LoginRow
from intrapaint.ui.window.generator_setup.model_folders_section import ModelFolders
from intrapaint.ui.window.generator_setup.models_section import ModelsSection
from intrapaint.util.layout import add_layout
from intrapaint.util.result_task import TaskRunner

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_page'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STATE_NOT_IN_USE = _tr('Not in use')
START_BUTTON = _tr('Start')
START_TOOLTIP = _tr('Start this install without switching to it')
RESTART_BUTTON = _tr('Restart')
STOP_TOOLTIP = _tr('Stop the ComfyUI IntraPaint started')
REMOVE_BUTTON = _tr('Remove from list')
NAME_TOOLTIP = _tr('Rename this image generator')
CONNECTION_SECTION_TITLE = _tr('Connection')
ADDRESS_LABEL = _tr('Address')
LAUNCH_SECTION_TITLE = _tr('Launch')
MODELS_SECTION_TITLE = _tr('Models')
LOG_SECTION_TITLE = _tr('Log')
CHECKS_SECTION_TITLE = _tr('Checks')

# Lines of text the open Log section shows at least:
LOG_MIN_LINES = 6


class BackendPage(QWidget):
    """Shows one listed row, and reports what the user does on it."""

    name_edited = Signal(str)
    """A new, non-empty name for the shown row."""
    address_edited = Signal(str)
    """A new, non-empty address for the shown row."""
    login_requested = Signal(str, str)
    """The username and password entered for the shown row."""
    strip_clicked = Signal()
    """The status strip's main button: use, disconnect, or stop a starting install."""
    start_clicked = Signal()
    restart_clicked = Signal()
    stop_clicked = Signal()
    remove_clicked = Signal()
    check_action = Signal(object, str)
    """A `CheckAction` and its value, from a check's button, the install's guide button, or the launch settings'
    folder button."""
    cancel_install_clicked = Signal()
    resume_install_clicked = Signal()
    change_location_clicked = Signal()
    install_value_changed = Signal(str, object)
    """A key of the shown row's `install` dict, and the value the user chose for it."""
    model_folders_changed = Signal(list)
    """The `model_folders` items the user chose, in order."""
    download_requested = Signal(object)
    """The `StarterModel` the user chose to download into the shown install."""
    cancel_download_clicked = Signal()

    def __init__(self, run: TaskRunner, starter_models: Sequence[StarterModel] = ()) -> None:
        """Builds the page, empty until `show_row`. `run` runs the Models section's folder scan off the main thread,
        and a launchable install's Models section offers `starter_models`."""
        super().__init__()
        self._row: Optional[ListRow] = None
        self._state = RowState()
        # The row whose Log the Log view shows, so that switching rows starts the view at the end:
        self._log_key: Optional[str] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2, STRIP_MARGIN * 2)
        layout.setSpacing(STRIP_MARGIN + 2)
        header = QHBoxLayout()
        header.setSpacing(STRIP_MARGIN)
        self._name_field = QLineEdit()
        set_help_exempt(self._name_field)
        self._name_field.setFrame(False)
        self._name_field.setFont(heading_label().font())
        self._name_field.setToolTip(NAME_TOOLTIP)
        self._name_field.editingFinished.connect(self._name_editing_finished)
        self._kind_badge = Badge()
        self._in_use_badge = Badge('', accent=True)
        header.addWidget(self._name_field, stretch=1)
        header.addWidget(self._kind_badge)
        header.addWidget(self._in_use_badge)
        add_layout(layout, header)
        self._description = dim_label()
        layout.addWidget(self._description)

        self._strip = StatusStrip()
        self._start_button = self._strip.add_button(START_BUTTON)
        self._start_button.setToolTip(START_TOOLTIP)
        self._start_button.clicked.connect(self.start_clicked)
        self._restart_button = self._strip.add_button(RESTART_BUTTON)
        self._restart_button.clicked.connect(self.restart_clicked)
        self._stop_button = self._strip.add_button(STOP_BUTTON)
        self._stop_button.setToolTip(STOP_TOOLTIP)
        self._stop_button.clicked.connect(self.stop_clicked)
        for button in (self._start_button, self._restart_button, self._stop_button):
            button.setVisible(False)
            set_help_id(button, HelpIds.WINDOW_IMAGE_GENERATORS_STATUS)
        self._install_controls = InstallControls(self._strip)
        self._strip_button = self._strip.add_button('')
        set_help_id(self._strip_button, HelpIds.WINDOW_IMAGE_GENERATORS_STATUS)
        self._strip_button.clicked.connect(self.strip_clicked)
        self._install_controls.cancel_clicked.connect(self.cancel_install_clicked)
        self._install_controls.resume_clicked.connect(self.resume_install_clicked)
        self._install_controls.change_location_clicked.connect(self.change_location_clicked)
        self._install_controls.guide_clicked.connect(held_weakly(self._guide_clicked))
        layout.addWidget(self._strip)
        layout.addWidget(self._install_controls.steps_view)

        self._checks_view = ChecksView()
        self._checks_view.action_triggered.connect(self.check_action)
        self._checks_section = PanelSection(CHECKS_SECTION_TITLE, self._checks_view)
        self._checks_section.setVisible(False)
        layout.addWidget(self._checks_section)

        connection_body = QWidget()
        connection_layout = QVBoxLayout(connection_body)
        connection_layout.setContentsMargins(0, 4, 0, 4)
        address_layout = QHBoxLayout()
        address_layout.addWidget(QLabel(ADDRESS_LABEL))
        self._address_field = QLineEdit()
        set_help_id(self._address_field, HelpIds.WINDOW_IMAGE_GENERATORS_ADDRESS)
        self._address_field.editingFinished.connect(self._address_editing_finished)
        address_layout.addWidget(self._address_field, stretch=1)
        add_layout(connection_layout, address_layout)
        self._login_row = LoginRow()
        self._login_row.login_requested.connect(self.login_requested)
        self._login_row.setVisible(False)
        connection_layout.addWidget(self._login_row)
        self._connection_section = PanelSection(CONNECTION_SECTION_TITLE, connection_body)
        layout.addWidget(self._connection_section)
        self._launch_settings = LaunchSettings()
        self._launch_settings.value_changed.connect(self.install_value_changed)
        self._launch_settings.open_folder_requested.connect(held_weakly(self._open_folder))
        self._launch_section = PanelSection(LAUNCH_SECTION_TITLE, self._launch_settings)
        self._launch_section.setVisible(False)
        layout.addWidget(self._launch_section)
        self._models = ModelsSection(MODELS_SECTION_TITLE, run, starter_models, self)
        self._models.folders_changed.connect(self.model_folders_changed)
        self._models.download_requested.connect(self.download_requested)
        self._models.cancel_download_requested.connect(self.cancel_download_clicked)
        layout.addWidget(self._models.section)

        self._log_view = LogView()
        set_help_id(self._log_view, HelpIds.WINDOW_IMAGE_GENERATORS_LOG)
        self._log_view.setMinimumHeight(self._log_view.fontMetrics().lineSpacing() * LOG_MIN_LINES)
        self._log_section = PanelSection(LOG_SECTION_TITLE, self._log_view, expanded=False)
        layout.addWidget(self._log_section)
        layout.addStretch(1)

        footer = QHBoxLayout()
        footer.addWidget(guide_link())
        footer.addStretch(1)
        self._remove_button = QPushButton(REMOVE_BUTTON)
        set_help_id(self._remove_button, HelpIds.WINDOW_IMAGE_GENERATORS_REMOVE)
        set_button_weight(self._remove_button, ButtonWeight.DANGER)
        self._remove_button.clicked.connect(self.remove_clicked)
        footer.addWidget(self._remove_button)
        add_layout(layout, footer)

    # Accessors:

    def status_text(self) -> tuple[str, str]:
        """Returns the status strip's state and detail."""
        return self._strip.state_label.text(), self._strip.detail_label.text()

    def strip_button(self) -> QPushButton:
        """Returns the status strip's main button."""
        return self._strip_button

    def strip_buttons(self) -> list[QPushButton]:
        """Returns the status strip's shown buttons, in order: Start, Restart and Stop where they apply, an install's
        buttons, then the main button."""
        buttons = [self._start_button, self._restart_button, self._stop_button, *self._install_controls.buttons(),
                   self._strip_button]
        return [button for button in buttons if button.isVisibleTo(self._strip)]

    def install_controls(self) -> InstallControls:
        """Returns the strip's install buttons and the steps view."""
        return self._install_controls

    def name_field(self) -> QLineEdit:
        """Returns the name field in the page's header."""
        return self._name_field

    def address_field(self) -> QLineEdit:
        """Returns the Connection section's address field."""
        return self._address_field

    def login_row(self) -> LoginRow:
        """Returns the Connection section's login row."""
        return self._login_row

    def is_login_row_shown(self) -> bool:
        """Returns whether the page asks for a login."""
        return not self._login_row.isHidden()

    def focus_login(self) -> None:
        """Opens the Connection section, then submits its login row if it is filled in, or focuses it."""
        self._connection_section.set_expanded(True)
        self._login_row.submit_or_focus()

    def remove_button(self) -> QPushButton:
        """Returns the "Remove from list" button."""
        return self._remove_button

    def log_section(self) -> PanelSection:
        """Returns the Log section."""
        return self._log_section

    def log_view(self) -> LogView:
        """Returns the Log section's view."""
        return self._log_view

    def launch_settings(self) -> LaunchSettings:
        """Returns the Launch section's settings widget."""
        return self._launch_settings

    def is_launch_section_shown(self) -> bool:
        """Returns whether the page shows its launch settings."""
        return self._launch_section.isVisibleTo(self)

    def models(self) -> ModelsSection:
        """Returns the Models section's controller."""
        return self._models

    def model_folders(self) -> ModelFolders:
        """Returns the Models section's folder list."""
        return self._models.folders

    def models_section(self) -> PanelSection:
        """Returns the Models section."""
        return self._models.section

    def shown_checks(self) -> list[Check]:
        """Returns the checks the page shows, or [] while it shows none."""
        return self._checks_view.checks if self._checks_section.isVisibleTo(self) else []

    def check_action_buttons(self) -> list[QPushButton]:
        """Returns the buttons of the page's checks, in order."""
        return self._checks_view.action_buttons()

    # Display:

    def show_row(self, row: ListRow, state: RowState, active: bool, can_resume: bool) -> None:
        """Shows a row and its state. `active` is whether IntraPaint uses the row's generator, and `can_resume` whether
        an unfinished install can run again from here. A field the user is editing keeps its text."""
        self._row = row
        self._state = state
        if not self._name_field.hasFocus():
            self._name_field.setText(row.name)
            self._name_field.setCursorPosition(0)
        self._name_field.setReadOnly(row.entry is None)
        self._name_field.setToolTip(NAME_TOOLTIP if row.entry is not None else '')
        self._kind_badge.set_badge_text(row.badge)
        self._in_use_badge.set_badge_text(IN_USE_BADGE if active else '')
        self._remove_button.setVisible(row.entry is not None)
        self._connection_section.setVisible(row.generator is None and not row.is_pending)
        if not self._address_field.hasFocus():
            self._address_field.setText(row.url)
            self._address_field.setCursorPosition(0)
        self._address_field.setReadOnly(row.entry is None)
        show_login = needs_login(row, state, active)
        self._login_row.setVisible(show_login)
        if show_login:
            self._login_row.show_login(f'{row.key} {row.url}', state.logging_in, state.login_error)
        else:
            self._login_row.clear_login()
        self._launch_section.setVisible(row.is_launchable)
        if row.is_launchable:
            assert row.entry is not None and row.entry.install is not None
            accelerator = ACCELERATOR_CHECKING if state.accelerator is None else state.accelerator
            self._launch_settings.show_install(row.entry.install, accelerator)
        self._models.show_row(row, state)
        view = strip_view(row, state, active)
        self._description.setVisible(row.generator is not None)
        if row.generator is not None:
            self._description.setText(row.generator.get_description())
            if state.connect_failure is not None:
                self._strip.set_state(STATE_CONNECTION_FAILED, view.detail, failure_color())
            else:
                self._strip.set_state(STATE_CONNECTED if active else STATE_NOT_IN_USE, '',
                                      OK_COLOR if active else None)
        else:
            self._strip.set_state(state.state_text(active), view.detail, state.state_color(active, self.palette()))
        checks = [] if row.generator is not None or state.starting or row.is_pending else state.checks
        self._checks_view.set_checks(checks)
        self._checks_section.setVisible(len(checks) > 0)
        self._strip_button.setText(view.button_text)
        set_button_weight(self._strip_button, view.button_weight)
        self._install_controls.show_row(state, can_resume, self.palette())
        self._strip_button.setVisible(view.show_button)
        self._strip_button.setEnabled(view.button_enabled)
        self._start_button.setVisible(view.show_start)
        self._restart_button.setVisible(view.show_restart_stop)
        self._stop_button.setVisible(view.show_restart_stop)
        self.refresh_log()

    def refresh_log(self) -> None:
        """Shows the shown row's Log, keeping the view's scroll position unless the row changed."""
        key = None if self._row is None else self._row.key
        lines = self._state.log
        self._log_view.set_log('\n'.join(lines), scroll_to_end=self._log_key != key)
        self._log_key = key
        self._log_section.set_summary(lines[-1] if lines else '')

    def forget_model_scan(self) -> None:
        """Drops the Models section's folder scan, so it scans again the next time it opens."""
        self._models.forget_scan()

    # Edits:

    def _name_editing_finished(self) -> None:
        self._finish_edit(self._name_field, '' if self._row is None else self._row.name, self.name_edited)

    def _address_editing_finished(self) -> None:
        self._finish_edit(self._address_field, '' if self._row is None else self._row.url, self.address_edited)

    def _finish_edit(self, field: QLineEdit, shown: str, edited: SignalInstance) -> None:
        """Emits a saved row's edited field text, or restores the field when the text is empty or unchanged."""
        text = field.text().strip()
        if self._row is None:
            return
        if self._row.entry is None or text in ('', shown):
            field.setText(shown)
        else:
            edited.emit(text)

    def _guide_clicked(self) -> None:
        self.check_action.emit(CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL)

    def _open_folder(self, path: str) -> None:
        self.check_action.emit(CheckAction.OPEN_FOLDER, path)
