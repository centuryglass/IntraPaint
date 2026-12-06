"""The document's undo/redo history, as a thin wrapper over a QUndoStack."""
import logging
from contextlib import contextmanager
from typing import Callable, Optional, Generator
from weakref import ref

from PySide6.QtCore import QObject, Signal, SignalInstance, SIGNAL, QCoreApplication, QThread
from PySide6.QtGui import QUndoStack, QUndoCommand
from shiboken6 import isValid

from intrapaint.app_context import AppContext, AppService
from intrapaint.config.application_config import AppConfig

logger = logging.getLogger(__name__)


_merge_ids: dict[str, int] = {}


def _merge_id(action_type: str) -> int:
    """Returns the stable QUndoCommand id shared by every mergeable command of one action type."""
    return _merge_ids.setdefault(action_type, len(_merge_ids) + 1)


class _CallableCommand(QUndoCommand):
    """A QUndoCommand that runs plain callables.

    PySide6 swallows exceptions raised in virtual overrides, so `redo` and `undo` hand them to `on_error` and the
    owning `UndoStack` re-raises the first one after Qt returns.

    A command with a `merge_target` absorbs the next command of the same action type and target that follows it inside
    the same group: it takes over that command's redo and keeps its own undo, so a continuous change undoes back to
    the value before it started.
    """

    def __init__(self, redo_fn: Callable[[], None], undo_fn: Callable[[], None], action_type: str,
                 merge_target: Optional[object], first_redo_is_noop: bool,
                 on_error: Callable[[BaseException], None]) -> None:
        super().__init__(action_type)
        self.redo_fn = redo_fn
        self.undo_fn = undo_fn
        self.action_type = action_type
        self._merge_target = merge_target
        self._first_redo_is_noop = first_redo_is_noop
        self._on_error = on_error

    def id(self) -> int:
        """Returns the shared merge id for mergeable commands, or -1 to opt out of merging."""
        return -1 if self._merge_target is None else _merge_id(self.action_type)

    def mergeWith(self, other: QUndoCommand) -> bool:  # pylint: disable=invalid-name
        """Absorbs a later change to the same target."""
        # pylint: disable=protected-access
        if not isinstance(other, _CallableCommand) or self._merge_target is None \
                or other._merge_target is not self._merge_target or other.action_type != self.action_type:
            return False
        self.redo_fn = other.redo_fn
        return True

    def redo(self) -> None:
        """Re-applies the change, except for a first call that the committer already performed."""
        if self._first_redo_is_noop:
            self._first_redo_is_noop = False
            return
        try:
            self.redo_fn()
        except Exception as err:  # pylint: disable=broad-exception-caught
            self._on_error(err)

    def undo(self) -> None:
        """Reverses the change."""
        try:
            self.undo_fn()
        except Exception as err:  # pylint: disable=broad-exception-caught
            self._on_error(err)


