"""Provides various functions that act on an ImageStack.

Includes only functions that the ImageStack itself does not need to access, which don't access any protected internal
data.
"""
from typing import Optional

from PySide6.QtCore import QPoint, QRectF
from PySide6.QtGui import QColor, QPolygonF, QPainterPath
from PySide6.QtWidgets import QApplication

from src.image.layers.image_layer import ImageLayer
from src.image.layers.image_stack import ImageStack
from src.image.layers.layer_group import LayerGroup
from src.image.layers.non_destructive_layer import NonDestructiveLayer
from src.image.layers.transform_layer import TransformLayer

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.image_stack_utils'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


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
