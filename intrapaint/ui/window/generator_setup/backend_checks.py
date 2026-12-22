"""The setup checks on a backend's page: each detection finding as a one-line problem with its fix and actions.

Detection reports findings as data with no wording, so `FINDING_HINTS` is the in-app setup text for every
`FindingCode`. `build_checks` adds a check for a URL where nothing answers, and the passing checks, then orders them
failures first. `ChecksView` lists them and reports a clicked action; the window carries it out.
"""
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
from sd_backend_client import Finding, FindingCode, FindingSeverity
from sd_backend_client.discovery.backend_detector import REDACTED_VALUE

from intrapaint.config.saved_backends import LOCAL_HOSTS
from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.status_dot import OK_COLOR, failure_color, warning_color
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_checks'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


SETUP_GUIDE_URL = 'https://github.com/centuryglass/IntraPaint/blob/main/doc/stable_diffusion_setup.md'
"""The setup guide on `main`, not the release tag, since it describes backends that change between releases."""

OWNER_LABELS = {
    'stability_matrix': 'Stability Matrix',
    'krita_ai_diffusion': 'Krita AI Diffusion',
    'comfy_desktop': 'ComfyUI Desktop'
}
"""The names of the apps that manage installs, by `sd_backend_client.InstallOwner` value."""


class CheckState(Enum):
    """Whether a check passed, and how much a failure matters. Checks are listed in this order."""
    FAILED = 'failed'
    WARNING = 'warning'
    INFO = 'info'
    PASSED = 'passed'


class CheckAction(Enum):
    """What a check's button does. Each action carries a value: the text to copy, a folder, or a URL."""
    COPY_LINE = 'copy_line'
    OPEN_FOLDER = 'open_folder'
    RETRY = 'retry'
    OPEN_GUIDE = 'open_guide'
    SHOW_MODELS = 'show_models'
    """Opens the backend page's Models section. Its value is unused."""


ACTION_LABELS = {
    CheckAction.COPY_LINE: _tr('Copy line'),
    CheckAction.OPEN_FOLDER: _tr('Open folder'),
    CheckAction.RETRY: _tr('Retry'),
    CheckAction.OPEN_GUIDE: _tr('Setup guide'),
    CheckAction.SHOW_MODELS: _tr('Models')
}


@dataclass(frozen=True)
class Check:
    """One line in a backend's checks: a state, a short title, a sentence saying what to do, and actions."""
    state: CheckState
    title: str
    detail: str = ''
    actions: tuple[tuple[CheckAction, str], ...] = ()


@dataclass(frozen=True)
class FindingHint:
    """A finding's wording. `detail` may name the finding's `details` keys as `str.format` fields."""
    title: str
    detail: str
    action: Optional[CheckAction] = None


FINDING_HINTS: dict[FindingCode, FindingHint] = {
    FindingCode.ENTRY_POINT_MISSING: FindingHint(
        _tr("The install's files are missing"),
        _tr('{path} wasn\'t found. Add the install again, or remove this image generator.'), CheckAction.OPEN_FOLDER),
    FindingCode.INTERPRETER_MISSING: FindingHint(
        _tr("The install's Python environment is broken"),
        _tr('{environment} has no Python in it. Run the install\'s setup script again.'), CheckAction.OPEN_FOLDER),
    FindingCode.BASE_PYTHON_MISSING: FindingHint(
        _tr('The Python the install was set up with is gone'),
        _tr('Its environment uses {home}. Reinstall that Python, or run the install\'s setup script again.'),
        CheckAction.OPEN_FOLDER),
    FindingCode.TORCH_MISSING: FindingHint(
        _tr("PyTorch isn't installed"),
        _tr('Run the install\'s setup script again to install its packages.'), CheckAction.OPEN_FOLDER),
    FindingCode.INSTALL_INCOMPLETE: FindingHint(
        _tr("The install didn't finish"),
        _tr('Finish or repair it in the app that installed it.'), CheckAction.OPEN_FOLDER),
    FindingCode.API_DISABLED: FindingHint(
        _tr('The API is turned off'),
        _tr('Add --api to COMMANDLINE_ARGS in webui-user.bat (webui-user.sh on Linux and macOS), then restart it.'),
        CheckAction.COPY_LINE),
    FindingCode.NO_MODELS: FindingHint(
        _tr('No checkpoints found'),
        _tr('Put a Stable Diffusion checkpoint in the models folder, then restart the image generator.'),
        CheckAction.OPEN_FOLDER),
    FindingCode.PYTHON_VERSION_MISMATCH: FindingHint(
        _tr('The Python version may not work'),
        _tr('The install uses Python {version}, and expects {expected}.'), CheckAction.OPEN_GUIDE),
    FindingCode.CPU_ONLY_TORCH: FindingHint(
        _tr('Generation will be very slow'),
        _tr('PyTorch {torch_version} has no GPU support. The setup guide explains how to replace it.'),
        CheckAction.OPEN_GUIDE),
    FindingCode.INTERPRETER_UNKNOWN: FindingHint(
        _tr("The install's Python wasn't found"),
        _tr('IntraPaint can\'t check its packages. It may still work.')),
    FindingCode.API_FLAG_UNKNOWN: FindingHint(
        _tr("The launch arguments weren't found"),
        _tr('IntraPaint needs the API. Make sure the WebUI starts with --api.')),
    FindingCode.AUTH_REQUIRED: FindingHint(
        _tr('The server wants a login'),
        _tr('"Use this image generator" asks for the login.'))
}

