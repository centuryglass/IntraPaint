"""Checks that every interactive widget and menu action has a help ID, and that help IDs and definitions match.

`HelpCoverage` walks the panel and window capture scenes and the main window's menus. A widget or action needs a help ID
(`set_help_id`), an ancestor in its window tagged with `covers_children=True`, or an exemption (`set_help_exempt`).

`test/resources/help_coverage_baseline.json`, the list of widgets allowed to have none, is empty. Give a new widget a
help ID or an exemption, and don't add it to the baseline.

Dialogs and panels without a capture scene aren't checked.
"""
import json
import os
import sys
from typing import Iterable
from unittest.mock import patch

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication,
                               QComboBox, QLineEdit, QMainWindow, QMenu, QMenuBar, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollBar, QTabBar, QTextEdit, QVBoxLayout, QWidget)

from intrapaint.help.help_definitions import HelpDefinitions, default_definitions
from intrapaint.help.help_id import (HELP_ID_PROPERTY, get_help_id, help_covers_children, is_help_exempt,
                                     set_help_exempt, set_help_id)
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT, TEST_RESOURCE_DIR
from test.ui.panel_capture import _is_qt_internal, mock_app_controller, panel_scenes, widget_path
from test.ui.window_capture import release_window, window_scenes

app = QApplication.instance() or QApplication(sys.argv)

BASELINE_PATH = 'test/resources/help_coverage_baseline.json'
FIXTURE_DEFINITIONS_PATH = os.path.join(TEST_RESOURCE_DIR, 'help_definitions_test.json')

INTERACTIVE_TYPES = (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit, QTextEdit,
                     QPlainTextEdit, QAbstractItemView, QTabBar)

# Object names of the scroll buttons Qt adds to a tab bar:
TAB_SCROLL_BUTTONS = ('ScrollLeftButton', 'ScrollRightButton')
# The C++ class of the window Qt shows a combo box's options in:
COMBO_BOX_POPUP_CLASS = 'QComboBoxPrivateContainer'
# The C++ class of the box Qt adds to a message box for its detailed text:
MESSAGE_BOX_DETAILS_CLASS = 'QMessageBoxDetailsText'


def _is_built_in_part(widget: QWidget) -> bool:
    """Returns whether Qt built a widget into another control: anything `_is_qt_internal` finds, a tab bar's scroll
    buttons, a line edit's buttons, an editable combo box's line edit and popup list, and a message box's details."""
    window = widget.window()
    if _is_qt_internal(widget, window) or window.metaObject().className() == COMBO_BOX_POPUP_CLASS:
        return True
    parent = widget.parentWidget()
    if parent is not None and parent.metaObject().className() == MESSAGE_BOX_DETAILS_CLASS:
        return True
    return (isinstance(parent, QTabBar) and widget.objectName() in TAB_SCROLL_BUTTONS
            or isinstance(parent, QLineEdit) and isinstance(widget, QAbstractButton)
            or isinstance(parent, QComboBox) and isinstance(widget, QLineEdit))


def _is_covered(widget: QWidget) -> bool:
    """Returns whether a widget is tagged or exempt, or an ancestor in its window covers its children.

    The search stops at the window because Qt doesn't send a What's This event past it.
    """
    if get_help_id(widget) is not None or is_help_exempt(widget):
        return True
    ancestor = widget
    while not ancestor.isWindow():
        ancestor = ancestor.parentWidget()
        if help_covers_children(ancestor):
            return True
    return False


