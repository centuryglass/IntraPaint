"""Tests `CommandRegistry` with small command sets, and with no window or menus."""
from intrapaint.util.command import CommandEffect, CommandSet, menu_action, MenuPath
from intrapaint.util.command_registry import CommandRefusedError, CommandRegistry, CommandState
from test.base_test_case import IntraPaintTestCase

MENU = MenuPath('test', 'Test menu')


class _Commands(CommandSet):
    """Records the commands it runs."""

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.ran: list[str] = []


class _EditCommands(_Commands):
    """Declares a command for each way `invoke` can treat one."""
    toggle_on = False

    @menu_action(MENU, 'undo_shortcut', requires={'layer'}, effects=[CommandEffect.CHANGES_IMAGE])
    def undo(self) -> None:
        """Needs a layer."""
        self.ran.append('undo')

    @menu_action(MENU, 'settings_shortcut', effects=[CommandEffect.OPENS_MODAL])
    def settings(self) -> None:
        """Opens a dialog."""
        self.ran.append('settings')

    @menu_action(MENU, 'quit_shortcut', effects=[CommandEffect.LEAVES_APP])
    def quit(self) -> None:
        """Quits."""
        self.ran.append('quit')

    @menu_action(MENU, 'clear_shortcut', effects=[CommandEffect.MAY_PROMPT])
    def clear(self) -> None:
        """May show a message box."""
        self.ran.append('clear')

    @menu_action(MENU, 'toggle_rulers_shortcut', effects=[])
    def toggle(self) -> None:
        """Is a toggle."""

    def refine_commands(self) -> None:
        self.command_for_method(self.toggle).checked = self.toggle_on


class _GeneratorCommands(_Commands):
    """Stands in for one generator's commands."""

    @menu_action(MENU, 'lora_shortcut', effects=[CommandEffect.OPENS_WINDOW])
    def lora(self) -> None:
        """Is shared by both generators."""
        self.ran.append('lora')


class _OtherGeneratorCommands(_GeneratorCommands):
    """Stands in for a second generator, with a command the first lacks."""

    @menu_action(MENU, 'clear_memory_shortcut', effects=[])
    def clear_memory(self) -> None:
        """Belongs to this generator alone."""


class CommandRegistryTest(IntraPaintTestCase):
    """Tests `CommandRegistry`."""

    def setUp(self) -> None:
        super().setUp()
        self.met: set[str] = set()
        self.registry = CommandRegistry(lambda: self.met)
        self.commands = _EditCommands(self.app_state, self.key_config)
        self.registry.add_commands(self.commands)

    def _keys(self) -> list[str]:
        return [command.key for command in self.registry.list_commands()]

    def test_list_reports_current_state(self) -> None:
        """Commands are listed in declaration order with their state when asked, though nothing evaluated their set."""
        self.assertEqual(self._keys(), ['undo_shortcut', 'settings_shortcut', 'quit_shortcut', 'clear_shortcut',
                                        'toggle_rulers_shortcut'])
        undo = CommandState('undo_shortcut', False, True, self.key_config.get_label('undo_shortcut'), None,
                            frozenset({CommandEffect.CHANGES_IMAGE}))
        self.assertEqual(self.registry.list_commands()[0], undo)
        self.met.add('layer')
        self.assertTrue(self.registry.list_commands()[0].enabled)
        self.assertIs(self.registry.list_commands()[-1].checked, False)

    def test_state_of_one_command(self) -> None:
        """`state` follows changes the menus weren't told about, and rejects a key no command has."""
        self.assertIs(self.registry.state('toggle_rulers_shortcut').checked, False)
        self.commands.toggle_on = True
        self.assertIs(self.registry.state('toggle_rulers_shortcut').checked, True)
        with self.assertRaises(KeyError):
            self.registry.state('lora_shortcut')

    def test_invoke_checks_current_state(self) -> None:
        """A disabled command is refused, and runs once its requirements are met."""
        with self.assertRaises(CommandRefusedError):
            self.registry.invoke('undo_shortcut')
        self.assertEqual(self.commands.ran, [])
        self.met.add('layer')
        self.registry.invoke('undo_shortcut')
        self.assertEqual(self.commands.ran, ['undo'])

    def test_invoke_refuses_modal_and_leaving_commands(self) -> None:
        """Commands that open a dialog or leave the application are refused though enabled, naming the effect. One that
        may only show a message box runs."""
        for key, effect in (('settings_shortcut', 'OPENS_MODAL'), ('quit_shortcut', 'LEAVES_APP')):
            with self.subTest(key=key):
                self.assertTrue(self.registry.state(key).enabled)
                with self.assertRaisesRegex(CommandRefusedError, effect):
                    self.registry.invoke(key)
        self.registry.invoke('clear_shortcut')
        self.assertEqual(self.commands.ran, ['clear'])

    def test_invoke_unknown_key(self) -> None:
        """Invoking a key no command has raises `KeyError`."""
        with self.assertRaises(KeyError):
            self.registry.invoke('lora_shortcut')

    def test_switching_generators(self) -> None:
        """Replacing a generator's commands replaces its keys, and a shared key runs the active generator's command."""
        first = _GeneratorCommands(self.app_state, self.key_config)
        second = _OtherGeneratorCommands(self.app_state, self.key_config)
        base_keys = self._keys()
        self.registry.add_commands(first)
        self.assertEqual(self._keys(), [*base_keys, 'lora_shortcut'])
        self.registry.remove_commands(first)
        self.registry.add_commands(second)
        self.assertEqual(self._keys(), [*base_keys, 'lora_shortcut', 'clear_memory_shortcut'])
        self.registry.invoke('lora_shortcut')
        self.assertEqual((first.ran, second.ran), ([], ['lora']))
        self.registry.remove_commands(second)
        self.registry.remove_commands(second)
        self.assertEqual(self._keys(), base_keys)

    def test_repeated_keys_are_rejected(self) -> None:
        """Adding a set twice does nothing, and a different set can't reuse a registered key."""
        self.registry.add_commands(self.commands)
        self.assertEqual(len(self._keys()), 5)
        self.registry.add_commands(_GeneratorCommands(self.app_state, self.key_config))
        with self.assertRaisesRegex(ValueError, 'lora_shortcut'):
            self.registry.add_commands(_OtherGeneratorCommands(self.app_state, self.key_config))
