"""Operations that change canvas geometry: resize, crop, scale, flip, rotate and transform.

Each function takes the `ImageStack` first, acts only through its public members, and commits each change as one undo
step.
"""
from __future__ import annotations

import math
from typing import Optional, TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QSize, QPoint, QPointF, QRect, QRectF
from PySide6.QtGui import QTransform, QPolygonF
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.image.layers.canvas_follower import CanvasFollower
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_resize_mode import LayerResizeMode
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.modal_utils import show_error_dialog, show_warning_dialog
from intrapaint.undo_actions import UndoAction
from intrapaint.util.rich_text import escape_rich_text
from intrapaint.util.visual.geometry_utils import map_rect_precise, transform_is_axis_aligned, \
    transform_needs_smooth_sampling
from intrapaint.util.visual.pil_image_utils import pil_image_resized

# `image_stack.py` imports `layer_clipboard.py`, which imports this module through `layer_content_ops.py`, so
# `ImageStack` appears only in annotations:
if TYPE_CHECKING:
    from intrapaint.image.layers.image_stack import ImageStack

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.canvas_ops'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ERROR_TITLE_RESIZE_FAILED = _tr('Resizing image canvas failed')
ERROR_TITLE_IMAGE_SCALE_FAILED = _tr('Image scaling failed')
ACTION_NAME_RESIZE_IMAGE_CANVAS = _tr('resize image canvas')
ERROR_TITLE_CROP_FAILED = _tr('Crop to selection bounds failed')
ERROR_MESSAGE_CROP_FAILED_NO_SELECTION = _tr('Nothing is selected, select an area in the image first.')
WARNING_TITLE_CROP_DELETED_LAYERS = _tr('Warning: cropping deleted layer(s)')
WARNING_MESSAGE_CROP_DELETED_LAYERS = _tr('<p>Cropping the image deleted the following layers:</p><ul>'
                                          '{layer_names}</ul>')


# How far past a layer pixel's edge a canvas edge may fall, in layer pixels, before `_covering_layer_rect` includes that
# pixel. It absorbs the float residue of inverting the layer's transform.
LAYER_PIXEL_TOLERANCE = 1e-6


def _covering_layer_rect(layer: TransformLayer, canvas_rect: QRect) -> QRect:
    """Returns the smallest rect of whole layer pixels that covers canvas_rect under the layer's transform.

    A scaled layer's pixels may not line up with the edges of canvas_rect, so the result can extend past each edge by
    less than one layer pixel.
    """
    inverse, invert_success = layer.transform.inverted()
    assert invert_success
    assert isinstance(inverse, QTransform)
    exact_rect = map_rect_precise(canvas_rect, inverse)
    left = math.floor(exact_rect.left() + LAYER_PIXEL_TOLERANCE)
    top = math.floor(exact_rect.top() + LAYER_PIXEL_TOLERANCE)
    right = math.ceil(exact_rect.right() - LAYER_PIXEL_TOLERANCE)
    bottom = math.ceil(exact_rect.bottom() - LAYER_PIXEL_TOLERANCE)
    return QRect(left, top, right - left, bottom - top)


