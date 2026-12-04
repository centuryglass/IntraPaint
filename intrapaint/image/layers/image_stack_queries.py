"""Read-only queries on an ImageStack: the color and layers at a point, the outline of all layers, and the inpaint crop.

Each function takes the `ImageStack` first, reads only its public members, and changes nothing.
"""
import logging
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF
from PySide6.QtGui import QColor, QPolygonF, QPainterPath

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.mask_blur import blur_extent_in_image
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer

logger = logging.getLogger(__name__)

# Upper bound on the passes that grow the inpaint crop's context to fit the mask blur band.
MAX_BLUR_CONTEXT_PASSES = 4


def image_stack_color_at_point(image_stack: ImageStack, image_point: QPoint) -> QColor:
    """Gets the combined color of visible saved layers at a single point, or QColor(0, 0, 0) if out of bounds."""
    image_bounds = image_stack.bounds
    if image_bounds.contains(image_point):
        return image_stack.qimage(True).pixelColor(image_point)
    content_bounds = image_stack.merged_layer_bounds
    if not content_bounds.contains(image_point):
        return QColor(0, 0, 0)
    return image_stack.qimage(False).pixelColor(image_point - content_bounds.topLeft())


def top_layer_at_point(image_stack: ImageStack,
                       image_coordinates: QPoint) -> Optional[ImageLayer | NonDestructiveLayer]:
    """Return the topmost shown image or non-destructive layer that contains non-transparent pixels at the given
       coordinates, or the topmost with transparent pixels if none are non-transparent at that point. Hidden layers,
       and layers inside hidden groups, are never returned."""
    all_layers = [layer for layer in image_stack.layer_stack.recursive_child_layers
                  if isinstance(layer, (ImageLayer, NonDestructiveLayer)) and layer.shown]
    top_transparent: Optional[ImageLayer | NonDestructiveLayer] = None
    for layer in all_layers:
        layer_point = layer.map_from_image(image_coordinates)
        if not layer.bounds.contains(layer_point):
            continue
        layer_image = layer.get_qimage()
        pixel_color = layer_image.pixelColor(layer_point)
        if pixel_color.alpha() > 0:
            return layer
        if top_transparent is None or (top_transparent.locked or top_transparent.parent_locked):
            top_transparent = layer
    return top_transparent


def layers_at_point(image_stack: ImageStack, image_coordinates: QPoint) -> list[ImageLayer | NonDestructiveLayer]:
    """Return every shown image or non-destructive layer whose transformed bounds contain the point.

    Layers with a non-transparent pixel at the point come first, then the rest, each group ordered topmost first.
    Hidden layers, and layers inside hidden groups, are never returned."""
    opaque: list[ImageLayer | NonDestructiveLayer] = []
    transparent: list[ImageLayer | NonDestructiveLayer] = []
    for layer in image_stack.layer_stack.recursive_child_layers:
        if not isinstance(layer, (ImageLayer, NonDestructiveLayer)) or not layer.shown:
            continue
        layer_point = layer.map_from_image(image_coordinates)
        if not layer.bounds.contains(layer_point):
            continue
        if layer.get_qimage().pixelColor(layer_point).alpha() > 0:
            opaque.append(layer)
        else:
            transparent.append(layer)
    return opaque + transparent


def image_stack_outline_path(image_stack: ImageStack) -> QPainterPath:
    """Gets the outline of all layers in an image stack."""
    polygon = QPolygonF()
    all_layers = [layer for layer in image_stack.all_layers() if not isinstance(layer, LayerGroup)]
    for layer in all_layers:
        layer_bounds = QRectF(layer.bounds)
        if isinstance(layer, TransformLayer):
            transformed_bounds_polygon = layer.transform.map(layer_bounds)
            assert isinstance(transformed_bounds_polygon, QPolygonF)
            polygon = polygon.united(transformed_bounds_polygon)
        else:
            polygon = polygon.united(layer_bounds)
    path = QPainterPath()
    path.addPolygon(polygon)
    return path


