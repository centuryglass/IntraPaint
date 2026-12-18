"""Tests that sample sources return layer-local content fixed at their snapshot, transparent where they have none."""
from PySide6.QtCore import QRect, QSize, QPoint
from PySide6.QtGui import QColor, QImage, QTransform

from intrapaint.image.brush.sample_source import LayerSampleSource, MergedSampleSource, copy_with_transparency
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.visual.image_utils import create_transparent_image
from test.base_test_case import IntraPaintTestCase
from test.image.brush.brush_test_case import brush_test_pattern

IMAGE_SIZE = QSize(32, 32)
# A rect that crosses the image's bottom-right corner:
EDGE_RECT = QRect(24, 24, 16, 16)


def solid_image(color: QColor, size: QSize = IMAGE_SIZE) -> QImage:
    """Returns an ARGB32_Premultiplied image filled with one color."""
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(color)
    return image


class SampleSourceTest(IntraPaintTestCase):
    """Checks copy_with_transparency, LayerSampleSource and MergedSampleSource."""

    def expected_edge_sample(self, image: QImage) -> QImage:
        """Returns EDGE_RECT's part of image, transparent past its edges."""
        expected = create_transparent_image(EDGE_RECT.size())
        for y in range(8):
            for x in range(8):
                expected.setPixelColor(x, y, image.pixelColor(24 + x, 24 + y))
        return expected

    def test_copy_with_transparency_pads_outside_image(self) -> None:
        """A rect past the image's edges copies what overlaps and leaves the rest transparent."""
        image = brush_test_pattern(IMAGE_SIZE)
        self.assert_images_equal(copy_with_transparency(image, EDGE_RECT), self.expected_edge_sample(image))
        self.assert_images_equal(copy_with_transparency(image, QRect(100, 100, 4, 4)),
                                 create_transparent_image(QSize(4, 4)))

    def test_layer_source_keeps_snapshot(self) -> None:
        """A layer source returns the layer's image from the snapshot, ignoring later edits."""
        layer = ImageLayer(brush_test_pattern(IMAGE_SIZE), 'layer', self.undo_stack)
        source = LayerSampleSource()
        source.snapshot(layer)
        layer.image = solid_image(QColor(0, 0, 0))
        self.assert_images_equal(source.sample(EDGE_RECT), self.expected_edge_sample(brush_test_pattern(IMAGE_SIZE)))

    def test_merged_source_combines_layers_and_keeps_snapshot(self) -> None:
        """A merged source returns every visible layer combined, as of the snapshot, in the layer's coordinates."""
        image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), QSize(1024, 1024), self.undo_stack,
                                 self.app_config, self.cache)
        lower = image_stack.create_layer('lower', solid_image(QColor(255, 0, 0)))
        image_stack.create_layer('upper', solid_image(QColor(0, 0, 255), QSize(8, 8)))
        target = image_stack.create_layer('target', create_transparent_image(QSize(8, 8)))
        target.transform = QTransform.fromTranslate(4, 4)
        source = MergedSampleSource(image_stack)
        source.snapshot(target)
        lower.image = solid_image(QColor(0, 255, 0))
        sample = source.sample(QRect(-4, -4, 12, 12))
        self.assertEqual(sample.pixelColor(QPoint(0, 0)), QColor(0, 0, 255))
        self.assertEqual(sample.pixelColor(QPoint(10, 10)), QColor(255, 0, 0))
        outside = source.sample(QRect(-20, -20, 4, 4))
        self.assert_images_equal(outside, create_transparent_image(QSize(4, 4)))

    def test_layer_source_bounds_are_layer_rect(self) -> None:
        """A layer source's bounds are its layer's rect."""
        layer = ImageLayer(brush_test_pattern(IMAGE_SIZE), 'layer', self.undo_stack)
        source = LayerSampleSource()
        source.snapshot(layer)
        self.assertEqual(source.bounds(), QRect(QPoint(), IMAGE_SIZE))

    def test_merged_source_bounds_follow_layer_transform(self) -> None:
        """A merged source's bounds are the composite's bounds in the layer's local coordinates."""
        image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), QSize(1024, 1024), self.undo_stack,
                                 self.app_config, self.cache)
        image_stack.create_layer('content', solid_image(QColor(255, 0, 0)))
        target = image_stack.create_layer('target', create_transparent_image(QSize(8, 8)))
        target.transform = QTransform.fromTranslate(4, 6)
        source = MergedSampleSource(image_stack)
        source.snapshot(target)
        self.assertEqual(source.bounds(), QRect(-4, -6, 32, 32))
        target.transform = QTransform.fromScale(2, 2)
        source.snapshot(target)
        self.assertEqual(source.bounds(), QRect(0, 0, 16, 16))
