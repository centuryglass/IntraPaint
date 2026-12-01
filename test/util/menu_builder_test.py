"""Tests the @menu_action decorator and MenuBuilder."""
from PySide6.QtWidgets import QMainWindow

from src.config.key_config import KeyConfig
from src.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_LOADING
from src.util.menu_builder import MenuBuilder, menu_action, MenuPath
from test.base_test_case import IntraPaintTestCase

MENU = MenuPath('test', 'Test menu')
# Titles with periods, as a translation might give them:
DOTTED_MENU = MenuPath('dotted', 'Abbr. menu')
DOTTED_SUBMENU = DOTTED_MENU.submenu('sub', 'Transf.')


class _Builder(MenuBuilder):
    @menu_action(MENU, 'undo_shortcut', 0)
    def first(self) -> None:
        """First group's first item."""

    @menu_action(MENU, 'redo_shortcut', 1)
    def second(self) -> None:
        """Same group as the first item."""

    @menu_action(MENU, 'cut_shortcut', 2, separator_before=True)
    def third(self) -> None:
        """Starts a second group."""

    @menu_action(MENU, 'copy_shortcut', 3)
    def fourth(self) -> None:
        """Same group as the third item."""


class MenuBuilderTest(IntraPaintTestCase):
    """Tests separator placement."""

    def test_separator_before(self) -> None:
        """A separator appears only before items that request it, and not again when menus are rebuilt."""
        window = QMainWindow()
        builder = _Builder(AppStateTracker())
        builder.menu_window = window
        for _ in range(2):
            builder.build_menus()
            layout = [action.isSeparator() for action in builder.menu_actions(MENU)]
            self.assertEqual(layout, [False, False, True, False, False])

    def test_separator_not_first(self) -> None:
        """A separator is never placed at the top of a menu."""
        class _FirstBuilder(MenuBuilder):
            @menu_action(MENU, 'undo_shortcut', 0, separator_before=True)
            def only(self) -> None:
                """The only item."""
        window = QMainWindow()
        builder = _FirstBuilder(AppStateTracker())
        builder.menu_window = window
        builder.build_menus()
        self.assertEqual([action.isSeparator() for action in builder.menu_actions(MENU)], [False])

    def test_priority_order_across_builders(self) -> None:
        """Actions from a second builder slot in by priority, and leave and return without leaving stray entries."""
        class _Late(MenuBuilder):
            @menu_action(MENU, 'paste_shortcut', 1)
            def late(self) -> None:
                """Sorts between the first builder's first two items."""
        window = QMainWindow()
        main = _Builder(AppStateTracker())
        main.menu_window = window
        main.build_menus()
        main.add_menu_separator(MENU, 10)
        late = _Late(AppStateTracker())
        late.menu_window = window
        late.build_menus()
        def _names() -> list[str]:
            return [action.text() if not action.isSeparator() else '----' for action in main.menu_actions(MENU)
                    if action.isVisible()]
        first, second, third, fourth = (KeyConfig().get_label(key) for key in
                                        ('undo_shortcut', 'redo_shortcut', 'cut_shortcut', 'copy_shortcut'))
        late_label = KeyConfig().get_label('paste_shortcut')
        self.assertEqual(_names(), [first, second, late_label, '----', third, fourth, '----'])
        late.clear_menus()
        self.assertEqual(_names(), [first, second, '----', third, fourth, '----'])
        late.build_menus()
        self.assertEqual(_names(), [first, second, late_label, '----', third, fourth, '----'])

    def test_action_found_after_its_text_changes(self) -> None:
        """An action's owner can change the text it shows, and lookups still find it by the title it was added with."""
        window = QMainWindow()
        builder = _Builder(AppStateTracker())
        builder.menu_window = window
        builder.build_menus()
        action = builder.get_action_for_method(builder.first)
        action.setText('Undo 3 things')
        self.assertIs(builder.get_action_for_method(builder.first), action)
        builder.build_menus()
        self.assertEqual(len(builder.menu_actions(MENU)), 5)


class _DottedBuilder(MenuBuilder):
    @menu_action(DOTTED_SUBMENU, 'undo_shortcut', 0)
    def nested(self) -> None:
        """Lives in a submenu whose title, and whose parent's title, contain periods."""


class MenuPathTest(IntraPaintTestCase):
    """Tests that menus are addressed by key, whatever their titles contain."""

    def test_titles_with_periods_add_one_level_each(self) -> None:
        """A path with two levels makes one menu and one submenu, even when titles contain periods."""
        window = QMainWindow()
        builder = _DottedBuilder(AppStateTracker())
        builder.menu_window = window
        builder.build_menus()
        top_menus = [action.menu() for action in window.menuBar().actions()]
        self.assertEqual([menu.title() for menu in top_menus], ['Abbr. menu'])
        submenu_actions = [action for action in top_menus[0].actions() if action.menu() is not None]
        self.assertEqual([action.text() for action in submenu_actions], ['Transf.'])
        self.assertEqual([action.text() for action in submenu_actions[0].menu().actions()],
                         [KeyConfig().get_label('undo_shortcut')])
        self.assertIs(builder.get_action_for_method(builder.nested).parent(), submenu_actions[0].menu())

    def test_builders_share_menus_by_key(self) -> None:
        """A second builder finds a menu by its key, even when its path gives the menu a different title."""
        window = QMainWindow()
        first = _Builder(AppStateTracker())
        first.menu_window = window
        first.build_menus()
        second = _Builder(AppStateTracker())
        second.menu_window = window
        self.assertIs(second.get_menu(MenuPath(MENU.keys[0], 'Other title')), first.get_menu(MENU))
        self.assertEqual(len(window.menuBar().actions()), 1)


class _RequiringBuilder(MenuBuilder):
    @menu_action(MENU, 'undo_shortcut', 0, valid_app_states=[APP_STATE_EDITING], requires={'a', 'b'})
    def requiring(self) -> None:
        """Needs both requirements and the editing state."""

    @menu_action(MENU, 'redo_shortcut', 1, requires={'a'})
    def any_state(self) -> None:
        """Needs one requirement, in any state."""

    @menu_action(MENU, 'cut_shortcut', 2, valid_app_states=[APP_STATE_EDITING])
    def unmanaged(self) -> None:
        """Declares no requirements."""


class UpdateRequiredActionsTest(IntraPaintTestCase):
    """Tests MenuBuilder.update_required_actions."""

    def setUp(self) -> None:
        super().setUp()
        self._window = QMainWindow()
        self._builder = _RequiringBuilder(AppStateTracker())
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