NOT_ANSWERING_TITLE = _tr('Nothing answers at {address}')
NOT_ANSWERING_LOCAL = _tr('Start the image generator, then Retry.')
NOT_ANSWERING_REMOTE = _tr('Is it started with --listen? Without it, the server only answers its own computer.')
NOT_RUNNING_TITLE = _tr("{kind} isn't running")
LAUNCHABLE_DETAIL = _tr('"Use this image generator" starts it.')
WEBUI_NOT_RUNNING_DETAIL = _tr("IntraPaint doesn't start Forge or A1111. Run webui-user.bat (webui-user.sh on Linux "
                               'and macOS) with --api, then Retry.')
OWNED_NOT_RUNNING_DETAIL = _tr('Start it from {app}, then Retry.')
NO_CHECKPOINTS_LAUNCHABLE_DETAIL = _tr('Download a starter model under Models, or add a folder that holds Stable '
                                       'Diffusion checkpoints there and restart.')
NO_CHECKPOINTS_DETAIL = _tr("Put a Stable Diffusion checkpoint in the image generator's models folder, then restart "
                            'it. The setup guide lists where to get one.')
SERVER_PASSED = _tr('The server answers')
INSTALL_PASSED = _tr("The install's files are in place")
TORCH_PASSED = _tr('PyTorch is installed with GPU support')


def checkpoints_passed(count: int) -> str:
    """Returns the passing check's title for a backend that lists `count` checkpoints."""
    return _tr('%n checkpoint(s) found', None, count)

# Findings about an install's files, any of which fails `INSTALL_PASSED`:
_INSTALL_FILE_CODES = (FindingCode.ENTRY_POINT_MISSING, FindingCode.INTERPRETER_MISSING,
                       FindingCode.BASE_PYTHON_MISSING, FindingCode.TORCH_MISSING, FindingCode.INSTALL_INCOMPLETE)
_STATES = {FindingSeverity.BLOCKER: CheckState.FAILED, FindingSeverity.WARNING: CheckState.WARNING,
           FindingSeverity.INFO: CheckState.INFO}
_STATE_ORDER = list(CheckState)


def api_line(arguments: Optional[str], platform: str = sys.platform) -> str:
    """Returns the `webui-user` line that sets a WebUI's launch arguments with `--api` added.

    With no known arguments, or arguments whose secrets detection redacted, it returns only `--api`, since a line
    rebuilt from them would drop the user's other arguments or secrets.
    """
    args = (arguments or '').split()
    if len(args) == 0 or any(REDACTED_VALUE in arg for arg in args):
        return '--api'
    value = ' '.join([*args, '--api'])
    return f'set COMMANDLINE_ARGS={value}' if platform == 'win32' else f'export COMMANDLINE_ARGS="{value}"'


def _existing_folder(*paths: Optional[str]) -> str:
    """Returns the first path that names an existing folder, or ''."""
    return next((path for path in paths if path and Path(path).is_dir()), '')


