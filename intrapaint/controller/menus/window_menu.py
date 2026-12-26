"""The Window menu: panel toggles and removal, saved panel layouts, and moving every panel to a window edge."""
from typing import Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.modal.layout_name_modal import prompt_layout_name, TITLE_SAVE
from intrapaint.ui.modal.manage_layouts_modal import ManageLayoutsModal
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.ui.dock import saved_layouts
from intrapaint.ui.dock.dock_menu import MENU_MOVE_ALL_TO_EDGE, edge_title
from intrapaint.ui.dock.dock_placement import DockEdge
from intrapaint.ui.dock.dock_registry import DOCK_SPECS, DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE
from intrapaint.util.command import CommandEffect, MenuPath, menu_action
from intrapaint.util.menu_builder import MenuBuilder, MenuCommandSet
from intrapaint.util.rich_text import rich_text_format

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.window_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_WINDOW = MenuPath('window', _tr('&Window'))
MENU_WINDOW_PANELS = MENU_WINDOW.submenu('panels', _tr('Panels'))
MENU_WINDOW_LAYOUTS = MENU_WINDOW.submenu('layouts', _tr('Layouts'))
MENU_WINDOW_MOVE_ALL_PANELS = MENU_WINDOW.submenu('move_all_panels', MENU_MOVE_ALL_TO_EDGE)
# Marks the actions `_update_layout_menu` adds, so it can remove them before listing the saved layouts again:
LAYOUT_ACTION_PROPERTY = 'saved_layout_entry'
TOOLTIP_PANEL_NOT_REMOVABLE = _tr('This panel can\'t be removed.')
TITLE_LAYOUT_ERROR = _tr('Layout not applied')
MESSAGE_LAYOUT_ERROR = _tr('The layout "{layout_name}" could not be restored. It may be corrupt or saved by an older '
                           'version. Delete it in Manage layouts.')


class WindowMenu(MenuCommandSet):
    """Holds the Window menu's commands, and its panel, saved layout and move-to-edge entries."""

    def __init__(self, app_state: AppStateTracker, window: MainWindow, cache: Cache, key_config: KeyConfig) -> None:
        """Prepares the menu for `window`, whose panels and layouts it controls. `cache` holds the saved layouts, and
        `key_config` defines the actions' labels and shortcuts."""
        super().__init__(app_state, key_config)
        self._window = window
        self._cache = cache
        self._panel_actions: dict[DockID, QAction] = {}
        self._layouts_menu: Optional[QMenu] = None

    def add_menu_entries(self, menus: MenuBuilder) -> None:
        """Adds the Panels submenu first, the panel toggles above it, and the move-to-edge entries below."""
        self._build_panels_menu(menus)
        menus.insert_menu_actions(MENU_WINDOW, self._window.dock_toggle_actions())
        self._layouts_menu = menus.get_menu(MENU_WINDOW_LAYOUTS)
        self._layouts_menu.aboutToShow.connect(self._update_layout_menu)
        move_all_menu = menus.get_menu(MENU_WINDOW_MOVE_ALL_PANELS)
        for edge in DockEdge:
            action = move_all_menu.addAction(edge_title(edge))
            assert action is not None
            set_help_id(action, HelpIds.WINDOW_MAIN_MOVE_ALL_PANELS)
            action.triggered.connect(lambda _=False, e=edge: self._window.move_all_docks_to_edge(e))
        move_all_action = move_all_menu.menuAction()
        assert move_all_action is not None
        move_all_action.setVisible(True)

    def _build_panels_menu(self, menus: MenuBuilder) -> None:
        """Adds the Panels submenu at the top of the Window menu, with a checkable entry per dock, checked while the
        dock isn't removed. A dock that can't be removed has a disabled entry."""
        window_menu = menus.get_menu(MENU_WINDOW)
        menu = menus.get_menu(MENU_WINDOW_PANELS)
        menu.setToolTipsVisible(True)
        menu_action_ = menu.menuAction()
        assert menu_action_ is not None
        menu_action_.setVisible(True)
        existing = window_menu.actions()
        if existing[0] is not menu_action_:
            window_menu.removeAction(menu_action_)
            window_menu.insertAction(existing[0], menu_action_)
        for spec in DOCK_SPECS:
            action = menu.addAction(spec.title)
            assert action is not None
            set_help_id(action, spec.help_id)
            action.setCheckable(True)
            if not spec.removable:
                action.setEnabled(False)
                action.setToolTip(TOOLTIP_PANEL_NOT_REMOVABLE)
            action.triggered.connect(lambda checked, dock_id=spec.dock_id: self._panel_toggled(dock_id, checked))
            self._panel_actions[spec.dock_id] = action
        self._window.removed_docks_changed.connect(self._sync_panel_actions)
        self._sync_panel_actions()

    def _panel_toggled(self, dock_id: DockID, checked: bool) -> None:
        """Adds a dock back, or removes it once the user confirms."""
        if checked:
            self._window.set_dock_removed(dock_id, False)
        else:
            self._window.remove_dock_after_confirmation(dock_id)
        self._sync_panel_actions()

    def _sync_panel_actions(self) -> None:
        for dock_id, action in self._panel_actions.items():
            action.setChecked(not self._window.dock(dock_id).is_removed)

    @menu_action(MENU_WINDOW_LAYOUTS, 'save_dock_layout_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_CONFIG])
    def save_panel_layout(self) -> None:
        """Save the current panel arrangement under a name chosen by the user."""
        name = prompt_layout_name(self._window, TITLE_SAVE, saved_layouts.default_layout_name(self._cache),
                                  set(saved_layouts.layout_names(self._cache)))
        if name is not None:
            saved_layouts.save_layout(self._cache, name, self._window.save_dock_state(),
                                      self._window.removed_dock_state())

    @menu_action(MENU_WINDOW_LAYOUTS, 'manage_dock_layouts_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_VIEW, CommandEffect.CHANGES_CONFIG])
    def manage_panel_layouts(self) -> None:
        """Open the dialog for applying, renaming and deleting saved panel layouts."""
        ManageLayoutsModal(self._apply_saved_layout, self._cache, self._window).exec()

    @menu_action(MENU_WINDOW, 'reset_dock_layout_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE], effects=[CommandEffect.CHANGES_VIEW])
    def reset_panel_layout(self) -> None:
        """Put every panel back where it starts on first run, adding back removed panels."""
        self._window.reset_dock_layout()

    def _apply_saved_layout(self, name: str) -> None:
        """Applies a saved layout, showing an error if its text can't be restored."""
        try:
            applied = self._window.apply_dock_state(saved_layouts.get_layout_state(self._cache, name),
                                                    saved_layouts.get_layout_removed_state(self._cache, name))
        except KeyError:
            applied = False
        if not applied:
            show_error_dialog(self._window, TITLE_LAYOUT_ERROR,
                              rich_text_format(MESSAGE_LAYOUT_ERROR, layout_name=name))

    def _update_layout_menu(self) -> None:
        """Lists the saved layouts below the static Layouts actions, rebuilt each time the submenu opens."""
        menu = self._layouts_menu
        assert menu is not None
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
