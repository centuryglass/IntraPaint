"""Defines the @menu_action decorator and the MenuBuilder class for more convenient Qt6 menu initialization."""
import inspect
import logging
from functools import wraps
from inspect import signature
from typing import Callable, Any, Optional, TypeVar

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu, QMenuBar

from src.config.key_config import KeyConfig
from src.util.application_state import AppStateTracker
from src.util.shared_constants import INT_MAX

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


def menu_action(menu_path: MenuPath, config_key: str, priority: int = INT_MAX,
                valid_app_states: Optional[list[str]] = None,
                condition_check: Optional[Callable[[Any], bool]] = None,
                separator_before: bool = False,
                requires: Optional[set[str]] = None) -> Callable[[GenericFn], GenericFn]:
    """Decorator used to associate a class method with a menu item and optionally disable it when busy.

    Parameters
    ----------
    menu_path: MenuPath
        The menu where the method action will be added
    config_key: str
        KeyConfig key for the menu item's label, tooltip, and shortcut.
    priority: int, default=MAX_INT
        Order to place this item in its menu. Items with the lowest values are added first.
    valid_app_states: string list, optional
        If present, the menu option will only be enabled when the application is in one of the specified states.
    condition_check: Optional function returning bool
        If not none, this function will be evaluated when the menu is initialized, and the menu option will not
        be added unless it returns true. The parameter passed in will be object initializing the menus.
    separator_before: bool, default=False
        If true, a separator is placed above this item when it is first added, unless it is the first item in its
        menu. Mark the first item of each group, and the separator follows that item through reordering.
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
        menu_data = MenuData(menu_path, config_key, priority, valid_app_states, condition_check, separator_before,
                             frozenset(requires) if requires is not None else frozenset())
        setattr(_wrapper, IS_MENU_ACTION_ATTR, True)
        setattr(_wrapper, MENU_DATA_ATTR, menu_data)
        return _wrapper
    return _decorator


class MenuBuilder:
    """Provides the build_menus method to initialize menus from annotated methods."""

    def __init__(self, app_state: AppStateTracker) -> None:
        """Prepares to build menus whose actions `app_state` enables and disables."""
        self._app_state = app_state
        self._menus: dict[tuple[str, ...], QMenu] = {}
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
                        priority: Optional[int] = None) -> Optional[QAction]:
        """Adds a new menu action to a window, or return an existing action with the same name.

        Parameters
        ----------
        menu_path: MenuPath
            The menu where the action will be added. If the menu or any of its parents does not yet exist, it will be
            created.
        new_action: Callable
            Function to run when the option is selected.
        config_key: str, optional
            If provided, will be used to load menu item info from KeyConfig. Config data will override title, tooltip
            and keybinding parameters only when those parameters are null or empty.
        title: str, optional
            Displayed title for the new menu option. If None, config_key cannot be None.
        tooltip: str, optional
            Tooltip to display over the new menu option.
        keybinding: list[str], optional
            Hotkeys that should trigger this menu option, one per alternative binding.
        priority: int, optional
            If provided, the new action is placed before the first action in the menu with a higher priority, so
            actions added by different builders end up in one order. Otherwise it goes at the end of the menu.
        """
        assert self._menu_window is not None, 'Assign a window before adding menu actions'
        menu = self._find_or_add_menu(menu_path)
        assert menu is not None
        try:
            if config_key is not None:
                config = KeyConfig()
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
        existing_action = self._find_action(menu, title)
        if existing_action is not None:
            if not existing_action.isVisible():
                existing_action.setVisible(True)
                existing_action.setEnabled(True)
            return existing_action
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
            KeyConfig().connect(self, config_key, lambda bindings: action.setShortcuts(_key_sequences(bindings)))
        self._add_by_priority(menu, action, priority)
        return action

    def add_menu_separator(self, menu_path: MenuPath, priority: int) -> None:
        """Adds a separator that sits among other prioritized actions according to `priority`.

        Menus collapse separators that touch each other or the menu's ends, so a separator between two groups of
        optional actions only shows while both groups have visible actions.
        """
        menu = self._find_or_add_menu(menu_path)
        assert menu is not None
        separator = QAction(menu)
        separator.setSeparator(True)
        self._add_by_priority(menu, separator, priority)

    @staticmethod
    def _add_by_priority(menu: QMenu, action: QAction, priority: Optional[int]) -> None:
        """Adds an action to a menu, stores its priority on it and puts it before the first action with a higher one."""
        if priority is None:
            menu.addAction(action)
            return
        action.setData(priority)
        for existing in menu.actions():
            existing_priority = existing.data()
            if isinstance(existing_priority, int) and existing_priority > priority:
                menu.insertAction(existing, action)
                return
        menu.addAction(action)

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
        """Removes an action from the menu."""
        assert self._menu_window is not None, 'Assign a window before removing menu actions'
        menu = self._find_or_add_menu(menu_path, False)
        if menu is None:
            return
        action = self._find_action(menu, action_name)
        if action is None:
            return
        if action.isEnabled():
            action.setEnabled(False)
            action.setVisible(False)
            self._app_state.disconnect_from_state(action)
        if len([act for act in menu.actions() if act.isEnabled() and not act.isSeparator()]) == 0:
            _menu_set_visible(menu, False)

    # noinspection PyUnresolvedReferences
    def build_menus(self) -> None:
        """Add all @menu_action methods from this class to the window as menu items."""
        assert self._menu_window is not None, 'Assign a window before building menus'
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = self._get_action_definitions()
        menu_bar = self._menu_window.menuBar()
        assert menu_bar is not None
        for menu_data, menu_action_method in action_definitions:
            menu_path = menu_data.menu_path
            key = menu_data.config_key
            title = KeyConfig().get_label(key)

            # Make sure any condition check passes before adding/restoring the menu item:
            if menu_data.condition_check is not None and menu_data.condition_check(self) is False:
                # Blocked by the condition check, disable the action if it's already present:
                existing_action = self._find_action(menu_path, title)
                if existing_action is not None:
                    self.remove_menu_action(menu_path, title)
                continue

            # Condition check passed, add or restore menu item:
            is_new = self._find_action(menu_path, title) is None
            action = self.add_menu_action(menu_path, menu_action_method, key, priority=menu_data.priority)
            if is_new and action is not None and menu_data.separator_before:
                menu = self._find_or_add_menu(menu_path, False)
                if menu is not None and len(menu.actions()) > 1:
                    separator = menu.insertSeparator(action)
                    separator.setData(menu_data.priority)
            if action is not None and menu_data.valid_app_states is not None:
                self._app_state.set_enabled_states(action, menu_data.valid_app_states)

    def clear_menus(self) -> None:
        """Remove all @menu_action methods that this class added to the menu"""
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = self._get_action_definitions()
        for menu_data, _ in action_definitions:
            action_name = KeyConfig().get_label(menu_data.config_key)
            self.remove_menu_action(menu_data.menu_path, action_name)

    def update_required_actions(self, met: set[str], app_state: str) -> None:
        """Enables each action with a non-empty `requires` only if all of its requirements are in `met` and
        `app_state` is one of its valid states, and disables it otherwise.

        Actions without `requires` are left to `AppStateTracker`. Missing actions are skipped.
        """
        for menu_data, _ in self._get_action_definitions():
            if not menu_data.requires:
                continue
            action = self._find_action(menu_data.menu_path, KeyConfig().get_label(menu_data.config_key))
            if action is None:
                continue
            state_valid = menu_data.valid_app_states is None or app_state in menu_data.valid_app_states
            action.setEnabled(state_valid and menu_data.requires <= met)

    def get_action_for_method(self, method: Callable[..., None]) -> QAction:
        """Returns the menu action defined by a method, or None if that action isn't present."""
        assert self._menu_window is not None, 'Assign a window before finding menus'
        if not callable(method) or not getattr(method, IS_MENU_ACTION_ATTR, False):
            raise TypeError(f'Invalid method: {method}')
        menu_data = getattr(method, MENU_DATA_ATTR, None)
        assert isinstance(menu_data, MenuData)
        action_name = KeyConfig().get_label(menu_data.config_key)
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

    def _find_action(self, menu: Optional[MenuPath | QMenu], action_name: str) -> Optional[QAction]:
        if isinstance(menu, MenuPath):
            menu = self._find_or_add_menu(menu, False)
        if menu is None:
            return None
        assert isinstance(menu, QMenu)
        for action in menu.actions():
            if _action_has_title(action, action_name):
                return action
        return None

    def _get_action_definitions(self) -> list[tuple['MenuData', Callable[..., None]]]:
        action_definitions: list[tuple['MenuData', Callable[..., None]]] = []
        for attr_name in dir(self):
            if not hasattr(self, attr_name):
                continue
            attr = getattr(self, attr_name)
            if callable(attr) and getattr(attr, IS_MENU_ACTION_ATTR, False):
                data = getattr(attr, MENU_DATA_ATTR, None)
                assert isinstance(data, MenuData)
                # noinspection PyTypeChecker
                action_definitions.append((data, attr))
        action_definitions.sort(key=lambda action: action[0].priority)
        return action_definitions


def _menu_set_visible(menu: QMenu, visible: bool) -> None:
    main_menu_action = menu.menuAction()
    assert main_menu_action is not None
    main_menu_action.setVisible(visible)


def _action_has_title(action: QAction, title: str) -> bool:
    """Returns whether an action has a title, ignoring mnemonics. An action added by `add_menu_action` matches the title
    it was added with (`MENU_TITLE_PROPERTY`), whatever text it shows now."""
    added_title = action.property(MENU_TITLE_PROPERTY)
    action_title = added_title if isinstance(added_title, str) else action.text()
    return action_title.replace('&', '') == title.replace('&', '')


class MenuData:
    """Defines how a method is used to construct a menu item."""

    def __init__(self,
                 menu_path: MenuPath,
                 config_key: str,
                 priority: int,
                 valid_app_states: Optional[list[str]],
                 condition_check: Optional[Callable[[Any], bool]],
                 separator_before: bool = False,
                 requires: frozenset[str] = frozenset()):
        self.menu_path = menu_path
        self.config_key = config_key
        self.priority = priority
        self.valid_app_states = valid_app_states
        self.condition_check = condition_check
        self.separator_before = separator_before
        self.requires = requires
