"""Operations that change canvas geometry: resize, crop, scale, flip, rotate and transform.

Each function takes the `ImageStack` first, acts only through its public members, and commits each change as one undo
step.
"""
from __future__ import annotations

from typing import Optional, TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QSize, QPoint, QRect, QRectF, QPointF
from PySide6.QtGui import QTransform, QPolygonF
from PySide6.QtWidgets import QApplication

from src.config.application_config import AppConfig
from src.config.cache import Cache
from src.image.layers.image_layer import ImageLayer
from src.image.layers.layer_group import LayerGroup
from src.image.layers.layer_resize_mode import LayerResizeMode
from src.image.layers.non_destructive_layer import NonDestructiveLayer
from src.image.layers.transform_layer import TransformLayer
from src.ui.modal.modal_utils import show_error_dialog, show_warning_dialog
from src.util.rich_text import escape_rich_text
from src.util.visual.geometry_utils import map_rect_precise, transform_needs_smooth_sampling
from src.util.visual.pil_image_utils import pil_image_scaling

# `image_stack.py` imports `layer_clipboard.py`, which imports this module through `layer_content_ops.py`, so
# `ImageStack` appears only in annotations:
if TYPE_CHECKING:
    from src.image.layers.image_stack import ImageStack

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


def resize_canvas(image_stack: ImageStack, new_size: QSize, x_offset: int, y_offset: int,
                  resize_mode: Optional[LayerResizeMode] = None,
                  crop_layers: Optional[bool] = None) -> None:
    """
    Changes image size, possibly resizing, translating, or cropping layers to match.

    Parameters
    ----------
    new_size: QSize
        New layer size in pixels.
    x_offset: int
        X offset where existing image content will be placed in the adjusted image
    y_offset: int
        Y offset where existing image content will be placed in the adjusted layer
    resize_mode: LayerResizeMode, optional, default=None
        Sets which layers will be expanded to the new image bounds. If None, the value stored in
        Cache.CANVAS_RESIZE_LAYER_MODE is used.
    crop_layers: bool, optional, default=None
        Sets whether layers should be cropped to fit the new bounds. if None, the value stored in
        Cache.CANVAS_RESIZE_CROP_LAYERS is used.
    """
    assert isinstance(new_size, QSize)
    last_size = image_stack.size
    selection_state = image_stack.selection_layer.save_state()
    last_pins = image_stack.context_pins.points
    transform = QTransform.fromTranslate(x_offset, y_offset)
    canvas_image_bounds = QRect(QPoint(), new_size)
    expand_mode = resize_mode if resize_mode is not None \
        else LayerResizeMode.get_from_text(Cache().get(Cache.CANVAS_RESIZE_LAYER_MODE))
    should_crop_layers = crop_layers if crop_layers is not None else Cache().get(Cache.CANVAS_RESIZE_CROP_LAYERS)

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
    with image_stack.undo_stack.combining_actions('ImageStack.resize_canvas'):
        if len(affected_layers) > 0:
            layer_names = [layer.name for layer in affected_layers]
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names,
                                                                         ACTION_NAME_RESIZE_IMAGE_CANVAS):
                return
            for non_destructive_layer in affected_layers:
                image_stack.replace_layer_with_image(non_destructive_layer)

        layer_state = image_stack.layer_stack.save_state()

        def _resize(bounds=canvas_image_bounds, translate=transform):
            with image_stack.batching_content_updates():
                image_stack.size = bounds.size()
                image_stack.selection_layer.set_transform(image_stack.selection_layer.transform * translate)
                moved_pins = [translate.map(pin) for pin in image_stack.context_pins.points]
                image_stack.context_pins.set_points([pin for pin in moved_pins if bounds.contains(pin)], False)
                deleted_layer_names = []
                mapped_bounds = image_stack.selection_layer.map_rect_from_image(bounds)
                image_stack.selection_layer.adjust_local_bounds(mapped_bounds, False)
                for layer in image_stack.image_layers:
                    with layer.with_alpha_lock_disabled(), layer.with_lock_disabled():
                        if expand_mode == LayerResizeMode.FULL_IMAGE_LAYERS_ONLY:
                            transformed_bounds = layer.transformed_bounds
                            expand_bounds = transformed_bounds.topLeft() == QPoint(0, 0) \
                                    and transformed_bounds.size() == last_size
                        else:
                            expand_bounds = expand_mode == LayerResizeMode.RESIZE_ALL
                        layer.set_transform(layer.transform * translate)
                        if layer.locked or layer.parent_locked:
                            continue
                        if transform_needs_smooth_sampling(layer.transform):
                            # Expanding a smoothly sampled layer either softens its edge pixels or bakes in its
                            # transformation, so it keeps its bounds.
                            expand_bounds = False
                            # Flatten the transformation when the cropped canvas would cut off part of the layer:
                            if should_crop_layers:
                                layer_transform_poly = layer.transform.map(QRectF(layer.bounds))
                                assert isinstance(layer_transform_poly, QPolygonF)
                                if not bounds.contains(layer_transform_poly.boundingRect().toAlignedRect()):
                                    layer.apply_transform()
                        new_bounds = layer.transformed_bounds
                        final_bounds = QRect(new_bounds)
                        if expand_bounds:
                            final_bounds = final_bounds.united(bounds)
                        if should_crop_layers:
                            final_bounds = final_bounds.intersected(bounds)
                        if final_bounds.isEmpty():
                            deleted_layer_names.append(layer.name)
                            image_stack.remove_layer_without_undo(layer)
                        elif final_bounds != new_bounds:
                            mapped_bounds = layer.map_rect_from_image(final_bounds)
                            layer.adjust_local_bounds(mapped_bounds, False)
                for layer in image_stack.non_destructive_layers:
                    with layer.with_lock_disabled():
                        layer.set_transform(layer.transform * translate)

                if len(deleted_layer_names) > 0:
                    warning_message = WARNING_MESSAGE_CROP_DELETED_LAYERS.format(
                        layer_names=''.join(f'<li>{escape_rich_text(name)}</li>' for name in deleted_layer_names))
                    show_warning_dialog(None, WARNING_TITLE_CROP_DELETED_LAYERS, warning_message,
                                        AppConfig.WARN_WHEN_CROP_DELETES_LAYERS)

        def _undo_resize(size=last_size, sel_state=selection_state, stack_state=layer_state, pins=last_pins):
            with image_stack.batching_content_updates():
                image_stack.size = size
                image_stack.layer_stack.restore_state(stack_state)
                # restore_state reinserts deleted layers without updating z-values.
                image_stack.update_z_values()
                image_stack.selection_layer.restore_state(sel_state)
                image_stack.context_pins.set_points(pins, False)

        image_stack.undo_stack.commit_action(_resize, _undo_resize, 'ImageStack.resize_canvas')


