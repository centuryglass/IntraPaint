"""Defines menu commands and their state, with no widgets: the @menu_action decorator, Command and CommandSet.

A command's state lives only in its `Command`, and `CommandSet.evaluate` is the only code that sets it.
`intrapaint.util.menu_builder.MenuBuilder` shows command sets as menus, and
`intrapaint.util.command_registry.CommandRegistry` lists and invokes their commands by key.
"""
import inspect
from collections.abc import Iterable, Set
from dataclasses import dataclass
from enum import Enum, auto
from functools import wraps
from inspect import signature
from typing import Any, Callable, Optional, TypeVar
from weakref import WeakMethod

from PySide6.QtCore import QObject, Signal, SignalInstance

from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.util.application_state import AppStateTracker

GenericFn = TypeVar('GenericFn', bound=Callable[..., Any])

MENU_DATA_ATTR = '_menu_data'


class MenuPath:
    """Names a menu by its untranslated key at each level, and carries the translated title shown at each level.

    Paths are equal when their keys are equal. Titles are only displayed, so a translated title may contain any text.
    """

    def __init__(self, key: str, title: str, parent: Optional['MenuPath'] = None) -> None:
        """Names a top-level menu, or a submenu of `parent`."""
        self._keys: tuple[str, ...] = (key,) if parent is None else (*parent.keys, key)
        self._titles: tuple[str, ...] = (title,) if parent is None else (*parent.titles, title)

    def submenu(self, key: str, title: str) -> 'MenuPath':
        """Returns the path of a submenu within this menu."""
        return MenuPath(key, title, self)

    @property
    def keys(self) -> tuple[str, ...]:
        """Returns the untranslated key of each level, starting from the menu bar."""
        return self._keys

    @property
    def titles(self) -> tuple[str, ...]:
        """Returns the shown title of each level, starting from the menu bar."""
        return self._titles

    @property
    def title(self) -> str:
        """Returns this menu's own shown title."""
        return self._titles[-1]

    def __eq__(self, other: object) -> bool:
        return isinstance(other, MenuPath) and other.keys == self._keys

    def __hash__(self) -> int:
        return hash(self._keys)

    def __repr__(self) -> str:
        return f'MenuPath({self._keys})'


class CommandEffect(Enum):
    """Something that invoking a command can do, which the command declares.

    `test/integration/command_effects_test.py` invokes every command and compares what happened with its declaration,
    so each value needs a check there. A command declares an effect that happens only in some states, as Save does for
    the dialog that asks for a path when the image has none.
    """
    OPENS_MODAL = auto()
    """Blocks on a dialog other than a message box. The command's other effects follow accepting the dialog, and aren't
    checked."""
    MAY_PROMPT = auto()
    """Can interrupt with a message box, to confirm a change or explain why it can't make one. Commands declare the
    prompts the test's starting states cause, so a command without this can still prompt in a rarer state."""
    OPENS_WINDOW = auto()
    """Shows a window that doesn't block the main window."""
    CHANGES_IMAGE = auto()
    """Changes the undo history, or the document: its size, layers, active or selected layers, selection, generation
    area or context pins."""
    CHANGES_VIEW = auto()
    """Changes the image view's zoom, position, flip or rotation, or the main window's panels or full screen state."""
    CHANGES_CONFIG = auto()
    """Changes an `AppConfig` or `Cache` value."""
    LEAVES_APP = auto()
    """Quits, or opens something in another program."""


@dataclass(frozen=True)
class MenuData:
    """What a command declares: its menu, its `KeyConfig` key, its effects, and the shared rules that decide its state.

    `menu_action` describes each field.
    """
    menu_path: MenuPath
    config_key: str
    effects: frozenset[CommandEffect]
    valid_app_states: Optional[list[str]] = None
    condition_check: Optional[Callable[[Any], bool]] = None
    separator_before: bool = False
    requires: frozenset[str] = frozenset()


