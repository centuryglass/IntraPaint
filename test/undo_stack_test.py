"""Tests the UndoStack module."""
import sys
import unittest
import weakref
from itertools import count
from typing import Optional
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.undo_actions import UndoAction, undo_action_names
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)


class UndoStackTestCase(IntraPaintTestCase):
    """Starts each test with an empty history and an integer value for test actions to change."""

    def setUp(self) -> None:
        super().setUp()
        self.undo_stack.clear()
        self.value = 0
        self._buffer_keys = count(1)

    def commit_value(self, new_value: int, action_type: str = 'test.set_value',
                     merge_target: Optional[object] = None, done_bytes: int = 0, undone_bytes: int = 0) -> None:
        """Commits an action that changes self.value, standing in for an edit to application state. It holds a new
        buffer of done_bytes while done and another of undone_bytes while undone."""
        old_value = self.value

        def _apply(value=new_value) -> None:
            self.value = value

        def _revert(value=old_value) -> None:
            self.value = value

        self.undo_stack.commit_action(_apply, _revert, action_type, merge_target=merge_target,
                                      done_buffers={next(self._buffer_keys): done_bytes},
                                      undone_buffers={next(self._buffer_keys): undone_bytes})


class UndoStackTest(UndoStackTestCase):
    """Tests the UndoStack module."""

    def test_commit_runs_and_records_action(self) -> None:
        """commit_action applies the change immediately and adds one undo entry."""
        self.commit_value(1)
        self.assertEqual(self.value, 1)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assertEqual(self.undo_stack.redo_count(), 0)

    def test_entry_labels(self) -> None:
        """An entry is named by its label, or its type's name. A group's name replaces its commits' names."""
        names = undo_action_names()
        self.commit_value(1)
        self.commit_value(2, UndoAction.CREATE_LAYER)
        self.undo_stack.commit_action(lambda: None, lambda: None, UndoAction.FILTER, label='Blur')
        with self.undo_stack.combining_actions(UndoAction.PASTE):
            self.commit_value(3, UndoAction.CREATE_LAYER)
        self.undo_stack.begin_gesture(UndoAction.BRUSH_STROKE, label='Eraser')
        self.commit_value(4)
        self.undo_stack.end_gesture()
        expected = ['test.set_value', names[UndoAction.CREATE_LAYER], 'Blur', names[UndoAction.PASTE], 'Eraser']
        self.assertEqual(self.undo_stack.entry_labels(), expected)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.entry_labels(), expected)
        self.assertEqual(self.undo_stack.history_position(), 4)

    def test_history_changed_in_full_history(self) -> None:
        """history_changed fires when a commit replaces the oldest entry, though the undo count doesn't change."""
        self.app_config.set(AppConfig.MAX_UNDO, 1)
        self.undo_stack.clear()
        self.commit_value(1, 'test.first')
        count_changed, history_changed = MagicMock(), MagicMock()
        self.undo_stack.undo_count_changed.connect(count_changed)
        self.undo_stack.history_changed.connect(history_changed)
        self.commit_value(2, 'test.second')
        count_changed.assert_not_called()
        history_changed.assert_called()
        self.assertEqual(self.undo_stack.entry_labels(), ['test.second'])

    def test_jump_to(self) -> None:
        """jump_to undoes and redoes to a count, stops at the ends of the history and emits history_changed once."""
        for value in range(1, 5):
            self.commit_value(value)
        history_changed = MagicMock()
        self.undo_stack.history_changed.connect(history_changed)
        for target, expected in ((1, 1), (3, 3), (3, 3), (-1, 0), (10, 4)):
            with self.subTest(target=target):
                history_changed.reset_mock()
                self.undo_stack.jump_to(target)
                self.assertEqual((self.value, self.undo_stack.undo_count()), (expected, expected))
                history_changed.assert_called_once()

    def test_undo_and_redo(self) -> None:
        """Undo and redo walk the history in order and move entries between the two stacks."""
        self.commit_value(1)
        self.commit_value(2)
        self.undo_stack.undo()
        self.assertEqual((self.value, self.undo_stack.undo_count(), self.undo_stack.redo_count()), (1, 1, 1))
        self.undo_stack.undo()
        self.assertEqual((self.value, self.undo_stack.undo_count(), self.undo_stack.redo_count()), (0, 0, 2))
        self.undo_stack.redo()
        self.assertEqual((self.value, self.undo_stack.undo_count(), self.undo_stack.redo_count()), (1, 1, 1))
        self.undo_stack.redo()
        self.assertEqual((self.value, self.undo_stack.undo_count(), self.undo_stack.redo_count()), (2, 2, 0))

    def test_commit_clears_redo_history(self) -> None:
        """A new action after an undo discards the undone actions."""
        self.commit_value(1)
        self.commit_value(2)
        self.undo_stack.undo()
        self.commit_value(3)
        self.assertEqual(self.undo_stack.redo_count(), 0)
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)

    def test_count_signals(self) -> None:
        """The count signals report each stack's new size."""
        undo_count_changed = MagicMock()
        redo_count_changed = MagicMock()
        self.undo_stack.undo_count_changed.connect(undo_count_changed)
        self.undo_stack.redo_count_changed.connect(redo_count_changed)
        try:
            self.commit_value(1)
            undo_count_changed.assert_called_with(1)
            self.undo_stack.undo()
            undo_count_changed.assert_called_with(0)
            redo_count_changed.assert_called_with(1)
        finally:
            self.undo_stack.undo_count_changed.disconnect(undo_count_changed)
            self.undo_stack.redo_count_changed.disconnect(redo_count_changed)

    def test_skip_initial_call(self) -> None:
        """With skip_initial_call, the action isn't run on commit, but is still undone and redone."""
        apply = MagicMock()
        revert = MagicMock()
        self.undo_stack.commit_action(apply, revert, 'test.skip', skip_initial_call=True)
        apply.assert_not_called()
        self.undo_stack.undo()
        revert.assert_called_once()
        self.undo_stack.redo()
        apply.assert_called_once()

    def test_combining_actions(self) -> None:
        """Actions committed inside combining_actions form one entry, undone in reverse order."""
        with self.undo_stack.combining_actions('test.group'):
            self.commit_value(1)
            self.commit_value(2)
            self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)
        self.undo_stack.redo()
        self.assertEqual(self.value, 3)

    def test_empty_group_adds_nothing(self) -> None:
        """A combining_actions block with no commits leaves the history unchanged."""
        with self.undo_stack.combining_actions('test.group'):
            pass
        self.assertEqual(self.undo_stack.undo_count(), 0)

    def test_unrelated_commits_stay_separate(self) -> None:
        """Unrelated commits stay separate entries, however close together they are."""
        self.commit_value(1, 'test.first_type')
        self.commit_value(2, 'test.second_type')
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)

    def test_nested_combining_actions_join_outer_group(self) -> None:
        """A group opened inside another group adds its commits to the outer entry."""
        with self.undo_stack.combining_actions('test.outer'):
            self.commit_value(1)
            with self.undo_stack.combining_actions('test.inner'):
                self.commit_value(2)
            self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)
        self.undo_stack.redo()
        self.assertEqual(self.value, 3)

    def test_exception_in_nested_group_keeps_outer_group_open(self) -> None:
        """An exception caught inside an outer group leaves the outer group recording, then closing normally."""
        with self.undo_stack.combining_actions('test.outer'):
            self.commit_value(1)
            with self.assertRaises(ValueError):
                with self.undo_stack.combining_actions('test.inner'):
                    self.commit_value(2)
                    raise ValueError('simulated failure in an inner group')
            self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.commit_value(4)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.undo_stack.undo()
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)

    def test_merge_target_commits_merge_inside_gesture(self) -> None:
        """Commits for one merge target inside a gesture become one entry that undoes to the first old value."""
        target = object()
        self.undo_stack.begin_gesture('test.drag')
        for value in (1, 2, 3):
            self.commit_value(value, 'test.drag', merge_target=target)
        self.undo_stack.end_gesture()
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)
        self.undo_stack.redo()
        self.assertEqual(self.value, 3)

    def test_merge_target_commits_stay_separate_outside_group(self) -> None:
        """Commits with a merge target never merge when no group is open, however close together they are."""
        target = object()
        self.commit_value(1, 'test.drag', merge_target=target)
        self.commit_value(2, 'test.drag', merge_target=target)
        self.assertEqual(self.undo_stack.undo_count(), 2)

    def test_merge_requires_same_target_and_type(self) -> None:
        """Inside a group, a different merge target or action type is a separate child of the group's entry."""
        with self.undo_stack.combining_actions('test.group'):
            self.commit_value(1, 'test.drag', merge_target=self)
            self.commit_value(2, 'test.drag', merge_target=object())
            self.commit_value(3, 'test.other_drag', merge_target=self)
            self.commit_value(4, 'test.other_drag', merge_target=None)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)

    def test_merge_does_not_reach_before_group(self) -> None:
        """A mergeable commit inside a group never merges into the entry from before the group."""
        target = object()
        self.commit_value(1, 'test.drag', merge_target=target)
        with self.undo_stack.combining_actions('test.group'):
            self.commit_value(2, 'test.drag', merge_target=target)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)

    def test_gesture_is_one_entry(self) -> None:
        """Every commit between begin_gesture and end_gesture is one undo entry, and later commits are separate."""
        self.undo_stack.begin_gesture('test.gesture')
        self.commit_value(1)
        self.commit_value(2)
        self.undo_stack.end_gesture()
        self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.undo_stack.undo()
        self.assertEqual(self.value, 2)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)

    def test_gesture_with_same_type_continues(self) -> None:
        """Beginning a gesture of the open gesture's type continues it, and a different type starts a new entry."""
        self.undo_stack.begin_gesture('test.typing')
        self.commit_value(1)
        self.undo_stack.begin_gesture('test.typing')
        self.commit_value(2)
        self.undo_stack.begin_gesture('test.drag')
        self.commit_value(3)
        self.undo_stack.end_gesture()
        self.assertEqual(self.undo_stack.undo_count(), 2)

    def test_undo_ends_open_gesture(self) -> None:
        """Undo closes an open gesture first, so it undoes the gesture's whole entry."""
        self.commit_value(1)
        self.undo_stack.begin_gesture('test.gesture')
        self.commit_value(2)
        self.commit_value(3)
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)
        self.commit_value(4)
        self.assertEqual(self.undo_stack.undo_count(), 2)

    def test_end_gesture_without_gesture_does_nothing(self) -> None:
        """Ending a gesture that was never begun leaves the history alone."""
        self.undo_stack.end_gesture()
        self.commit_value(1)
        self.assertEqual(self.undo_stack.undo_count(), 1)

    def test_commit_inside_action_raises(self) -> None:
        """An action that commits another action is rejected rather than corrupting the history."""
        def _nested_commit() -> None:
            self.commit_value(2)

        with self.assertRaises(RuntimeError):
            self.undo_stack.commit_action(_nested_commit, lambda: None, 'test.nested')

    def test_exception_in_combined_actions_keeps_history_working(self) -> None:
        """An exception inside combining_actions still records the completed actions, and later ones as usual."""
        with self.assertRaises(ValueError):
            with self.undo_stack.combining_actions('test.failing_group'):
                self.commit_value(1)
                raise ValueError('simulated failure partway through a grouped edit')
        self.assertEqual(self.value, 1)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.commit_value(2)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        with self.undo_stack.combining_actions('test.next_group'):
            self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 3)
        for expected_value in (2, 1, 0):
            self.undo_stack.undo()
            self.assertEqual(self.value, expected_value)

    def test_undo_in_progress(self) -> None:
        """undo_in_progress is True only while an undo action runs."""
        states_during_undo = []

        def _revert() -> None:
            states_during_undo.append(self.undo_stack.undo_in_progress)

        self.undo_stack.commit_action(lambda: None, _revert, 'test.undo_state')
        self.assertFalse(self.undo_stack.undo_in_progress)
        self.undo_stack.undo()
        self.assertEqual(states_during_undo, [True])
        self.assertFalse(self.undo_stack.undo_in_progress)

    def test_redo_in_progress(self) -> None:
        """redo_in_progress is True only while a redo action runs, and undo_in_progress stays False then."""
        states_during_redo = []

        def _apply() -> None:
            states_during_redo.append((self.undo_stack.undo_in_progress, self.undo_stack.redo_in_progress))

        self.undo_stack.commit_action(_apply, lambda: None, 'test.redo_state')
        self.undo_stack.undo()
        states_during_redo.clear()
        self.undo_stack.redo()
        self.assertEqual(states_during_redo, [(False, True)])
        self.assertFalse(self.undo_stack.redo_in_progress)

    def test_undo_with_empty_history_is_not_in_progress(self) -> None:
        """Undo with nothing to undo leaves undo_in_progress False."""
        self.undo_stack.undo()
        self.assertFalse(self.undo_stack.undo_in_progress)

    def test_failed_undo_is_not_in_progress(self) -> None:
        """An undo action that raises doesn't leave undo_in_progress stuck on."""
        def _failing_revert() -> None:
            raise ValueError('simulated failure while undoing')

        self.undo_stack.commit_action(lambda: None, _failing_revert, 'test.failing_undo')
        with self.assertRaises(ValueError):
            self.undo_stack.undo()
        self.assertFalse(self.undo_stack.undo_in_progress)

    def test_failed_redo_raises(self) -> None:
        """A redo action that raises propagates out of redo()."""
        calls = []

        def _apply() -> None:
            calls.append(1)
            if len(calls) > 1:
                raise ValueError('simulated failure while redoing')

        self.undo_stack.commit_action(_apply, lambda: None, 'test.failing_redo')
        self.undo_stack.undo()
        with self.assertRaises(ValueError):
            self.undo_stack.redo()
        self.assertFalse(self.undo_stack.redo_in_progress)

    def test_undo_limit_follows_config(self) -> None:
        """After clear(), the history holds at most AppConfig.MAX_UNDO entries, dropping the oldest."""
        self.app_config.set(AppConfig.MAX_UNDO, 3)
        self.undo_stack.clear()
        for value in range(1, 6):
            self.commit_value(value)
        self.assertEqual(self.undo_stack.undo_count(), 3)
        for _ in range(3):
            self.undo_stack.undo()
        self.assertEqual(self.value, 2)