class HelpCoverage:
    """Collects the help IDs that widgets and actions use, and the interactive ones that need an ID and have none."""

    def __init__(self) -> None:
        # Locations are `<window class>: <path>` strings, with a widget or menu path.
        self.untagged: set[str] = set()
        # The first location found with each help ID.
        self.used_ids: dict[str, str] = {}
        # Widgets already checked. A widget that several scenes share is listed once, by the first path it had, since
        # its path changes when it is raised above its siblings.
        self._checked: set[QWidget] = set()

    def add_widgets(self, root: QWidget) -> None:
        """Checks a widget and everything inside it, including hidden widgets and child windows."""
        for widget in [root, *root.findChildren(QWidget)]:
            if widget in self._checked:
                continue
            self._checked.add(widget)
            needs_help = isinstance(widget, INTERACTIVE_TYPES) and not isinstance(widget, QScrollBar) \
                and not _is_built_in_part(widget) and not _is_covered(widget)
            help_id = get_help_id(widget)
            if not needs_help and help_id is None:
                continue
            window = widget.window()
            self._add(f'{type(window).__name__}: {widget_path(widget, window)}', help_id, needs_help)

    def add_menus(self, menu_bar: QMenuBar) -> None:
        """Checks every action in a menu bar's menus and submenus, including hidden actions."""
        self._add_actions(menu_bar, f'{type(menu_bar.window()).__name__}: ')

    def _add_actions(self, menu: QMenuBar | QMenu, prefix: str) -> None:
        for action in menu.actions():
            # Text after a tab is the action's shortcut:
            location = prefix + action.text().split('\t')[0].replace('&', '')
            submenu = action.menu()
            if isinstance(submenu, QMenu):
                self._add_actions(submenu, f'{location} > ')
            elif not action.isSeparator():
                help_id = get_help_id(action)
                self._add(location, help_id, help_id is None and not is_help_exempt(action))

    def _add(self, location: str, help_id: str | None, needs_help: bool) -> None:
        if needs_help:
            self.untagged.add(location)
        if help_id is not None:
            self.used_ids.setdefault(help_id, location)

    def undefined_ids(self, definitions: HelpDefinitions) -> list[str]:
        """Lists each help ID in use that has no definition, with where it is used."""
        return [f'"{help_id}" on {location}' for help_id, location in sorted(self.used_ids.items())
                if not definitions.has_id(help_id)]

    def unused_definitions(self, definitions: HelpDefinitions) -> list[str]:
        """Lists the explicit definitions nothing uses, leaving out those that are parents of another ID."""
        explicit_ids = definitions.explicit_ids()
        return sorted(help_id for help_id in explicit_ids if help_id not in self.used_ids
                      and not any(other.startswith(f'{help_id}.') for other in explicit_ids))


def _new_untagged_message(locations: Iterable[str]) -> str:
    return ('These have no help ID. Give each one an ID with set_help_id, or mark it with set_help_exempt if it needs '
            'no help (intrapaint/help/help_id.py):\n' + '\n'.join(locations))


class HelpCoverageTest(IntraPaintTestCase):
    """Checks the help coverage of the whole mock-mode app."""

    def test_help_ids_cover_the_ui(self) -> None:
        """Every widget and action outside the baseline is covered, and used and defined help IDs match."""
        controller = mock_app_controller(self.services)
        coverage = HelpCoverage()
        for scene in panel_scenes(controller, self.app_config, self.cache):
            with scene.context():
                panel = scene.build(controller)
                if panel is None:
                    continue
                if isinstance(panel, QMainWindow):
                    # The window exempts each dock tab bar when Qt polishes it, which happens when the window shows:
                    for tab_bar in panel.findChildren(QTabBar):
                        tab_bar.ensurePolished()
                coverage.add_widgets(panel)
                if isinstance(panel, QMainWindow):
                    menu_bar = panel.menuBar()
                    assert isinstance(menu_bar, QMenuBar)
                    coverage.add_menus(menu_bar)
        for window_scene in window_scenes(controller, self.app_config, self.cache, self.key_config):
            with window_scene.context():
                window = window_scene.build(controller)
                try:
                    coverage.add_widgets(window)
                finally:
                    release_window(window)

        definitions = default_definitions()
        self.assertEqual(coverage.undefined_ids(definitions), [], 'These help IDs have no definition')
        self.assertEqual(coverage.unused_definitions(definitions), [], 'No widget or action uses these definitions')
        with open(os.path.join(PROJECT_ROOT, BASELINE_PATH), encoding='utf-8') as baseline_file:
            baseline = json.load(baseline_file)
        new_untagged = sorted(coverage.untagged.difference(baseline))
        if len(new_untagged) > 0:
            self.fail(_new_untagged_message(new_untagged))
        self.assert_json_matches_snapshot(sorted(coverage.untagged), BASELINE_PATH)