def menu_action(menu_path: MenuPath, config_key: str,
                valid_app_states: Optional[list[str]] = None,
                condition_check: Optional[Callable[[Any], bool]] = None,
                separator_before: bool = False,
                requires: Optional[set[str]] = None,
                *, effects: Iterable[CommandEffect]) -> Callable[[GenericFn], GenericFn]:
    """Decorator that makes a `CommandSet` method a menu command.

    A set's commands are in the order their methods are declared, base-class commands first, so declaration order is
    menu order. A submenu takes its place in its parent when its first command is added.

    Parameters
    ----------
    menu_path: MenuPath
        The menu that shows the command.
    config_key: str
        KeyConfig key for the menu item's label, tooltip, and shortcut. Each command in a set needs its own key.
    valid_app_states: string list, optional
        If present, the command is only enabled when the application is in one of the specified states.
    condition_check: Optional function returning bool
        If not none, `CommandSet.evaluate` calls this function with the command set, and hides the command unless it
        returns true. A hidden command keeps its place in the menu.
    separator_before: bool, default=False
        If true, a separator is placed above this item when it is first added, unless it is the first item in its
        menu. Mark the first item of each group.
    requires: set of str, optional
        Requirement names that must be among those passed to `CommandSet.evaluate` for the command to be enabled. The
        names are opaque here; the caller defines what each one means.
    effects: iterable of CommandEffect
        Everything invoking the command can do that `CommandEffect` names, or an empty list.
    """

    def _decorator(func):
        @wraps(func)
        def _wrapper(*args, **kwargs):
            # Discard any unwanted signal parameters that the function won't accept:
            params = signature(func).parameters
            num_positional_params = 0
            for param in params.values():
                if param.kind == inspect.Parameter.KEYWORD_ONLY:
                    break
                num_positional_params += 1
            args = args[:num_positional_params]
            return func(*args, **kwargs)
        menu_data = MenuData(menu_path, config_key, frozenset(effects), valid_app_states, condition_check,
                             separator_before, frozenset(requires) if requires is not None else frozenset())
        setattr(_wrapper, MENU_DATA_ATTR, menu_data)
        return _wrapper
    return _decorator


class Command:
    """One menu command: what it declares, what it runs, and its current state.

    Only `CommandSet.evaluate` and the `CommandSet.refine_commands` hook it calls set the state. A value set anywhere
    else is lost at the next evaluation, and isn't shown.
    """

    def __init__(self, data: MenuData, callback: Callable[[], None], label: str) -> None:
        """Creates a disabled command, which stays disabled until its set is evaluated.

        A bound method is held weakly, since the object it belongs to normally owns the command. Any other `callback`
        is held strongly, so one that captures the command's owner makes a reference cycle.
        """
        self.data = data
        self._callback: Callable[[], Optional[Callable[[], None]]] = (
            WeakMethod(callback) if inspect.ismethod(callback) else lambda: callback)
        self.enabled = False
        """Whether the command can be run. Always False while the command isn't visible."""
        self.visible = True
        """Whether the command's menu shows it."""
        self.label = label
        """The text the menu shows."""
        self.checked: Optional[bool] = None
        """Whether a toggle is on, or None if the command isn't a toggle."""

    def invoke(self) -> None:
        """Runs the command, whatever its state."""
        callback = self._callback()
        assert callback is not None, f'{self.data.config_key} outlived the object it belongs to'
        callback()

    def state(self) -> tuple[bool, bool, str, Optional[bool]]:
        """Returns the enabled, visible, label and checked values, for comparing states."""
        return self.enabled, self.visible, self.label, self.checked


class _CommandSignals(QObject):
    command_changed = Signal(object)


