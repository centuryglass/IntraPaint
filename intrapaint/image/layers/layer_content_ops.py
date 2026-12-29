"""Pixel edits through the selection or the generation area: select, fill, stroke, clear and crop layer content.

Each function takes the `ImageStack` first, acts only through its public members, and commits each change as one undo
step.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional, TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPainter, QImage, QTransform, QPolygonF, QColor, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.image.layers.canvas_ops import ERROR_TITLE_CROP_FAILED, WARNING_MESSAGE_CROP_DELETED_LAYERS, \
    WARNING_TITLE_CROP_DELETED_LAYERS
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer, LayerParent
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.modal_utils import show_error_dialog, show_warning_dialog
from intrapaint.undo_actions import UndoAction
from intrapaint.util.rich_text import escape_rich_text
from intrapaint.util.visual.image_utils import (create_transparent_image, image_content_bounds,
                                                image_is_fully_transparent)

# `image_stack.py` imports `layer_clipboard.py`, which imports this module, so `ImageStack` appears only in annotations:
if TYPE_CHECKING:
    from intrapaint.image.layers.image_stack import ImageStack

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.layer_content_ops'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ACTION_NAME_CLEAR_SELECTED = _tr('cut/clear selection')
ACTION_NAME_FILL_SELECTION = _tr('fill selection')
ACTION_NAME_STROKE_SELECTION = _tr('stroke selection')
ACTION_NAME_CROP_LAYER_TO_SELECTION = _tr('crop layer to selection')

ERROR_MESSAGE_CROP_FAILED_NO_OVERLAP = _tr('The selection does not cover any part of the layer.')
ERROR_MESSAGE_CROP_FAILED_FULLY_CONTAINED = _tr('The selection does not cut out any part of the layer.')
ERROR_MESSAGE_CROP_FAILED_MULTI = _tr('All selected layers are either fully covered by the selection or do not '
                                      'intersect with it at all.')


class StrokePosition(Enum):
    """Where `stroke_selection` draws its outline relative to the selection edge.

    Values are the strings `Cache.STROKE_SELECTION_POSITION` stores.
    """
    INSIDE = 'inside'
    CENTER = 'center'
    OUTSIDE = 'outside'


def get_layer_selection_mask(image_stack: ImageStack, layer: Layer) -> QImage:
    """Transform the selection layer to another layer's local coordinates, crop to bounds, and return the
    resulting image mask."""
    area = _selected_area_in_layer(image_stack, layer)
    if area.isEmpty():
        return create_transparent_image(layer.size)
    return selection_space_to_layer(image_stack, image_stack.selection_layer.cropped_image_content(area), layer,
                                    area.topLeft())


def _selected_area_in_layer(image_stack: ImageStack, layer: Layer) -> QRect:
    """Returns the selection's content bounds within `_layer_area_in_selection`, in selection layer coordinates.

    The result is empty when nothing selected overlaps the layer.
    """
    area = image_stack.selection_layer.local_content_bounds()
    if area.isEmpty():
        return area
    return area.intersected(_layer_area_in_selection(image_stack, layer))


def _layer_area_in_selection(image_stack: ImageStack, layer: Layer) -> QRect:
    """Returns the area a layer covers in selection layer coordinates, clipped to the selection layer.

    It has a one-pixel margin, so a transformed layer's edge pixels still sample the selection.
    """
    selection_layer = image_stack.selection_layer
    layer_area = layer.transformed_bounds if isinstance(layer, TransformLayer) else layer.bounds
    return selection_layer.map_rect_from_image(layer_area).adjusted(-1, -1, 1, 1).intersected(selection_layer.bounds)


def selection_space_to_layer(image_stack: ImageStack, selection_mask: QImage, layer: Layer,
                             offset: Optional[QPoint] = None) -> QImage:
    """Maps an image in the selection layer's local coordinates to a layer's local coordinates, cropped to the
    layer's bounds.

    `offset` is where the image's top left corner is in selection layer coordinates, so a crop of the selection can
    be passed. It defaults to the origin.
    """
    transformed_mask = create_transparent_image(layer.size)
    # mask image coordinates to image coordinates:
    painter_transform = image_stack.selection_layer.transform
    if offset is not None:
        painter_transform = QTransform.fromTranslate(offset.x(), offset.y()) * painter_transform
    # Image coordinates to local layer coordinates:
    if isinstance(layer, TransformLayer):
        painter_transform = painter_transform * layer.transform.inverted()[0]
    else:
        layer_pos = layer.bounds.topLeft()
        painter_transform = painter_transform * QTransform.fromTranslate(-layer_pos.x(), -layer_pos.y())
    painter = QPainter(transformed_mask)
    painter.setTransform(painter_transform)
    painter.drawImage(QRect(0, 0, selection_mask.width(), selection_mask.height()), selection_mask)
    painter.end()
    return transformed_mask


def select_layer_content(image_stack: ImageStack, layer: Optional[Layer] = None) -> None:
    """Selects all pixels in a layer that are not fully transparent.  Defaults to the active layer if the layer
    parameter is None."""
    select_layers_content(image_stack, [image_stack.active_layer if layer is None else layer])


def select_layers_content(image_stack: ImageStack, layers: list[Layer]) -> None:
    """Replaces the selection with every pixel that is not fully transparent in any of a list of layers."""
    selection_layer = image_stack.selection_layer
    selection_image = create_transparent_image(selection_layer.size)
    painter = QPainter(selection_image)
    for layer in layers:
        assert layer != selection_layer
        if isinstance(layer, TransformLayer):
            painter.setTransform(layer.transform * selection_layer.transform.inverted()[0])
        else:
            offset = layer.bounds.topLeft()
            painter.setTransform(selection_layer.transform.inverted()[0]
                                 * QTransform.fromTranslate(offset.x(), offset.y()))
        painter.drawImage(0, 0, layer.image)
    painter.end()
    selection_layer.image = selection_image


def clear_selected(image_stack: ImageStack, layer: Optional[Layer] = None) -> bool:
    """Replaces all selected image content in a layer with transparency, as one undo step.

    Uses the active layer if `layer` is None. Non-destructive layers with selected content, including ones inside a
    group, are rendered to image layers first if the user confirms. A layer group skips its locked layers. Returns
    False when it refuses: the layer is locked or hidden, or the render-to-image confirmation was declined. A
    non-destructive layer with no selected content, or a group with no content, is left unchanged and returns True.
    """
    if layer is None:
        layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(layer, allow_layer_stack=True):
        return False
    if layer.bounds.isEmpty():
        return True
    if isinstance(layer, LayerGroup):
        candidates = [child for child in layer.recursive_child_layers if not child.locked and not child.parent_locked]
    else:
        candidates = [layer]
    converted = [candidate for candidate in candidates if isinstance(candidate, NonDestructiveLayer)
                 and not image_is_fully_transparent(
                     masked_layer_content(candidate, get_layer_selection_mask(image_stack, candidate))[0])]
    if isinstance(layer, NonDestructiveLayer) and len(converted) == 0:
        return True  # Clearing changes nothing, so there is no need to render to an image.
    if len(converted) > 0 and not NonDestructiveLayer.confirm_or_cancel_render_to_image(
            [candidate.name for candidate in converted], ACTION_NAME_CLEAR_SELECTED):
        return False
    transformed_mask = get_layer_selection_mask(image_stack, layer)
    with image_stack.undo_stack.combining_actions(UndoAction.CLEAR_SELECTED):
        for candidate in converted:
            image_layer = image_stack.replace_layer_with_image(candidate)
            if candidate is layer:
                layer = image_layer
        layer.cut_masked(transformed_mask)
    return True


def masked_layer_content(layer: Layer, mask: QImage) -> tuple[QImage, QTransform]:
    """Returns a layer's content within a mask, cropped to its non-transparent bounds, and the content's transform.

    `mask` is in the layer's local coordinates. The transform places the cropped content in image coordinates. Content
    with no opaque pixels is returned uncropped. A layer with no size, such as an empty group, returns a null image.
    """
    if layer.bounds.isEmpty():
        return QImage(), QTransform()
    image = layer.image
    painter = QPainter(image)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(QRect(0, 0, image.width(), image.height()), mask)
    painter.end()
    if isinstance(layer, TransformLayer):
        transform = layer.transform
    else:
        offset = layer.bounds.topLeft()
        transform = QTransform.fromTranslate(offset.x(), offset.y())
    content_bounds = image_content_bounds(image)
    if content_bounds.size() != image.size():
        image = image.copy(content_bounds)
        transform = QTransform.fromTranslate(content_bounds.x(), content_bounds.y()) * transform
    return image, transform


def fill_selected(image_stack: ImageStack, color: QColor, layer: Optional[Layer] = None) -> None:
    """Paints a color over the selected region of a layer, defaulting to the active layer, as one undo step.

    The color is drawn over existing content, and an alpha-locked layer keeps its alpha.
    """
    if layer is None:
        layer = image_stack.active_layer
    area = _selected_area_in_layer(image_stack, layer)
    fill = QImage() if area.isEmpty() else image_stack.selection_layer.cropped_image_content(area)
    if not fill.isNull():
        painter = QPainter(fill)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(fill.rect(), color)
        painter.end()
    _paint_selection_space_content(image_stack, fill, area.topLeft(), layer, ACTION_NAME_FILL_SELECTION,
                                   UndoAction.FILL_SELECTION)


def stroke_selection(image_stack: ImageStack, color: QColor, width: int, position: StrokePosition,
                     layer: Optional[Layer] = None) -> None:
    """Draws a line along the selection outline onto a layer, defaulting to the active layer, as one undo step.

    The line is `width` image pixels wide. INSIDE and OUTSIDE keep the whole width on one side of the selection
    edge, and CENTER straddles it. Like `fill_selected`, it draws over existing content and keeps an alpha lock.
    """
    assert width > 0
    if layer is None:
        layer = image_stack.active_layer
    selection_layer = image_stack.selection_layer
    selection_pos = selection_layer.position
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for polygon in selection_layer.outline:
        # Outline polygons can repeat a point, and a zero-length segment gives a miter join no direction:
        points = [point for i, point in enumerate(polygon) if point != polygon[i - 1]]
        if len(points) < 2:
            continue
        path.addPolygon(QPolygonF(points).translated(-selection_pos.x(), -selection_pos.y()))
        path.closeSubpath()
    # One side of a doubled line is clipped away for INSIDE and OUTSIDE, leaving `width` pixels:
    pen_width = width if position == StrokePosition.CENTER else width * 2
    pen = QPen(color, pen_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
    # The stroke image covers the antialiased stroke where it overlaps the selection layer and the target layer:
    area = QRect()
    if not path.isEmpty():
        area = QPainterPathStroker(pen).createStroke(path).boundingRect().toAlignedRect().adjusted(-1, -1, 1, 1)
        area = area.intersected(_layer_area_in_selection(image_stack, layer))
        if position == StrokePosition.INSIDE:
            area = area.intersected(selection_layer.local_content_bounds())
    stroke = QImage()
    if not area.isEmpty():
        stroke = create_transparent_image(area.size())
        painter = QPainter(stroke)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-area.x(), -area.y())
        painter.strokePath(path, pen)
        if position != StrokePosition.CENTER:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn
                                       if position == StrokePosition.INSIDE
                                       else QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(area.topLeft(), selection_layer.cropped_image_content(area))
        painter.end()
    _paint_selection_space_content(image_stack, stroke, area.topLeft(), layer, ACTION_NAME_STROKE_SELECTION,
                                   UndoAction.STROKE_SELECTION)


def _paint_selection_space_content(image_stack: ImageStack, content: QImage, offset: QPoint, layer: Layer,
                                   action_name: str, action_type: UndoAction) -> None:
    """Draws an image in selection layer coordinates over a layer's content as one undo step.

    `offset` is the content's top left corner in selection layer coordinates. Null content changes nothing, after the
    layer is validated. Groups are skipped. A non-destructive layer is rendered to an image layer first, if the user
    confirms.
    """
    if not isinstance(layer, (ImageLayer, NonDestructiveLayer)) \
            or not image_stack.validate_layer_showing_errors(layer):
        return
    if content.isNull():
        return
    local_content = selection_space_to_layer(image_stack, content, layer, offset)
    if image_is_fully_transparent(local_content):
        return
    if isinstance(layer, NonDestructiveLayer) \
            and not NonDestructiveLayer.confirm_or_cancel_render_to_image([layer.name], action_name):
        return
    with image_stack.undo_stack.combining_actions(action_type):
        if isinstance(layer, NonDestructiveLayer):
            layer = image_stack.replace_layer_with_image(layer)
        assert isinstance(layer, ImageLayer)
        with layer.borrow_image() as layer_image:
            assert layer_image is not None
            painter = QPainter(layer_image)
            painter.drawImage(0, 0, local_content)
            painter.end()


def crop_layer_to_selection(image_stack: ImageStack, layer: Optional[Layer] = None) -> None:
    """Crop a layer to perfectly fit selected content within that layer, using the active layer if no specific layer
    is provided."""
    if layer is None:
        layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(layer, allow_layer_stack=True):
        return
    if image_stack.selection_layer.is_empty():
        show_error_dialog(None, ERROR_TITLE_CROP_FAILED, ERROR_MESSAGE_CROP_FAILED_NO_OVERLAP)
        return
    if isinstance(layer, LayerGroup):
        all_layers = layer.recursive_child_layers
    else:
        all_layers = [layer]
    non_destructive_layers = [crop_layer for crop_layer in all_layers if isinstance(crop_layer, NonDestructiveLayer)]
    if len(non_destructive_layers) > 0:
        layer_names = [layer.name for layer in non_destructive_layers]
        if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names,
                                                                     ACTION_NAME_CROP_LAYER_TO_SELECTION):
            return
    with image_stack.undo_stack.combining_actions(UndoAction.CROP_LAYER_TO_SELECTION):
        no_overlap_count = 0
        no_content_cropped_count = 0
        crop_success_count = 0
        to_delete = []
        deleted_layer_names = []
        if len(non_destructive_layers) > 0:
            replacements: dict[int, Layer] = {}
            for i, updated_layer in enumerate(all_layers):
                if isinstance(updated_layer, NonDestructiveLayer):
                    replacements[i] = image_stack.replace_layer_with_image(updated_layer)
            for i, image_layer in replacements.items():
                all_layers[i] = image_layer
        for cropped_layer in all_layers:
            if not isinstance(cropped_layer, ImageLayer):
                assert isinstance(cropped_layer, LayerGroup)
                continue
            layer_mask = get_layer_selection_mask(image_stack, cropped_layer)
            content_bounds = image_content_bounds(layer_mask)
            layer_bounds = cropped_layer.bounds
            if content_bounds == layer_bounds:
                no_content_cropped_count += 1
                continue
            if content_bounds.isEmpty():
                if len(all_layers) > 1:
                    to_delete.append(cropped_layer)
                else:
                    no_overlap_count += 1
                continue
            cropped_layer.crop_to_bounds(content_bounds, False)
            crop_success_count += 1
        for deleted_layer in to_delete:
            deleted_layer_names.append(deleted_layer.name)
            image_stack.remove_layer(deleted_layer)
            crop_success_count += 1
        if crop_success_count == 0:
            if no_overlap_count > 0 and no_content_cropped_count > 0:
                show_error_dialog(None, ERROR_TITLE_CROP_FAILED, ERROR_MESSAGE_CROP_FAILED_MULTI)
            elif no_overlap_count > 0:
                show_error_dialog(None, ERROR_TITLE_CROP_FAILED, ERROR_MESSAGE_CROP_FAILED_NO_OVERLAP)
            else:
                assert no_content_cropped_count > 0
                show_error_dialog(None, ERROR_TITLE_CROP_FAILED, ERROR_MESSAGE_CROP_FAILED_FULLY_CONTAINED)
            if not layer_bounds.intersects(content_bounds):
                return
        if len(deleted_layer_names) > 0:
            warning_message = WARNING_MESSAGE_CROP_DELETED_LAYERS.format(
                layer_names=''.join(f'<li>{escape_rich_text(name)}</li>' for name in deleted_layer_names))
            show_warning_dialog(None, WARNING_TITLE_CROP_DELETED_LAYERS, warning_message,
                                AppConfig.WARN_WHEN_CROP_DELETES_LAYERS, image_stack.app_config)


def set_generation_area_content(image_stack: ImageStack,
                                image_data: QImage,
                                layer: Optional[Layer] = None,
                                composition_mode: QPainter.CompositionMode
                                = QPainter.CompositionMode.CompositionMode_SourceOver) -> None:
    """Updates generation area content within a layer.
    Parameters
    ----------
    image_data: QImage
        Image data to draw into the generation area. If the size of the image doesn't match the size of the
        bounds_rect, it will be scaled to fit.
    layer: Layer | None, default=None
        The layer object to copy, or its id. If None, the active layer will be used
    composition_mode: QPainter.CompositionMode, default=Source
        Mode used to insert image content.
    """
    if layer is None:
        layer = image_stack.active_layer
    if not image_stack.validate_layer_showing_errors(layer, allow_layer_stack=True):
        return
    generation_area = image_stack.generation_area
    scale = QTransform.fromScale(generation_area.width() / image_data.width(),
                                 generation_area.height() / image_data.height())
    offset = QTransform.fromTranslate(generation_area.x(), generation_area.y())
    data_transform = scale * offset
    if not isinstance(layer, ImageLayer):
        new_layer = ImageLayer(image_data, image_stack.default_new_layer_name(), image_stack.undo_stack)
        new_layer.set_transform(data_transform)
        if isinstance(layer, LayerGroup):
            parent: Optional[LayerParent] = layer
            insert_index = 0
        else:
            parent = layer.layer_parent
            assert parent is not None
            layer_index = parent.get_layer_index(layer)
            assert layer_index is not None and layer_index >= 0
            insert_index = layer_index

        assert isinstance(parent, LayerGroup)

        def _insert(added=new_layer, layer_parent=parent, index=insert_index):
            image_stack.insert_layer_without_undo(added, layer_parent, index)

        def _remove(removed=new_layer):
            image_stack.remove_layer_without_undo(removed)

        image_stack.undo_stack.commit_action(_insert, _remove, UndoAction.GENERATION_AREA_CONTENT,
                                             undone_buffers=held_buffers(new_layer))
    else:
        assert isinstance(layer, ImageLayer)
        data_transform = data_transform * layer.transform.inverted()[0]
        target_bounds = layer.map_rect_from_image(generation_area)
        if not data_transform.isIdentity():
            transformed_image = create_transparent_image(target_bounds.size())
            painter = QPainter(transformed_image)
            painter.setTransform(data_transform * QTransform.fromTranslate(-target_bounds.x(), -target_bounds.y()))
            painter.drawImage(QPoint(), image_data)
            painter.end()
            image_data = transformed_image
        layer.insert_image_content(image_data, target_bounds, composition_mode)
