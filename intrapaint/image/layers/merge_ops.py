"""Operations that flatten and merge layers, and resize a layer to the image.

Each function takes the stack first, acts only through its public members, and commits each change as one undo step.
Functions that need only the layer tree take a `LayerStack`, and the rest an `ImageStack`.
"""
import logging
from typing import Optional, cast

import numpy as np
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPainter, QImage, QTransform
from PySide6.QtWidgets import QApplication

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_stack import LayerStack, ERROR_MESSAGE_LOCK_CONFLICT_PLURAL, \
    ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR, ERROR_MESSAGE_LOCKED_LAYER, ERROR_TITLE_MERGE_FAILED, layer_name_list
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.modal_utils import show_error_dialog, request_confirmation
from intrapaint.undo_actions import UndoAction
from intrapaint.util.rich_text import rich_text_format
from intrapaint.util.visual.geometry_utils import map_rect_precise, transform_needs_smooth_sampling
from intrapaint.util.visual.image_utils import create_transparent_image, image_content_bounds, \
    image_data_as_numpy_8bit, image_data_as_numpy_8bit_readonly, ARGB32_ALPHA, ARGB32_COLOR

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.merge_ops'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ACTION_NAME_MERGE_LAYERS = _tr('merge layers')
ACTION_NAME_MERGE_VISIBLE = _tr('merge visible layers')
ACTION_NAME_LAYER_TO_IMAGE_SIZE = _tr('resize layer to image')
MERGED_LAYER_NAME = _tr('Merged')

# Alpha values tried either side of the estimate when flattening over partially transparent content:
FLATTEN_ALPHA_SEARCH = 4
FLATTEN_NEAR_OPAQUE_ALPHA = 250

# Transform matrix entries closer to zero than this count as zero when checking for axis alignment:
AXIS_ALIGNED_TOLERANCE = 1e-9

ERROR_TITLE_LOCKED_LAYER = _tr('Error: tried to change a locked layer')
ERROR_MESSAGE_HIDDEN_LAYER_MERGE = _tr('Only visible layers can be merged.')
ERROR_TITLE_FLATTEN_FAILED = _tr('Flattening layer failed')
ERROR_MESSAGE_HIDDEN_LAYER_FLATTEN = _tr('Only visible layers can be flattened.')
ERROR_MESSAGE_GROUP_MERGE_BLOCKED = _tr('The layer below is a layer group, flatten the group into a single image layer'
                                        ' first.')

WARNING_TITLE_HIDDEN_LAYERS_LOST = _tr('Hidden layers will be deleted')
WARNING_MESSAGE_HIDDEN_LAYERS_LOST = _tr(
    'Merging will delete the following hidden layers: {layer_names}. Continue?')


def layer_is_flat(layer: Layer) -> bool:
    """Returns true if calling flatten_layer on a layer would do nothing."""
    if isinstance(layer, ImageLayer):
        transform = layer.transform
        return layer.composition_mode == CompositeMode.NORMAL and layer.opacity == 1.0 \
            and transform == QTransform.fromTranslate(round(transform.dx()), round(transform.dy()))
    if isinstance(layer, LayerGroup):
        return layer.count == 0
    return False


def _is_axis_aligned(transform: QTransform) -> bool:
    """Returns whether a transform maps rectangles to rectangles with axis-aligned edges.

    Translation, scaling, flips and quarter turns are axis-aligned. Other rotations, skew and perspective are not.
    """
    if transform.type() == QTransform.TransformationType.TxProject:
        return False
    no_shear = abs(transform.m12()) < AXIS_ALIGNED_TOLERANCE and abs(transform.m21()) < AXIS_ALIGNED_TOLERANCE
    swaps_axes = abs(transform.m11()) < AXIS_ALIGNED_TOLERANCE and abs(transform.m22()) < AXIS_ALIGNED_TOLERANCE
    return no_shear or swaps_axes