def resize_canvas(image_stack: ImageStack, new_size: QSize, x_offset: int, y_offset: int,
                  resize_mode: Optional[LayerResizeMode] = None,
                  crop_layers: Optional[bool] = None) -> None:
    """
    Changes image size, possibly resizing, translating, or cropping layers to match.

    Expanding a layer adds transparent pixels and keeps its transform. At a fractional scale, smooth sampling blends
    those into the layer's old edge, which softens it. Skewed layers, and layers turned by anything but a right angle,
    are never expanded.

    Parameters
    ----------
    new_size: QSize
        New layer size in pixels.
    x_offset: int
        X offset where existing image content will be placed in the adjusted image
    y_offset: int
        Y offset where existing image content will be placed in the adjusted layer
    resize_mode: LayerResizeMode, optional, default=None
        Sets which layers will be expanded to the new image bounds. If None, the value stored in the image
        stack's Cache.CANVAS_RESIZE_LAYER_MODE is used.
    crop_layers: bool, optional, default=None
        Sets whether layers should be cropped to fit the new bounds. if None, the value stored in the image stack's
        Cache.CANVAS_RESIZE_CROP_LAYERS is used.
    """
    assert isinstance(new_size, QSize)
    last_size = image_stack.size
    last_generation_area = image_stack.generation_area
    follower_states = _save_followers(image_stack)
    transform = QTransform.fromTranslate(x_offset, y_offset)
    canvas_image_bounds = QRect(QPoint(), new_size)
    expand_mode = resize_mode if resize_mode is not None \
        else LayerResizeMode.get_from_text(image_stack.cache.get(Cache.CANVAS_RESIZE_LAYER_MODE))
    should_crop_layers = crop_layers if crop_layers is not None \
        else image_stack.cache.get(Cache.CANVAS_RESIZE_CROP_LAYERS)

    intersect_bounds = canvas_image_bounds.translated(-x_offset, -y_offset)
    interfering_locked_layers = []
    affected_layers = []

    # Exit with an appropriate error message if the resize would need to crop a locked layer:

    def _layer_within_bounds(locked_layer) -> bool:
        if isinstance(locked_layer, LayerGroup):
            return True
        if isinstance(locked_layer, TransformLayer):
            locked_layer_bounds = locked_layer.transformed_bounds
        else:
            locked_layer_bounds = locked_layer.bounds
        return intersect_bounds.contains(locked_layer_bounds)

    if should_crop_layers and not image_stack.confirm_no_locked_layers(ERROR_TITLE_RESIZE_FAILED, _layer_within_bounds):
        return

    for tested_layer in image_stack.all_layers():
        if not isinstance(tested_layer, NonDestructiveLayer):
            continue
        layer_bounds = tested_layer.transformed_bounds
        if not intersect_bounds.contains(layer_bounds):
            if tested_layer.locked or tested_layer.parent_locked:
                interfering_locked_layers.append(tested_layer)
            affected_layers.append(tested_layer)
    with image_stack.undo_stack.combining_actions(UndoAction.RESIZE_CANVAS):
        if len(affected_layers) > 0:
            layer_names = [layer.name for layer in affected_layers]
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names,
                                                                         ACTION_NAME_RESIZE_IMAGE_CANVAS):
                return
            for non_destructive_layer in affected_layers:
                image_stack.replace_layer_with_image(non_destructive_layer)

        layer_state = image_stack.layer_stack.save_state()

        # The first call collects the layers the crop removes in deleted, which history holds while the resize is done:
        def _resize(bounds=canvas_image_bounds, translate=transform, deleted: Optional[list[Layer]] = None):
            with image_stack.batching_content_updates():
                image_stack.size = bounds.size()
                _transform_followers(follower_states, translate, bounds)
                deleted_layer_names = []
                for layer in image_stack.image_layers:
                    with layer.with_alpha_lock_disabled(), layer.with_lock_disabled():
                        if expand_mode == LayerResizeMode.FULL_IMAGE_LAYERS_ONLY:
                            last_canvas_bounds = QRect(QPoint(), last_size)
                            # An expanded layer at a scale matches the covering rect, not the canvas itself.
                            expand_bounds = layer.transformed_bounds == last_canvas_bounds \
                                    or layer.bounds == _covering_layer_rect(layer, last_canvas_bounds)
                        else:
                            expand_bounds = expand_mode == LayerResizeMode.RESIZE_ALL
                        layer.set_transform(layer.transform * translate)
                        if layer.locked or layer.parent_locked:
                            continue
                        axis_aligned = transform_is_axis_aligned(layer.transform)
                        # Flatten a smoothly sampled layer when the cropped canvas would cut off part of it. Overhang
                        # within the covering rect stays, so that expanding doesn't flatten layers that were expanded
                        # before:
                        if should_crop_layers and transform_needs_smooth_sampling(layer.transform) \
                                and not (axis_aligned
                                         and _covering_layer_rect(layer, bounds).contains(layer.bounds)):
                            layer_transform_poly = layer.transform.map(QRectF(layer.bounds))
                            assert isinstance(layer_transform_poly, QPolygonF)
                            if not bounds.contains(layer_transform_poly.boundingRect().toAlignedRect()):
                                layer.apply_transform()
                        # Bounds are compared in layer pixels: rounding out to canvas pixels and back would add a layer
                        # pixel on every resize.
                        layer_bounds = layer.bounds
                        covering_bounds = _covering_layer_rect(layer, bounds)
                        final_bounds = QRect(layer_bounds)
                        if expand_bounds and axis_aligned:
                            final_bounds = final_bounds.united(covering_bounds)
                        if should_crop_layers:
                            final_bounds = final_bounds.intersected(covering_bounds)
                        if final_bounds.isEmpty():
                            deleted_layer_names.append(layer.name)
                            image_stack.remove_layer_without_undo(layer)
                            if deleted is not None:
                                deleted.append(layer)
                        elif final_bounds != layer_bounds:
                            layer.adjust_local_bounds(final_bounds, False)
                for layer in image_stack.non_destructive_layers:
                    with layer.with_lock_disabled():
                        layer.set_transform(layer.transform * translate)

                if len(deleted_layer_names) > 0:
                    warning_message = WARNING_MESSAGE_CROP_DELETED_LAYERS.format(
                        layer_names=''.join(f'<li>{escape_rich_text(name)}</li>' for name in deleted_layer_names))
                    show_warning_dialog(None, WARNING_TITLE_CROP_DELETED_LAYERS, warning_message,
                                        AppConfig.WARN_WHEN_CROP_DELETES_LAYERS, image_stack.app_config)

        def _undo_resize(size=last_size, stack_state=layer_state):
            with image_stack.batching_content_updates():
                image_stack.size = size
                image_stack.layer_stack.restore_state(stack_state)
                # restore_state reinserts deleted layers without updating z-values.
                image_stack.update_z_values()
                _restore_followers(follower_states)
                image_stack.set_generation_area_without_undo(last_generation_area)

        deleted_layers: list[Layer] = []
        _resize(deleted=deleted_layers)
        state_buffers = held_buffers(layer_state)
        image_stack.undo_stack.commit_action(_resize, _undo_resize, UndoAction.RESIZE_CANVAS, skip_initial_call=True,
                                             done_buffers=state_buffers | held_buffers(*deleted_layers),
                                             undone_buffers=state_buffers)


