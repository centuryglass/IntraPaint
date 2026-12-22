"""The Tools menu: a checkable entry per available tool that makes it active, showing the tool's key."""
from typing import Optional

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu

from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.tool_controller import ToolController
from intrapaint.help.help_id import set_help_id
from intrapaint.tools.base_tool import BaseTool
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command import MenuPath
from intrapaint.util.menu_builder import MenuBuilder, MenuCommandSet

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.tools_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_TOOLS = MenuPath('tools', _tr('T&ools'))

# The menu's groups, in order, by each tool's activation key. Separators go between non-empty groups, and tools in no
# group go in a last group of their own.
TOOL_GROUPS: tuple[tuple[str, ...], ...] = (
    (KeyConfig.GENERATION_AREA_TOOL_KEY,),
    (KeyConfig.BRUSH_TOOL_KEY, KeyConfig.DRAW_TOOL_KEY, KeyConfig.ERASER_TOOL_KEY, KeyConfig.SMUDGE_TOOL_KEY,
     KeyConfig.CLONE_STAMP_TOOL_KEY, KeyConfig.FILTER_TOOL_KEY, KeyConfig.FILL_TOOL_KEY),
    (KeyConfig.SELECTION_BRUSH_TOOL_KEY, KeyConfig.SHAPE_SELECTION_TOOL_KEY, KeyConfig.FREE_SELECTION_TOOL_KEY,
     KeyConfig.SELECTION_FILL_TOOL_KEY),
    (KeyConfig.TRANSFORM_TOOL_KEY, KeyConfig.TEXT_TOOL_KEY, KeyConfig.SHAPE_TOOL_KEY),
    (KeyConfig.EYEDROPPER_TOOL_KEY,),
)


def key_text(bindings: list[str]) -> str:
    """Returns a tool key's bindings as the menu shows them, comma-separated."""
    return ', '.join(QKeySequence(binding).toString(QKeySequence.SequenceFormat.NativeText)
                     for binding in bindings if binding)


class ToolsMenu(MenuCommandSet):
    """Fills the Tools menu, and keeps its entries matched to a `ToolController`'s tools and active tool.

    The entries aren't commands, so this set has none.

    Each entry shows its tool's key after a tab, which Qt draws in the shortcut column without binding it. Tool keys
    are bare keys that `ToolController.register_hotkeys` routes through `HotkeyFilter`, and a `QAction` shortcut on the
    same key would be ambiguous and would fire while a text field has focus.
    """

    def __init__(self, app_state: AppStateTracker, tool_controller: ToolController, key_config: KeyConfig) -> None:
        """Prepares the menu to list and activate `tool_controller`'s tools, with keys from `key_config`."""
        super().__init__(app_state, key_config)
        self._tool_controller = tool_controller
        self._tool_actions: dict[BaseTool, QAction] = {}
        self._menu: Optional[QMenu] = None
        self._action_group: Optional[QActionGroup] = None

    def add_menu_entries(self, menus: MenuBuilder) -> None:
        """Lists the controller's tools, and follows its tool and active tool changes from then on."""
        menu = menus.get_menu(MENU_TOOLS)
        self._menu = menu
        menu.setToolTipsVisible(True)
        # The menu owns the group, and the group owns the tool actions, so clearing the menu keeps them:
        self._action_group = QActionGroup(menu)
        # Optional, so no entry is checked while the active tool has none:
        self._action_group.setExclusionPolicy(QActionGroup.ExclusionPolicy.ExclusiveOptional)
        self._tool_controller.tool_added.connect(self._rebuild)
        self._tool_controller.tool_removed.connect(self._rebuild)
        self._tool_controller.active_tool_changed.connect(self._sync_checked)
        self._rebuild()

    def tool_action(self, tool: BaseTool) -> Optional[QAction]:
        """Returns the entry for a tool, or None if the menu doesn't list it."""
        return self._tool_actions.get(tool)

    def _rebuild(self, _unused: object = None) -> None:
        """Lists the controller's current tools in group order, dropping entries for removed tools."""
        menu = self._menu
        assert menu is not None
        tools = self._tool_controller.tools
        for tool in [tool for tool in self._tool_actions if tool not in tools]:
            action = self._tool_actions.pop(tool)
            self._app_state.disconnect_from_state(action)
            assert self._action_group is not None
            self._action_group.removeAction(action)
            action.deleteLater()
        menu.clear()
        by_key = {tool.get_activation_config_key(): tool for tool in tools}
        grouped = [[by_key[key] for key in group if key in by_key] for group in TOOL_GROUPS]
        group_keys = {key for group in TOOL_GROUPS for key in group}
        grouped.append([tool for tool in tools if tool.get_activation_config_key() not in group_keys])
        for group_tools in (group for group in grouped if len(group) > 0):
            if len(menu.actions()) > 0:
                menu.addSeparator()
            for tool in group_tools:
                menu.addAction(self._action_for(tool))
        menu_bar_action = menu.menuAction()
        assert menu_bar_action is not None
        menu_bar_action.setVisible(len(tools) > 0)
        self._sync_checked(self._tool_controller.active_tool)

    def _action_for(self, tool: BaseTool) -> QAction:
        """Returns a tool's entry, creating it on first use."""
        if tool in self._tool_actions:
            return self._tool_actions[tool]
        assert self._action_group is not None
        action = QAction(tool.get_icon(), '', self._action_group)
        action.setCheckable(True)
        action.setToolTip(tool.get_tooltip_text())
        if tool.HELP_ID is not None:
            set_help_id(action, tool.HELP_ID)
        config_key = tool.get_activation_config_key()
        label = tool.get_label_text().replace('&', '&&')

        def _set_text(bindings: list[str], entry=action) -> None:
            entry.setText(f'{label}\t{key_text(bindings)}')

        _set_text(self._key_config().get(config_key))
        # The action owns the connection, so it ends when the action is deleted:
        self._key_config().connect(action, config_key, _set_text)
        action.triggered.connect(lambda _checked=False, selected=tool: self._activate(selected))
        self._app_state.set_enabled_states(action, [APP_STATE_EDITING])
        self._tool_actions[tool] = action
        return action

    def _activate(self, tool: BaseTool) -> None:
        """Makes a tool active, unless the controller has since removed it."""
        if tool in self._tool_controller.tools:
            self._tool_controller.active_tool = tool
        self._sync_checked(self._tool_controller.active_tool)

    def _sync_checked(self, active_tool: Optional[object]) -> None:
        """Checks the active tool's entry, and no entry if it has none."""
        assert self._action_group is not None
        active_action = self._tool_actions.get(active_tool) if isinstance(active_tool, BaseTool) else None
        if active_action is not None:
            active_action.setChecked(True)
            return
        checked = self._action_group.checkedAction()
        if checked is not None:
            checked.setChecked(False)
