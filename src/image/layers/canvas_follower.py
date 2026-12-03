"""The CanvasFollower protocol: objects outside the layer tree that move with every canvas geometry change.

`ImageStack` keeps the followers in order (`add_canvas_follower`), and `canvas_ops` applies each geometry change to all
of them inside the operation's undo action. A follower holds no reference to the stack.
"""
from typing import Protocol

from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QTransform


class CanvasFollower(Protocol):
    """An object that keeps image-space content in step with the canvas.

    None of these methods record undo steps: the geometry operation that calls them owns the undo action.
    """

    def save_canvas_state(self) -> object:
        """Returns a snapshot that `restore_canvas_state` can return to after a geometry change."""

    def restore_canvas_state(self, state: object) -> None:
        """Returns to a snapshot from `save_canvas_state`."""

    def canvas_transformed(self, transform: QTransform, new_bounds: QRect) -> None:
        """Moves content through a transformation from old to new image coordinates.

        The canvas is now new_bounds, at the origin. Content outside it may be dropped. Redo calls this again after
        `restore_canvas_state`, so the result depends only on the follower's state and the arguments.
        """

    def canvas_reset(self, new_size: QSize) -> None:
        """Clears the content for a newly loaded image of new_size."""