def flatten_layer(image_stack: LayerStack, layer: Optional[Layer] = None) -> None:
    """Flatten a layer within the layer stack.

    Flattening a layer does the following:
    - Converts all other layer types to ImageLayer
    - Removes all transformations other than offset by applying them directly to image data
    - Sets opacity to 100%, recalculating color alpha levels accordingly.

    The goal is to simplify a layer's properties while leaving the final image as close to unchanged as possible.
    Note that this isn't totally possible in some cases, it doesn't work with some composition modes.
    Hidden layers can't be flattened.

    Where both the top and base are partially transparent, the composite is reproduced to within 8-bit rounding.
    """
    if layer is None:
        layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(layer):
        return
    # The replacement layer is rendered from the parent, which leaves out hidden layers.
    if not layer.shown:
        show_error_dialog(None, ERROR_TITLE_FLATTEN_FAILED, ERROR_MESSAGE_HIDDEN_LAYER_FLATTEN)
        return
    parent = layer.layer_parent
    assert isinstance(parent, LayerGroup)

    if layer_is_flat(layer):
        logger.warning(f'Skipping flatten, layer {layer.name} cannot be simplified further.')
        return

    if isinstance(layer, LayerGroup):
        base_z = layer.z_value - 1
        for child_layer in layer.recursive_child_layers:
            base_z = min(base_z, child_layer.z_value - 1)
    else:
        base_z = layer.z_value - 1

    base_render = parent.render_to_new_image(z_max=base_z)
    top_render = parent.render_to_new_image(z_max=layer.z_value)
    # Subtract out base from top:
    np_base = image_data_as_numpy_8bit(base_render)
    np_combined = image_data_as_numpy_8bit(top_render)
    np_top = np_combined
    identical_regions = (np_base == np_combined).all(axis=2)
    np_combined[identical_regions, :] = 0

    # Attempt a reversed SourceOver composition to calculate color values for the final top layer in areas where
    # both top and base are partially transparent:
    base_alpha8 = np_base[:, :, ARGB32_ALPHA]
    combined_alpha8 = np_combined[:, :, ARGB32_ALPHA]
    blended_px = (~identical_regions & (base_alpha8 < 255) & (base_alpha8 > 0)
                  & (combined_alpha8 < 255) & (combined_alpha8 > 0))
    alpha_combined = combined_alpha8 / 255.0
    alpha_base = base_alpha8 / 255.0
    alpha_top = alpha_combined - alpha_base
    alpha_top[blended_px] /= (1 - alpha_base[blended_px])
    alpha_top[blended_px] = np.clip(alpha_top[blended_px], .00001, 1.0)

    # The renders are premultiplied, so SourceOver is C = T + B * (1 - alpha_top) per channel, with C, T and B the
    # premultiplied combined, top and base values. Solving for the top layer:
    #   T = C - B * (1 - alpha_top)
    # The result stays premultiplied, so it can't exceed its own alpha. 8-bit alpha can't be recovered exactly,
    # so nearby alpha values are tried and the one that best reproduces the combined pixel is kept. Where the base
    # is nearly opaque the estimate is unreliable, so every alpha value is tried.
    est_alpha = np.round(alpha_top[blended_px] * 255)
    comb_px = np_combined[blended_px].astype(np.float64)
    base_px = np_base[blended_px].astype(np.float64)
    wide_search = base_px[:, ARGB32_ALPHA] >= FLATTEN_NEAR_OPAQUE_ALPHA
    best_alpha = est_alpha
    best_color = np.zeros((est_alpha.shape[0], 3))
    best_error = np.full(est_alpha.shape, np.inf)
    candidates = [np.clip(est_alpha + offset, 1, 255) for offset in range(-FLATTEN_ALPHA_SEARCH,
                                                                          FLATTEN_ALPHA_SEARCH + 1)]
    if wide_search.any():
        candidates.extend(np.where(wide_search, alpha_value, est_alpha) for alpha_value in range(1, 256))
    for candidate_alpha in candidates:
        inv_alpha = 1 - candidate_alpha / 255.0
        candidate_color = np.clip(np.round(comb_px[:, ARGB32_COLOR]
                                           - base_px[:, ARGB32_COLOR] * inv_alpha[:, None]),
                                  0, candidate_alpha[:, None])
        candidate_px = np.empty_like(comb_px)
        candidate_px[:, ARGB32_COLOR] = candidate_color
        candidate_px[:, ARGB32_ALPHA] = candidate_alpha
        recomposed = candidate_px + np.round(base_px * inv_alpha[:, None])
        error = np.abs(recomposed - comb_px).max(axis=1)
        better = error < best_error
        best_error[better] = error[better]
        best_alpha = np.where(better, candidate_alpha, best_alpha)
        best_color[better] = candidate_color[better]
    np_top[blended_px, ARGB32_COLOR] = best_color
    np_top[blended_px, ARGB32_ALPHA] = best_alpha

    layer_offset = parent.bounds.topLeft()
    replacement_layer = ImageLayer(top_render, layer.name, image_stack.undo_stack)
    replacement_layer.set_transform(QTransform.fromTranslate(layer_offset.x(), layer_offset.y()))
    with image_stack.undo_stack.combining_actions(UndoAction.FLATTEN_LAYER):
        image_stack.replace_layer(layer, replacement_layer)


