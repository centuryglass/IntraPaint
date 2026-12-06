"""Tests the @menu_action decorator and MenuBuilder."""
from PySide6.QtWidgets import QMainWindow

from intrapaint.config.key_config import KeyConfig
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_LOADING
from intrapaint.util.menu_builder import MenuBuilder, menu_action, MenuPath
from test.base_test_case import IntraPaintTestCase

MENU = MenuPath('test', 'Test menu')
# Titles with periods, as a translation might give them:
DOTTED_MENU = MenuPath('dotted', 'Abbr. menu')
DOTTED_SUBMENU = DOTTED_MENU.submenu('sub', 'Transf.')


class _Builder(MenuBuilder):
    @menu_action(MENU, 'undo_shortcut')
    def first(self) -> None:
        """First group's first item."""

    @menu_action(MENU, 'redo_shortcut')
    def second(self) -> None:
        """Same group as the first item."""

    @menu_action(MENU, 'cut_shortcut', separator_before=True)
    def third(self) -> None:
        """Starts a second group."""

    @menu_action(MENU, 'copy_shortcut')
    def fourth(self) -> None:
        """Same group as the third item."""


def _visible_layout(builder: MenuBuilder) -> list[str]:
    """Lists the visible entries in `MENU`, with separators as '----'."""
    return [action.text() if not action.isSeparator() else '----' for action in builder.menu_actions(MENU)
            if action.isVisible()]


