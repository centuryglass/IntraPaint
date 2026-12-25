"""Renders how much of a layer the content above it covers, for previews drawn over the finished composite."""
from typing import Iterator, Optional

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QImage, QTransform

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.util.visual.image_utils import create_transparent_image


def render_occlusion_above(layer: Layer) -> Optional[tuple[QPoint, QImage]]:
    """Returns an image whose alpha is how much the content above layer covers it, or None if nothing does.

    The returned point is the image coordinate of the image's top left corner. Nothing outside the image is covered.

    Only Normal mode content counts. Other modes blend with the layer or change its alpha, so treating them as cover
    would hide a layer under, for example, an opaque Multiply layer. An isolated Normal group counts as a whole,
    whatever modes are used inside it.

    The opacity of the groups containing the layer is left out, since it fades the layer and its cover together.
    """
    occluders = list(_occluders_above(layer))
    bounds = QRect()
    for occluder in occluders:
        bounds = bounds.united(_image_bounds(occluder))
    if bounds.isEmpty():
        return None
    image = create_transparent_image(bounds.size())
    to_image = QTransform.fromTranslate(-bounds.x(), -bounds.y())
    for occluder in reversed(occluders):
        occluder.render(image, to_image)
    return bounds.topLeft(), image


def _occluders_above(layer: Layer) -> Iterator[Layer]:
    """Yields the covering layers and isolated groups above layer, within every group that contains it."""
    parent = layer.layer_parent
    while parent is not None:
        index = parent.get_layer_index(layer)
        assert index is not None
        for i in range(index):
            yield from _occluders_in(parent.get_layer_by_index(i))
        layer, parent = parent, parent.layer_parent


def _occluders_in(layer: Layer) -> Iterator[Layer]:
    """Yields layer if it covers what is beneath it, or the covering content of a group that isn't isolated."""
    if not layer.visible or layer.opacity == 0.0 or layer.composition_mode != CompositeMode.NORMAL:
        return
    if isinstance(layer, LayerGroup) and not layer.renders_isolated:
        for child in layer.child_layers:
            yield from _occluders_in(child)
    else:
        yield layer


def _image_bounds(layer: Layer) -> QRect:
    if isinstance(layer, TransformLayer):
        return layer.map_changed_rect_to_image(layer.bounds)
    return layer.bounds