def merge_group(image_stack: LayerStack, layer: Optional[Layer] = None) -> None:
    """Merge a layer group into a single image layer.

    Parameters
    ----------
        layer: Layer | None, default=None
            The layer group to merge. If None, the active layer will be used.
    """
    if layer is None:
        layer = image_stack.active_layer
    if not isinstance(layer, LayerGroup) or layer == image_stack.layer_stack:
        return
    with image_stack.undo_stack.combining_actions(UndoAction.MERGE_GROUP):
        flatten_layer(image_stack, layer)


def merge_all_visible(image_stack: ImageStack) -> None:
    """Merge all visible top-level layers into a single image layer.

    Hidden top-level layers are preserved. Hidden layers within visible groups are
    deleted. The merged layer is placed at the former position of the bottommost
    visible layer.
    """
    visible_layers = [layer for layer in image_stack.layer_stack.child_layers if layer.shown]
    if len(visible_layers) == 0:
        return
    if len(visible_layers) == 1 and isinstance(visible_layers[0], ImageLayer):
        return  # Already a single image layer; nothing to merge.

    locked_layers = []
    layer_names = []
    for layer in visible_layers:
        if layer.locked:
            locked_layers.append(layer)
        if isinstance(layer, NonDestructiveLayer):
            layer_names.append(layer.name)
        elif isinstance(layer, LayerGroup):
            for child in layer.recursive_child_layers:
                if child.locked:
                    locked_layers.append(child)
                if isinstance(child, NonDestructiveLayer) and child.shown:
                    layer_names.append(child.name)
    if len(locked_layers) > 0:
        if len(locked_layers) > 1:
            layer_names = layer_name_list(locked_layers)
            error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_PLURAL,
                                             comma_separated_layer_names=layer_names)
        else:
            error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR,
                                             layer_name=locked_layers[0].name)
        show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, error_message)
        return
    if len(layer_names) > 0:
        if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names, ACTION_NAME_MERGE_VISIBLE):
            return

    # Check for hidden layers within visible groups that would be deleted:
    hidden_in_groups: list[Layer] = []
    for layer in visible_layers:
        if isinstance(layer, LayerGroup):
            for child in layer.recursive_child_layers:
                if not child.shown:
                    hidden_in_groups.append(child)
    if len(hidden_in_groups) > 0:
        hidden_names = layer_name_list(hidden_in_groups)
        warning_message = rich_text_format(WARNING_MESSAGE_HIDDEN_LAYERS_LOST, layer_names=hidden_names)
        if not request_confirmation(None, WARNING_TITLE_HIDDEN_LAYERS_LOST, warning_message, discards_work=True):
            return

    bottom_layer = visible_layers[-1]
    bottom_index = image_stack.layer_stack.get_layer_index(bottom_layer)
    assert bottom_index is not None
    insert_index = sum(1 for i in range(bottom_index)
                       if not image_stack.layer_stack.get_layer_by_index(i).shown)

    stack_bounds = image_stack.merged_layer_bounds
    if stack_bounds.isEmpty():
        return
    merged_image = image_stack.qimage(crop_to_image=False)
    new_layer = ImageLayer(merged_image, MERGED_LAYER_NAME, image_stack.undo_stack)
    new_layer.set_transform(QTransform.fromTranslate(stack_bounds.x(), stack_bounds.y()))

    removed_layers = tuple(visible_layers)
    removed_indices = tuple(image_stack.layer_stack.get_layer_index(layer) for layer in removed_layers)
    assert all(idx is not None for idx in removed_indices)
    last_active_id = image_stack.active_layer_id

    def _do_merge(to_remove=removed_layers, replacement=new_layer, idx=insert_index) -> None:
        with image_stack.batching_content_updates():
            for layer in to_remove:
                image_stack.remove_layer_without_undo(layer)
            image_stack.insert_layer_without_undo(replacement, image_stack.layer_stack, idx)
            image_stack.set_active_layer_without_undo(replacement)

    def _undo_merge(to_restore=removed_layers, indices=removed_indices, replacement=new_layer,
                    active_id=last_active_id) -> None:
        with image_stack.batching_content_updates():
            image_stack.remove_layer_without_undo(replacement)
            for layer, idx in sorted(zip(to_restore, indices), key=lambda item: cast(int, item[1])):
                image_stack.insert_layer_without_undo(layer, image_stack.layer_stack, cast(int, idx))
            image_stack.set_active_layer_without_undo(active_id)

    image_stack.undo_stack.commit_action(_do_merge, _undo_merge, UndoAction.MERGE_VISIBLE,
                                         done_buffers=held_buffers(*removed_layers),
                                         undone_buffers=held_buffers(new_layer))