def flip_image(image_stack: ImageStack, horizontal: bool) -> None:
    """Mirrors the whole image horizontally or vertically, as one undo step. See `transform_image`."""
    width, height = image_stack.width, image_stack.height
    if horizontal:
        transform_image(image_stack, QTransform(-1, 0, 0, 1, width, 0))
    else:
        transform_image(image_stack, QTransform(1, 0, 0, -1, 0, height))


def rotate_image(image_stack: ImageStack, degrees: int) -> None:
    """Rotates the whole image clockwise by a multiple of 90 degrees, as one undo step. See `transform_image`."""
    if degrees % 90 != 0:
        raise ValueError(f'Image rotation must be a multiple of 90 degrees, got {degrees}')
    width, height = image_stack.width, image_stack.height
    degrees %= 360
    if degrees == 90:
        transform_image(image_stack, QTransform(0, 1, -1, 0, height, 0))
    elif degrees == 180:
        transform_image(image_stack, QTransform(-1, 0, 0, -1, width, height))
    elif degrees == 270:
        transform_image(image_stack, QTransform(0, -1, 1, 0, 0, width))


def transform_image(image_stack: ImageStack, transform: QTransform) -> None:
    """Applies an image-space transformation to every layer, the selection, the context pins and the generation
    area, as one undo step.

    The transformation must map the canvas onto a rectangle at the origin, which becomes the new canvas. Locked
    and hidden layers are transformed too. Layer transforms absorb the change, so layer pixels are untouched. The
    selection layer only supports translation, so its mask is redrawn under the transformation; exact results
    need a transformation that only mirrors or rotates by multiples of 90 degrees.
    """
    new_bounds = map_rect_precise(image_stack.bounds, transform).toAlignedRect()
    if new_bounds.topLeft() != QPoint():
        raise ValueError(f'Image transformation must map the canvas to the origin, got {new_bounds}')
    layers = [layer for layer in image_stack.all_layers() if isinstance(layer, TransformLayer)]
    last_transforms = [layer.transform for layer in layers]
    last_size = image_stack.size
    last_generation_area = image_stack.generation_area
    new_generation_area = map_rect_precise(last_generation_area, transform).toAlignedRect()
    selection_state = image_stack.selection_layer.save_state()
    last_selection_transform = image_stack.selection_layer.transform
    last_pins = image_stack.context_pins.points
    # Pins are pixel coordinates, so each pin's pixel center is transformed:
    pixel_center = QPointF(0.5, 0.5)
    new_pins = [(transform.map(QPointF(pin) + pixel_center) - pixel_center).toPoint() for pin in last_pins]

    def _apply() -> None:
        with image_stack.batching_content_updates():
            image_stack.size = new_bounds.size()
            for layer, last_transform in zip(layers, last_transforms):
                layer.set_transform(last_transform * transform)
            selection_layer = image_stack.selection_layer
            selection_layer.set_transform(last_selection_transform * transform)
            selection_layer.apply_transform()
            image_stack.context_pins.set_points(new_pins, False)
            image_stack.set_generation_area_without_undo(new_generation_area)

    def _undo() -> None:
        with image_stack.batching_content_updates():
            image_stack.size = last_size
            for layer, last_transform in zip(layers, last_transforms):
                layer.set_transform(last_transform)
            image_stack.selection_layer.restore_state(selection_state)
            image_stack.context_pins.set_points(last_pins, False)
            image_stack.set_generation_area_without_undo(last_generation_area)

    image_stack.undo_stack.commit_action(_apply, _undo, 'ImageStack.transform_image')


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


