"""Tests that every undo action type has a name, and that code under `intrapaint/` records no other types."""
import ast
from pathlib import Path

from intrapaint.undo_actions import UndoAction, undo_action_names
from test.base_test_case import IntraPaintTestCase

SOURCE_DIR = Path('intrapaint')
# The position of the action type in each `UndoStack` method that takes one:
ACTION_TYPE_POSITIONS = {'commit_action': 2, 'combining_actions': 0, 'begin_gesture': 0}


def _action_type_argument(call: ast.Call) -> ast.expr | None:
    """Returns the action type that a call to one of the `UndoStack` methods passes, or None for any other call."""
    if not isinstance(call.func, ast.Attribute) or call.func.attr not in ACTION_TYPE_POSITIONS:
        return None
    for keyword in call.keywords:
        if keyword.arg == 'action_type':
            return keyword.value
    return call.args[ACTION_TYPE_POSITIONS[call.func.attr]]


class UndoActionsTest(IntraPaintTestCase):
    """Tests `UndoAction` and the calls that pass its members."""

    def test_every_action_has_a_name(self) -> None:
        """Each member has a name, and nothing else does."""
        names = undo_action_names()
        self.assertEqual(set(names), set(UndoAction))
        self.assertEqual([action for action, name in names.items() if name.strip() == ''], [])

    def test_no_call_passes_a_string(self) -> None:
        """No call under `intrapaint/` passes a string of its own, which the History panel would show untranslated."""
        checked = 0
        problems = []
        for path in sorted(SOURCE_DIR.rglob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                argument = _action_type_argument(node) if isinstance(node, ast.Call) else None
                if argument is None:
                    continue
                checked += 1
                if isinstance(argument, (ast.Constant, ast.JoinedStr)):
                    problems.append(f'{path}:{argument.lineno}')
        self.assertGreater(checked, 0)
        self.assertEqual(problems, [])
