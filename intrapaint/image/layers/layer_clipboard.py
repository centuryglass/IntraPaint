"""The copy buffer for layer content: copy, copy merged, cut and paste within an image.

`ImageStack` owns one `LayerClipboard` as `ImageStack.clipboard`, so copied content lasts as long as the image stack.
"""
from __future__ import annotations

from typing import Optional, TYPE_CHECKING
from weakref import ref

from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import clear_selected, get_layer_selection_mask, masked_layer_content
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.undo_actions import UndoAction
from intrapaint.util.visual.image_utils import (create_transparent_image, image_content_bounds,
                                                image_is_fully_transparent)

# `image_stack.py` imports this module, so this module and the ops modules it imports name `ImageStack` only in
# annotations:
if TYPE_CHECKING:
    from intrapaint.image.layers.image_stack import ImageStack

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.layer_clipboard'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


PASTE_LAYER_NAME = _tr('Paste layer')


class LayerClipboard:
    """Holds copied layer content with its placement, opacity and composite mode, and pastes it as new layers.

    The buffer is separate from the system clipboard. `AppController` puts copied images on the system clipboard too.
    """

    def __init__(self, image_stack: ImageStack) -> None:
        """Creates an empty clipboard for content from `image_stack`."""
        # The stack owns this object, so a strong reference back would form a cycle (`test/qt_cycles.py`):
        self._image_stack_ref = ref(image_stack)
        self._image: Optional[QImage] = None
        self._transform: Optional[QTransform] = None
        # Opacity and mode for the pasted layer. Group copies hold rendered pixels, so theirs are already applied.
        self._layer_properties: tuple[float, CompositeMode] = (1.0, CompositeMode.NORMAL)

    def copy_selected(self, layer: Optional[Layer] = None, mask: Optional[QImage] = None) -> QImage:
        """Returns the image content within a layer that's covered by the mask, saving it in the copy buffer.

        The copy buffer also keeps the layer's opacity and composite mode for paste to apply. A layer group's image is
        its rendered content, so a group copy keeps neither. A group with no content leaves the buffer unchanged and
        returns a null image.

        Parameters
        ----------
            layer: Layer | None, default=None
                The layer object to copy. If None, the active layer is used.
            mask: QImage | None, default=None
                The mask image to apply to the un-transformed layer image. If None, use selection layer content
                transformed to local layer coordinates
        """
        if layer is None:
            layer = self._image_stack.active_layer
        if mask is None:
            mask = get_layer_selection_mask(self._image_stack, layer)
        image, transform = masked_layer_content(layer, mask)
        if image.isNull():
            return image
        self._store_layer_content(layer, image, transform)
        return image

    def copy_merged(self) -> Optional[QImage]:
        """Returns the visible layers' combined content within the selection, saving it in the copy buffer.

        With nothing selected, the whole image is copied. Hidden layers are left out. Paste applies the default
        opacity and composite mode. Returns None when the copied region has no visible content.
        """
        image_stack = self._image_stack
        selection_layer = image_stack.selection_layer
        if selection_layer.is_empty():
            image = image_stack.qimage().copy()
            origin = QPoint(0, 0)
        else:
            # The copy and its mask cover only the selected part of the layer stack:
            stack_bounds = image_stack.layer_stack.bounds
            selected_bounds = selection_layer.get_content_bounds().intersected(stack_bounds)
            if selected_bounds.isEmpty():
                return None
            origin = selected_bounds.topLeft()
            image = image_stack.qimage(crop_to_image=False).copy(selected_bounds.translated(-stack_bounds.topLeft()))
            mask = create_transparent_image(image.size())
            local_bounds = selection_layer.local_content_bounds()
            painter = QPainter(mask)
            painter.setTransform(QTransform.fromTranslate(local_bounds.x(), local_bounds.y())
                                 * selection_layer.transform * QTransform.fromTranslate(-origin.x(), -origin.y()))
            painter.drawImage(0, 0, selection_layer.cropped_image_content(local_bounds))
            painter.end()
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.drawImage(0, 0, mask)
            painter.end()
        if image_is_fully_transparent(image):
            return None
        content_bounds = image_content_bounds(image)
        if content_bounds.size() != image.size():
            image = image.copy(content_bounds)
        self._image = image
        self._transform = QTransform.fromTranslate(origin.x() + content_bounds.x(), origin.y() + content_bounds.y())
        self._layer_properties = (1.0, CompositeMode.NORMAL)
        return image

    def cut_selected(self, layer: Optional[Layer] = None) -> Optional[QImage]:
        """Clears a layer's selected content as one undo step, saves it in the copy buffer, and returns it.

        Uses the active layer if `layer` is None. When `clear_selected` refuses, the copy buffer keeps its earlier
        content and this returns None. A non-destructive layer with no selected content is left unchanged, and this
        returns None after saving the empty content. A group with no content leaves the copy buffer unchanged and
        returns None.
        """
        if layer is None:
            layer = self._image_stack.active_layer
        image, transform = masked_layer_content(layer, get_layer_selection_mask(self._image_stack, layer))
        if not clear_selected(self._image_stack, layer):
            return None
        if image.isNull():
            return None
        self._store_layer_content(layer, image, transform)
        if isinstance(layer, NonDestructiveLayer) and image_is_fully_transparent(image):
            return None
        return image

    def paste(self) -> None:
        """If the copy buffer contains image data, paste it into a new layer with the copied layer's opacity and
        composite mode."""
        if self._image is None:
            return
        image_stack = self._image_stack
        with image_stack.undo_stack.combining_actions(UndoAction.PASTE):
            new_layer = image_stack.create_layer(PASTE_LAYER_NAME, self._image.copy(), transform=self._transform)
            opacity, mode = self._layer_properties
            new_layer.set_opacity(opacity)
            new_layer.set_composition_mode(mode)
            image_stack.activate_layer_as_undo_step(new_layer)

    def paste_image(self, image: QImage, transform: Optional[QTransform] = None) -> None:
        """Creates a new layer from image content that didn't come from the copy buffer, and makes it active.

        The layer keeps the default opacity and composite mode; `transform` decides where the image sits.
        """
        image_stack = self._image_stack
        with image_stack.undo_stack.combining_actions(UndoAction.PASTE):
            new_layer = image_stack.create_layer(PASTE_LAYER_NAME, image, transform=transform)
            image_stack.activate_layer_as_undo_step(new_layer)

    @property
    def _image_stack(self) -> ImageStack:
        image_stack = self._image_stack_ref()
        assert image_stack is not None, 'A LayerClipboard outlived its ImageStack'
        return image_stack

    def _store_layer_content(self, layer: Layer, image: QImage, transform: QTransform) -> None:
        """Saves content copied from a layer, with the layer's opacity and composite mode unless it is a group."""
        self._image = image
        self._transform = transform
        if isinstance(layer, LayerGroup):
            self._layer_properties = (1.0, CompositeMode.NORMAL)
        else:
            self._layer_properties = (layer.opacity, layer.composition_mode)
