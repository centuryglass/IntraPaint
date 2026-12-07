"""Interface for performing drawing operations on an image layer."""
import time
from typing import Optional, TypeVar, Callable
from weakref import WeakSet

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage

from intrapaint.image.brush.sample_source import SampleSource
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.util.shared_text import (ERROR_MESSAGE_LAYER_NONE, ERROR_MESSAGE_LAYER_HIDDEN,
                                  ERROR_MESSAGE_LAYER_GROUP_HIDDEN, ERROR_MESSAGE_LAYER_LOCKED,
                                  ERROR_MESSAGE_EMPTY_MASK, ERROR_TITLE_EDIT_FAILED, ERROR_MESSAGE_LAYER_GROUP_LOCKED,
                                  LOCK_ERROR_MESSAGES)
from intrapaint.util.visual.image_utils import image_is_fully_transparent
from intrapaint.util.rich_text import rich_text_format

# Longest a mid-stroke draw should block the event loop. Input left over is drawn on the next event loop pass, so the
# window can repaint and take input during a long stroke.
MAX_DRAW_SECONDS = 0.025

InputT = TypeVar('InputT')


def draw_buffered_input(input_buffer: list[InputT], count_per_draw: int, stroke_ended: bool,
                        draw: Callable[[list[InputT]], None], buffer_timer: QTimer) -> int:
    """Draws input from the front of a brush's input buffer and removes it, returning the count to draw next time.

    Mid-stroke, this draws `count_per_draw` items, sets the returned count so a draw takes about MAX_DRAW_SECONDS, and
    restarts `buffer_timer` with no delay if input remains. Once the stroke has ended, it draws all buffered input.
    """
    count = len(input_buffer) if stroke_ended else min(len(input_buffer), count_per_draw)
    start_time = time.perf_counter()
    draw(input_buffer[:count])
    del input_buffer[:count]
    if stroke_ended:
        return count_per_draw
    elapsed = max(time.perf_counter() - start_time, 1e-6)
    if len(input_buffer) > 0:
        buffer_timer.start(0)
    return max(1, int(count * MAX_DRAW_SECONDS / elapsed))


class LayerBrush:
    """Draws content to an image layer."""

    # Brushes between `start_stroke` and `end_stroke`. A stroke's content isn't in its layer's image until it ends.
    _drawing_brushes: WeakSet['LayerBrush'] = WeakSet()

    @staticmethod
    def any_stroke_in_progress() -> bool:
        """Returns whether any brush is in the middle of a stroke."""
        return len(LayerBrush._drawing_brushes) > 0

    def __init__(self, layer: Optional[ImageLayer] = None) -> None:
        self._layer: Optional[ImageLayer] = None
        self._mask: Optional[QImage] = None
        self._eraser = False
        self._color = QColor(0, 0, 0)
        self._brush_size = 1
        self._drawing = False
        self._sample_source: Optional[SampleSource] = None
        if layer is not None:
            self.connect_to_layer(layer)

    def connect_to_layer(self, new_layer: Optional[ImageLayer]):
        """Disconnects from the current layer, and connects to a new one."""
        assert new_layer is None or isinstance(new_layer, ImageLayer)
        if self._drawing:
            self.end_stroke()
        self._layer = new_layer

    @property
    def eraser(self) -> bool:
        """Returns whether the brush is acting as an eraser."""
        return self._eraser

    @eraser.setter
    def eraser(self, should_erase: bool) -> None:
        """Sets whether the active brush should work as an eraser."""
        self._set_is_eraser(should_erase)

    @property
    def brush_size(self) -> int:
        """Gets the current brush size."""
        return self._brush_size

    @brush_size.setter
    def brush_size(self, size: int):
        """Sets the base brush size.

        Parameters
        ----------
        size : int
            Base brush blot diameter in pixels.
        """
        self._set_brush_size(size)

    @property
    def brush_color(self) -> QColor:
        """Returns the current brush color."""
        return self._color

    @brush_color.setter
    def brush_color(self, new_color: QColor) -> None:
        """Updates the active brush color."""
        self._set_brush_color(new_color)

    @property
    def drawing(self) -> bool:
        """Returns whether the stroke is still in-progress."""
        return self._drawing

    @property
    def layer(self) -> Optional[ImageLayer]:
        """Returns the active ImageLayer, or None if no ImageLayer is active."""
        return self._layer

    @property
    def sample_source(self) -> Optional[SampleSource]:
        """Where brushes that copy image content read it from. None means the brush's own layer.

        Each stroke takes a new snapshot from the source when it starts. A source set mid-stroke snapshots at once.
        """
        return self._sample_source

    @sample_source.setter
    def sample_source(self, source: Optional[SampleSource]) -> None:
        self._sample_source = source
        if source is not None and self._drawing and self._layer is not None:
            source.snapshot(self._layer)

    @property
    def input_mask(self) -> Optional[QImage]:
        """Access the optional input mask image."""
        return self._mask

    def start_stroke(self) -> None:
        """Signals the start of a brush stroke, to be called once whenever user input starts or resumes."""
        if self._layer is None or not self._layer.shown or self._layer.locked or self._layer.parent_locked:
            return
        if self._drawing:
            self.end_stroke()
        self._drawing = True
        LayerBrush._drawing_brushes.add(self)
        if self._sample_source is not None:
            self._sample_source.snapshot(self._layer)

    def stroke_to(self, x: float, y: float, pressure: Optional[float], x_tilt: Optional[float],
                  y_tilt: Optional[float]) -> None:
        """Continue a brush stroke with optional tablet inputs."""
        error_message: Optional[str] = None
        if self._layer is None:
            error_message = ERROR_MESSAGE_LAYER_NONE
        elif not self._layer.visible:
            error_message = ERROR_MESSAGE_LAYER_HIDDEN
        elif (hidden_parent := self._layer.hidden_parent) is not None:
            error_message = rich_text_format(ERROR_MESSAGE_LAYER_GROUP_HIDDEN, group_name=hidden_parent.name)
        elif self._layer.locked:
            error_message = ERROR_MESSAGE_LAYER_LOCKED
        elif self._layer.parent_locked:
            error_message = ERROR_MESSAGE_LAYER_GROUP_LOCKED
        elif self._mask is not None:
            if image_is_fully_transparent(self._mask):
                error_message = ERROR_MESSAGE_EMPTY_MASK
        if error_message is not None:
            show_error_dialog(None, ERROR_TITLE_EDIT_FAILED, error_message,
                              signal=error_message in LOCK_ERROR_MESSAGES)
            return
        if not self._drawing:
            self.start_stroke()
        self._draw(x, y, pressure, x_tilt, y_tilt)

    def end_stroke(self) -> None:
        """Finishes a brush stroke, copying it back to the layer."""
        self._drawing = False
        LayerBrush._drawing_brushes.discard(self)

    def set_input_mask(self, mask_image: Optional[QImage]) -> None:
        """Sets a mask image, restricting brush changes to areas covered by non-transparent mask areas"""
        self._mask = mask_image

    def _set_brush_size(self, new_size: int) -> None:
        self._brush_size = new_size

    def _set_brush_color(self, new_color: QColor) -> None:
        """Updates the brush color."""
        self._color = new_color

    def _set_is_eraser(self, should_erase: bool) -> None:
        """Sets whether the active brush should work as an eraser."""
        self._eraser = should_erase

    def _draw(self, x: float, y: float, pressure: Optional[float], x_tilt: Optional[float],
              y_tilt: Optional[float]) -> None:
        """Use active settings to use the brush with the given inputs."""
        raise NotImplementedError()
