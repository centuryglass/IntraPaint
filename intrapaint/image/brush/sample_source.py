"""Sources a brush reads image content from: its own layer, or every visible layer combined.

A `LayerBrush` with a `sample_source` reads from it instead of its own layer. The source takes a snapshot when a stroke
starts, so content the stroke paints never feeds back into it.
"""
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF
from PySide6.QtGui import QImage, QPainter, QTransform

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import (create_transparent_image, image_data_as_numpy_8bit,
                                                image_data_as_numpy_8bit_readonly, numpy_bounds_index)


def copy_with_transparency(image: QImage, rect: QRect) -> QImage:
    """Returns the part of image within rect, transparent wherever rect extends past the image."""
    image_bounds = QRect(QPoint(), image.size())
    if image_bounds.contains(rect):
        return image.copy(rect)
    result = create_transparent_image(rect.size())
    overlap = image_bounds.intersected(rect)
    if not overlap.isEmpty():
        np_result = numpy_bounds_index(image_data_as_numpy_8bit(result), overlap.translated(-rect.topLeft()))
        np_result[:, :, :] = numpy_bounds_index(image_data_as_numpy_8bit_readonly(image), overlap)[:, :, :]
    return result


class SampleSource:
    """Image content a brush reads in its layer's local pixel coordinates, fixed from the last snapshot."""

    def snapshot(self, layer: ImageLayer) -> None:
        """Captures the content `sample` returns, mapped into the layer's local coordinates."""
        raise NotImplementedError()

    def sample(self, rect: QRect) -> QImage:
        """Returns the snapshot's content within rect, in layer-local coordinates, transparent where it has none.

        `snapshot` must have been called first.
        """
        raise NotImplementedError()

    def bounds(self) -> QRect:
        """Returns the rect in layer-local coordinates that holds the snapshot's content. `sample` is transparent
           outside it.

        `snapshot` must have been called first.
        """
        raise NotImplementedError()


class LayerSampleSource(SampleSource):
    """Samples a layer's own image as it was at the snapshot."""

    def __init__(self) -> None:
        self._image: Optional[QImage] = None

    def snapshot(self, layer: ImageLayer) -> None:
        """Captures the layer's image."""
        self._image = layer.image

    def sample(self, rect: QRect) -> QImage:
        """Returns the layer image within rect, transparent outside the layer."""
        assert self._image is not None, 'sample called before snapshot'
        return copy_with_transparency(self._image, rect)

    def bounds(self) -> QRect:
        """Returns the layer image's rect."""
        assert self._image is not None, 'bounds called before snapshot'
        return self._image.rect()


class MergedSampleSource(SampleSource):
    """Samples every visible layer combined, including the brush's own layer and those above it.

    The snapshot holds `ImageStack.qimage(crop_to_image=False)`, which shares data with the layer stack's tile cache.
    """

    def __init__(self, image_stack: ImageStack) -> None:
        self._image_stack = image_stack
        self._image: Optional[QImage] = None
        self._image_bounds = QRect()
        self._layer_transform = QTransform()

    def snapshot(self, layer: ImageLayer) -> None:
        """Captures the visible composite and the layer's transform."""
        self._image = self._image_stack.qimage(crop_to_image=False)
        self._image_bounds = self._image_stack.merged_layer_bounds
        self._layer_transform = QTransform(layer.transform)

    def bounds(self) -> QRect:
        """Returns the composite's bounds mapped into the layer's local coordinates."""
        assert self._image is not None, 'bounds called before snapshot'
        return map_rect_precise(QRectF(self._image_bounds), self._layer_transform.inverted()[0]).toAlignedRect()

    def sample(self, rect: QRect) -> QImage:
        """Returns the composite projected into the layer's local coordinates within rect.

        Through a transformed layer, the composite is painted through the layer's inverse transform without
        smoothing.
        """
        assert self._image is not None, 'sample called before snapshot'
        transform = self._layer_transform
        if transform.type() in (QTransform.TransformationType.TxNone, QTransform.TransformationType.TxTranslate) \
                and transform.dx().is_integer() and transform.dy().is_integer():
            offset = QPoint(int(transform.dx()), int(transform.dy())) - self._image_bounds.topLeft()
            return copy_with_transparency(self._image, rect.translated(offset))
        result = create_transparent_image(rect.size())
        painter = QPainter(result)
        painter.setTransform(QTransform.fromTranslate(self._image_bounds.x(), self._image_bounds.y())
                             * transform.inverted()[0] * QTransform.fromTranslate(-rect.x(), -rect.y()))
        painter.drawImage(0, 0, self._image)
        painter.end()
        return result
