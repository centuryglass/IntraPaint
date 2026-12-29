"""Lists and invokes menu commands by `KeyConfig` key, with their current state and declared effects.

`AppController` owns the registry, which holds the menus' command sets and the active generator's. It never reads a
`QAction`.
"""
from collections.abc import Set
from dataclasses import dataclass
from typing import Callable, Optional

from intrapaint.util.command import Command, CommandEffect, CommandSet

REFUSED_EFFECTS = frozenset({CommandEffect.OPENS_MODAL, CommandEffect.LEAVES_APP})
"""`CommandRegistry.invoke` refuses commands that declare any of these, since its callers can't answer a dialog."""


class CommandRefusedError(RuntimeError):
    """Raised when `CommandRegistry.invoke` refuses to run a command."""


@dataclass(frozen=True)
class CommandState:
    """One command's key, state and declared effects, as they were when the registry was asked."""
    key: str
    enabled: bool
    visible: bool
    label: str
    checked: Optional[bool]
    """Whether a toggle is on, or None if the command isn't a toggle."""
    effects: frozenset[CommandEffect]


class CommandRegistry:
    """Finds commands by key in the command sets added to it.

    Every query evaluates the sets it reads, so its answer is current even if nothing told the menus to refresh. The
    evaluation also updates the menus, so read a `QAction` first when checking whether it is stale.
    """

    def __init__(self, met_requirements: Callable[[], Set[str]]) -> None:
        """Creates an empty registry. `met_requirements` returns the names passed to `CommandSet.evaluate`."""
        self._met_requirements = met_requirements
        self._command_sets: list[CommandSet] = []

    def add_commands(self, command_set: CommandSet) -> None:
        """Adds a set's commands after the existing ones. Raises `ValueError` if another set has one of their keys."""
        if command_set in self._command_sets:
            return
        used_keys = {command.data.config_key for existing in self._command_sets for command in existing.commands}
        repeated = used_keys.intersection(command.data.config_key for command in command_set.commands)
        if len(repeated) > 0:
            raise ValueError(f'{type(command_set).__name__} repeats registered command keys: {sorted(repeated)}')
        self._command_sets.append(command_set)

    def remove_commands(self, command_set: CommandSet) -> None:
        """Removes a set's commands. Does nothing if the set isn't registered."""
        if command_set in self._command_sets:
            self._command_sets.remove(command_set)

    def list_commands(self) -> list[CommandState]:
        """Returns every command's current state, in the order the sets were added."""
        met = self._met_requirements()
        for command_set in self._command_sets:
            command_set.evaluate(met)
        return [_command_state(command) for command_set in self._command_sets for command in command_set.commands]

    def state(self, key: str) -> CommandState:
        """Returns the current state of the command with a `KeyConfig` key. Raises `KeyError` if there is none."""
        return _command_state(self._evaluated_command(key))

    def invoke(self, key: str) -> None:
        """Runs the command with a `KeyConfig` key.

        Raises `KeyError` if there is none, and `CommandRefusedError` if it is disabled or declares one of
        `REFUSED_EFFECTS`.
        """
        command = self._evaluated_command(key)
        refused = command.data.effects & REFUSED_EFFECTS
        if len(refused) > 0:
            raise CommandRefusedError(f'{key} declares {", ".join(sorted(effect.name for effect in refused))}')
        if not command.enabled:
            raise CommandRefusedError(f'{key} is disabled')
        command.invoke()

    def _evaluated_command(self, key: str) -> Command:
        """Returns the command with a key, after evaluating its set."""
        for command_set in self._command_sets:
            for command in command_set.commands:
                if command.data.config_key == key:
                    command_set.evaluate(self._met_requirements())
                    return command
        raise KeyError(key)


def _command_state(command: Command) -> CommandState:
    return CommandState(command.data.config_key, command.enabled, command.visible, command.label, command.checked,
                        command.data.effects)
