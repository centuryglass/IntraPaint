"""Tests how MenuBuilder shows command sets as menus and actions."""
from PySide6.QtWidgets import QMainWindow

from intrapaint.config.key_config import KeyConfig
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command import CommandSet, menu_action, MenuPath
from intrapaint.util.menu_builder import MenuBuilder, MenuCommandSet
from test.base_test_case import IntraPaintTestCase

MENU = MenuPath('test', 'Test menu')
# Titles with periods, as a translation might give them:
DOTTED_MENU = MenuPath('dotted', 'Abbr. menu')
DOTTED_SUBMENU = DOTTED_MENU.submenu('sub', 'Transf.')


class _Commands(CommandSet):
    @menu_action(MENU, 'undo_shortcut', effects=[])
    def first(self) -> None:
        """First group's first item."""

    @menu_action(MENU, 'redo_shortcut', effects=[])
    def second(self) -> None:
        """Same group as the first item."""

    @menu_action(MENU, 'cut_shortcut', separator_before=True, effects=[])
    def third(self) -> None:
        """Starts a second group."""

    @menu_action(MENU, 'copy_shortcut', effects=[])
    def fourth(self) -> None:
        """Same group as the third item."""


def _visible_layout(menus: MenuBuilder) -> list[str]:
    """Lists the visible entries in `MENU`, with separators as '----'."""
    return [action.text() if not action.isSeparator() else '----' for action in menus.menu_actions(MENU)
            if action.isVisible()]


