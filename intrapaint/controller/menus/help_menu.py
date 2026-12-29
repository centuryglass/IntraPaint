"""The Help menu: documentation, What's This mode, issue tracker and release links, and the About dialogs."""
import webbrowser

from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QWhatsThis

from intrapaint.config.key_config import KeyConfig
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.command import CommandEffect, CommandSet, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.help_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_HELP = MenuPath('help', _tr('&Help'))

PROJECT_LINK = 'https://github.com/centuryglass/IntraPaint'
HELP_INDEX_PATH = 'doc/help_index.md'
ISSUES_LINK = f'{PROJECT_LINK}/issues'
RELEASES_LINK = f'{PROJECT_LINK}/releases'
LICENSE_PATH = 'LICENSE'
ABOUT_TITLE = _tr('About IntraPaint')
ABOUT_TEXT = _tr('<h3>IntraPaint {version}</h3>'
                 '<p>An image editor that combines digital painting tools with AI image generation and inpainting.</p>'
                 '<p>Free software, released under the <a href="{license_link}">GNU General Public License v3</a>.</p>'
                 '<p><a href="{project_link}">Project page</a> - <a href="{issues_link}">Report a bug</a></p>')


def versioned_link(app_version: str, path: str) -> str:
    """Returns the GitHub URL of the project file at `path` in the release tagged `app_version`, so the page matches
    the running version."""
    return f'{PROJECT_LINK}/blob/{app_version}/{path}'


class HelpMenu(CommandSet):
    """Holds the Help menu's commands."""

    def __init__(self, app_state: AppStateTracker, window: QMainWindow, key_config: KeyConfig,
                 app_version: str) -> None:
        """Prepares the menu for `window`, whose About dialog shows `app_version`. `key_config` defines the actions'
        labels and shortcuts."""
        super().__init__(app_state, key_config)
        self._window = window
        self._app_version = app_version

    @menu_action(MENU_HELP, 'help_index_shortcut', effects=[CommandEffect.LEAVES_APP])
    def open_help_index(self) -> None:
        """Open the IntraPaint documentation index in a browser window."""
        webbrowser.open(versioned_link(self._app_version, HELP_INDEX_PATH))

    @menu_action(MENU_HELP, 'whats_this_shortcut', effects=[])
    def enter_whats_this_mode(self) -> None:
        """Enter What's This mode, where clicking a control shows its help text."""
        QWhatsThis.enterWhatsThisMode()

    @menu_action(MENU_HELP, 'report_bug_shortcut', separator_before=True, effects=[CommandEffect.LEAVES_APP])
    def open_issue_tracker(self) -> None:
        """Open the GitHub issue tracker in a browser window."""
        webbrowser.open(ISSUES_LINK)

    @menu_action(MENU_HELP, 'release_notes_shortcut', effects=[CommandEffect.LEAVES_APP])
    def open_release_notes(self) -> None:
        """Open the GitHub releases page in a browser window."""
        webbrowser.open(RELEASES_LINK)

    @menu_action(MENU_HELP, 'about_shortcut', separator_before=True, effects=[CommandEffect.OPENS_MODAL])
    def show_about(self) -> None:
        """Show IntraPaint's version, license and project links."""
        license_link = versioned_link(self._app_version, LICENSE_PATH)
        QMessageBox.about(self._window, ABOUT_TITLE,
                          ABOUT_TEXT.format(version=self._app_version, license_link=license_link,
                                            project_link=PROJECT_LINK, issues_link=ISSUES_LINK))

    @menu_action(MENU_HELP, 'about_qt_shortcut', effects=[CommandEffect.OPENS_MODAL])
    def show_about_qt(self) -> None:
        """Show Qt's version and license."""
        QMessageBox.aboutQt(self._window)