def merge_layer_down(image_stack: LayerStack, top_layer: Optional[Layer] = None) -> None:
    """Merges a layer with the one beneath it on the stack.

    - If this layer is on the bottom of the stack, the function will fail silently.
    - This will trigger the 'layer_removed' signal first as the top layer is removed.
    - If either layer is hidden, the merge fails with an error dialog.
    - If the active layer layer_index was greater than or equal to the layer_index of the removed layer, the active
      layer index will be decreased by one.
    - The merged layer covers the base layer's bounds and the top layer's bounds. When the top layer is rotated or
      skewed relative to the base, it covers only the base layer's bounds and the merged content, so transparent
      corners around rotated content don't compound over repeated merges. Layer bounds limit where brushes paint, so
      the base's bounds are always kept.

    Parameters
    ----------
        top_layer: Layer | None, default=None
            The layer object to merge down. If None, the active layer will be used.
    """
    if top_layer is None:
        top_layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(top_layer):
        return
    layer_parent = top_layer.layer_parent
    assert layer_parent is not None and layer_parent.contains(top_layer), \
        f'invalid layer: {top_layer.name}:{top_layer.id}'
    if not isinstance(top_layer, TransformLayer):
        logger.error('merge_layer_down should be blocked on non-transform layers but was called on'
                     f' {top_layer.name}:{top_layer.id}')
        return
    layer_index = layer_parent.get_layer_index(top_layer)
    assert layer_index is not None
    if layer_index == layer_parent.count - 1:
        return
    base_layer = layer_parent.get_layer_by_index(layer_index + 1)
    if isinstance(base_layer, LayerGroup):
        show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_GROUP_MERGE_BLOCKED)
        return
    if not isinstance(base_layer, TransformLayer) or base_layer.locked or base_layer.parent_locked:
        show_error_dialog(None, ERROR_TITLE_LOCKED_LAYER, ERROR_MESSAGE_LOCKED_LAYER, signal=True)
        return
    if not top_layer.shown or not base_layer.shown:
        show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_HIDDEN_LAYER_MERGE)
        return

    with image_stack.undo_stack.combining_actions(UndoAction.MERGE_LAYER_DOWN):
        layer_names = []
        if isinstance(base_layer, NonDestructiveLayer):
            layer_names.append(base_layer.name)
        if isinstance(top_layer, NonDestructiveLayer):
            layer_names.append(top_layer.name)
        if len(layer_names) > 0:
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names, ACTION_NAME_MERGE_LAYERS):
                return
            if isinstance(base_layer, NonDestructiveLayer):
                base_layer = image_stack.replace_layer_with_image(base_layer)
            if isinstance(top_layer, NonDestructiveLayer):
                top_layer = image_stack.replace_layer_with_image(top_layer)
        assert isinstance(base_layer, ImageLayer)
        assert isinstance(top_layer, ImageLayer)

        base_layer_state = base_layer.save_state()
        is_active_layer = bool(top_layer.id == image_stack.active_layer_id)

        top_to_base_transform = top_layer.transform * base_layer.transform.inverted()[0]
        base_bounds = base_layer.bounds
        top_bounds = map_rect_precise(top_layer.bounds, top_to_base_transform).toAlignedRect()
        merged_bounds = base_bounds.united(top_bounds)
        merged_image = create_transparent_image(merged_bounds.size())
        painter = QPainter(merged_image)
        painter.setRenderHint(QPainter.RenderHint.LosslessImageRendering)

        offset = base_bounds.topLeft() - merged_bounds.topLeft()
        base_paint_transform = QTransform.fromTranslate(offset.x(), offset.y())
        painter.setTransform(base_paint_transform, False)
        # The base layer's opacity is baked into its pixels, and the merged layer is set to full opacity, so the
        # base opacity doesn't also apply to the merged top content.
        painter.setOpacity(base_layer.opacity)
        painter.drawImage(QRect(QPoint(), base_layer.size), base_layer.image)
        if base_layer.alpha_locked:
            painter.end()
            locked_alpha = image_data_as_numpy_8bit_readonly(merged_image)[:, :, ARGB32_ALPHA].copy()
            painter.begin(merged_image)
            painter.setRenderHint(QPainter.RenderHint.LosslessImageRendering)

        painter.setTransform(top_to_base_transform * base_paint_transform)
        # Matches how the layer stack draws the top layer, so merging doesn't change its look.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                              transform_needs_smooth_sampling(top_to_base_transform))
        painter.setOpacity(top_layer.opacity)
        top_image = top_layer.image
        qt_composite_mode = top_layer.composition_mode.qt_composite_mode()
        if qt_composite_mode is not None:
            painter.setCompositionMode(qt_composite_mode)
            painter.drawImage(top_layer.bounds, top_image)
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            composite_op = top_layer.composition_mode.custom_composite_op()
            composite_op(top_image, merged_image, top_layer.opacity, painter.transform(),
                         map_rect_precise(top_layer.bounds, painter.transform()).toAlignedRect())
        painter.end()
        if base_layer.alpha_locked:
            # Alpha is copied rather than composited: the base's alpha at its opacity inside its old bounds,
            # transparent outside.
            straight_image = merged_image.convertToFormat(QImage.Format.Format_ARGB32)
            image_data_as_numpy_8bit(straight_image)[:, :, ARGB32_ALPHA] = locked_alpha
            merged_image = straight_image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

        # Cropping happens after compositing: some composite modes change base pixels under the top layer's
        # transparent pixels.
        kept_bounds = merged_image.rect()
        if not _is_axis_aligned(top_to_base_transform):
            kept_bounds = QRect(offset, base_bounds.size()).united(image_content_bounds(merged_image))
            if kept_bounds != merged_image.rect():
                merged_image = merged_image.copy(kept_bounds)
        merged_origin = merged_bounds.topLeft() + kept_bounds.topLeft()
        final_transform = QTransform.fromTranslate(merged_origin.x(), merged_origin.y()) * base_layer.transform

        def _do_merge(removed=top_layer, base=base_layer, matrix=final_transform,
                      img=merged_image, update_active=is_active_layer) -> None:
            image_stack.remove_layer_without_undo(removed)
            with base.with_alpha_lock_disabled():
                base.set_image(img)
            base.set_transform(matrix)
            base.set_opacity(1.0)
            if removed.shown != base.shown:
                image_stack.emit_content_changed()
            if update_active:
                image_stack.set_active_layer_without_undo(base)

        assert layer_index is not None
        def _undo_merge(parent=layer_parent, restored=top_layer, base=base_layer, state=base_layer_state,
                        idx=layer_index, update_active=is_active_layer) -> None:
            base.restore_state(state)
            image_stack.insert_layer_without_undo(restored, parent, idx)
            if update_active:
                image_stack.set_active_layer_without_undo(restored)
            if restored.shown != base.shown:
                image_stack.emit_content_changed()

        base_buffers = held_buffers(base_layer_state, merged_image)
        image_stack.undo_stack.commit_action(_do_merge, _undo_merge, UndoAction.MERGE_LAYER_DOWN,
                                             done_buffers=base_buffers | held_buffers(top_layer),
                                             undone_buffers=base_buffers)