def finding_check(finding: Finding, install_path: Optional[str] = None) -> Check:
    """Returns the check for one finding, with its hint's action if that action has a value.

    `OPEN_FOLDER` opens the first searched models folder for `NO_MODELS`, and the install folder otherwise.
    """
    hint = FINDING_HINTS[finding.code]
    detail = hint.detail.format_map(defaultdict(str, finding.details))
    value = ''
    if hint.action == CheckAction.COPY_LINE:
        value = api_line(finding.details.get('arguments'))
    elif hint.action == CheckAction.OPEN_FOLDER:
        searched = finding.details.get('searched', '').split(os.pathsep) if finding.code == FindingCode.NO_MODELS \
            else []
        value = _existing_folder(*searched, install_path)
    elif hint.action == CheckAction.OPEN_GUIDE:
        value = SETUP_GUIDE_URL
    actions = ((hint.action, value),) if hint.action is not None and value else ()
    return Check(_STATES[finding.severity], hint.title, detail, actions)


def is_remote(url: str) -> bool:
    """Returns whether a URL names another computer."""
    host = urlsplit(url if '://' in url else f'http://{url}').hostname or ''
    return host.lower() not in LOCAL_HOSTS


def not_answering_check(url: str, address: str, kind_label: str, install_path: Optional[str], launchable: bool,
                        is_webui: bool, owner: str) -> Check:
    """Returns the check for a backend URL where nothing answered.

    A launchable install only needs starting. A WebUI install, or another app's install, needs the user to start it.
    A remote URL asks whether the server listens beyond its own computer.
    """
    retry = (CheckAction.RETRY, url)
    if launchable:
        return Check(CheckState.INFO, NOT_RUNNING_TITLE.format(kind=kind_label), LAUNCHABLE_DETAIL)
    if install_path is not None and owner in OWNER_LABELS:
        return Check(CheckState.FAILED, NOT_RUNNING_TITLE.format(kind=kind_label),
                     OWNED_NOT_RUNNING_DETAIL.format(app=OWNER_LABELS[owner]), (retry,))
    if install_path is not None and is_webui:
        folder = _existing_folder(install_path)
        actions = ((CheckAction.OPEN_FOLDER, folder), retry) if folder else (retry,)
        return Check(CheckState.FAILED, NOT_RUNNING_TITLE.format(kind=kind_label), WEBUI_NOT_RUNNING_DETAIL, actions)
    detail = NOT_ANSWERING_REMOTE if is_remote(url) else NOT_ANSWERING_LOCAL
    return Check(CheckState.FAILED, NOT_ANSWERING_TITLE.format(address=address), detail, (retry,))


def no_checkpoints_check(install_path: Optional[str], launchable: bool) -> Check:
    """Returns the check for a backend that lists no checkpoints.

    A launchable install's check opens its Models section. Any other install's opens its models folder.
    """
    title = FINDING_HINTS[FindingCode.NO_MODELS].title
    guide = (CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL)
    if launchable:
        return Check(CheckState.WARNING, title, NO_CHECKPOINTS_LAUNCHABLE_DETAIL,
                     ((CheckAction.SHOW_MODELS, ''), guide))
    folder = '' if install_path is None else _existing_folder(os.path.join(install_path, 'models'), install_path)
    actions = ((CheckAction.OPEN_FOLDER, folder), guide) if folder else (guide,)
    return Check(CheckState.WARNING, title, NO_CHECKPOINTS_DETAIL, actions)


