"""The Window menu: panel toggles, saved panel layouts, and moving every panel to a window edge."""
from typing import Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.modal.layout_name_modal import prompt_layout_name, TITLE_SAVE
from intrapaint.ui.modal.manage_layouts_modal import ManageLayoutsModal
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.ui.window import saved_layouts
from intrapaint.ui.window.dock_menu import MENU_MOVE_ALL_TO_EDGE, edge_title
from intrapaint.ui.window.dock_placement import DockEdge
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE
from intrapaint.util.menu_builder import MenuBuilder, MenuPath, menu_action
from intrapaint.util.rich_text import rich_text_format

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.window_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_WINDOW = MenuPath('window', _tr('&Window'))
MENU_WINDOW_LAYOUTS = MENU_WINDOW.submenu('layouts', _tr('Layouts'))
MENU_WINDOW_MOVE_ALL_PANELS = MENU_WINDOW.submenu('move_all_panels', MENU_MOVE_ALL_TO_EDGE)
# Marks the actions `_update_layout_menu` adds, so it can remove them before listing the saved layouts again:
LAYOUT_ACTION_PROPERTY = 'saved_layout_entry'
TITLE_LAYOUT_ERROR = _tr('Layout not applied')
MESSAGE_LAYOUT_ERROR = _tr('The layout "{layout_name}" could not be restored. It may be corrupt or saved by an older '
                           'version. Delete it in Manage layouts.')


class WindowMenu(MenuBuilder):
    """Builds the Window menu in a window's menu bar, and lists the window's saved panel layouts in it."""

    def __init__(self, app_state: AppStateTracker, window: MainWindow, cache: Cache, key_config: KeyConfig) -> None:
        """Prepares the menu for `window`, whose panels and layouts it controls. `cache` holds the saved layouts, and
        `key_config` defines the actions' labels and shortcuts."""
        super().__init__(app_state, key_config)
        self.menu_window = window
        self._window = window
        self._cache = cache

    def build_menus(self, insert_before: Optional[QAction] = None) -> None:
        """Builds the menu, then adds the panel toggles above its actions and the move-to-edge entries below."""
        super().build_menus(insert_before)
        self.insert_menu_actions(MENU_WINDOW, self._window.dock_toggle_actions())
        self.get_menu(MENU_WINDOW_LAYOUTS).aboutToShow.connect(self._update_layout_menu)
        for edge in DockEdge:
            self.add_menu_action(MENU_WINDOW_MOVE_ALL_PANELS, lambda e=edge: self._window.move_all_docks_to_edge(e),
                                 title=edge_title(edge))

    @menu_action(MENU_WINDOW_LAYOUTS, 'save_dock_layout_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE])
    def save_panel_layout(self) -> None:
        """Save the current panel arrangement under a name chosen by the user."""
        name = prompt_layout_name(self._window, TITLE_SAVE, saved_layouts.default_layout_name(self._cache),
                                  set(saved_layouts.layout_names(self._cache)))
        if name is not None:
            saved_layouts.save_layout(self._cache, name, self._window.save_dock_state())

    @menu_action(MENU_WINDOW_LAYOUTS, 'manage_dock_layouts_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE])
    def manage_panel_layouts(self) -> None:
        """Open the dialog for applying, renaming and deleting saved panel layouts."""
        ManageLayoutsModal(self._apply_saved_layout, self._cache, self._window).exec()

    @menu_action(MENU_WINDOW, 'reset_dock_layout_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE])
    def reset_panel_layout(self) -> None:
        """Put every panel back where it starts on first run, and open it."""
        self._window.reset_dock_layout()

    def _apply_saved_layout(self, name: str) -> None:
        """Applies a saved layout, showing an error if its text can't be restored."""
        try:
            applied = self._window.apply_dock_state(saved_layouts.get_layout_state(self._cache, name))
        except KeyError:
            applied = False
        if not applied:
            show_error_dialog(self._window, TITLE_LAYOUT_ERROR,
                              rich_text_format(MESSAGE_LAYOUT_ERROR, layout_name=name))

    def _update_layout_menu(self) -> None:
        """Lists the saved layouts below the static Layouts actions, rebuilt each time the submenu opens."""
        menu = self.get_menu(MENU_WINDOW_LAYOUTS)
        for action in menu.actions():
            if action.property(LAYOUT_ACTION_PROPERTY):
                menu.removeAction(action)
                action.deleteLater()
        names = saved_layouts.layout_names(self._cache)
        if len(names) == 0:
            return
        separator = menu.addSeparator()
        assert separator is not None
        separator.setProperty(LAYOUT_ACTION_PROPERTY, True)
        enabled = self._app_state.app_state() in (APP_STATE_EDITING, APP_STATE_NO_IMAGE)
        for name in names:
            action = menu.addAction(name.replace('&', '&&'))
            assert action is not None
            action.setProperty(LAYOUT_ACTION_PROPERTY, True)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _=False, layout_name=name: self._apply_saved_layout(layout_name))
