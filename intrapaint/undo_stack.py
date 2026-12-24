"""The document's undo/redo history, as a thin wrapper over a QUndoStack, capped by step count and by memory."""
import logging
from contextlib import contextmanager
from typing import Callable, Mapping, Optional, Generator
from weakref import ref

from PySide6.QtCore import QObject, Signal, SignalInstance, SIGNAL, QCoreApplication, QThread
from PySide6.QtGui import QUndoStack, QUndoCommand
from shiboken6 import isValid

from intrapaint.config.application_config import AppConfig
from intrapaint.undo_actions import undo_action_names

logger = logging.getLogger(__name__)


# The size in bytes of each buffer an action holds, by an ID that every action holding the same buffer gives it.
HeldBuffers = Mapping[int, int]

_merge_ids: dict[str, int] = {}


def _merge_id(action_type: str) -> int:
    """Returns the stable QUndoCommand id shared by every mergeable command of one action type."""
    return _merge_ids.setdefault(action_type, len(_merge_ids) + 1)


class _CallableCommand(QUndoCommand):
    """A QUndoCommand that runs plain callables.

    PySide6 swallows exceptions raised in virtual overrides, so `redo` and `undo` hand them to `on_error` and the
    owning `UndoStack` re-raises the first one after Qt returns.

    A command lists the memory its callables hold that the document doesn't: `done_buffers` while it is done and
    `undone_buffers` while it is undone. `release` drops the callables when the history trims the command.

    A command with a `merge_target` absorbs the next command of the same action type and target that follows it inside
    the same group: it takes over that command's redo and keeps its own undo, so a continuous change undoes back to
    the value before it started.
    """

    def __init__(self, redo_fn: Callable[[], None], undo_fn: Callable[[], None], action_type: str,
                 label: Optional[str], merge_target: Optional[object], first_redo_is_noop: bool,
                 on_error: Callable[[BaseException], None], done_buffers: HeldBuffers,
                 undone_buffers: HeldBuffers) -> None:
        super().__init__(label or action_type)
        self.redo_fn: Optional[Callable[[], None]] = redo_fn
        self.undo_fn: Optional[Callable[[], None]] = undo_fn
        self.done_buffers = done_buffers
        self.undone_buffers = undone_buffers
        self.released = False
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
        self.done_buffers = {**self.done_buffers, **other.done_buffers}
        self.undone_buffers = {**self.undone_buffers, **other.undone_buffers}
        return True

    def release(self) -> None:
        """Drops the callables and everything they hold. A released command must never run again."""
        self.redo_fn = None
        self.undo_fn = None
        self._merge_target = None
        self.released = True

    def redo(self) -> None:
        """Re-applies the change, except for a first call that the committer already performed."""
        if self._first_redo_is_noop:
            self._first_redo_is_noop = False
            return
        try:
            assert self.redo_fn is not None, f'Released undo command {self.action_type} was redone'
            self.redo_fn()
        except Exception as err:  # pylint: disable=broad-exception-caught
            self._on_error(err)

    def undo(self) -> None:
        """Reverses the change."""
        try:
            assert self.undo_fn is not None, f'Released undo command {self.action_type} was undone'
            self.undo_fn()
        except Exception as err:  # pylint: disable=broad-exception-caught
            self._on_error(err)