class MenuBuilderTest(IntraPaintTestCase):
    """Tests action placement, and that actions follow their commands."""

    def setUp(self) -> None:
        super().setUp()
        self.window = QMainWindow()
        self.menus = MenuBuilder(self.window, self.key_config)

    def _labels(self, *keys: str) -> list[str]:
        return [self.key_config.get_label(key) for key in keys]

    def test_separator_before(self) -> None:
        """A separator appears only before items that request it, and not again when commands return."""
        commands = _Commands(self.app_state, self.key_config)
        for _ in range(2):
            self.menus.add_commands(commands)
            layout = [action.isSeparator() for action in self.menus.menu_actions(MENU)]
            self.assertEqual(layout, [False, False, True, False, False])
            self.menus.remove_commands(commands)

    def test_stored_keybinding_sets_shortcut(self) -> None:
        """An action built after its keybinding changes starts with the stored shortcut."""
        self.key_config.set('undo_shortcut', ['Ctrl+Shift+F9'])
        commands = _Commands(self.app_state, self.key_config)
        self.menus.add_commands(commands)
        shortcuts = [sequence.toString() for sequence in self.menus.get_action_for_method(commands.first).shortcuts()]
        self.assertEqual(shortcuts, ['Ctrl+Shift+F9'])

    def test_separator_not_first(self) -> None:
        """A separator is never placed at the top of a menu."""
        class _First(CommandSet):
            @menu_action(MENU, 'undo_shortcut', separator_before=True, effects=[])
            def only(self) -> None:
                """The only item."""
        self.menus.add_commands(_First(self.app_state, self.key_config))
        self.assertEqual([action.isSeparator() for action in self.menus.menu_actions(MENU)], [False])

    def test_insert_before_anchor(self) -> None:
        """A second set's actions go before the anchor, and leave and return there without stray entries.

        Hidden actions leave their separators in place, which Qt collapses when they touch.
        """
        class _Late(CommandSet):
            @menu_action(MENU, 'paste_shortcut', effects=[])
            def late(self) -> None:
                """Goes before the anchor."""

            @menu_action(MENU, 'select_all_shortcut', separator_before=True, effects=[])
            def later(self) -> None:
                """Starts a second group before the anchor."""
        main = _Commands(self.app_state, self.key_config)
        self.menus.add_commands(main)
        anchor = self.menus.get_menu(MENU).insertSeparator(self.menus.get_action_for_method(main.third))
        late = _Late(self.app_state, self.key_config)
        self.menus.add_commands(late, insert_before=anchor)
        first, second, third, fourth, late_label, later_label = self._labels(
            'undo_shortcut', 'redo_shortcut', 'cut_shortcut', 'copy_shortcut', 'paste_shortcut', 'select_all_shortcut')
        with_late = [first, second, '----', late_label, '----', later_label, '----', third, fourth]
        self.assertEqual(_visible_layout(self.menus), with_late)
        self.menus.remove_commands(late)
        self.assertEqual(_visible_layout(self.menus), [first, second, '----', '----', '----', third, fourth])
        self.menus.add_commands(late, insert_before=anchor)
        self.assertEqual(_visible_layout(self.menus), with_late)
        self.assertEqual(len(self.menus.menu_actions(MENU)), len(with_late))

    def test_hidden_command_keeps_position(self) -> None:
        """A command whose condition check fails is hidden, and shows in its declared position once it passes."""
        available = {'value': False}

        class _Conditional(CommandSet):
            @menu_action(MENU, 'undo_shortcut', effects=[])
            def before(self) -> None:
                """Always shown."""

            @menu_action(MENU, 'redo_shortcut', valid_app_states=[APP_STATE_EDITING],
                         condition_check=lambda _commands: available['value'], effects=[])
            def conditional(self) -> None:
                """Shown only while available."""

            @menu_action(MENU, 'cut_shortcut', effects=[])
            def after(self) -> None:
                """Always shown."""
        commands = _Conditional(self.app_state, self.key_config)
        self.menus.add_commands(commands)
        before, conditional, after = self._labels('undo_shortcut', 'redo_shortcut', 'cut_shortcut')
        self.assertEqual(_visible_layout(self.menus), [before, after])
        self.assertFalse(self.menus.get_action_for_method(commands.conditional).isEnabled())
        for value, layout in ((True, [before, conditional, after]), (False, [before, after])):
            available['value'] = value
            commands.evaluate()
            self.assertEqual(_visible_layout(self.menus), layout)

    def test_action_shows_every_state_field(self) -> None:
        """An action follows its command's enabled, visible, label and checked state, and runs the command."""
        state = {'enabled': True, 'visible': True, 'label': 'Undo 3 things', 'checked': True}
        calls: list[str] = []

        class _Refined(CommandSet):
            @menu_action(MENU, 'undo_shortcut', effects=[])
            def refined(self) -> None:
                """Takes its state from the test."""
                calls.append('refined')

            def refine_commands(self) -> None:
                for name, value in state.items():
                    setattr(self.command_for_method(self.refined), name, value)
        commands = _Refined(self.app_state, self.key_config)
        self.menus.add_commands(commands)
        action = self.menus.get_action_for_method(commands.refined)

        def _shown() -> dict[str, object]:
            return {'enabled': action.isEnabled(), 'visible': action.isVisible(), 'label': action.text(),
                    'checked': action.isChecked()}
        self.assertTrue(action.isCheckable())
        self.assertEqual(_shown(), state)
        action.trigger()
        self.assertEqual(calls, ['refined'])
        for changes in ({'enabled': False}, {'label': 'Undo', 'checked': False}, {'visible': False},
                        {'enabled': True, 'visible': True}):
            state.update(changes)
            commands.evaluate()
            self.assertEqual(_shown(), state)

    def test_menu_shows_only_with_a_visible_command(self) -> None:
        """A menu is hidden until a command in it is visible, and again once its commands are removed."""
        self.menus.add_menu(MENU)
        menu_bar_action = self.menus.get_menu(MENU).menuAction()
        self.assertFalse(menu_bar_action.isVisible())
        commands = _Commands(self.app_state, self.key_config)
        self.menus.add_commands(commands)
        self.assertTrue(menu_bar_action.isVisible())
        self.menus.remove_commands(commands)
        self.assertFalse(menu_bar_action.isVisible())

    def test_removed_commands_stay_hidden(self) -> None:
        """Evaluating a set after it is removed doesn't bring its actions back, and removing it again does nothing."""
        class _Editing(CommandSet):
            @menu_action(MENU, 'undo_shortcut', valid_app_states=[APP_STATE_EDITING], effects=[])
            def editing(self) -> None:
                """Changes state with the application."""
        commands = _Editing(self.app_state, self.key_config)
        self.menus.add_commands(commands)
        self.menus.remove_commands(commands)
        self.assertEqual(self.menus.command_sets, [])
        self.app_state.set_app_state(APP_STATE_EDITING)
        commands.evaluate()
        self.menus.remove_commands(commands)
        action = self.menus.get_action_for_method(commands.editing)
        self.assertFalse(action.isVisible())
        self.assertFalse(action.isEnabled())
        self.menus.add_commands(commands)
        self.assertTrue(action.isVisible())
        self.assertTrue(action.isEnabled())

    def test_other_entries_added_once(self) -> None:
        """A `MenuCommandSet` adds its other entries after its commands, and only the first time it is added."""
        class _WithEntries(MenuCommandSet):
            @menu_action(MENU, 'undo_shortcut', effects=[])
            def command(self) -> None:
                """Goes above the other entry."""

            def add_menu_entries(self, menus: MenuBuilder) -> None:
                menus.get_menu(MENU).addAction('entry')
        commands = _WithEntries(self.app_state, self.key_config)
        for _ in range(2):
            self.menus.add_commands(commands)
            self.assertEqual(_visible_layout(self.menus), [*self._labels('undo_shortcut'), 'entry'])
            self.menus.remove_commands(commands)

    def test_action_lookup_rejects_unknown_commands(self) -> None:
        """Looking up an action raises an error for a set that was never added, and for other callables."""
        commands = _Commands(self.app_state, self.key_config)
        with self.assertRaises(ValueError):
            self.menus.get_action_for_method(commands.first)
        with self.assertRaises(TypeError):
            self.menus.get_action_for_method(self.window.close)