def _save_followers(image_stack: ImageStack) -> list[tuple[CanvasFollower, object]]:
    """Returns each canvas follower with its saved state, for `_transform_followers` and `_restore_followers`."""
    return [(follower, follower.save_canvas_state()) for follower in image_stack.canvas_followers]


def _transform_followers(follower_states: list[tuple[CanvasFollower, object]], transform: QTransform,
                         new_bounds: QRect) -> None:
    for follower, _ in follower_states:
        follower.canvas_transformed(transform, new_bounds)


def _restore_followers(follower_states: list[tuple[CanvasFollower, object]]) -> None:
    for follower, state in follower_states:
        follower.restore_canvas_state(state)


def flip_image(image_stack: ImageStack, horizontal: bool) -> None:
    """Mirrors the whole image horizontally or vertically, as one undo step. See `transform_image`."""
    width, height = image_stack.width, image_stack.height
    if horizontal:
        transform_image(image_stack, QTransform(-1, 0, 0, 1, width, 0), UndoAction.FLIP_IMAGE)
    else:
        transform_image(image_stack, QTransform(1, 0, 0, -1, 0, height), UndoAction.FLIP_IMAGE)


def rotate_image(image_stack: ImageStack, degrees: int) -> None:
    """Rotates the whole image clockwise by a multiple of 90 degrees, as one undo step. See `transform_image`."""
    if degrees % 90 != 0:
        raise ValueError(f'Image rotation must be a multiple of 90 degrees, got {degrees}')
    width, height = image_stack.width, image_stack.height
    degrees %= 360
    if degrees == 90:
        transform_image(image_stack, QTransform(0, 1, -1, 0, height, 0), UndoAction.ROTATE_IMAGE)
    elif degrees == 180:
        transform_image(image_stack, QTransform(-1, 0, 0, -1, width, height), UndoAction.ROTATE_IMAGE)
    elif degrees == 270:
        transform_image(image_stack, QTransform(0, -1, 1, 0, 0, width), UndoAction.ROTATE_IMAGE)


def transform_image(image_stack: ImageStack, transform: QTransform,
                    action_type: UndoAction = UndoAction.TRANSFORM_IMAGE) -> None:
    """Applies an image-space transformation to every layer, every canvas follower and the generation area, as one
    undo step.

    The transformation must map the canvas onto a rectangle at the origin, which becomes the new canvas. Locked
    and hidden layers are transformed too. Layer transforms absorb the change, so layer pixels are untouched.
    Followers that hold pixels, such as the selection, redraw them under the transformation; exact results need a
    transformation that only mirrors or rotates by multiples of 90 degrees.
    """
    new_bounds = map_rect_precise(image_stack.bounds, transform).toAlignedRect()
    if new_bounds.topLeft() != QPoint():
        raise ValueError(f'Image transformation must map the canvas to the origin, got {new_bounds}')
    layers = [layer for layer in image_stack.all_layers() if isinstance(layer, TransformLayer)]
    last_transforms = [layer.transform for layer in layers]
    last_size = image_stack.size
    last_generation_area = image_stack.generation_area
    new_generation_area = map_rect_precise(last_generation_area, transform).toAlignedRect()
    follower_states = _save_followers(image_stack)

    def _apply() -> None:
        with image_stack.batching_content_updates():
            image_stack.size = new_bounds.size()
            for layer, last_transform in zip(layers, last_transforms):
                layer.set_transform(last_transform * transform)
            _transform_followers(follower_states, transform, new_bounds)
            image_stack.set_generation_area_without_undo(new_generation_area)

    def _undo() -> None:
        with image_stack.batching_content_updates():
            image_stack.size = last_size
            for layer, last_transform in zip(layers, last_transforms):
                layer.set_transform(last_transform)
            _restore_followers(follower_states)
            image_stack.set_generation_area_without_undo(last_generation_area)

    image_stack.undo_stack.commit_action(_apply, _undo, action_type)