class UndoStackCleanStateTest(UndoStackTestCase):
    """Tests tracking which history state matches the open file."""

    def test_clear_makes_history_clean(self) -> None:
        """A cleared history is clean, and an edit makes it modified."""
        self.assertTrue(self.undo_stack.is_clean())
        self.commit_value(1)
        self.assertFalse(self.undo_stack.is_clean())

    def test_undoing_back_to_save_point_is_clean(self) -> None:
        """Undoing to the saved state makes the history clean, and redoing past it makes it modified again."""
        self.commit_value(1)
        self.undo_stack.save_point()()
        self.assertTrue(self.undo_stack.is_clean())
        self.commit_value(2)
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertTrue(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.redo()
        self.assertTrue(self.undo_stack.is_clean())

    def test_new_edit_after_undoing_past_save_point_is_never_clean(self) -> None:
        """An edit that replaces the saved entry leaves no clean state, though the entry count matches again."""
        self.commit_value(1)
        self.undo_stack.save_point()()
        self.undo_stack.undo()
        self.commit_value(3)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertFalse(self.undo_stack.is_clean())

    def test_change_during_save_leaves_no_clean_state(self) -> None:
        """A save point whose history changed before the save finished marks no state clean."""
        self.commit_value(1)
        mark_saved = self.undo_stack.save_point()
        self.undo_stack.undo()
        mark_saved()
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.redo()
        self.assertFalse(self.undo_stack.is_clean())

    def test_mark_modified_leaves_no_clean_state(self) -> None:
        """mark_modified makes the current state modified, and no undo or redo returns to a clean one."""
        self.commit_value(1)
        self.undo_stack.undo()
        self.undo_stack.mark_modified()
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.redo()
        self.assertFalse(self.undo_stack.is_clean())

    def test_save_point_ends_gesture(self) -> None:
        """A merging edit after a save point starts a new entry, so it can't fold into the saved one."""
        target = object()
        self.undo_stack.begin_gesture('test.set_value')
        self.commit_value(1, merge_target=target)
        self.undo_stack.save_point()()
        self.assertTrue(self.undo_stack.is_clean())
        self.undo_stack.begin_gesture('test.set_value')
        self.commit_value(2, merge_target=target)
        self.undo_stack.end_gesture()
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)
        self.assertTrue(self.undo_stack.is_clean())

    def test_clean_changed_signal(self) -> None:
        """clean_changed reports each change of the clean state."""
        clean_states: list[bool] = []
        self.undo_stack.clean_changed.connect(clean_states.append)
        self.commit_value(1)
        self.undo_stack.undo()
        self.undo_stack.redo()
        self.undo_stack.save_point()()
        self.assertEqual(clean_states, [False, True, False, True])

    def test_dropping_saved_entry_past_undo_limit_keeps_clean_state(self) -> None:
        """The saved state stays clean when the undo limit drops the entry that made it."""
        self.app_config.set(AppConfig.MAX_UNDO, 2)
        self.undo_stack.clear()
        self.commit_value(1)
        self.undo_stack.save_point()()
        self.commit_value(2)
        self.commit_value(3)
        self.undo_stack.undo()
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)
        self.assertTrue(self.undo_stack.is_clean())