class _SharedBase(CommandSet):
    """Declares the same commands for every subclass, as `SDGenerator` does for its generators."""

    def __init__(self, app_state: AppStateTracker, key_config: KeyConfig, calls: list[str]) -> None:
        super().__init__(app_state, key_config)
        self._calls = calls

    @menu_action(MENU, 'paste_shortcut', separator_before=True, effects=[])
    def shared(self) -> None:
        """Records which class ran it."""
        self._calls.append(type(self).__name__)


class _SharedFirst(_SharedBase):
    @menu_action(MENU, 'select_all_shortcut', effects=[])
    def first_only(self) -> None:
        """Only this subclass adds it."""


class _SharedSecond(_SharedBase):
    """Adds only the shared command."""


class SharedKeyTest(IntraPaintTestCase):
    """Tests sets that add commands with the same config key to one menu, one set at a time."""

    def setUp(self) -> None:
        super().setUp()
        self._window = QMainWindow()
        self._menus = MenuBuilder(self._window, self.key_config)
        main = _Commands(self.app_state, self.key_config)
        self._menus.add_commands(main)
        self._anchor = self._menus.get_menu(MENU).insertSeparator(self._menus.get_action_for_method(main.third))
        self._calls: list[str] = []
        self._first = _SharedFirst(self.app_state, self.key_config, self._calls)
        self._second = _SharedSecond(self.app_state, self.key_config, self._calls)
        self._menus.add_commands(self._first, insert_before=self._anchor)
        self._first_layout = _visible_layout(self._menus)
        self._menus.remove_commands(self._first)
        self._menus.add_commands(self._second, insert_before=self._anchor)
        self._first_action = self._menus.get_action_for_method(self._first.shared)
        self._second_action = self._menus.get_action_for_method(self._second.shared)

    def test_each_set_triggers_its_own_command(self) -> None:
        """A set adding a key another set's hidden action has gets its own action, which runs its command."""
        self.assertIsNot(self._first_action, self._second_action)
        self.assertFalse(self._first_action.isVisible())
        self.assertTrue(self._second_action.isVisible())
        self._second_action.trigger()
        self.assertEqual(self._calls, ['_SharedSecond'])

    def test_shared_key_takes_the_hidden_slot(self) -> None:
        """The new action goes where the hidden one is, without adding a separator."""
        actions = self._menus.menu_actions(MENU)
        self.assertEqual(actions.index(self._second_action) + 1, actions.index(self._first_action))
        self.assertTrue(actions[actions.index(self._second_action) - 1].isSeparator())
        self.assertEqual(sum(1 for action in actions if action.isSeparator()), 3)
        first_only_label = self.key_config.get_label('select_all_shortcut')
        self.assertEqual(_visible_layout(self._menus),
                         [entry for entry in self._first_layout if entry != first_only_label])
        self.assertIn(self.key_config.get_label('paste_shortcut'), _visible_layout(self._menus))

    def test_switching_back_restores_each_sets_action(self) -> None:
        """Removing one set and adding the other back shows the other's own action again, in the same place."""
        self._menus.remove_commands(self._second)
        self._menus.add_commands(self._first, insert_before=self._anchor)
        self.assertIs(self._menus.get_action_for_method(self._first.shared), self._first_action)
        self.assertTrue(self._first_action.isVisible())
        self.assertFalse(self._second_action.isVisible())
        self.assertEqual(_visible_layout(self._menus), self._first_layout)
        self._first_action.trigger()
        self.assertEqual(self._calls, ['_SharedFirst'])

    def test_removing_leaves_other_sets_actions(self) -> None:
        """Removing a set never hides another set's action for the same key."""
        self._menus.remove_commands(self._first)
        self.assertTrue(self._second_action.isVisible())

    def test_keybinding_changes_reach_every_sets_action(self) -> None:
        """Each set's action follows changes to its keybinding."""
        self.key_config.set('paste_shortcut', ['Ctrl+Shift+F9'])
        for action in (self._first_action, self._second_action):
            self.assertEqual([sequence.toString() for sequence in action.shortcuts()], ['Ctrl+Shift+F9'])