def build_checks(result: CheckResult, url: str, address: str, kind_label: str, install_path: Optional[str] = None,
                 launchable: bool = False, is_webui: bool = False, owner: str = '',
                 downloading: bool = False) -> list[Check]:
    """Returns a backend's checks, failures first. Passing checks are left out unless something failed.

    Parameters
    ----------
    result: CheckResult
        What `check_backend` found at the URL and install.
    url, address: str
        The backend's URL, and the URL as the window shows it.
    kind_label: str
        The backend's kind as the user knows it, such as "Forge".
    install_path: str, optional
        The install folder the saved entry records.
    launchable: bool
        Whether IntraPaint starts the install when the backend is used.
    is_webui: bool
        Whether the backend is a WebUI, which IntraPaint never starts.
    owner: str
        The `sd_backend_client.InstallOwner` value of the app managing the install, or ''.
    downloading: bool
        Whether a starter model downloads into the install, which leaves out the check for no checkpoints.
    """
    checks: list[Check] = []
    if not result.reached:
        checks.append(not_answering_check(url, address, kind_label, install_path, launchable, is_webui, owner))
    codes: set[FindingCode] = set()
    for finding in result.findings:
        if finding.code not in codes:
            codes.add(finding.code)
            checks.append(finding_check(finding, install_path))
    if result.reached and not codes & {FindingCode.API_DISABLED, FindingCode.AUTH_REQUIRED}:
        checks.append(Check(CheckState.PASSED, SERVER_PASSED))
    if result.checkpoint_count == 0:
        if not downloading:
            checks.append(no_checkpoints_check(install_path, launchable))
    elif result.checkpoint_count is not None:
        checks.append(Check(CheckState.PASSED, checkpoints_passed(result.checkpoint_count)))
    if result.install is not None:
        if not codes & set(_INSTALL_FILE_CODES):
            checks.append(Check(CheckState.PASSED, INSTALL_PASSED))
        if result.install.interpreter is not None and not codes & {FindingCode.TORCH_MISSING,
                                                                     FindingCode.CPU_ONLY_TORCH}:
            checks.append(Check(CheckState.PASSED, TORCH_PASSED))
    if not any(check.state in (CheckState.FAILED, CheckState.WARNING) for check in checks):
        checks = [check for check in checks if check.state != CheckState.PASSED]
    return sorted(checks, key=lambda check: _STATE_ORDER.index(check.state))


_ICONS = {CheckState.FAILED: '✕', CheckState.WARNING: '!', CheckState.INFO: 'i', CheckState.PASSED: '✓'}


def _state_color(state: CheckState, widget: QWidget) -> QColor:
    if state == CheckState.FAILED:
        return failure_color()
    if state == CheckState.WARNING:
        return warning_color()
    if state == CheckState.PASSED:
        return OK_COLOR
    return widget.palette().color(QPalette.ColorRole.PlaceholderText)


class ChecksView(QWidget):
    """Lists checks as rows of an icon, a title, a detail line and action buttons."""

    action_triggered = Signal(CheckAction, str)

    def __init__(self) -> None:
        super().__init__()
        self._checks: list[Check] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 2, 0, 2)
        self._layout.setSpacing(6)
        self._rows: list[QWidget] = []

    @property
    def checks(self) -> list[Check]:
        """The checks shown."""
        return list(self._checks)

    def action_buttons(self) -> list[QPushButton]:
        """Returns every row's action buttons, in order."""
        return [button for row in self._rows for button in row.findChildren(QPushButton)]

    def set_checks(self, checks: list[Check]) -> None:
        """Replaces the rows, unless the checks are unchanged."""
        if checks == self._checks:
            return
        self._checks = list(checks)
        for row in self._rows:
            row.setParent(None)
            row.deleteLater()
        self._rows = [self._build_row(check) for check in checks]
        for row in self._rows:
            self._layout.addWidget(row)

    def _build_row(self, check: Check) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        icon = QLabel(_ICONS[check.state])
        icon_font = icon.font()
        icon_font.setWeight(QFont.Weight.Bold)
        icon.setFont(icon_font)
        icon.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        icon.setFixedWidth(icon.fontMetrics().averageCharWidth() * 2)
        icon_palette = icon.palette()
        icon_palette.setColor(QPalette.ColorRole.WindowText, _state_color(check.state, self))
        icon.setPalette(icon_palette)
        layout.addWidget(icon, alignment=Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(1)
        title = QLabel(check.title)
        title.setWordWrap(True)
        title_font = title.font()
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        text.addWidget(title)
        if check.detail:
            detail = QLabel(check.detail)
            detail.setWordWrap(True)
            detail.setForegroundRole(QPalette.ColorRole.PlaceholderText)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.addWidget(detail)
        text.addStretch(1)
        add_layout(layout, text, stretch=1)
        for action, value in check.actions:
            button = QPushButton(ACTION_LABELS[action])
            button.clicked.connect(held_weakly(partial(self._emit_action, action, value)))
            layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignTop)
        row.setAccessibleName(f'{check.title}. {check.detail}' if check.detail else check.title)
        return row

    def _emit_action(self, action: CheckAction, value: str, *_args) -> None:
        self.action_triggered.emit(action, value)