class HelpCoverageCheckTest(IntraPaintTestCase):
    """Checks what `HelpCoverage` reports for small panels and menus, using the help definitions fixture."""

    def setUp(self) -> None:
        super().setUp()
        self.definitions = HelpDefinitions.load(FIXTURE_DEFINITIONS_PATH)
        definitions_patch = patch('intrapaint.help.help_definitions.default_definitions',
                                  return_value=self.definitions)
        definitions_patch.start()
        self.addCleanup(definitions_patch.stop)
        self.panel = QWidget()
        QVBoxLayout(self.panel)

    def _add_button(self, text: str, parent: QWidget | None = None) -> QPushButton:
        """Adds a button to a widget with a layout, by default the panel."""
        button = QPushButton(text)
        layout = (parent or self.panel).layout()
        assert layout is not None
        layout.addWidget(button)
        return button

    def _coverage(self) -> HelpCoverage:
        coverage = HelpCoverage()
        coverage.add_widgets(self.panel)
        return coverage

    def test_reports_untagged_widgets(self) -> None:
        """An interactive widget with no help ID is reported, and tagged and exempt ones aren't."""
        self._add_button('Untagged')
        set_help_id(self._add_button('Tagged'), 'tool.brush')
        set_help_exempt(self._add_button('Exempt'))
        self.assertEqual(self._coverage().untagged, {"QWidget: QPushButton 'Untagged'"})

    def test_ignores_built_in_parts(self) -> None:
        """The controls Qt builds into a tagged widget aren't reported."""
        layout = self.panel.layout()
        assert layout is not None
        line_edit = QLineEdit()
        line_edit.setClearButtonEnabled(True)
        combo_box = QComboBox()
        combo_box.setEditable(True)
        combo_box.view()  # Creates the popup.
        for widget in (line_edit, combo_box, QTabBar(), QTextEdit()):
            set_help_id(widget, 'tool.brush')
            layout.addWidget(widget)
        message_box = QMessageBox(self.panel)
        message_box.setDetailedText('Details')
        self.assertEqual(self._coverage().untagged, set())

    def test_tagged_container_covers_children_only_when_told(self) -> None:
        """A composite's inner widgets are covered with `covers_children`, and reported without it."""
        composite = QWidget()
        QVBoxLayout(composite)
        layout = self.panel.layout()
        assert layout is not None
        layout.addWidget(composite)
        self._add_button('Inner', composite)
        set_help_id(composite, 'tool.brush', covers_children=True)
        self.assertEqual(self._coverage().untagged, set())
        set_help_id(composite, 'tool.brush')
        self.assertEqual(self._coverage().untagged, {"QWidget: QWidget/QPushButton 'Inner'"})

    def test_window_does_not_cover_child_windows(self) -> None:
        """A dialog inside a window that covers its children still needs its own help IDs."""
        set_help_id(self.panel, 'tool.brush', covers_children=True)
        dialog = QMainWindow(self.panel)
        dialog.setCentralWidget(QPushButton('In dialog'))
        self.assertEqual(self._coverage().untagged, {"QMainWindow: QPushButton 'In dialog'"})

    def test_reports_undefined_ids(self) -> None:
        """A help ID with no definition is reported with the widget that has it."""
        self._add_button('Unknown').setProperty(HELP_ID_PROPERTY, 'panel.missing')
        self.assertEqual(self._coverage().undefined_ids(self.definitions),
                         ['"panel.missing" on QWidget: QPushButton \'Unknown\''])

    def test_reports_unused_definitions(self) -> None:
        """An unused definition is reported unless its ID is a parent of another, even one that is unused too."""
        set_help_id(self._add_button('Brush'), 'tool.brush')
        self.assertEqual(self._coverage().unused_definitions(self.definitions),
                         ['panel.generation.denoising_strength'])
        set_help_id(self._add_button('Denoising'), 'panel.generation.denoising_strength')
        self.assertEqual(self._coverage().unused_definitions(self.definitions), [])

    def test_checks_menus(self) -> None:
        """Untagged actions are reported by menu path. Separators and the actions that open submenus aren't."""
        window = QMainWindow()
        menu = window.menuBar().addMenu('&File')
        menu.addAction('&Open\tCtrl+O')
        menu.addSeparator()
        submenu = menu.addMenu('Export')
        submenu.addAction('As image')
        tagged = QAction('Tagged', submenu)
        set_help_id(tagged, 'tool.brush')
        exempt = QAction('Exempt', submenu)
        set_help_exempt(exempt)
        submenu.addActions([tagged, exempt])
        coverage = HelpCoverage()
        coverage.add_menus(window.menuBar())
        self.assertEqual(coverage.untagged, {'QMainWindow: File > Open', 'QMainWindow: File > Export > As image'})
        self.assertEqual(coverage.used_ids, {'tool.brush': 'QMainWindow: File > Export > Tagged'})