class UndoStack(metaclass=AppService):
    """Manages the application's shared undo history.

    `AppController` reads the installed context's instance once and passes it to `ImageStack`. Everything else gets it
    from `ImageStack.undo_stack`, `Layer.undo_stack` or its own constructor, and keeps it in an `UndoStackRef`.

    The history also tracks whether the document matches its file: one history state is clean, the state the open
    file holds. `clear` makes the current state clean, `save_point` records a save's state, and `mark_modified` leaves
    no state clean. Undoing or redoing back to the clean state makes the document clean again.
    """

    def __init__(self, app_config: AppConfig) -> None:
        """Creates an empty history, holding at most `app_config`'s `AppConfig.MAX_UNDO` entries."""
        self._stack = QUndoStack()
        self._app_config = app_config
        self._open_group_depth = 0
        self._gesture_open = False
        self._gesture_type = ''
        self._group_started = False
        self._group_type = ''
        self._busy_change = ''
        self._unrecorded_depth = 0
        self._undo_in_progress = False
        self._redo_in_progress = False
        self._errors: list[BaseException] = []
        self._last_undo_count = 0
        self._last_redo_count = 0
        # Changes on every recorded history change, so a save can tell whether the history moved while it ran:
        self._history_serial = 0
        self._apply_undo_limit()

        class _SignalManager(QObject):
            undo_count_changed = Signal(int)
            redo_count_changed = Signal(int)
            clean_changed = Signal(bool)
        self._signal_manager = _SignalManager()
        self._stack.indexChanged.connect(self._emit_count_changes)
        self._stack.cleanChanged.connect(self._emit_clean_changed)

    @property
    def undo_in_progress(self) -> bool:
        """Returns whether an undo action is currently in progress."""
        return self._undo_in_progress

    @property
    def redo_in_progress(self) -> bool:
        """Returns whether a redo action is currently in progress."""
        return self._redo_in_progress

    @property
    def undo_count_changed(self) -> SignalInstance:
        """Returns the signal emitted whenever undo action count changes."""
        return self._signal_manager.undo_count_changed

    @property
    def redo_count_changed(self) -> SignalInstance:
        """Returns the signal emitted whenever redo action count changes."""
        return self._signal_manager.redo_count_changed

    @property
    def clean_changed(self) -> SignalInstance:
        """Returns the signal emitted with the new value whenever `is_clean` changes."""
        return self._signal_manager.clean_changed

    def is_clean(self) -> bool:
        """Returns whether the current history state is the clean one, the state the open file holds."""
        return self._stack.isClean()

    def save_point(self) -> Callable[[], None]:
        """Records the current state for a save that is reading the document, returning what to run once it succeeds.

        Ends any open gesture first, so later edits start a new entry. The returned function makes this state clean.
        If the history changed after this call, no state matches the file any more, and it leaves no state clean.
        """
        self.end_gesture()
        serial = self._history_serial

        def _mark_saved() -> None:
            if not isValid(self._stack):
                return
            # QUndoStack can't set a clean state while a group's macro is open:
            if serial != self._history_serial or self._group_started:
                self._stack.resetClean()
            else:
                self._stack.setClean()
        return _mark_saved

    def mark_modified(self) -> None:
        """Leaves no history state clean, for a document that doesn't match its file in any state."""
        self._stack.resetClean()

    def undo_count(self) -> int:
        """Returns the number of saved actions in the undo stack."""
        return self._stack.index()

    def redo_count(self) -> int:
        """Returns the number of saved actions in the redo stack."""
        return self._stack.count() - self._stack.index()

    def commit_action(self, action: Callable[[], None], undo_action: Callable[[], None], action_type: str,
                      merge_target: Optional[object] = None, skip_initial_call=False) -> bool:
        """Performs an action, then commits it to the undo stack.

        Each commit outside `combining_actions` is its own undo entry. The parameter functions must not call
        `commit_action`, `combining_actions`, `undo` or `redo`.

        Parameters
        ----------
        action: Callable
            Some action function to run, accepting zero parameters.
        undo_action: Callable
            A function that completely reverses the changes caused by the `action` function.

            These parameters should be designed to leave the application in the same state if the following code runs,
            for any value n:
            ```
            for i in range(n):
                action()
                undo_action()
        action_type: str
            An arbitrary label used for logging and as the entry's text, and to match actions when merging.
        merge_target: object, optional
            If set and a group is open, this action merges into the group's previous action when that action has the
            same `action_type` and `merge_target` (compared by identity). The merged action runs the latest `action`
            and undoes back to before the first one. Outside a group, nothing merges.
        skip_initial_call: bool, default=False
            If true, skip the initial action() call.
        """
        self._assert_idle(action_type)
        logger.info(f'ADD ACTION:{action_type}, UNDO_COUNT={self.undo_count()}, REDO_COUNT={self.redo_count()}')
        self._busy_change = action_type
        try:
            if not skip_initial_call:
                action()
            if self._unrecorded_depth > 0:
                return True
            if self._open_group_depth > 0 and not self._group_started:
                self._stack.beginMacro(self._group_type)
                self._group_started = True
            if self._open_group_depth == 0:
                merge_target = None
            self._stack.push(_CallableCommand(action, undo_action, action_type, merge_target, True,
                                              self._errors.append))
            self._history_serial += 1
        finally:
            self._busy_change = ''
        return True

    @contextmanager
    def unrecorded(self) -> Generator[None, None, None]:
        """Runs actions committed inside the block without adding them to the history.

        For work on throwaway objects, like a brush preview's scratch layer, whose undo steps would otherwise bury the
        user's own. Open groups and gestures are unaffected."""
        self._unrecorded_depth += 1
        try:
            yield
        finally:
            self._unrecorded_depth -= 1

    @contextmanager
    def combining_actions(self, action_type: str) -> Generator[None, None, None]:
        """Combines all actions added with commit_action until the context is exited.

        Groups nest: an inner group joins the outer one. If the block raises, the actions it already committed still go
        into the history as one entry, and the group closes so that later actions are recorded normally. A group with
        no commits adds nothing.

        Combine with other context managers as `with A, B:` or nested `with` blocks. `with A and B:` enters only B, so
        the actions are silently left ungrouped."""
        self._assert_idle(action_type)
        self._open_group(action_type)
        try:
            yield
        finally:
            self._close_group()

    def begin_gesture(self, action_type: str) -> None:
        """Opens a group that stays open across input events, for a gesture like a drag.

        Commits until `end_gesture` form one undo entry, and consecutive commits with the same `merge_target`
        coalesce. Callers must end the gesture on every exit path (release, tool deactivation). `undo`, `redo` and
        `clear` end an open gesture first. Beginning a gesture with a different `action_type` ends the open one;
        beginning one with the same `action_type` continues it, so repeated edits like typing can call this on each
        change."""
        self._assert_idle(action_type)
        if self._gesture_open and self._gesture_type == action_type:
            return
        self.end_gesture()
        self._gesture_open = True
        self._gesture_type = action_type
        self._open_group(action_type)

    def end_gesture(self) -> None:
        """Closes the group opened by `begin_gesture`. Does nothing if no gesture is open."""
        if self._gesture_open:
            self._gesture_open = False
            self._close_group()

    def _open_group(self, action_type: str) -> None:
        if self._open_group_depth == 0:
            self._group_type = action_type
            self._group_started = False
        self._open_group_depth += 1

    def _close_group(self) -> None:
        self._open_group_depth -= 1
        if self._open_group_depth == 0 and self._group_started:
            self._group_started = False
            self._stack.endMacro()

    def undo(self) -> None:
        """Reverses the most recent action taken."""
        self.end_gesture()
        self._assert_idle('undo')
        if not self._stack.canUndo():
            return
        logger.info(f'UNDO ACTION:{self._stack.undoText()}, UNDO_COUNT={self.undo_count()},'
                    f' REDO_COUNT={self.redo_count()}')
        self._busy_change = 'undo'
        # ImageLayer skips alpha lock enforcement while this is set, so it must never outlive the undo:
        self._undo_in_progress = True
        try:
            self._stack.undo()
            self._history_serial += 1
        finally:
            self._undo_in_progress = False
            self._busy_change = ''
        self._raise_recorded_error()

    def redo(self) -> None:
        """Re-applies the last undone action as long as no new actions were registered after the last undo."""
        self.end_gesture()
        self._assert_idle('redo')
        if not self._stack.canRedo():
            return
        logger.info(f'REDO ACTION:{self._stack.redoText()}, UNDO_COUNT={self.undo_count()},'
                    f' REDO_COUNT={self.redo_count()}')
        self._busy_change = 'redo'
        self._redo_in_progress = True
        try:
            self._stack.redo()
            self._history_serial += 1
        finally:
            self._redo_in_progress = False
            self._busy_change = ''
        self._raise_recorded_error()

    def clear(self) -> None:
        """Clears the entire undo/redo history, making the current state clean.

        This is also the only point where a changed `AppConfig.MAX_UNDO` takes effect, since QUndoStack accepts a new
        limit only while empty."""
        self.end_gesture()
        assert self._open_group_depth == 0
        self._stack.clear()
        self._history_serial += 1
        self._apply_undo_limit()
        self._emit_count_changes()

    def close(self) -> None:
        """Disconnects everything connected to the history signals. `AppContext.close` calls this.

        A connected slot that captures its owner keeps the owner alive for as long as the connection exists, which is
        as long as anything still holds this stack.
        """
        for signal, signature in ((self.undo_count_changed, 'undo_count_changed(int)'),
                                  (self.redo_count_changed, 'redo_count_changed(int)'),
                                  (self.clean_changed, 'clean_changed(bool)')):
            if self._signal_manager.receivers(SIGNAL(signature)) > 0:
                signal.disconnect()

    @classmethod
    def context_arguments(cls, context: AppContext) -> tuple[AppConfig]:
        """Returns the constructor arguments for `context`'s instance: its `AppConfig`."""
        return (context.service(AppConfig),)

    def _apply_undo_limit(self) -> None:
        # QUndoStack treats a limit of 0 as unlimited, so the smallest history is one entry.
        self._stack.setUndoLimit(max(self._app_config.get(AppConfig.MAX_UNDO), 1))

    def _emit_count_changes(self, *_args) -> None:
        # At interpreter exit Qt deletes the QUndoStack, and its destructor clears the history and emits indexChanged
        # after the Python wrapper is already invalid.
        if not isValid(self._stack):
            return
        undo_count = self.undo_count()
        redo_count = self.redo_count()
        undo_changed = undo_count != self._last_undo_count
        redo_changed = redo_count != self._last_redo_count
        self._last_undo_count = undo_count
        self._last_redo_count = redo_count
        if undo_changed:
            self.undo_count_changed.emit(undo_count)
        if redo_changed:
            self.redo_count_changed.emit(redo_count)

    def _emit_clean_changed(self, clean: bool) -> None:
        # Qt's destructor emits cleanChanged too, see `_emit_count_changes`.
        if isValid(self._stack):
            self.clean_changed.emit(clean)

    def _assert_idle(self, action_type: str) -> None:
        app = QCoreApplication.instance()
        assert app is None or QThread.currentThread() == app.thread(), \
            f'Undo history changes must happen on the main thread, attempted: {action_type}'
        if self._busy_change:
            raise RuntimeError(f'Concurrent undo history changes detected! Attempted: {action_type}, '
                               f'in-progress: {self._busy_change}')

    def _raise_recorded_error(self) -> None:
        if self._errors:
            error = self._errors[0]
            self._errors.clear()
            raise error


class UndoStackRef:
    """A weak reference to an `UndoStack`, which calling returns. The stack's owner keeps it alive.

    An object the stack can reach must hold it this way: through its commands' closures, or through the slots connected
    to its signals, which capture `AppController`. A strong reference from such an object forms a reference cycle.
    """

    def __init__(self, undo_stack: UndoStack) -> None:
        self._ref = ref(undo_stack)

    def __call__(self) -> UndoStack:
        undo_stack = self._ref()
        assert undo_stack is not None, 'An object outlived the undo stack it records into'
        return undo_stack