class UndoStack:
    """Manages the application's shared undo history.

    `AppController` receives the application's instance and passes it to `ImageStack`. Everything else gets it from
    `ImageStack.undo_stack`, `Layer.undo_stack` or its own constructor, and keeps it in an `UndoStackRef`.

    The history also tracks whether the document matches its file: one history state is clean, the state the open
    file holds. `clear` makes the current state clean, `save_point` records a save's state, and `mark_modified` leaves
    no state clean. Undoing or redoing back to the clean state makes the document clean again.

    The history holds at most `AppConfig.MAX_UNDO` entries, and Qt drops the oldest past that. It also holds about
    `AppConfig.UNDO_MEMORY_LIMIT` megabytes, counted from the buffers passed to `commit_action`, each one once: after
    each commit outside a group, and when the outermost group closes, the oldest entries past that budget are released,
    except the newest one. Released entries stay at the bottom of the `QUndoStack` with their callables dropped, and
    undo stops above them. `_released_count` finds them by scanning, so Qt removing entries from the bottom can't leave
    a stale count.
    """

    def __init__(self, app_config: AppConfig) -> None:
        """Creates an empty history, limited by `app_config`'s `AppConfig.MAX_UNDO` and
        `AppConfig.UNDO_MEMORY_LIMIT`."""
        self._stack = QUndoStack()
        self._app_config = app_config
        self._open_group_depth = 0
        self._gesture_open = False
        self._gesture_type = ''
        self._group_started = False
        self._group_text = ''
        self._busy_change = ''
        self._unrecorded_depth = 0
        self._undo_in_progress = False
        self._redo_in_progress = False
        self._errors: list[BaseException] = []
        self._last_undo_count = 0
        self._last_redo_count = 0
        self._jumping = False
        # Changes on every recorded history change, so a save can tell whether the history moved while it ran:
        self._history_serial = 0
        self._apply_undo_limit()

        class _SignalManager(QObject):
            undo_count_changed = Signal(int)
            redo_count_changed = Signal(int)
            clean_changed = Signal(bool)
            history_trimmed = Signal(int)
            history_changed = Signal()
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

    @property
    def history_trimmed(self) -> SignalInstance:
        """Returns the signal emitted with the number of steps removed whenever the memory limit removes steps.

        Steps that `AppConfig.MAX_UNDO` removes don't emit it."""
        return self._signal_manager.history_trimmed

    @property
    def history_changed(self) -> SignalInstance:
        """Returns the signal emitted whenever `entry_labels` or `history_position` may have changed.

        Unlike the count signals, it is emitted when a new entry replaces the oldest one in a full history. `jump_to`
        emits it once."""
        return self._signal_manager.history_changed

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
        return self._stack.index() - self._released_count()

    def history_bytes(self) -> int:
        """Returns the memory the kept history entries hold, counting a buffer that several entries hold once."""
        index = self._stack.index()
        buffers: dict[int, int] = {}
        for i in range(self._released_count(), self._stack.count()):
            buffers |= _entry_buffers(self._stack.command(i), i < index)
        return sum(buffers.values())

    def redo_count(self) -> int:
        """Returns the number of saved actions in the redo stack."""
        return self._stack.count() - self._stack.index()

    def entry_labels(self) -> list[str]:
        """Returns the name of each history entry that can be undone or redone, oldest first.

        The first `history_position` entries are done, and the rest are undone. An open group is the last entry, once
        something is committed in it. An entry's name is the label it was committed
        with, or its action type's name in `intrapaint.undo_actions`. A type with no name there is shown as it is."""
        names = undo_action_names()
        texts = [self._stack.text(i) for i in range(self._released_count(), self._stack.count())]
        return [names.get(text, text) for text in texts]

    def history_position(self) -> int:
        """Returns how many of the entries in `entry_labels` are done.

        It is `undo_count`, plus one while an open group has a commit, since Qt counts a group only once it closes."""
        return self.undo_count() + int(self._group_started)

    def commit_action(self, action: Callable[[], None], undo_action: Callable[[], None], action_type: str,
                      merge_target: Optional[object] = None, skip_initial_call=False,
                      done_buffers: Optional[HeldBuffers] = None,
                      undone_buffers: Optional[HeldBuffers] = None, label: Optional[str] = None) -> bool:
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
            Identifies the kind of action, for logging, for matching actions when merging, and for the entry's name.
            Code under `intrapaint/` passes an `intrapaint.undo_actions.UndoAction`.
        merge_target: object, optional
            If set and a group is open, this action merges into the group's previous action when that action has the
            same `action_type` and `merge_target` (compared by identity). The merged action runs the latest `action`
            and undoes back to before the first one. Outside a group, nothing merges.
        skip_initial_call: bool, default=False
            If true, skip the initial action() call.
        done_buffers: HeldBuffers, optional
            Memory the two functions hold that the document doesn't, while the action is done. Counts toward
            `AppConfig.UNDO_MEMORY_LIMIT`. `intrapaint.image.undo_size.held_buffers` finds the buffers of image data.
        undone_buffers: HeldBuffers, optional
            The same, while the action is undone. It differs from `done_buffers` when the functions hold a layer, which
            costs history memory only while it is out of the document.
        label: str, optional
            A translated name for the entry, for when the action type's own name is too general. Inside a group, the
            group's name is used.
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
                self._stack.beginMacro(self._group_text)
                self._group_started = True
                self.history_changed.emit()
            if self._open_group_depth == 0:
                merge_target = None
            self._stack.push(_CallableCommand(action, undo_action, action_type, label, merge_target, True,
                                              self._errors.append, done_buffers or {}, undone_buffers or {}))
            self._history_serial += 1
        finally:
            self._busy_change = ''
        if self._open_group_depth == 0:
            self._enforce_memory_limit()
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
    def combining_actions(self, action_type: str, label: Optional[str] = None) -> Generator[None, None, None]:
        """Combines all actions added with commit_action until the context is exited.

        Groups nest: an inner group joins the outer one. If the block raises, the actions it already committed still go
        into the history as one entry, and the group closes so that later actions are recorded normally. A group with
        no commits adds nothing. The entry is named after the outermost group, by `label` if given and otherwise by
        `action_type`.

        Combine with other context managers as `with A, B:` or nested `with` blocks. `with A and B:` enters only B, so
        the actions are silently left ungrouped."""
        self._assert_idle(action_type)
        self._open_group(label or action_type)
        try:
            yield
        finally:
            self._close_group()

    def begin_gesture(self, action_type: str, label: Optional[str] = None) -> None:
        """Opens a group that stays open across input events, for a gesture like a drag.

        Commits until `end_gesture` form one undo entry, and consecutive commits with the same `merge_target`
        coalesce. Callers must end the gesture on every exit path (release, tool deactivation). `undo`, `redo` and
        `clear` end an open gesture first. Beginning a gesture with a different `action_type` ends the open one;
        beginning one with the same `action_type` continues it, so repeated edits like typing can call this on each
        change. The entry is named as in `combining_actions`."""
        self._assert_idle(action_type)
        if self._gesture_open and self._gesture_type == action_type:
            return
        self.end_gesture()
        self._gesture_open = True
        self._gesture_type = action_type
        self._open_group(label or action_type)

    def end_gesture(self) -> None:
        """Closes the group opened by `begin_gesture`. Does nothing if no gesture is open."""
        if self._gesture_open:
            self._gesture_open = False
            self._close_group()

    def _open_group(self, text: str) -> None:
        if self._open_group_depth == 0:
            self._group_text = text
            self._group_started = False
        self._open_group_depth += 1

    def _close_group(self) -> None:
        self._open_group_depth -= 1
        if self._open_group_depth == 0 and self._group_started:
            self._group_started = False
            self._stack.endMacro()
            self._enforce_memory_limit()

    def undo(self) -> None:
        """Reverses the most recent action taken."""
        self.end_gesture()
        self._assert_idle('undo')
        if not self._stack.canUndo() or self.undo_count() == 0:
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

    def jump_to(self, undo_count: int) -> None:
        """Undoes or redoes until `undo_count` returns the given count, or as near to it as the history goes.

        An open gesture ends first, so its entry is one of the steps. If a step raises, the jump stops there."""
        self.end_gesture()
        self._jumping = True
        try:
            while self.undo_count() > max(undo_count, 0):
                self.undo()
            while self.undo_count() < undo_count and self.redo_count() > 0:
                self.redo()
        finally:
            self._jumping = False
            self.history_changed.emit()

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
        """Disconnects everything connected to the history signals. `AppServices.close` calls this.

        A connected slot that captures its owner keeps the owner alive for as long as the connection exists, which is
        as long as anything still holds this stack.
        """
        for signal, signature in ((self.undo_count_changed, 'undo_count_changed(int)'),
                                  (self.redo_count_changed, 'redo_count_changed(int)'),
                                  (self.clean_changed, 'clean_changed(bool)'),
                                  (self.history_trimmed, 'history_trimmed(int)'),
                                  (self.history_changed, 'history_changed()')):
            if self._signal_manager.receivers(SIGNAL(signature)) > 0:
                signal.disconnect()

    def _apply_undo_limit(self) -> None:
        # QUndoStack treats a limit of 0 as unlimited, so the smallest history is one entry.
        self._stack.setUndoLimit(max(self._app_config.get(AppConfig.MAX_UNDO), 1))

    def _released_count(self) -> int:
        """Returns the number of released entries at the bottom of the history."""
        count = 0
        while count < self._stack.count() and _is_released(self._stack.command(count)):
            count += 1
        return count

    def _enforce_memory_limit(self) -> None:
        """Releases the oldest entries until the history fits `AppConfig.UNDO_MEMORY_LIMIT`, keeping the newest one.

        Counts from the newest entry back, so a buffer stays counted for as long as any kept entry holds it.
        Runs only with no group open, after a commit has discarded the redo entries."""
        limit = self._app_config.get(AppConfig.UNDO_MEMORY_LIMIT) * 1024 * 1024
        first = self._released_count()
        last = self._stack.count() - 1
        index = self._stack.index()
        kept: dict[int, int] = {}
        total = 0
        first_kept = last + 1
        while first_kept > first:
            entry = _entry_buffers(self._stack.command(first_kept - 1), first_kept - 1 < index)
            added = {key: size for key, size in entry.items() if key not in kept}
            added_bytes = sum(added.values())
            if total + added_bytes > limit and first_kept <= last:
                break
            kept |= added
            total += added_bytes
            first_kept -= 1
        released = first_kept - first
        for i in range(first, first_kept):
            _release(self._stack.command(i))
        if released > 0:
            logger.info(f'Released {released} undo steps to stay under the {limit} byte undo memory limit, history'
                        f' now holds {total} bytes')
            self.history_trimmed.emit(released)
            self._emit_count_changes()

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
        if not self._jumping:
            self.history_changed.emit()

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


def _children(command: QUndoCommand) -> list[QUndoCommand]:
    """Returns a group entry's commands, or the entry itself when it isn't a group."""
    if command.childCount() == 0:
        return [command]
    return [command.child(i) for i in range(command.childCount())]


def _is_released(command: QUndoCommand) -> bool:
    return all(isinstance(child, _CallableCommand) and child.released for child in _children(command))


def _release(command: QUndoCommand) -> None:
    for child in _children(command):
        if isinstance(child, _CallableCommand):
            child.release()


def _entry_buffers(command: QUndoCommand, done: bool) -> dict[int, int]:
    """Returns the buffers a history entry holds while it is done or undone."""
    buffers: dict[int, int] = {}
    for child in _children(command):
        if isinstance(child, _CallableCommand):
            buffers |= child.done_buffers if done else child.undone_buffers
    return buffers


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
