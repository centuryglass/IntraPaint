"""Context pins: image-space points that stretch the inpainting crop without being inpainted.

`ImageStack` owns one `ContextPins`. Pins are never written to image files. `image_stack_queries.selection_gen_area`
reads them, and they only count while some of the generation area is selected.
"""
from PySide6.QtCore import QObject, QPoint, QRect, QSize, Signal
from PySide6.QtGui import QTransform

from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack, UndoStackRef
from intrapaint.util.visual.geometry_utils import map_pixel


class ContextPins(QObject):
    """An ordered list of unique image-space points, with undoable changes and a signal on each change.

    It is a `CanvasFollower`: canvas geometry changes move each pin with its pixel, and drop pins that leave the canvas.
    """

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
                                         UndoAction.CONTEXT_PINS)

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
                                         UndoAction.CONTEXT_PINS, skip_initial_call=True)

    def add(self, pin: QPoint) -> None:
        """Adds a pin at an image coordinate, as an undoable action."""
        self.set_points([*self._points, pin])

    def remove(self, pin: QPoint) -> None:
        """Removes the pin at an image coordinate, as an undoable action."""
        self.set_points([existing for existing in self._points if existing != pin])

    def clear(self, save_to_undo_history: bool = True) -> None:
        """Removes all pins."""
        self.set_points([], save_to_undo_history)

    def save_canvas_state(self) -> object:
        """Returns a copy of the pin list, for `CanvasFollower`."""
        return self.points

    def restore_canvas_state(self, state: object) -> None:
        """Restores a pin list from `save_canvas_state`, for `CanvasFollower`."""
        assert isinstance(state, list)
        self.set_points(state, False)

    def canvas_transformed(self, transform: QTransform, new_bounds: QRect) -> None:
        """Moves each pin with its pixel (`map_pixel`), dropping pins outside new_bounds."""
        mapped = [map_pixel(pin, transform) for pin in self._points]
        self.set_points([pin for pin in mapped if new_bounds.contains(pin)], False)

    # The protocol's signature; pins don't depend on the new size:
    def canvas_reset(self, new_size: QSize) -> None:  # pylint: disable=unused-argument
        """Removes all pins, for `CanvasFollower`."""
        self.clear(False)

    def _apply(self, points: list[QPoint]) -> None:
        self._points = [QPoint(pin) for pin in points]
        self.changed.emit(self.points)