class MenuBuilderTest(IntraPaintTestCase):
    """Tests separator placement."""

    def test_separator_before(self) -> None:
        """A separator appears only before items that request it, and not again when menus are rebuilt."""
        window = QMainWindow()
        builder = _Builder(AppStateTracker(), self.key_config)
        builder.menu_window = window
        for _ in range(2):
            builder.build_menus()
            layout = [action.isSeparator() for action in builder.menu_actions(MENU)]
            self.assertEqual(layout, [False, False, True, False, False])

    def test_stored_keybinding_sets_shortcut(self) -> None:
        """An action built after its keybinding changes starts with the stored shortcut."""
        self.key_config.set('undo_shortcut', ['Ctrl+Shift+F9'])
        builder = _Builder(AppStateTracker(), self.key_config)
        builder.menu_window = QMainWindow()
        builder.build_menus()
        shortcuts = [sequence.toString() for sequence in builder.get_action_for_method(builder.first).shortcuts()]
        self.assertEqual(shortcuts, ['Ctrl+Shift+F9'])

    def test_separator_not_first(self) -> None:
        """A separator is never placed at the top of a menu."""
        class _FirstBuilder(MenuBuilder):
            @menu_action(MENU, 'undo_shortcut', separator_before=True)
            def only(self) -> None:
                """The only item."""
        window = QMainWindow()
        builder = _FirstBuilder(AppStateTracker(), self.key_config)
        builder.menu_window = window
        builder.build_menus()
        self.assertEqual([action.isSeparator() for action in builder.menu_actions(MENU)], [False])

    def test_insert_before_anchor(self) -> None:
        """A second builder's actions go before the anchor, and leave and return there without stray entries.

        Hidden actions leave their separators in place, which Qt collapses when they touch.
        """
        class _Late(MenuBuilder):
            @menu_action(MENU, 'paste_shortcut')
            def late(self) -> None:
                """Goes before the anchor."""

            @menu_action(MENU, 'select_all_shortcut', separator_before=True)
            def later(self) -> None:
                """Starts a second group before the anchor."""
        window = QMainWindow()
        main = _Builder(AppStateTracker(), self.key_config)
        main.menu_window = window
        main.build_menus()
        anchor = main.get_menu(MENU).insertSeparator(main.get_action_for_method(main.third))
        late = _Late(AppStateTracker(), self.key_config)
        late.menu_window = window
        late.build_menus(insert_before=anchor)
        first, second, third, fourth, late_label, later_label = (
            self.key_config.get_label(key) for key in ('undo_shortcut', 'redo_shortcut', 'cut_shortcut',
                                                       'copy_shortcut',
                                                   'paste_shortcut', 'select_all_shortcut'))
        with_late = [first, second, '----', late_label, '----', later_label, '----', third, fourth]
        self.assertEqual(_visible_layout(main), with_late)
        late.clear_menus()
        self.assertEqual(_visible_layout(main), [first, second, '----', '----', '----', third, fourth])
        late.build_menus(insert_before=anchor)
        self.assertEqual(_visible_layout(main), with_late)
        self.assertEqual(len(main.menu_actions(MENU)), len(with_late))

    def test_declaration_order(self) -> None:
        """Actions come out in declaration order, not name order, with base-class actions first."""
        calls: list[str] = []

        class _Base(MenuBuilder):
            @menu_action(MENU, 'undo_shortcut')
            def zebra(self) -> None:
                """Declared first."""

            @menu_action(MENU, 'redo_shortcut')
            def apple(self) -> None:
                """Declared second."""
                calls.append('base')

        class _Sub(_Base):
            @menu_action(MENU, 'cut_shortcut')
            def aardvark(self) -> None:
                """Declared in the subclass."""

            @menu_action(MENU, 'redo_shortcut')
            def apple(self) -> None:
                """Overrides a base-class action, keeping its position."""
                calls.append('sub')
        window = QMainWindow()
        builder = _Sub(AppStateTracker(), self.key_config)
        builder.menu_window = window
        builder.build_menus()
        self.assertEqual(_visible_layout(builder), [self.key_config.get_label(key) for key in
                                                   ('undo_shortcut', 'redo_shortcut', 'cut_shortcut')])
        builder.get_action_for_method(builder.apple).trigger()
        self.assertEqual(calls, ['sub'])

    def test_condition_check_keeps_position(self) -> None:
        """An action whose condition check fails is hidden, and shows in its declared position once it passes."""
        available = {'value': False}

        class _Conditional(MenuBuilder):
            @menu_action(MENU, 'undo_shortcut')
            def before(self) -> None:
                """Always shown."""

            @menu_action(MENU, 'redo_shortcut', valid_app_states=[APP_STATE_EDITING],
                         condition_check=lambda _builder: available['value'])
            def conditional(self) -> None:
                """Shown only while available."""

            @menu_action(MENU, 'cut_shortcut')
            def after(self) -> None:
                """Always shown."""
        window = QMainWindow()
        builder = _Conditional(AppStateTracker(), self.key_config)
        builder.menu_window = window
        builder.build_menus()
        before, conditional, after = (self.key_config.get_label(key) for key in
                                      ('undo_shortcut', 'redo_shortcut', 'cut_shortcut'))
        self.assertEqual(_visible_layout(builder), [before, after])
        self.assertFalse(builder.get_action_for_method(builder.conditional).isEnabled())
        available['value'] = True
        builder.build_menus()
        self.assertEqual(_visible_layout(builder), [before, conditional, after])
        available['value'] = False
        builder.build_menus()
        self.assertEqual(_visible_layout(builder), [before, after])

    def test_action_found_after_its_text_changes(self) -> None:
        """An action's owner can change the text it shows, and lookups still find it by the title it was added with."""
        window = QMainWindow()
        builder = _Builder(AppStateTracker(), self.key_config)
        builder.menu_window = window
        builder.build_menus()
        action = builder.get_action_for_method(builder.first)
        action.setText('Undo 3 things')
        self.assertIs(builder.get_action_for_method(builder.first), action)
        builder.build_menus()
        self.assertEqual(len(builder.menu_actions(MENU)), 5)


class _SharedBase(MenuBuilder):
    """Declares same-titled actions for every subclass, as `SDGenerator` does for its generators."""

    def __init__(self, app_state: AppStateTracker, key_config: KeyConfig, calls: list[str]) -> None:
        super().__init__(app_state, key_config)
        self._calls = calls

    @menu_action(MENU, 'paste_shortcut', separator_before=True)
    def shared(self) -> None:
        """Records which builder class ran it."""
        self._calls.append(type(self).__name__)


class _SharedFirst(_SharedBase):
    @menu_action(MENU, 'select_all_shortcut')
    def first_only(self) -> None:
        """Only this subclass adds it."""


class _SharedSecond(_SharedBase):
    """Adds only the shared action."""


