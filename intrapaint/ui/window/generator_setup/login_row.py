"""The backend page's login row: the username and password fields a WebUI that requires a login shows.

The row only reports what the user entered. The backend window checks it, and nothing entered here is saved.
"""
import os
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QGridLayout, QLabel, QLineEdit, QPushButton, QWidget

from intrapaint.controller.image_generation.sd_adapters.credentials_adapter import PASSWORD_VARIABLE, USERNAME_VARIABLE
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.widget.status_dot import failure_color

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.login_row'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


USERNAME_LABEL = _tr('Username')
PASSWORD_LABEL = _tr('Password')
LOGIN_BUTTON = _tr('Log in')
MISSING_LOGIN = _tr('Enter a username and password.')


# The narrowest either field gets, in average characters:
FIELD_MIN_CHARS = 10


class LoginRow(QWidget):
    """Username and password fields with a "Log in" button, and a line for why the last login failed."""

    login_requested = Signal(str, str)
    """The username and password entered, neither empty."""

    def __init__(self) -> None:
        super().__init__()
        self._key: Optional[str] = None
        self._busy = False
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.username_field = QLineEdit()
        self.password_field = QLineEdit()
        self.password_field.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_button = QPushButton(LOGIN_BUTTON)
        for column, (text, field) in enumerate(((USERNAME_LABEL, self.username_field),
                                                (PASSWORD_LABEL, self.password_field))):
            label = QLabel(text)
            label.setBuddy(field)
            field.setMinimumWidth(field.fontMetrics().averageCharWidth() * FIELD_MIN_CHARS)
            grid.addWidget(label, 0, column * 2)
            grid.addWidget(field, 0, column * 2 + 1)
            grid.setColumnStretch(column * 2 + 1, 1)
            field.returnPressed.connect(self.submit)
        self.login_button.clicked.connect(self.submit)
        grid.addWidget(self.login_button, 0, 4)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        grid.addWidget(self.error_label, 1, 0, 1, 5)
        set_help_id(self, HelpIds.WINDOW_IMAGE_GENERATORS_LOGIN, covers_children=True)

    def show_login(self, key: str, busy: bool, error: str) -> None:
        """Shows the login for a server, identified by any string. `busy` is whether a login is being checked, and
        `error` is why the last one failed. A different server starts with the environment's login, if it has one. A
        failed login clears the password."""
        if key != self._key:
            self._key = key
            self.username_field.setText(os.environ.get(USERNAME_VARIABLE, ''))
            self.password_field.setText(os.environ.get(PASSWORD_VARIABLE, ''))
        failed = self._busy and not busy
        self._busy = busy
        for widget in (self.username_field, self.password_field, self.login_button):
            widget.setEnabled(not busy)
        self._set_error(error)
        if failed:
            self.password_field.clear()
            self.password_field.setFocus()

    def clear_login(self) -> None:
        """Forgets what was entered. The next `show_login` starts over."""
        self._key = None
        self._busy = False
        self.username_field.clear()
        self.password_field.clear()
        self._set_error('')

    def submit_or_focus(self) -> None:
        """Submits a complete login, or else focuses the first empty field."""
        if self._busy:
            return
        for field in (self.username_field, self.password_field):
            if field.text() == '':
                field.setFocus()
                return
        self.submit()

    def submit(self) -> None:
        """Reports the entered login, or shows that a field is empty."""
        if self._busy:
            return
        username, password = self.username_field.text(), self.password_field.text()
        if username == '' or password == '':
            self._set_error(MISSING_LOGIN)
            self.submit_or_focus()
            return
        self.login_requested.emit(username, password)

    def _set_error(self, error: str) -> None:
        palette = self.error_label.palette()
        palette.setColor(self.error_label.foregroundRole(), failure_color())
        self.error_label.setPalette(palette)
        self.error_label.setText(error)
        self.error_label.setVisible(error != '')
