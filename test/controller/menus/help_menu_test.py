"""Tests the Help menu's links and About dialogs."""
from unittest.mock import patch

from PySide6.QtWidgets import QMainWindow, QMessageBox, QWhatsThis

from intrapaint.controller.menus.help_menu import HelpMenu, MENU_HELP, ISSUES_LINK, RELEASES_LINK
from test.base_test_case import IntraPaintTestCase

VERSION = 'v0.0.0-test'
HELP_INDEX_LINK = f'https://github.com/centuryglass/IntraPaint/blob/{VERSION}/doc/help_index.md'
LICENSE_LINK = f'https://github.com/centuryglass/IntraPaint/blob/{VERSION}/LICENSE'


class HelpMenuTest(IntraPaintTestCase):
    """Tests `HelpMenu` alone, in a plain window."""

    def setUp(self) -> None:
        super().setUp()
        self.window = QMainWindow()
        self.menu = HelpMenu(self.app_state, self.window, self.key_config, VERSION)
        self.menu.build_menus()

    def test_actions_in_declaration_order(self) -> None:
        """The menu holds each action in declaration order, with separators between its groups."""
        layout = ['----' if action.isSeparator() else action for action in self.menu.menu_actions(MENU_HELP)]
        menu = self.menu
        self.assertEqual(layout, [menu.get_action_for_method(menu.open_help_index),
                                  menu.get_action_for_method(menu.enter_whats_this_mode), '----',
                                  menu.get_action_for_method(menu.open_issue_tracker),
                                  menu.get_action_for_method(menu.open_release_notes), '----',
                                  menu.get_action_for_method(menu.show_about),
                                  menu.get_action_for_method(menu.show_about_qt)])

    def test_links_open_project_pages(self) -> None:
        """Help index, Report a bug and Release notes open the running version's help index, the issue tracker and the
        releases page."""
        with patch('intrapaint.controller.menus.help_menu.webbrowser.open') as open_url:
            for method in (self.menu.open_help_index, self.menu.open_issue_tracker, self.menu.open_release_notes):
                self.menu.get_action_for_method(method).trigger()
        self.assertEqual([call.args[0] for call in open_url.call_args_list],
                         [HELP_INDEX_LINK, ISSUES_LINK, RELEASES_LINK])

    def test_whats_this_enters_mode(self) -> None:
        """What's This? enters What's This mode."""
        self.addCleanup(QWhatsThis.leaveWhatsThisMode)
        self.assertFalse(QWhatsThis.inWhatsThisMode())
        self.menu.get_action_for_method(self.menu.enter_whats_this_mode).trigger()
        self.assertTrue(QWhatsThis.inWhatsThisMode())
        QWhatsThis.leaveWhatsThisMode()
        self.assertFalse(QWhatsThis.inWhatsThisMode())

    def test_about_dialogs(self) -> None:
        """About IntraPaint shows the given version, that version's license and the project links, and About Qt shows
        Qt's dialog."""
        with patch.object(QMessageBox, 'about') as about, patch.object(QMessageBox, 'aboutQt') as about_qt:
            self.menu.show_about()
            self.menu.show_about_qt()
        about.assert_called_once()
        self.assertIs(about.call_args.args[0], self.window)
        text = about.call_args.args[2]
        for expected in (VERSION, LICENSE_LINK, ISSUES_LINK):
            self.assertIn(expected, text)
        about_qt.assert_called_once_with(self.window)
        # Their recorded calls hold the window (test/qt_cycles.py):
        about.reset_mock()
        about_qt.reset_mock()
