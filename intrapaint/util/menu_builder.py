"""Defines the @menu_action decorator and the MenuBuilder class for more convenient Qt6 menu initialization."""
import inspect
import logging
from functools import wraps
from inspect import signature
from typing import Callable, Any, Optional, TypeVar

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu, QMenuBar

from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.util.application_state import AppStateTracker

GenericFn = TypeVar('GenericFn', bound=Callable[..., Any])

IS_MENU_ACTION_ATTR = '_is_menu_action'
MENU_DATA_ATTR = '_menu_data'
# The QMenu property holding the key a menu was created with. Menus are matched by key, never by their shown title:
MENU_KEY_PROPERTY = 'menu_builder_key'
# The QAction property holding the title an action was added with. Lookups match it, so an owner may change the shown
# text (as `AppController` does for counted labels) without losing the action:
MENU_TITLE_PROPERTY = 'menu_builder_title'

logger = logging.getLogger(__name__)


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


def _key_sequences(bindings: list[str]) -> list[QKeySequence]:
    """Returns one key sequence for each alternative binding in a config key's value."""
    return [QKeySequence(alternative) for alternative in bindings if alternative]


def menu_action(menu_path: MenuPath, config_key: str,
                valid_app_states: Optional[list[str]] = None,
                condition_check: Optional[Callable[[Any], bool]] = None,
                separator_before: bool = False,
                requires: Optional[set[str]] = None) -> Callable[[GenericFn], GenericFn]:
    """Decorator used to associate a class method with a menu item and optionally disable it when busy.

    `MenuBuilder.build_menus` adds a class's actions in the order their methods are declared, base-class actions
    first, so declaration order is menu order. A submenu takes its place in its parent when its first action is added.

    Parameters
    ----------
    menu_path: MenuPath
        The menu where the method action will be added
    config_key: str
        KeyConfig key for the menu item's label, tooltip, and shortcut.
    valid_app_states: string list, optional
        If present, the menu option will only be enabled when the application is in one of the specified states.
    condition_check: Optional function returning bool
        If not none, this function is evaluated each time the menus are built, and the menu option is hidden
        unless it returns true. The option is created either way, so it keeps its place in the menu. The parameter
        passed in is the object building the menus.
    separator_before: bool, default=False
        If true, a separator is placed above this item when it is first added, unless it is the first item in its
        menu. Mark the first item of each group.
    requires: set of str, optional
        Requirement names the owner must report as met before the action is enabled, through
        `MenuBuilder.update_required_actions`. The names are opaque here; the owner defines what each one means.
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
        menu_data = MenuData(menu_path, config_key, valid_app_states, condition_check, separator_before,
                             frozenset(requires) if requires is not None else frozenset())
        setattr(_wrapper, IS_MENU_ACTION_ATTR, True)
        setattr(_wrapper, MENU_DATA_ATTR, menu_data)
        return _wrapper
    return _decorator


class MenuBuilder:
    """Provides the build_menus method to initialize menus from annotated methods.

    Several builders can add actions to one menu, and each builder only finds, restores and hides the actions it
    created. Builders with a same-titled action in one menu each get their own `QAction`.
    """

    def __init__(self, app_state: AppStateTracker, key_config: KeyConfig) -> None:
        """Prepares to build menus whose actions `app_state` enables and disables, with the labels, tooltips and
        shortcuts `key_config` defines."""
        self._app_state = app_state
        # Held weakly, since subclasses can connect to key_config:
        self._key_config = ConfigRef(key_config)
        self._menus: dict[tuple[str, ...], QMenu] = {}
        # The actions this builder created, keyed by menu path keys and `_title_key` of the title they were added with:
        self._actions: dict[tuple[tuple[str, ...], str], QAction] = {}
        self._menu_window: Optional[QMainWindow] = None

    @property
    def menu_window(self) -> Optional[QMainWindow]:
        """Returns the associated window where this object may add or remove menus."""
        return self._menu_window

    @menu_window.setter
    def menu_window(self, window: QMainWindow) -> None:
        self._menu_window = window

    def add_menu(self, menu_path: MenuPath) -> None:
        """Add a menu to the menu bar. Useful for ensuring menus are ordered correctly even when not initialized in
           order."""
        self._find_or_add_menu(menu_path)

    def add_menu_action(self,
                        menu_path: MenuPath,
                        new_action: Callable[..., None],
                        config_key: Optional[str] = None,
                        title: Optional[str] = None,
                        tooltip: Optional[str] = None,
                        keybinding: Optional[list[str]] = None,
                        insert_before: Optional[QAction] = None) -> Optional[QAction]:
        """Adds a new menu action to a window, or returns the action this builder already added with the same title.

        Parameters
        ----------
        menu_path: MenuPath
            The menu where the action will be added. If the menu or any of its parents does not yet exist, it will be
            created.
        new_action: Callable
            Function to run when the option is selected.
        config_key: str, optional
            If provided, will be used to load menu item info from the builder's `KeyConfig`. Config data will
            override title, tooltip and keybinding parameters only when those parameters are null or empty. A new
            action takes the key's help ID and What's This text.
        title: str, optional
            Displayed title for the new menu option. If None, config_key cannot be None.
        tooltip: str, optional
            Tooltip to display over the new menu option.
        keybinding: list[str], optional
            Hotkeys that should trigger this menu option, one per alternative binding.
        insert_before: QAction, optional
            If provided and in the action's menu, a new action goes before it. Otherwise a new action goes at the end
            of the menu. An existing action keeps its place, and a new action whose title matches another builder's
            hidden action takes that action's place (`_shared_slot`).
        """
        assert self._menu_window is not None, 'Assign a window before adding menu actions'
        menu = self._find_or_add_menu(menu_path)
        assert menu is not None
        try:
            if config_key is not None:
                config = self._key_config()
                if title is None or title == '':
                    title = config.get_label(config_key)
                if tooltip is None or tooltip == '':
                    tooltip = config.get_tooltip(config_key)
                if not keybinding:
                    keybinding = config.get(config_key)
            if title is None or title == '':
                raise RuntimeError('Missing menu action title')
        except RuntimeError as err:
            logger.error(f'Failed to load menu option {config_key}: {err}')
            return None
        _menu_set_visible(menu, True)
        existing_action = self._find_action(menu_path, title)
        if existing_action is not None:
            if not existing_action.isVisible():
                existing_action.setVisible(True)
                existing_action.setEnabled(True)
            return existing_action
        shared_slot = self._shared_slot(menu, title)
        # The menu owns the action, so the action lasts as long as the menu and is deleted with it. Python owns a
        # parentless action, and deletes it as soon as nothing else references it.
        action = QAction(title, menu)
        action.setProperty(MENU_TITLE_PROPERTY, title)
        if tooltip is not None and tooltip != '':
            action.setToolTip(tooltip)
        if keybinding:
            action.setShortcuts(_key_sequences(keybinding))
        action.triggered.connect(lambda: new_action())
        if config_key is not None and config_key != '':
            set_help_id(action, help_id_for_config_key(config_key))
            # The action owns the connection, so it ends when the action is deleted:
            self._key_config().connect(action, config_key,
                                       lambda bindings: action.setShortcuts(_key_sequences(bindings)))
        if shared_slot is not None:
            menu.insertAction(shared_slot, action)
        elif insert_before is not None and insert_before in menu.actions():
            menu.insertAction(insert_before, action)
        else:
            menu.addAction(action)
        self._actions[(menu_path.keys, _title_key(title))] = action
        return action

    def get_menu(self, menu_path: MenuPath) -> QMenu:
        """Returns the `QMenu` for a menu path, creating it if needed."""
        menu = self._find_or_add_menu(menu_path)
        assert menu is not None
        return menu

    def insert_menu_actions(self, menu_path: MenuPath, actions: list[QAction]) -> None:
        """Adds existing actions at the start of a menu, above a separator, creating the menu if needed.

        The menu doesn't own the actions, so their owner keeps them alive and decides when they are visible.
        """
        menu = self._find_or_add_menu(menu_path)
        assert menu is not None
        existing = menu.actions()
        if len(existing) == 0:
            menu.addActions(actions)
            return
        menu.insertActions(existing[0], actions)
        menu.insertSeparator(existing[0])

    def menu_actions(self, menu_path: MenuPath) -> list[QAction]:
        """Access all actions within a particular menu."""
        menu = self._find_or_add_menu(menu_path, False)
        if menu is None:
            return []
        return menu.actions()

    def remove_menu_action(self, menu_path: MenuPath, action_name: str) -> None:
        """Hides and disables an action, keeping its place in the menu, and hides the menu if nothing in it is left
        visible."""
        assert self._menu_window is not None, 'Assign a window before removing menu actions'
        menu = self._find_or_add_menu(menu_path, False)
        if menu is None:
            return
        action = self._find_action(menu_path, action_name)
        if action is None:
            return
        action.setVisible(False)
        action.setEnabled(False)
        self._app_state.disconnect_from_state(action)
        if len([act for act in menu.actions() if act.isVisible() and not act.isSeparator()]) == 0:
            _menu_set_visible(menu, False)

    # noinspection PyUnresolvedReferences
    def build_menus(self, insert_before: Optional[QAction] = None) -> None:
        """Adds all @menu_action methods from this class to the window as menu items, in declaration order.

        Parameters
        ----------
        insert_before: QAction, optional
            New actions go before this action in menus that hold it, and at the end of other menus. Actions that
            already exist keep their places.
        """
        assert self._menu_window is not None, 'Assign a window before building menus'
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = self._get_action_definitions()
        for menu_data, menu_action_method in action_definitions:
            menu_path = menu_data.menu_path
            key = menu_data.config_key
            title = self._key_config().get_label(key)
            is_new = self._find_action(menu_path, title) is None
            # A shared slot already has the other builder's separator before it:
            if is_new and menu_data.separator_before:
                menu = self._find_or_add_menu(menu_path)
                assert menu is not None
                add_separator = self._shared_slot(menu, title) is None
            else:
                add_separator = False
            action = self.add_menu_action(menu_path, menu_action_method, key, insert_before=insert_before)
            if action is None:
                continue
            if add_separator:
                menu = self._find_or_add_menu(menu_path, False)
                if menu is not None and menu.actions()[0] is not action:
                    menu.insertSeparator(action)
            if menu_data.condition_check is not None and menu_data.condition_check(self) is False:
                self.remove_menu_action(menu_path, title)
            elif menu_data.valid_app_states is not None:
                self._app_state.set_enabled_states(action, menu_data.valid_app_states)

    def clear_menus(self) -> None:
        """Remove all @menu_action methods that this class added to the menu"""
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = self._get_action_definitions()
        for menu_data, _ in action_definitions:
            action_name = self._key_config().get_label(menu_data.config_key)
            self.remove_menu_action(menu_data.menu_path, action_name)

    def update_required_actions(self, met: set[str], app_state: str) -> None:
        """Enables each action with a non-empty `requires` only if all of its requirements are in `met` and
        `app_state` is one of its valid states, and disables it otherwise.

        Actions without `requires` are left to `AppStateTracker`. Missing actions are skipped.
        """
        for menu_data, _ in self._get_action_definitions():
            if not menu_data.requires:
                continue
            action = self._find_action(menu_data.menu_path, self._key_config().get_label(menu_data.config_key))
            if action is None:
                continue
            state_valid = menu_data.valid_app_states is None or app_state in menu_data.valid_app_states
            action.setEnabled(state_valid and menu_data.requires <= met)

    def get_action_for_method(self, method: Callable[..., None]) -> QAction:
        """Returns the menu action this builder added for a method, raising `ValueError` if it hasn't added it."""
        assert self._menu_window is not None, 'Assign a window before finding menus'
        if not callable(method) or not getattr(method, IS_MENU_ACTION_ATTR, False):
            raise TypeError(f'Invalid method: {method}')
        menu_data = getattr(method, MENU_DATA_ATTR, None)
        assert isinstance(menu_data, MenuData)
        action_name = self._key_config().get_label(menu_data.config_key)
        action = self._find_action(menu_data.menu_path, action_name)
        if action is None:
            raise ValueError('Failed to find menu action for method')
        return action

    def _find_or_add_menu(self, menu_path: MenuPath, create_if_missing: bool = True) -> Optional[QMenu]:
        assert self._menu_window is not None, 'Assign a window before finding menus'
        if menu_path.keys in self._menus:
            return self._menus[menu_path.keys]
        menu_bar = self._menu_window.menuBar()
        assert menu_bar is not None
        menu_iter: QMenuBar | QMenu = menu_bar
        for depth, (key, title) in enumerate(zip(menu_path.keys, menu_path.titles)):
            level_keys = menu_path.keys[:depth + 1]
            next_menu: Optional[QMenu] = self._menus.get(level_keys)
            if next_menu is None:
                # Another builder sharing the window may have created this menu already:
                for action in menu_iter.actions():
                    possible_menu = action.menu()
                    assert possible_menu is None or isinstance(possible_menu, QMenu)
                    if possible_menu is not None and possible_menu.property(MENU_KEY_PROPERTY) == key:
                        next_menu = possible_menu
                        break
                if next_menu is None:
                    if not create_if_missing:
                        return None
                    next_menu = menu_iter.addMenu(title)
                    assert next_menu is not None
                    next_menu.setProperty(MENU_KEY_PROPERTY, key)
                self._menus[level_keys] = next_menu
            menu_iter = next_menu
        assert isinstance(menu_iter, QMenu)
        _menu_set_visible(menu_iter, False)
        return menu_iter

    def _find_action(self, menu_path: MenuPath, action_name: str) -> Optional[QAction]:
        """Returns the action this builder added to a menu with a title, ignoring mnemonics, or None."""
        return self._actions.get((menu_path.keys, _title_key(action_name)))

    def _shared_slot(self, menu: QMenu, title: str) -> Optional[QAction]:
        """Returns another builder's hidden action with a title in a menu, where a same-titled new action goes.

        Generators that share a base class add same-titled actions, so taking the slot keeps each action at its
        declared position whichever generator is loaded.
        """
        own_actions = set(self._actions.values())
        for action in menu.actions():
            if not action.isVisible() and action not in own_actions and _action_has_title(action, title):
                return action
        return None

    def _get_action_definitions(self) -> list[tuple['MenuData', Callable[..., None]]]:
        """Returns each @menu_action method's data and bound method, in declaration order with base classes first.

        An override keeps the position of the method it overrides.
        """
        names: dict[str, None] = {}
        for cls in reversed(type(self).__mro__):
            for attr_name, attr in vars(cls).items():
                if callable(attr) and getattr(attr, IS_MENU_ACTION_ATTR, False):
                    names.setdefault(attr_name)
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = []
        for attr_name in names:
            attr = getattr(self, attr_name, None)
            if callable(attr) and getattr(attr, IS_MENU_ACTION_ATTR, False):
                data = getattr(attr, MENU_DATA_ATTR, None)
                assert isinstance(data, MenuData)
                action_definitions.append((data, attr))
        return action_definitions


def _menu_set_visible(menu: QMenu, visible: bool) -> None:
    main_menu_action = menu.menuAction()
    assert main_menu_action is not None
    main_menu_action.setVisible(visible)


def _title_key(title: str) -> str:
    """Returns a title without its mnemonic markers, for comparing titles."""
    return title.replace('&', '')


def _action_has_title(action: QAction, title: str) -> bool:
    """Returns whether an action has a title, ignoring mnemonics. An action added by `add_menu_action` matches the title
    it was added with (`MENU_TITLE_PROPERTY`), whatever text it shows now."""
    added_title = action.property(MENU_TITLE_PROPERTY)
    action_title = added_title if isinstance(added_title, str) else action.text()
    return _title_key(action_title) == _title_key(title)


class MenuData:
    """Defines how a method is used to construct a menu item."""

    def __init__(self,
                 menu_path: MenuPath,
                 config_key: str,
                 valid_app_states: Optional[list[str]],
                 condition_check: Optional[Callable[[Any], bool]],
                 separator_before: bool = False,
                 requires: frozenset[str] = frozenset()):
        self.menu_path = menu_path
        self.config_key = config_key
        self.valid_app_states = valid_app_states
        self.condition_check = condition_check
        self.separator_before = separator_before
        self.requires = requires