def selection_gen_area(image_stack: ImageStack, ignore_config: bool = False,
                       include_context_pins: bool = True) -> Optional[QRect]:
    """Returns the smallest QRect within the generation area containing all masked areas and pins, plus context.

    Used for showing the actual area visible to the image model while `Cache.limited_context_in_effect` is true.
    The context amount is set by the `Cache.INPAINT_FULL_RES_PADDING` option, measured in pixels. Context
    pins only count while some of the generation area is selected, and pins outside the generation area stretch the
    bounds to its edge. The returned rectangle uses image coordinates.

    Parameters
    ----------
    ignore_config : bool
        If true, return the masked area bounds even when `Cache.limited_context_in_effect` is false.
    include_context_pins : bool
        If false, return the bounds the selection would have without any context pins.
    Returns
    -------
    QRect or None
       Rectangle containing all non-transparent selected content plus context, or None if the selection is empty
       or `Cache.limited_context_in_effect` is false and ignore_config is false.
    """
    cache = image_stack.cache
    selection_box = image_stack.selection_layer.generation_area_selection_bounds
    if (not ignore_config and not cache.limited_context_in_effect()) or selection_box is None:
        return None
    pins = image_stack.context_pins.points if include_context_pins else []
    generation_area = image_stack.generation_area
    context = cache.get(Cache.INPAINT_FULL_RES_PADDING)
    pad_x, pad_y = context, context
    selection_rect = _padded_gen_area(selection_box, pins, generation_area, pad_x, pad_y)
    # Grow the context until the mask blur band fits inside the crop. The band's width in image pixels depends on
    # the crop's size, so iterate; the generation area bounds the growth.
    mask_blur = image_stack.app_config.get(AppConfig.MASK_BLUR)
    generation_resolution = cache.get(Cache.GENERATION_SIZE)
    for _ in range(MAX_BLUR_CONTEXT_PASSES):
        if selection_rect is None:
            return None
        band_x, band_y = blur_extent_in_image(mask_blur, selection_rect.size(), generation_resolution)
        if band_x <= pad_x and band_y <= pad_y:
            break
        pad_x, pad_y = max(pad_x, band_x), max(pad_y, band_y)
        selection_rect = _padded_gen_area(selection_box, pins, generation_area, pad_x, pad_y)
    return selection_rect

def _padded_gen_area(selection_box: QRect, pins: list[QPoint], generation_area: QRect, pad_x: int,
                     pad_y: int) -> Optional[QRect]:
    """Returns the selection and pin bounds padded by pad_x and pad_y, expanded to the generation area's aspect
    ratio and clipped to the generation area. Returns None if the selection is empty."""
    top: int = selection_box.top()
    bottom: int = selection_box.bottom()
    left: int = selection_box.left()
    right: int = selection_box.right()
    for pin in pins:
        top = min(top, pin.y())
        bottom = max(bottom, pin.y())
        left = min(left, pin.x())
        right = max(right, pin.x())
    if top >= bottom:
        return None  # mask was empty

    # Add context:
    area_left = generation_area.x()
    area_right = area_left + generation_area.width() - 1
    area_top = generation_area.y()
    area_bottom = area_top + generation_area.height() - 1
    top = max(area_top, top - pad_y)
    bottom = min(area_bottom, bottom + pad_y)
    left = max(area_left, left - pad_x)
    right = min(area_right, right + pad_x)
    height = bottom - top
    width = right - left

    # Expand to match image section's aspect ratio:
    image_ratio = generation_area.width() / generation_area.height()
    bounds_ratio = width / height

    if image_ratio > bounds_ratio:
        target_width = int(image_ratio * height)
        width_to_add = target_width - width
        assert width_to_add >= 0
        d_left = min(left - area_left, width_to_add // 2)
        width_to_add -= d_left
        d_right = min(area_right - right, width_to_add)
        width_to_add -= d_right
        if width_to_add > 0:
            d_left = min(left - area_left, d_left + width_to_add)
        left -= d_left
        right += d_right
    else:
        target_height = int(width // image_ratio)
        if target_height < height:
            logger.warning(f'Target height < height! old size={width}x{height}, target_height={target_height},'
                           f' image_ratio={image_ratio}, bounds_ratio={bounds_ratio}')
        height_to_add = max(target_height - height, 0)
        d_top = min(top - area_top, height_to_add // 2)
        height_to_add -= d_top
        d_bottom = min(area_bottom - bottom, height_to_add)
        height_to_add -= d_bottom
        if height_to_add > 0:
            d_top = min(top - area_top, d_top + height_to_add)
        top -= int(d_top)
        bottom += int(d_bottom)
    selection_rect = QRect(QPoint(int(left), int(top)),
                           QPoint(int(right), int(bottom)))
    return selection_rect