class CommandSet:
    """Holds the commands a class declares with @menu_action, and decides their state.

    Subclasses override `refine_commands` for rules the declarations can't express.
    """

    def __init__(self, app_state: AppStateTracker, key_config: KeyConfig) -> None:
        """Collects the class's commands, whose labels `key_config` defines, and whose `valid_app_states` are checked
        against `app_state`."""
        self._app_state = app_state
        # Held weakly, since subclasses can connect to key_config:
        self._key_config = ConfigRef(key_config)
        self._command_signals = _CommandSignals()
        self._met_requirements: frozenset[str] = frozenset()
        self._commands: dict[str, Command] = {}
        for menu_data, method in self._declared_commands():
            self._add_command(menu_data, method)

    @property
    def commands(self) -> list[Command]:
        """Returns every command in menu order, which is declaration order followed by the commands added in code."""
        return list(self._commands.values())

    @property
    def command_changed(self) -> SignalInstance:
        """Emits each `Command` whose state an evaluation changed, once the whole set is evaluated."""
        return self._command_signals.command_changed

    def command_for_method(self, method: Callable[..., None]) -> Command:
        """Returns the command that one of this object's @menu_action methods declares."""
        menu_data = getattr(method, MENU_DATA_ATTR, None)
        if not isinstance(menu_data, MenuData):
            raise TypeError(f'Not a @menu_action method: {method}')
        return self._commands[menu_data.config_key]

    def evaluate(self, met_requirements: Optional[Set[str]] = None) -> None:
        """Sets every command's state, then emits `command_changed` for each one that changed.

        The declared rules apply first, then `refine_commands`.

        Parameters
        ----------
        met_requirements: set of str, optional
            The requirement names that are currently met. If None, the names from the last evaluation still apply. No
            requirements are met before the first evaluation that passes them.
        """
        if met_requirements is not None:
            self._met_requirements = frozenset(met_requirements)
        previous_states = [(command, command.state()) for command in self._commands.values()]
        for command in self._commands.values():
            data = command.data
            command.visible = data.condition_check is None or bool(data.condition_check(self))
            command.enabled = self.app_state_allows(command) and data.requires <= self._met_requirements
            command.label = self._key_config().get_label(data.config_key)
        self.refine_commands()
        for command in self._commands.values():
            command.enabled = command.enabled and command.visible
        for command, previous_state in previous_states:
            if command.state() != previous_state:
                self.command_changed.emit(command)

    def refine_commands(self) -> None:
        """Adjusts command states after `evaluate` applies the declared rules. Does nothing by default.

        An override sets the fields of this set's `Command`s. It sets every toggle's `checked`, which has no declared
        rule.
        """

    def app_state_allows(self, command: Command) -> bool:
        """Returns whether the application is in one of a command's `valid_app_states`."""
        valid_states = command.data.valid_app_states
        return valid_states is None or self._app_state.app_state() in valid_states

    def _add_command(self, menu_data: MenuData, callback: Callable[[], None]) -> Command:
        """Adds a command after the existing ones. Subclasses call this only while they are constructed, before a
        `MenuBuilder` shows the set. `Command` describes how `callback` is held."""
        key = menu_data.config_key
        assert key not in self._commands, f'{type(self).__name__} already has a {key} command'
        command = Command(menu_data, callback, self._key_config().get_label(key))
        self._commands[key] = command
        return command

    def _declared_commands(self) -> list[tuple[MenuData, Callable[..., None]]]:
        """Returns each @menu_action method's data and bound method, in declaration order with base classes first.

        An override keeps the position of the method it overrides.
        """
        names: dict[str, None] = {}
        for cls in reversed(type(self).__mro__):
            for attr_name, attr in vars(cls).items():
                if isinstance(getattr(attr, MENU_DATA_ATTR, None), MenuData):
                    names.setdefault(attr_name)
        declared: list[tuple[MenuData, Callable[..., None]]] = []
        for attr_name in names:
            method = getattr(self, attr_name, None)
            menu_data = getattr(method, MENU_DATA_ATTR, None)
            if callable(method) and isinstance(menu_data, MenuData):
                declared.append((menu_data, method))
        return declared