class _Dotted(CommandSet):
    @menu_action(DOTTED_SUBMENU, 'undo_shortcut', effects=[])
    def nested(self) -> None:
        """Lives in a submenu whose title, and whose parent's title, contain periods."""


class MenuPathTest(IntraPaintTestCase):
    """Tests that menus are addressed by key, whatever their titles contain."""

    def test_titles_with_periods_add_one_level_each(self) -> None:
        """A path with two levels makes one menu and one submenu, even when titles contain periods."""
        window = QMainWindow()
        menus = MenuBuilder(window, self.key_config)
        commands = _Dotted(self.app_state, self.key_config)
        menus.add_commands(commands)
        top_menus = [action.menu() for action in window.menuBar().actions()]
        self.assertEqual([menu.title() for menu in top_menus], ['Abbr. menu'])
        submenu_actions = [action for action in top_menus[0].actions() if action.menu() is not None]
        self.assertEqual([action.text() for action in submenu_actions], ['Transf.'])
        self.assertEqual([action.text() for action in submenu_actions[0].menu().actions()],
                         [self.key_config.get_label('undo_shortcut')])
        self.assertIs(menus.get_action_for_method(commands.nested).parent(), submenu_actions[0].menu())

    def test_menus_match_by_key(self) -> None:
        """A menu is found by its key, even when the path gives it a different title."""
        window = QMainWindow()
        menus = MenuBuilder(window, self.key_config)
        menu = menus.get_menu(MENU)
        self.assertIs(menus.get_menu(MenuPath(MENU.keys[0], 'Other title')), menu)
        self.assertEqual(len(window.menuBar().actions()), 1)
