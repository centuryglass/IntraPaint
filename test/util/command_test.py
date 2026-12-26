"""Tests the @menu_action decorator, Command and CommandSet, with no window or menus."""
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING
from intrapaint.util.command import Command, CommandSet, MenuData, menu_action, MenuPath
from test.base_test_case import IntraPaintTestCase

MENU = MenuPath('test', 'Test menu')


class _Rules(CommandSet):
    """Declares one command for each shared rule. The test sets what the condition check and refine hook use."""
    shown = True
    disable_refined = False
    toggle_on = False

    @menu_action(MENU, 'undo_shortcut', effects=[])
    def plain(self) -> None:
        """Declares no rules."""

    @menu_action(MENU, 'redo_shortcut', valid_app_states=[APP_STATE_EDITING], effects=[])
    def editing_only(self) -> None:
        """Needs the editing state."""

    @menu_action(MENU, 'cut_shortcut', valid_app_states=[APP_STATE_EDITING], requires={'a', 'b'}, effects=[])
    def requiring(self) -> None:
        """Needs both requirements and the editing state."""

    @menu_action(MENU, 'copy_shortcut', condition_check=lambda commands: commands.shown, effects=[])
    def conditional(self) -> None:
        """Shown only while the set's `shown` is true."""

    @menu_action(MENU, 'paste_shortcut', valid_app_states=[APP_STATE_EDITING], effects=[])
    def refined(self) -> None:
        """The refine hook can disable and rename it."""

    @menu_action(MENU, 'clear_shortcut', effects=[])
    def toggle(self) -> None:
        """Turns `toggle_on` on and off."""
        self.toggle_on = not self.toggle_on
        self.evaluate()

    def refine_commands(self) -> None:
        self.command_for_method(self.toggle).checked = self.toggle_on
        if self.disable_refined:
            refined = self.command_for_method(self.refined)
            refined.enabled = False
            refined.label = 'Refined'


class CommandSetTest(IntraPaintTestCase):
    """Tests `CommandSet`."""

    def setUp(self) -> None:
        super().setUp()
        self.commands = _Rules(self.app_state, self.key_config)
        self.changed: list[str] = []
        self.commands.command_changed.connect(self._record_change)

    def _record_change(self, command: Command) -> None:
        self.changed.append(command.data.config_key)

    def test_declaration_order(self) -> None:
        """Commands are in declaration order, not name order, with base-class commands first and an override in the
        place of the method it overrides. Commands added in code come last."""
        calls: list[str] = []

        class _Base(CommandSet):
            @menu_action(MENU, 'undo_shortcut', effects=[])
            def zebra(self) -> None:
                """Declared first."""

            @menu_action(MENU, 'redo_shortcut', effects=[])
            def apple(self) -> None:
                """Declared second."""
                calls.append('base')

        class _Sub(_Base):
            @menu_action(MENU, 'cut_shortcut', effects=[])
            def aardvark(self) -> None:
                """Declared in the subclass."""

            @menu_action(MENU, 'redo_shortcut', effects=[])
            def apple(self) -> None:
                """Overrides a base-class command, keeping its position."""
                calls.append('sub')

            def add_copy(self) -> None:
                """Adds a command in code."""
                self._add_command(MenuData(MENU, 'copy_shortcut', frozenset()), lambda: calls.append('added'))
        commands = _Sub(self.app_state, self.key_config)
        commands.add_copy()
        self.assertEqual([command.data.config_key for command in commands.commands],
                         ['undo_shortcut', 'redo_shortcut', 'cut_shortcut', 'copy_shortcut'])
        commands.command_for_method(commands.apple).invoke()
        commands.commands[-1].invoke()
        self.assertEqual(calls, ['sub', 'added'])

    def test_disabled_until_evaluated(self) -> None:
        """Every command starts disabled, and a command with no rules is enabled by the first evaluation."""
        self.assertFalse(any(command.enabled for command in self.commands.commands))
        self.commands.evaluate()
        self.assertTrue(self.commands.command_for_method(self.commands.plain).enabled)

    def test_valid_app_states(self) -> None:
        """A command with valid app states is enabled only in one of them."""
        command = self.commands.command_for_method(self.commands.editing_only)
        for state, enabled in ((APP_STATE_EDITING, True), (APP_STATE_LOADING, False)):
            self.app_state.set_app_state(state)
            self.commands.evaluate()
            self.assertEqual(command.enabled, enabled, state)

    def test_requirements(self) -> None:
        """A command is enabled only when all of its requirements are met in a valid state, and an evaluation without
        requirement names uses the last ones."""
        command = self.commands.command_for_method(self.commands.requiring)
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.commands.evaluate()
        self.assertFalse(command.enabled, 'none given yet')
        self.commands.evaluate({'a', 'b', 'c'})
        self.assertTrue(command.enabled)
        self.commands.evaluate()
        self.assertTrue(command.enabled, 'kept from the last evaluation')
        self.commands.evaluate({'a'})
        self.assertFalse(command.enabled, 'one missing')
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.commands.evaluate({'a', 'b'})
        self.assertFalse(command.enabled, 'invalid state')

    def test_condition_check_hides_and_disables(self) -> None:
        """A command is hidden and disabled while its condition check fails."""
        command = self.commands.command_for_method(self.commands.conditional)
        for shown in (True, False, True):
            self.commands.shown = shown
            self.commands.evaluate()
            self.assertEqual((command.visible, command.enabled), (shown, shown))

    def test_refine_hook_applies_after_shared_rules(self) -> None:
        """The refine hook changes the shared rules' result, and its changes don't outlast the evaluation."""
        self.app_state.set_app_state(APP_STATE_EDITING)
        command = self.commands.command_for_method(self.commands.refined)
        self.commands.disable_refined = True
        self.commands.evaluate()
        self.assertEqual((command.enabled, command.label), (False, 'Refined'))
        self.commands.disable_refined = False
        self.commands.evaluate()
        self.assertEqual((command.enabled, command.label), (True, self.key_config.get_label('paste_shortcut')))

    def test_toggle_checked_state(self) -> None:
        """A toggle's checked state follows what it shows, and commands that aren't toggles have none."""
        self.commands.evaluate()
        toggle = self.commands.command_for_method(self.commands.toggle)
        self.assertIs(toggle.checked, False)
        toggle.invoke()
        self.assertIs(toggle.checked, True)
        self.assertIsNone(self.commands.command_for_method(self.commands.plain).checked)

    def test_signals_only_changed_commands(self) -> None:
        """An evaluation emits each command it changed once, and nothing when no state changed."""
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.commands.evaluate()
        self.changed.clear()
        self.commands.evaluate()
        self.assertEqual(self.changed, [])
        self.commands.disable_refined = True
        self.commands.evaluate()
        self.assertEqual(self.changed, ['paste_shortcut'])

    def test_command_lookup_rejects_other_methods(self) -> None:
        """Looking up a command by a method that declares none raises an error."""
        with self.assertRaises(TypeError):
            self.commands.command_for_method(self.commands.evaluate)