def scale_all_layers(image_stack: ImageStack, width: int, height: int,
                     image_scale_mode: Optional[Image.Resampling] = None) -> None:
    """Scale all layer content by applying PIL scaling or adjusting layer transformations, as one undo action.

    The selection mask scales with nearest-neighbor sampling and is fit to the new canvas, and context pins scale
    with it.
    """
    initial_size = image_stack.size
    if width == initial_size.width() and height == initial_size.height():
        return
    if width <= 0 or height <= 0:
        raise ValueError(f'size must be greater than zero, got {width}x{height}')
    if not image_stack.confirm_no_locked_layers(ERROR_TITLE_IMAGE_SCALE_FAILED):
        return
    with image_stack.undo_stack.combining_actions('canvas_ops.scale_all_layers'):
        initial_size = image_stack.size
        x_scale = width / initial_size.width()
        y_scale = height / initial_size.height()
        scale_transform = QTransform.fromScale(x_scale, y_scale)
        with image_stack.batching_content_updates():
            for layer in image_stack.all_layers():
                if not isinstance(layer, TransformLayer):
                    continue
                if isinstance(layer, ImageLayer) and image_scale_mode is not None:
                    image = layer.image
                    if image.size() == initial_size:
                        new_size = QSize(width, height)
                    else:
                        new_size = QSize(round(image.width() * x_scale), round(image.height() * y_scale))
                    layer.image = pil_image_scaling(image, new_size, image_scale_mode)
                else:
                    layer.transform = layer.transform * scale_transform
            new_size = QSize(width, height)
            selection_layer = image_stack.selection_layer
            selection_state = selection_layer.save_state()
            last_selection_transform = selection_layer.transform
            last_pins = image_stack.context_pins.points
            new_pins = [QPoint(min(int(pin.x() * x_scale), width - 1), min(int(pin.y() * y_scale), height - 1))
                        for pin in last_pins]

            def _final_size_update(size=new_size) -> None:
                image_stack.size = size
                selection_layer.set_transform(last_selection_transform * scale_transform)
                selection_layer.apply_transform()
                canvas_bounds = QRect(QPoint(), size)
                if selection_layer.transformed_bounds != canvas_bounds:
                    selection_layer.adjust_local_bounds(selection_layer.map_rect_from_image(canvas_bounds), False)
                image_stack.context_pins.set_points(new_pins, False)

            def _revert(size=initial_size) -> None:
                image_stack.size = size
                selection_layer.restore_state(selection_state)
                image_stack.context_pins.set_points(last_pins, False)

            image_stack.undo_stack.commit_action(_final_size_update, _revert, 'canvas_ops.scale_all_layers')