class SharedTitleTest(IntraPaintTestCase):
    """Tests builders that add same-titled actions to one menu, one builder at a time."""

    def setUp(self) -> None:
        super().setUp()
        self._window = QMainWindow()
        self._main = _Builder(AppStateTracker(), self.key_config)
        self._main.menu_window = self._window
        self._main.build_menus()
        self._anchor = self._main.get_menu(MENU).insertSeparator(self._main.get_action_for_method(self._main.third))
        self._calls: list[str] = []
        self._first = _SharedFirst(AppStateTracker(), self.key_config, self._calls)
        self._second = _SharedSecond(AppStateTracker(), self.key_config, self._calls)
        for builder in (self._first, self._second):
            builder.menu_window = self._window
        self._first.build_menus(insert_before=self._anchor)
        self._first_layout = _visible_layout(self._main)
        self._first.clear_menus()
        self._second.build_menus(insert_before=self._anchor)

    def test_each_builder_triggers_its_own_action(self) -> None:
        """A builder adding a title another builder's hidden action has gets its own action, which calls it."""
        first_action = self._first.get_action_for_method(self._first.shared)
        second_action = self._second.get_action_for_method(self._second.shared)
        self.assertIsNot(first_action, second_action)
        self.assertFalse(first_action.isVisible())
        self.assertTrue(second_action.isVisible())
        second_action.trigger()
        self.assertEqual(self._calls, ['_SharedSecond'])

    def test_shared_title_takes_the_hidden_slot(self) -> None:
        """The new action goes where the hidden one is, without adding a separator."""
        actions = self._main.menu_actions(MENU)
        first_action = self._first.get_action_for_method(self._first.shared)
        second_action = self._second.get_action_for_method(self._second.shared)
        self.assertEqual(actions.index(second_action) + 1, actions.index(first_action))
        self.assertTrue(actions[actions.index(second_action) - 1].isSeparator())
        self.assertEqual(sum(1 for action in actions if action.isSeparator()), 3)
        shared_label = self.key_config.get_label('paste_shortcut')
        first_only_label = self.key_config.get_label('select_all_shortcut')
        self.assertEqual(_visible_layout(self._main), [entry for entry in self._first_layout if entry != first_only_label])
        self.assertIn(shared_label, _visible_layout(self._main))

    def test_switching_back_restores_each_builders_action(self) -> None:
        """Clearing one builder and rebuilding the other shows the other's own action again, in the same place."""
        first_action = self._first.get_action_for_method(self._first.shared)
        self._second.clear_menus()
        self._first.build_menus(insert_before=self._anchor)
        self.assertIs(self._first.get_action_for_method(self._first.shared), first_action)
        self.assertTrue(first_action.isVisible())
        self.assertFalse(self._second.get_action_for_method(self._second.shared).isVisible())
        self.assertEqual(_visible_layout(self._main), self._first_layout)
        first_action.trigger()
        self.assertEqual(self._calls, ['_SharedFirst'])

    def test_removing_leaves_other_builders_actions(self) -> None:
        """A builder's `remove_menu_action` never hides another builder's same-titled action."""
        title = self.key_config.get_label('paste_shortcut')
        self._first.remove_menu_action(MENU, title)
        self.assertTrue(self._second.get_action_for_method(self._second.shared).isVisible())

    def test_keybinding_changes_reach_every_builders_action(self) -> None:
        """Each builder's action follows changes to its keybinding."""
        self.key_config.set('paste_shortcut', ['Ctrl+Shift+F9'])
        for builder in (self._first, self._second):
            shortcuts = [sequence.toString() for sequence in builder.get_action_for_method(builder.shared).shortcuts()]
            self.assertEqual(shortcuts, ['Ctrl+Shift+F9'])


class _DottedBuilder(MenuBuilder):
    @menu_action(DOTTED_SUBMENU, 'undo_shortcut')
    def nested(self) -> None:
        """Lives in a submenu whose title, and whose parent's title, contain periods."""