def layer_to_image_size(image_stack: ImageStack, layer: Optional[Layer] = None) -> None:
    """Resizes a layer to match the image size. Out-of-bounds content is cropped, new content is transparent.

    A layer group resizes each unlocked image layer it contains, as one undo step.

    Parameters
    ----------
        layer: Layer | None, default=None
            The layer or group to resize. If None, the active layer will be used.
    """
    if layer is None:
        layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(layer):
        return
    with image_stack.undo_stack.combining_actions(UndoAction.LAYER_TO_IMAGE_SIZE):
        if isinstance(layer, LayerGroup):
            for child_layer in layer.recursive_child_layers:
                if child_layer.locked or child_layer.parent_locked or not isinstance(child_layer, ImageLayer):
                    continue
                _layer_to_image_size_internal(image_stack, child_layer)
        else:
            _layer_to_image_size_internal(image_stack, layer)


def _layer_to_image_size_internal(image_stack: ImageStack, layer: Layer) -> None:
    """Resizes one unlocked image or non-destructive layer to match the image size, committing to the open undo
    group. Non-destructive layers outside the image bounds are converted to image layers if the user confirms."""
    if isinstance(layer, NonDestructiveLayer):
        if image_stack.bounds.contains(layer.transformed_bounds):
            return  # No need to alter non-destructive layers that are already fully in the image bounds.
        if not NonDestructiveLayer.confirm_or_cancel_render_to_image([layer.name],
                                                                     ACTION_NAME_LAYER_TO_IMAGE_SIZE):
            return
        layer = image_stack.replace_layer_with_image(layer)
    assert isinstance(layer, ImageLayer)
    if layer.transformed_bounds == image_stack.bounds:
        return
    base_state = layer.save_state()
    layer_image, offset_transform = layer.transformed_image()
    layer_position = QPoint(int(offset_transform.dx()), int(offset_transform.dy()))
    resized_image = create_transparent_image(image_stack.size)
    painter = QPainter(resized_image)
    painter.drawImage(QRect(layer_position, layer_image.size()), layer_image)
    painter.end()
    content_changed = layer.shown and not layer.empty

    def _resize(resized=layer, img=resized_image, changed=content_changed) -> None:
        with resized.with_alpha_lock_disabled():
            resized.set_image(img)
            resized.set_transform(QTransform())
        if changed:
            image_stack.emit_content_changed()

    def _undo_resize(restored=layer, state=base_state, changed=content_changed) -> None:
        restored.restore_state(state)
        if changed:
            image_stack.emit_content_changed()

    buffers = held_buffers(base_state, resized_image)
    image_stack.undo_stack.commit_action(_resize, _undo_resize, UndoAction.LAYER_TO_IMAGE_SIZE, done_buffers=buffers,
                                         undone_buffers=buffers)
