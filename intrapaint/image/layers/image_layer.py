"""Manages an edited image layer."""
from collections.abc import Generator
from contextlib import contextmanager
from typing import Optional, Any

import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, QSize, QPoint, Signal, QObject, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QApplication

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack
from intrapaint.util.visual.image_utils import (image_content_bounds, create_transparent_image,
                                                image_data_as_numpy_8bit, image_data_as_numpy_8bit_readonly,
                                                numpy_intersect, numpy_bounds_index, numpy_source_over_composition)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.image_layer'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


CROP_LAYER_ERROR_TITLE = _tr('Layer cropping failed')
CROP_LAYER_ERROR_MESSAGE_NO_CONTENT = _tr('Layer has no image content.')
CROP_LAYER_ERROR_MESSAGE_ALREADY_CONTENT_CROPPED = _tr('Layer is already cropped to fit image content.')
CROP_LAYER_ERROR_MESSAGE_SELECTION_EMPTY = _tr('No layer content is selected.')
CROP_LAYER_ERROR_MESSAGE_SELECTION_FULL = _tr('Selection contains the entire layer.')


class ImageLayer(TransformLayer):
    """Represents an edited image layer."""

    alpha_lock_changed = Signal(QObject, bool)

    def __init__(self, image_data: QImage | QSize, name: str, undo_stack: UndoStack):
        """
        Initializes a new layer with image data.

        Parameters
        ----------
        image_data: PIL Image or QImage or QSize
            Initial image data, or size of initial transparent image to create.
        name: str
            Name string to assign to this layer.
        undo_stack: UndoStack
            The history this layer records its changes in.
        """
        super().__init__(name, undo_stack)
        self._image = QImage()
        if isinstance(image_data, QImage):
            self.set_image(image_data)
        elif isinstance(image_data, QSize):
            self._set_blank(image_data)
        else:
            raise TypeError(f'Invalid layer image data: {image_data}')
        self._alpha_locked = False

    @property
    def alpha_locked(self) -> bool:
        """Return whether changes to transparent content in this layer are blocked."""
        return self._alpha_locked

    @alpha_locked.setter
    def alpha_locked(self, lock: bool) -> None:
        if lock == self._alpha_locked:
            return

        def _update_lock(locked=lock) -> None:
            self._alpha_locked = locked
            self.alpha_lock_changed.emit(self, locked)

        def _undo(locked=not lock) -> None:
            self._alpha_locked = locked
            self.alpha_lock_changed.emit(self, locked)

        self.undo_stack.commit_action(_update_lock, _undo, UndoAction.LAYER_ALPHA_LOCKED)

    @contextmanager
    def with_alpha_lock_disabled(self) -> Generator[None, None, None]:
        """Temporarily disables transparency locking while the context is held."""
        alpha_lock_state = self._alpha_locked
        self._alpha_locked = False
        yield
        self._alpha_locked = alpha_lock_state

    def get_qimage(self) -> QImage:
        """Return layer image data as an ARGB32 formatted QImage."""
        return self._image

    def set_qimage(self, image: QImage) -> None:
        """Replaces the layer's QImage content, sharing the new image's data until either one is written."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        initial_image = self._image
        self._image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self._handle_content_change(self._image, initial_image)
        if self.size != image.size():
            self.set_size(image.size())

    # LAYER/IMAGE FUNCTIONS:

    def copy(self) -> 'ImageLayer':
        """Creates a copy of this layer."""
        layer = ImageLayer(self._image, self.name + ' copy', self.undo_stack)
        layer.set_opacity(self.opacity)
        layer.set_visible(self.visible)
        layer.set_composition_mode(self.composition_mode)
        layer.set_transform(self.transform)
        return layer

    def _image_prop_setter(self, new_image: QImage | tuple[QImage, QPoint]) -> None:
        """Replaces the layer's QImage content.  Unlike other setters, subsequent changes won't be combined in the
           undo history."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        if isinstance(new_image, tuple):
            new_image, offset = new_image
            undo_offset = None if offset is None else -offset
        else:
            offset = None
            undo_offset = None
        # Converting first lets redo share its data with the layer. It also gives redo its own QImage, so the caller can
        # keep editing the one it passed in.
        new_image = new_image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        last_image = self._undo_snapshot()

        def _update_image(img=new_image, off=offset) -> None:
            self.set_image(img, off)

        def _undo_image(img=last_image, off=undo_offset) -> None:
            self._restore_snapshot(img, off)

        buffers = held_buffers(last_image, new_image)
        self.undo_stack.commit_action(_update_image, _undo_image, UndoAction.LAYER_IMAGE, done_buffers=buffers,
                                      undone_buffers=buffers)

    def set_image(self, new_image: QImage, offset: Optional[QPoint] = None) -> None:
        """Updates the layer image."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        assert not new_image.isNull()
        size_changed = new_image.size() != self._size
        if size_changed:
            new_size = new_image.size()
            self.set_size(new_size)
        if offset is not None and not offset.isNull():
            transform = self.transform
            transform.translate(offset.x(), offset.y())
            self.set_transform(transform)
        self.set_qimage(new_image)
        self._pixmap.invalidate()
        self.signal_content_changed(self.bounds)

    @contextmanager
    def borrow_image(self, change_bounds: Optional[QRect] = None) -> Generator[Optional[QImage], None, None]:
        """Provides direct access to the image for editing, automatically marking it as changed when complete."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        if change_bounds is None or change_bounds.isEmpty():
            change_bounds = self.bounds
        if not self.bounds.contains(change_bounds):
            raise ValueError(f'Change bounds {change_bounds} not within layer bounds {self.bounds}')

        initial_bounds_content = self._content_copy(change_bounds)
        try:
            yield self._borrow_target(change_bounds)
        finally:
            self._commit_borrowed(change_bounds)
            self.invalidate_pixmap()
            self._handle_content_change(self._image, initial_bounds_content, change_bounds)
            updated_content = self._content_copy(change_bounds)

            def _apply(c: QImage = updated_content, b: QRect = change_bounds) -> None:
                self._apply_borrowed_content(c, b)

            def _undo(c: QImage = initial_bounds_content, b: QRect = change_bounds) -> None:
                self._apply_borrowed_content(c, b)
                self.signal_content_changed(change_bounds)

            buffers = held_buffers(initial_bounds_content, updated_content)
            self.undo_stack.commit_action(_apply, _undo, UndoAction.LAYER_IMAGE_REGION, skip_initial_call=True,
                                          done_buffers=buffers, undone_buffers=buffers)

            self.signal_content_changed(change_bounds)

    def _undo_snapshot(self) -> object:
        """Returns a copy of the layer content to keep in undo history or saved state, in any form `_restore_snapshot`
        accepts."""
        return self.image

    def _set_blank(self, size: QSize) -> None:
        """Replaces the layer content with transparency at size, without recording undo history."""
        self.set_image(create_transparent_image(size))

    def _restore_snapshot(self, snapshot: object, offset: Optional[QPoint] = None) -> None:
        """Puts back content from `_undo_snapshot`, moving the layer by offset as `set_image` does."""
        assert isinstance(snapshot, QImage)
        self.set_image(snapshot, offset)

    def _content_copy(self, bounds: QRect) -> QImage:
        """Returns the layer content within bounds as an ARGB32_Premultiplied image, for undo history."""
        return self._image.copy(bounds)

    def _borrow_target(self, change_bounds: QRect) -> QImage:  # pylint: disable=unused-argument
        """Returns the image `borrow_image` hands out. Only change_bounds is read back afterwards."""
        return self._image

    def _commit_borrowed(self, change_bounds: QRect) -> None:
        """Called when a borrow ends, before change handling. Layers that borrow a copy copy changes back here."""

    def _apply_borrowed_content(self, content: QImage, bounds: QRect) -> None:
        """Replaces the layer content within bounds, as done when redoing or undoing a borrowed edit."""
        initial_bounds_content = self._image.copy(bounds)
        np_layer_image = numpy_bounds_index(image_data_as_numpy_8bit(self._image), bounds)
        np.copyto(np_layer_image, image_data_as_numpy_8bit_readonly(content))
        self.invalidate_pixmap()
        self._handle_content_change(self._image, initial_bounds_content, bounds)
        self.signal_content_changed(bounds)

    def adjust_local_bounds(self, relative_bounds: QRect, register_to_undo_history: bool = True) -> None:
        """Changes local image bounds, cropping or extending the layer image.

        - All image content within the new bounds will remain at the same position and scale within the image.
        - Content outside the bounds will be removed.
        - Areas where the bounds don't intersect with the existing image will be filled with transparency.
        - The top-left position of layer.local_bounds will *not* change. If the new bounds do not have the same
          top left point, the layer translation will be adjusted.

        Parameters:
        ----------
        new_bounds: QRect
            The area the layer should occupy. This is relative to the local coordinate system, i.e. transformations
            do not apply.
        register_to_undo_history: bool, default=True
            Whether the resize operation should be registered to the undo history.
        """
        new_image = create_transparent_image(relative_bounds.size())
        painter = QPainter(new_image)
        painter.drawImage(-relative_bounds.x(), -relative_bounds.y(), self._image)
        painter.end()
        offset = relative_bounds.topLeft()
        if register_to_undo_history:
            source_image = self._undo_snapshot()
            source_offset = -offset

            def _resize(img=new_image, off=offset):
                self.set_image(img, off)

            def _restore(img=source_image, off=source_offset):
                self._restore_snapshot(img, off)

            buffers = held_buffers(source_image, new_image)
            self.undo_stack.commit_action(_resize, _restore, UndoAction.LAYER_BOUNDS, done_buffers=buffers,
                                          undone_buffers=buffers)
        else:
            self.set_image(new_image, offset)

    def apply_transform(self) -> None:
        """Replace the image with the transformed image, setting the transform to one with only translation."""
        image, transform = self.transformed_image()
        if transform != self.transform:
            self.set_image(image)
            self.set_transform(transform)

    def insert_image_content(
            self,
            image_data: Image.Image | QImage | QPixmap,
            bounds_rect: QRect,
            composition_mode: QPainter.CompositionMode = QPainter.CompositionMode.CompositionMode_Source,
            register_to_undo_history: bool = True) -> None:
        """
        Replaces the contents of an area within the image with new image content.

        Parameters
        ----------
        image_data: QImage
            Image data to draw into the layer. If the size of the image doesn't match the size of the
            bounds_rect, it will be scaled to fit.
        bounds_rect: QRect
            Area where image data will be inserted. if this is not fully contained within the layer bounds, the layer
            bounds will be extended.
        composition_mode: QPainter.CompositionMode, default=Source
            Mode used to insert image content. Default behavior is for the new image content to completely replace the
            old content.
        register_to_undo_history: bool, default=True
            Whether the change should be saved to the undo history.
        """
        assert isinstance(image_data, QImage)
        assert isinstance(bounds_rect, QRect)
        layer_bounds = self.bounds
        if self.alpha_locked and not layer_bounds.contains(bounds_rect):
            # Alpha lock keeps everything outside the layer transparent, so only the overlap can change.
            if image_data.size() != bounds_rect.size():
                image_data = image_data.scaled(bounds_rect.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)
            overlap = layer_bounds.intersected(bounds_rect)
            if overlap.isEmpty():
                return
            image_data = image_data.copy(overlap.translated(-bounds_rect.topLeft()))
            bounds_rect = overlap
        if not layer_bounds.contains(bounds_rect):
            merged_bounds = layer_bounds.united(bounds_rect)
            updated_image = create_transparent_image(merged_bounds.size())
            painter = QPainter(updated_image)
            painter.drawImage(layer_bounds.topLeft() - merged_bounds.topLeft(), self.get_qimage())
            painter.end()
            offset = QPoint()
            if merged_bounds.left() < layer_bounds.left():
                offset.setX(merged_bounds.left() - layer_bounds.left())
            if merged_bounds.top() < layer_bounds.top():
                offset.setY(merged_bounds.top() - layer_bounds.top())
            bounds_rect = QRect(bounds_rect.topLeft() - merged_bounds.topLeft(), bounds_rect.size())
            assert QRect(QPoint(), updated_image.size()).contains(bounds_rect), (f'{bounds_rect} not contained within'
                                                                                 f' {updated_image.size()} image')
        elif register_to_undo_history:
            # Used instead of self.image to ensure post-processing is restricted to the change bounds:
            with self.borrow_image(bounds_rect) as layer_image:
                layer_painter = QPainter(layer_image)
                layer_painter.setCompositionMode(composition_mode)
                layer_painter.drawImage(bounds_rect, image_data)
                layer_painter.end()
            return
        else:
            updated_image = self.image
            offset = None
        painter = QPainter(updated_image)
        painter.setCompositionMode(composition_mode)
        painter.drawImage(bounds_rect, image_data)
        painter.end()
        if register_to_undo_history:
            self.image = (updated_image, offset)
        else:
            self.set_image(updated_image, offset)

    def clear(self, save_to_undo_history: bool = True):
        """Replaces all image content with transparency."""
        cleared_image = create_transparent_image(self.size)
        if save_to_undo_history:
            self.image = cleared_image
        else:
            self.set_image(cleared_image)

    def set_alpha_locked(self, locked: bool) -> None:
        """Locks or unlocks layer alpha content."""
        if locked != self._alpha_locked:
            self._alpha_locked = locked
            self.alpha_lock_changed.emit(self, locked)

    def _handle_content_change(self, image: QImage, last_bounds_content: QImage,
                               change_bounds: Optional[QRect] = None) -> None:
        """Preserve alpha channel if alpha is locked. Child classes should override to handle changes that they need to
         make before sending update signals.

        last_bounds_content holds the content of change_bounds before the change. With change_bounds None, it holds
        the whole previous image, aligned with the new one at the top left.
        """
        if not hasattr(self, 'alpha_locked'):
            return
        # Don't apply the alpha lock on undo, if it was applied initially there should be no need.
        if self.alpha_locked and not self.undo_stack.undo_in_progress:
            np_source = image_data_as_numpy_8bit_readonly(last_bounds_content)
            np_dst = image_data_as_numpy_8bit(image)
            if change_bounds is not None and change_bounds != image.rect():
                np_dst = numpy_bounds_index(np_dst, change_bounds)
            source_intersect, dst_intersect = numpy_intersect(np_source, np_dst)
            if source_intersect is None or dst_intersect is None:
                return
            numpy_source_over_composition(source_intersect, dst_intersect)

    def crop_to_bounds(self, bounds: QRect, show_warnings: bool = True) -> None:
        """Crop the layer to a bounding rectangle."""
        full_bounds = QRect(QPoint(), self.size)
        bounds = bounds.intersected(full_bounds)
        if bounds.isNull():
            if show_warnings:
                show_error_dialog(None, CROP_LAYER_ERROR_TITLE, CROP_LAYER_ERROR_MESSAGE_SELECTION_EMPTY)
        elif bounds.size() == full_bounds.size():
            if show_warnings:
                show_error_dialog(None, CROP_LAYER_ERROR_TITLE, CROP_LAYER_ERROR_MESSAGE_SELECTION_FULL)
        else:
            full_image = self._undo_snapshot()
            cropped_image = self._content_copy(bounds)
            transform = self.transform
            crop_transform = QTransform(transform)
            crop_transform.translate(float(bounds.x()), float(bounds.y()))

            def _do_crop(img=cropped_image, matrix=crop_transform):
                with self.with_alpha_lock_disabled():
                    self.set_image(img)
                    self.set_transform(matrix)

            def _undo_crop(img=full_image, matrix=transform):
                with self.with_alpha_lock_disabled():
                    self._restore_snapshot(img)
                    self.set_transform(matrix)

            buffers = held_buffers(full_image, cropped_image)
            self.undo_stack.commit_action(_do_crop, _undo_crop, UndoAction.CROP_LAYER_TO_CONTENT, done_buffers=buffers,
                                          undone_buffers=buffers)

    def crop_to_content(self, show_warnings: bool = True):
        """Crops the layer to remove transparent areas."""
        full_bounds = QRect(QPoint(), self.size)
        cropped_bounds = image_content_bounds(self.get_qimage())
        if cropped_bounds.isNull():
            if show_warnings:
                show_error_dialog(None, CROP_LAYER_ERROR_TITLE, CROP_LAYER_ERROR_MESSAGE_NO_CONTENT)
        elif cropped_bounds.size() == full_bounds.size():
            if show_warnings:
                show_error_dialog(None, CROP_LAYER_ERROR_TITLE, CROP_LAYER_ERROR_MESSAGE_ALREADY_CONTENT_CROPPED)
        else:
            self.crop_to_bounds(cropped_bounds, False)

    def cut_masked(self, image_mask: QImage) -> None:
        """Clear the contents of an area in the parent image."""
        layer_image = self.image
        assert image_mask.size() == layer_image.size(), 'Mask should be pre-converted to image size'
        painter = QPainter(layer_image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        painter.drawImage(self.bounds, image_mask)
        painter.end()
        self.image = layer_image

    def save_state(self) -> Any:
        """Export the current layer state, so it can be restored later."""
        return ImageLayerState(self.name,
                               self.visible,
                               self.opacity,
                               self.composition_mode,
                               self.transform,
                               self._undo_snapshot(),
                               self.locked,
                               self.alpha_locked)

    def restore_state(self, saved_state: Any) -> None:
        """Restore the layer state from a previous saved state."""
        assert isinstance(saved_state, ImageLayerState)
        with self.with_alpha_lock_disabled():
            self.set_name(saved_state.name)
            self.set_visible(saved_state.visible)
            self.set_opacity(saved_state.opacity)
            self.set_composition_mode(saved_state.mode)
            self.set_transform(saved_state.transform)
            self._restore_snapshot(saved_state.image)
            self.set_alpha_locked(saved_state.alpha_locked)
            self.set_locked(saved_state.locked)

    # INTERNAL:


class ImageLayerState:
    """Preserves a copy of an image layer's state."""

    def __init__(self, name: str, visible: bool, opacity: float, mode: CompositeMode,
                 transform: QTransform, image: object, locked: bool, alpha_locked: bool) -> None:
        self.name = name
        self.visible = visible
        self.opacity = opacity
        self.mode = mode
        self.transform = transform
        self.image = image
        self.locked = locked
        self.alpha_locked = alpha_locked