class MenuPathTest(IntraPaintTestCase):
    """Tests that menus are addressed by key, whatever their titles contain."""

    def test_titles_with_periods_add_one_level_each(self) -> None:
        """A path with two levels makes one menu and one submenu, even when titles contain periods."""
        window = QMainWindow()
        builder = _DottedBuilder(AppStateTracker(), self.key_config)
        builder.menu_window = window
        builder.build_menus()
        top_menus = [action.menu() for action in window.menuBar().actions()]
        self.assertEqual([menu.title() for menu in top_menus], ['Abbr. menu'])
        submenu_actions = [action for action in top_menus[0].actions() if action.menu() is not None]
        self.assertEqual([action.text() for action in submenu_actions], ['Transf.'])
        self.assertEqual([action.text() for action in submenu_actions[0].menu().actions()],
                         [self.key_config.get_label('undo_shortcut')])
        self.assertIs(builder.get_action_for_method(builder.nested).parent(), submenu_actions[0].menu())

    def test_builders_share_menus_by_key(self) -> None:
        """A second builder finds a menu by its key, even when its path gives the menu a different title."""
        window = QMainWindow()
        first = _Builder(AppStateTracker(), self.key_config)
        first.menu_window = window
        first.build_menus()
        second = _Builder(AppStateTracker(), self.key_config)
        second.menu_window = window
        self.assertIs(second.get_menu(MenuPath(MENU.keys[0], 'Other title')), first.get_menu(MENU))
        self.assertEqual(len(window.menuBar().actions()), 1)


class _RequiringBuilder(MenuBuilder):
    @menu_action(MENU, 'undo_shortcut', valid_app_states=[APP_STATE_EDITING], requires={'a', 'b'})
    def requiring(self) -> None:
        """Needs both requirements and the editing state."""

    @menu_action(MENU, 'redo_shortcut', requires={'a'})
    def any_state(self) -> None:
        """Needs one requirement, in any state."""

    @menu_action(MENU, 'cut_shortcut', valid_app_states=[APP_STATE_EDITING])
    def unmanaged(self) -> None:
        """Declares no requirements."""


class UpdateRequiredActionsTest(IntraPaintTestCase):
    """Tests MenuBuilder.update_required_actions."""

    def setUp(self) -> None:
        super().setUp()
        self._window = QMainWindow()
        self._builder = _RequiringBuilder(AppStateTracker(), self.key_config)
        self._builder.menu_window = self._window
        self._builder.build_menus()

    def test_enabled_when_requirements_met_in_valid_state(self) -> None:
        """An action is enabled when every requirement is met and the app state is valid."""
        self._builder.update_required_actions({'a', 'b', 'c'}, APP_STATE_EDITING)
        self.assertTrue(self._builder.get_action_for_method(self._builder.requiring).isEnabled())
        self.assertTrue(self._builder.get_action_for_method(self._builder.any_state).isEnabled())

    def test_disabled_when_a_requirement_is_unmet(self) -> None:
        """An action is disabled when any one of its requirements is missing."""
        self._builder.update_required_actions({'a', 'b'}, APP_STATE_EDITING)
        self._builder.update_required_actions({'a'}, APP_STATE_EDITING)
        self.assertFalse(self._builder.get_action_for_method(self._builder.requiring).isEnabled())
        self.assertTrue(self._builder.get_action_for_method(self._builder.any_state).isEnabled())
        self._builder.update_required_actions(set(), APP_STATE_EDITING)
        self.assertFalse(self._builder.get_action_for_method(self._builder.any_state).isEnabled())

    def test_disabled_in_invalid_state(self) -> None:
        """An action is disabled outside its valid app states even when its requirements are met."""
        self._builder.update_required_actions({'a', 'b'}, APP_STATE_LOADING)
        self.assertFalse(self._builder.get_action_for_method(self._builder.requiring).isEnabled())
        self.assertTrue(self._builder.get_action_for_method(self._builder.any_state).isEnabled())

    def test_actions_without_requirements_untouched(self) -> None:
        """An action without `requires` keeps whatever enabled state it had."""
        action = self._builder.get_action_for_method(self._builder.unmanaged)
        for enabled in (False, True):
            action.setEnabled(enabled)
            self._builder.update_required_actions(set(), APP_STATE_LOADING)
            self.assertEqual(action.isEnabled(), enabled)
