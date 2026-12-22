"""Defines MenuBuilder, which shows command sets as a window's menus and QActions, and MenuCommandSet.

The Qt layer over `intrapaint.util.command`. It only displays: no rule here decides a command's state.
"""
from abc import ABC, abstractmethod
from typing import Any, Callable, Optional

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu, QMenuBar

from intrapaint.config.key_config import KeyConfig
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.util.command import Command, CommandSet, MenuPath


class MenuCommandSet(CommandSet, ABC):
    """A command set whose menus also hold entries that aren't commands, such as separators at fixed places, lists
    filled when a menu opens, and toggles that belong to a widget."""

    @abstractmethod
    def add_menu_entries(self, menus: 'MenuBuilder') -> None:
        """Adds the entries that aren't commands. `menus` calls this once, after it first adds the set's commands."""


def _key_sequences(bindings: list[str]) -> list[QKeySequence]:
    """Returns one key sequence for each alternative binding in a config key's value."""
    return [QKeySequence(alternative) for alternative in bindings if alternative]


class MenuBuilder:
    """Shows command sets in a window's menu bar, and keeps each command's `QAction` matched to its state.

    Several sets can add commands to one menu. Each command gets its own `QAction`, including commands in different
    sets that share a config key.
    """

    def __init__(self, window: QMainWindow, key_config: KeyConfig) -> None:
        """Prepares to add menus to `window`, with the tooltips and shortcuts `key_config` defines."""
        self._window = window
        self._key_config = key_config
        self._menus: dict[tuple[str, ...], QMenu] = {}
        self._actions: dict[Command, QAction] = {}
        self._command_sets: list[CommandSet] = []
        # The sets that have added their other entries, which stay if the set's commands are removed:
        self._sets_with_entries: set[MenuCommandSet] = set()

    @property
    def command_sets(self) -> list[CommandSet]:
        """Returns the sets whose commands are in the menus, in the order they were added."""
        return list(self._command_sets)

    def add_menu(self, menu_path: MenuPath) -> None:
        """Adds a hidden menu to the menu bar, which shows once it holds a visible command. Useful for ordering menus
        before their commands are added."""
        self.get_menu(menu_path)

    def get_menu(self, menu_path: MenuPath) -> QMenu:
        """Returns the `QMenu` for a menu path, creating it and any missing parents if needed. A new menu is hidden
        until it holds a visible command, or the caller shows it."""
        if menu_path.keys in self._menus:
            return self._menus[menu_path.keys]
        menu_bar = self._window.menuBar()
        assert menu_bar is not None
        parent: QMenuBar | QMenu = menu_bar
        for depth, title in enumerate(menu_path.titles):
            level_keys = menu_path.keys[:depth + 1]
            if level_keys not in self._menus:
                new_menu = parent.addMenu(title)
                assert new_menu is not None
                self._menus[level_keys] = new_menu
            parent = self._menus[level_keys]
        menu = self._menus[menu_path.keys]
        _menu_set_visible(menu, False)
        return menu

    def menu_actions(self, menu_path: MenuPath) -> list[QAction]:
        """Returns all actions within a menu, or an empty list if the menu doesn't exist."""
        menu = self._menus.get(menu_path.keys)
        return [] if menu is None else menu.actions()

    def insert_menu_actions(self, menu_path: MenuPath, actions: list[QAction]) -> None:
        """Adds existing actions at the start of a menu, above a separator, creating the menu if needed.

        The menu doesn't own the actions, so their owner keeps them alive and decides when they are visible.
        """
        menu = self.get_menu(menu_path)
        existing = menu.actions()
        if len(existing) == 0:
            menu.addActions(actions)
            return
        menu.insertActions(existing[0], actions)
        menu.insertSeparator(existing[0])

    def add_commands(self, command_set: CommandSet, insert_before: Optional[QAction] = None) -> None:
        """Evaluates a set and shows its commands in the menus, in order.

        A set that was added before gets its actions back in their earlier places.

        Parameters
        ----------
        command_set: CommandSet
            The commands to show. Their actions follow the set's `command_changed` signal until `remove_commands`.
        insert_before: QAction, optional
            New actions go before this action in menus that hold it, and at the end of other menus. A new action whose
            config key matches another set's hidden action takes that action's place (`_shared_slot`).
        """
        command_set.evaluate()
        for command in command_set.commands:
            if command not in self._actions:
                self._create_action(command, insert_before)
            self._show_command(command)
        if command_set not in self._command_sets:
            self._command_sets.append(command_set)
            command_set.command_changed.connect(self._show_command)
        if isinstance(command_set, MenuCommandSet) and command_set not in self._sets_with_entries:
            self._sets_with_entries.add(command_set)
            command_set.add_menu_entries(self)

    def remove_commands(self, command_set: CommandSet) -> None:
        """Hides a set's actions, keeping their places in the menus, and hides any menu left with nothing visible.
        Does nothing if the set isn't in the menus."""
        if command_set not in self._command_sets:
            return
        self._command_sets.remove(command_set)
        command_set.command_changed.disconnect(self._show_command)
        for command in command_set.commands:
            action = self._actions[command]
            action.setVisible(False)
            action.setEnabled(False)
            self._update_menu_visibility(command.data.menu_path)

    def get_action(self, command: Command) -> QAction:
        """Returns the action that shows a command, raising `ValueError` if its set was never added."""
        if command not in self._actions:
            raise ValueError(f'{command.data.config_key} has no menu action')
        return self._actions[command]

    def get_action_for_method(self, method: Callable[..., None]) -> QAction:
        """Returns the action for a command set's bound @menu_action method, raising `ValueError` if the set was never
        added."""
        command_set: Any = getattr(method, '__self__', None)
        if not isinstance(command_set, CommandSet):
            raise TypeError(f'Not a command set method: {method}')
        return self.get_action(command_set.command_for_method(method))

    def _create_action(self, command: Command, insert_before: Optional[QAction]) -> None:
        """Adds a command's action to its menu, with a separator above it if it declares one."""
        config_key = command.data.config_key
        menu = self.get_menu(command.data.menu_path)
        shared_slot = self._shared_slot(menu, config_key)
        # The menu owns the action, so the action lasts as long as the menu and is deleted with it. Python owns a
        # parentless action, and deletes it as soon as nothing else references it.
        action = QAction(command.label, menu)
        tooltip = self._key_config.get_tooltip(config_key)
        if tooltip != '':
            action.setToolTip(tooltip)
        action.setShortcuts(_key_sequences(self._key_config.get(config_key)))
        # The action owns the connection, so it ends when the action is deleted:
        self._key_config.connect(action, config_key, lambda bindings: action.setShortcuts(_key_sequences(bindings)))
        action.triggered.connect(lambda: command.invoke())  # pylint: disable=unnecessary-lambda
        set_help_id(action, help_id_for_config_key(config_key))
        if shared_slot is not None:
            menu.insertAction(shared_slot, action)
        elif insert_before is not None and insert_before in menu.actions():
            menu.insertAction(insert_before, action)
        else:
            menu.addAction(action)
        # A shared slot already has the other set's separator before it:
        if command.data.separator_before and shared_slot is None and menu.actions()[0] is not action:
            menu.insertSeparator(action)
        self._actions[command] = action

    def _show_command(self, command: Command) -> None:
        """Copies a command's state to its action, and shows or hides the menu that holds it to match."""
        action = self._actions[command]
        action.setText(command.label)
        action.setVisible(command.visible)
        action.setEnabled(command.enabled)
        action.setCheckable(command.checked is not None)
        action.setChecked(bool(command.checked))
        self._update_menu_visibility(command.data.menu_path)

    def _update_menu_visibility(self, menu_path: MenuPath) -> None:
        """Shows a menu if anything in it other than a separator is visible, and hides it otherwise."""
        menu = self._menus[menu_path.keys]
        _menu_set_visible(menu, any(action.isVisible() and not action.isSeparator() for action in menu.actions()))

    def _shared_slot(self, menu: QMenu, config_key: str) -> Optional[QAction]:
        """Returns another set's hidden action for a config key in a menu, where a new action for the key goes.

        Generators that share a base class declare the same commands, so taking the slot keeps each action at its
        declared position whichever generator is loaded.
        """
        hidden = {action for command, action in self._actions.items()
                  if command.data.config_key == config_key and not action.isVisible()}
        return next((action for action in menu.actions() if action in hidden), None)


def _menu_set_visible(menu: QMenu, visible: bool) -> None:
    main_menu_action = menu.menuAction()
    assert main_menu_action is not None
    main_menu_action.setVisible(visible)
