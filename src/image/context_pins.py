"""Context pins: image-space points that stretch the inpainting crop without being inpainted.

`ImageStack` owns one `ContextPins`. Pins are never written to image files. `image_stack_queries.selection_gen_area`
reads them, and they only count while some of the generation area is selected.
"""
from PySide6.QtCore import QObject, QPoint, Signal

from src.undo_stack import UndoStack, UndoStackRef


class ContextPins(QObject):
    """An ordered list of unique image-space points, with undoable changes and a signal on each change."""

    changed = Signal(list)

    def __init__(self, undo_stack: UndoStack) -> None:
        super().__init__()
        self._undo_stack = UndoStackRef(undo_stack)
        self._points: list[QPoint] = []

    @property
    def points(self) -> list[QPoint]:
        """Returns a copy of the pin list, in image coordinates."""
        return [QPoint(pin) for pin in self._points]

    def set_points(self, points: list[QPoint], save_to_undo_history: bool = True) -> None:
        """Replaces all pins, dropping duplicates."""
        new_points: list[QPoint] = []
        for pin in points:
            if pin not in new_points:
                new_points.append(QPoint(pin))
        if new_points == self._points:
            return
        if not save_to_undo_history:
            self._apply(new_points)
            return
        last_points = self.points
        self._undo_stack().commit_action(lambda: self._apply(new_points), lambda: self._apply(last_points),
                                         'ContextPins.set_points')

    def record_change(self, previous_points: list[QPoint]) -> None:
        """Adds one undo step from previous_points to the current pins, which are already applied.

        Used after a series of `set_points(..., False)` calls, such as a pin drag, so the whole series undoes at once.
        Does nothing if the pins match previous_points.
        """
        current_points = self.points
        if current_points == previous_points:
            return
        last_points = [QPoint(pin) for pin in previous_points]
        self._undo_stack().commit_action(lambda: self._apply(current_points), lambda: self._apply(last_points),
                                         'ContextPins.set_points', skip_initial_call=True)

    def add(self, pin: QPoint) -> None:
        """Adds a pin at an image coordinate, as an undoable action."""
        self.set_points([*self._points, pin])

    def remove(self, pin: QPoint) -> None:
        """Removes the pin at an image coordinate, as an undoable action."""
        self.set_points([existing for existing in self._points if existing != pin])

    def clear(self, save_to_undo_history: bool = True) -> None:
        """Removes all pins."""
        self.set_points([], save_to_undo_history)

    def _apply(self, points: list[QPoint]) -> None:
        self._points = [QPoint(pin) for pin in points]
        self.changed.emit(self.points)