# A tenth of the memory budget the tests set, which the config keeps at 64 MB or more:
UNIT = 8 * 1024 * 1024


class UndoStackMemoryLimitTest(UndoStackTestCase):
    """Tests releasing the oldest steps past AppConfig.UNDO_MEMORY_LIMIT."""

    def setUp(self) -> None:
        super().setUp()
        self.app_config.set(AppConfig.UNDO_MEMORY_LIMIT, 80)
        self.trims: list[int] = []
        self.undo_stack.history_trimmed.connect(self.trims.append)

    def commit_sized(self, new_value: int, size_units: float) -> None:
        """Commits a value change that holds size_units units in both directions."""
        size = int(size_units * UNIT)
        self.commit_value(new_value, done_bytes=size, undone_bytes=size)

    def test_steps_under_budget_are_kept(self) -> None:
        """Steps that fit the budget all stay undoable, and nothing is trimmed."""
        for value in range(1, 6):
            self.commit_sized(value, 2)
        self.assertEqual(self.undo_stack.undo_count(), 5)
        self.assertEqual(self.undo_stack.history_bytes(), 10 * UNIT)
        self.assertEqual(self.trims, [])

    def test_oldest_steps_dropped_past_budget(self) -> None:
        """Past the budget the oldest steps go first, and undo stops at the oldest kept step."""
        for value in range(1, 6):
            self.commit_sized(value, 4)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.assertEqual(self.undo_stack.history_bytes(), 8 * UNIT)
        for _ in range(4):
            self.undo_stack.undo()
        self.assertEqual(self.value, 3)
        self.assertEqual(self.undo_stack.undo_count(), 0)
        self.assertEqual(self.undo_stack.redo_count(), 2)
        self.undo_stack.redo()
        self.undo_stack.redo()
        self.assertEqual(self.value, 5)

    def test_single_oversized_step_is_kept(self) -> None:
        """The newest step survives even when it alone exceeds the budget."""
        self.commit_sized(1, 1)
        self.commit_sized(2, 50)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assertEqual(self.trims, [1])
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)

    def test_released_steps_free_their_callables(self) -> None:
        """A released step drops its callables, so the objects they captured can be freed."""

        class _Held:
            pass
        held = _Held()
        held_ref = weakref.ref(held)
        self.undo_stack.commit_action(lambda h=held: None, lambda h=held: None, 'test.held',
                                      done_buffers={0: 8 * UNIT}, undone_buffers={0: 8 * UNIT})
        del held
        self.assertIsNotNone(held_ref())
        self.commit_sized(1, 8)
        self.assertIsNone(held_ref())

    def test_cutoff_survives_count_limit(self) -> None:
        """Qt dropping entries at AppConfig.MAX_UNDO doesn't leave released entries counted as undoable."""
        self.app_config.set(AppConfig.MAX_UNDO, 4)
        self.undo_stack.clear()
        for value in range(1, 9):
            self.commit_sized(value, 4)
            self.assertEqual(self.undo_stack.undo_count(), min(value, 2))
        for _ in range(4):
            self.undo_stack.undo()
        self.assertEqual(self.value, 6)

    def test_count_limit_alone_does_not_signal(self) -> None:
        """Steps that only AppConfig.MAX_UNDO drops don't emit history_trimmed."""
        self.app_config.set(AppConfig.MAX_UNDO, 2)
        self.undo_stack.clear()
        for value in range(1, 6):
            self.commit_sized(value, 1)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.assertEqual(self.trims, [])

    def test_group_counts_children_and_closing_enforces(self) -> None:
        """A group's size is its children's, enforced when the outermost group closes, not on each commit inside."""
        self.commit_sized(1, 4)
        with self.undo_stack.combining_actions('test.group'):
            with self.undo_stack.combining_actions('test.inner'):
                self.commit_sized(2, 4)
                self.commit_sized(3, 4)
            self.assertEqual(self.trims, [])
        self.assertEqual(self.trims, [1])
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assertEqual(self.undo_stack.history_bytes(), 8 * UNIT)
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)

    def test_released_group_frees_children(self) -> None:
        """Releasing a group entry releases each of its commands."""
        with self.undo_stack.combining_actions('test.group'):
            self.commit_sized(1, 4)
            self.commit_sized(2, 4)
        self.commit_sized(3, 4)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.assertEqual(self.undo_stack.history_bytes(), 4 * UNIT)

    def test_gesture_end_enforces(self) -> None:
        """Ending a gesture closes its group, which enforces the budget."""
        self.commit_sized(1, 8)
        self.undo_stack.begin_gesture('test.gesture')
        self.commit_sized(2, 8)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.end_gesture()
        self.assertEqual(self.trims, [1])
        self.assertEqual(self.undo_stack.undo_count(), 1)

    def test_undo_and_redo_never_trim(self) -> None:
        """Undo and redo move memory between the document and history without trimming."""
        self.commit_value(1, done_bytes=0, undone_bytes=8 * UNIT)
        self.commit_value(2, done_bytes=0, undone_bytes=8 * UNIT)
        self.undo_stack.undo()
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), 16 * UNIT)
        self.undo_stack.redo()
        self.undo_stack.redo()
        self.assertEqual(self.trims, [])
        self.assertEqual(self.undo_stack.undo_count(), 2)

    def test_direction_dependent_sizes(self) -> None:
        """A step counts done_bytes while done and undone_bytes while undone, so undoing a step that holds memory
        only while undone counts it."""
        self.commit_value(1, done_bytes=0, undone_bytes=3 * UNIT)
        self.commit_value(2, done_bytes=5 * UNIT, undone_bytes=0)
        self.assertEqual(self.undo_stack.history_bytes(), 5 * UNIT)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), 0)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), 3 * UNIT)

    def test_layer_held_while_undone_does_not_trim_on_commit(self) -> None:
        """A step whose memory is held only while undone counts nothing after commit."""
        for value in range(1, 6):
            self.commit_value(value, done_bytes=0, undone_bytes=8 * UNIT)
        self.assertEqual(self.undo_stack.undo_count(), 5)
        self.assertEqual(self.trims, [])

    def test_buffer_shared_between_steps_counts_once(self) -> None:
        """A buffer several steps hold counts once, so a chain of steps that share buffers keeps more of them."""
        for value in range(1, 6):
            buffers = {-value: 2 * UNIT, -value - 1: 2 * UNIT}
            self.undo_stack.commit_action(lambda: None, lambda: None, 'test.shared', done_buffers=buffers,
                                          undone_buffers=buffers)
            self.assertEqual(self.undo_stack.history_bytes(), min(value + 1, 5) * 2 * UNIT)
        self.assertEqual(self.undo_stack.undo_count(), 4)

    def test_shared_buffer_counts_until_last_holder_is_released(self) -> None:
        """Releasing a step frees only the buffers that no kept step still holds."""
        for buffers in ({-1: 5 * UNIT, -2: 3 * UNIT}, {-1: 5 * UNIT}):
            self.undo_stack.commit_action(lambda: None, lambda: None, 'test.shared', done_buffers=buffers,
                                          undone_buffers=buffers)
        self.assertEqual(self.undo_stack.history_bytes(), 8 * UNIT)
        self.commit_sized(1, 3)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        self.assertEqual(self.undo_stack.history_bytes(), 8 * UNIT)

    def test_merged_step_holds_both_steps_buffers(self) -> None:
        """A merged step holds the buffers of both steps."""
        target = object()
        with self.undo_stack.combining_actions('test.group'):
            self.commit_value(1, merge_target=target, done_bytes=2 * UNIT, undone_bytes=1 * UNIT)
            self.commit_value(2, merge_target=target, done_bytes=1 * UNIT, undone_bytes=3 * UNIT)
        self.assertEqual(self.undo_stack.history_bytes(), 3 * UNIT)
        self.undo_stack.undo()
        self.assertEqual(self.value, 0)
        self.assertEqual(self.undo_stack.history_bytes(), 4 * UNIT)

    def test_trim_signals(self) -> None:
        """history_trimmed fires once per trim with the count, and the count signals reflect the dropped steps."""
        undo_counts: list[int] = []
        self.undo_stack.undo_count_changed.connect(undo_counts.append)
        self.commit_sized(1, 4)
        self.commit_sized(2, 4)
        self.commit_sized(3, 7)
        self.assertEqual(self.trims, [2])
        self.assertEqual(undo_counts, [1, 2, 3, 1])
        self.commit_sized(4, 1)
        self.assertEqual(self.trims, [2])

    def test_limit_change_applies_without_restart(self) -> None:
        """A lower limit applies from the next commit."""
        for value in range(1, 5):
            self.commit_sized(value, 2)
        self.app_config.set(AppConfig.UNDO_MEMORY_LIMIT, 64)
        self.commit_sized(5, 2)
        self.assertEqual(self.undo_stack.undo_count(), 4)
        self.assertEqual(self.trims, [1])

    def test_released_clean_entry(self) -> None:
        """A clean state above the released entries stays reachable, and one below them can't be reached."""
        self.commit_sized(1, 4)
        self.undo_stack.save_point()()
        self.commit_sized(2, 4)
        self.commit_sized(3, 4)
        self.undo_stack.undo()
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)
        self.assertTrue(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertEqual(self.value, 1)
        self.undo_stack.redo()
        self.commit_sized(4, 8)
        self.assertFalse(self.undo_stack.is_clean())
        self.undo_stack.undo()
        self.assertEqual(self.value, 2)
        self.assertFalse(self.undo_stack.is_clean())


if __name__ == '__main__':
    unittest.main()