def resize_image_stack_to_content(image_stack: ImageStack) -> None:
    """Resizes the image to match image content."""
    full_bounds = image_stack.merged_layer_bounds
    resize_canvas(image_stack, full_bounds.size(), -full_bounds.x(), -full_bounds.y(), LayerResizeMode.RESIZE_NONE,
                  False)


def crop_image_stack_to_bounds(image_stack: ImageStack, bounds: QRect) -> None:
    """Crops the image stack to an arbitrary bounding rectangle."""
    resize_canvas(image_stack, bounds.size(), -bounds.x(), -bounds.y(), LayerResizeMode.RESIZE_NONE, crop_layers=True)


def crop_image_stack_to_selection(image_stack: ImageStack) -> None:
    """Crops the image stack to match its selection bounds"""
    selection_layer = image_stack.selection_layer
    selection_bounds = selection_layer.get_content_bounds()
    if selection_bounds.isEmpty():
        show_error_dialog(None, ERROR_TITLE_CROP_FAILED, ERROR_MESSAGE_CROP_FAILED_NO_SELECTION)
        return
    crop_image_stack_to_bounds(image_stack, selection_bounds)


def crop_image_stack_to_gen_area(image_stack: ImageStack) -> None:
    """Crops the image stack to the generation area."""
    gen_area_bounds = image_stack.generation_area
    crop_image_stack_to_bounds(image_stack, gen_area_bounds)


def _scaled_layer_image_size(layer: ImageLayer, scale_transform: QTransform) -> QSize:
    """Returns the pixel size that keeps a layer's resolution when scale_transform scales the canvas.

    Each layer axis scales by how much the canvas scale stretches it after the layer's own transform, so a rotated
    layer's axes take the canvas axis they lie along.
    """
    sizes = []
    for axis_point, length in ((QPointF(1.0, 0.0), layer.image.width()), (QPointF(0.0, 1.0), layer.image.height())):
        origin = layer.transform.map(QPointF())
        axis = layer.transform.map(axis_point) - origin
        scaled_axis = scale_transform.map(axis)
        axis_length = math.hypot(axis.x(), axis.y())
        scale = 1.0 if axis_length == 0 else math.hypot(scaled_axis.x(), scaled_axis.y()) / axis_length
        sizes.append(max(1, round(length * scale)))
    return QSize(sizes[0], sizes[1])


def scale_all_layers(image_stack: ImageStack, width: int, height: int,
                     image_scale_mode: Optional[Image.Resampling] = None) -> None:
    """Scale all layer content by applying PIL scaling or adjusting layer transformations, as one undo action.

    Canvas followers scale with the layers, in the same undo action.
    """
    initial_size = image_stack.size
    if width == initial_size.width() and height == initial_size.height():
        return
    if width <= 0 or height <= 0:
        raise ValueError(f'size must be greater than zero, got {width}x{height}')
    if not image_stack.confirm_no_locked_layers(ERROR_TITLE_IMAGE_SCALE_FAILED):
        return
    with image_stack.undo_stack.combining_actions(UndoAction.SCALE_IMAGE):
        initial_size = image_stack.size
        last_generation_area = image_stack.generation_area
        x_scale = width / initial_size.width()
        y_scale = height / initial_size.height()
        scale_transform = QTransform.fromScale(x_scale, y_scale)
        with image_stack.batching_content_updates():
            for layer in image_stack.all_layers():
                if not isinstance(layer, TransformLayer):
                    continue
                if isinstance(layer, ImageLayer) and image_scale_mode is not None:
                    image = layer.image
                    new_size = _scaled_layer_image_size(layer, scale_transform)
                    layer.image = pil_image_resized(image, new_size, image_scale_mode)
                    # Pixels scale in layer space, so the transform maps resized pixels back to where the scaled
                    # image places them:
                    local_unscale = QTransform.fromScale(image.width() / new_size.width(),
                                                         image.height() / new_size.height())
                    layer.transform = local_unscale * layer.transform * scale_transform
                else:
                    layer.transform = layer.transform * scale_transform
            new_size = QSize(width, height)
            follower_states = _save_followers(image_stack)

            def _final_size_update(size=new_size) -> None:
                image_stack.size = size
                _transform_followers(follower_states, scale_transform, QRect(QPoint(), size))

            def _revert(size=initial_size) -> None:
                image_stack.size = size
                _restore_followers(follower_states)
                image_stack.set_generation_area_without_undo(last_generation_area)

            image_stack.undo_stack.commit_action(_final_size_update, _revert, UndoAction.SCALE_IMAGE)
