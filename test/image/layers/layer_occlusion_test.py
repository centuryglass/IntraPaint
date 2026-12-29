"""Tests which content above a layer counts as covering it."""
from PySide6.QtCore import QPoint, QSize
from PySide6.QtGui import QColor, QImage, QTransform

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_occlusion import render_occlusion_above
from test.base_test_case import IntraPaintTestCase

IMAGE_SIZE = QSize(100, 100)
SQUARE = QSize(20, 20)
COVERED = QPoint(30, 30)


class LayerOcclusionTest(IntraPaintTestCase):
    """Tests render_occlusion_above."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, IMAGE_SIZE, IMAGE_SIZE, self.undo_stack,
                                      self.app_config, self.cache)
        self.group = self._add_top_group()
        self.layer = self._add_square(self.group)

    def _add_top_group(self) -> LayerGroup:
        return self.image_stack.create_layer_group(layer_parent=self.image_stack.layer_stack, layer_index=0)

    def _add_square(self, parent: LayerGroup | None = None, alpha: int = 255) -> ImageLayer:
        """Adds a square covering (20, 20) to (40, 40) on top of a group, or of the whole image."""
        image = QImage(SQUARE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(0, 0, 255, alpha))
        return self.image_stack.create_layer(image_data=image, layer_index=0,
                                             layer_parent=parent or self.image_stack.layer_stack,
                                             transform=QTransform.fromTranslate(20, 20))

    def _cover_at(self, point: QPoint, layer: Layer | None = None) -> int:
        occlusion = render_occlusion_above(self.layer if layer is None else layer)
        if occlusion is None:
            return 0
        origin, image = occlusion
        return image.pixelColor(point - origin).alpha() if image.rect().contains(point - origin) else 0

    def test_only_content_above_covers(self) -> None:
        """Siblings beneath a layer, the layer itself and an uncovered layer give no cover."""
        self.assertIsNone(render_occlusion_above(self.layer))
        top = self._add_square(self.group)
        self.assertEqual(self._cover_at(COVERED), 255)
        self.assertEqual(self._cover_at(QPoint(50, 50)), 0)
        self.assertIsNone(render_occlusion_above(top))

    def test_layers_above_parent_group_cover(self) -> None:
        """Content above a group covers the layers in it, and partial alphas combine."""
        self._add_square(self.group, 128)
        self.assertAlmostEqual(self._cover_at(COVERED), 128, delta=1)
        self._add_square(alpha=128)
        self.assertAlmostEqual(self._cover_at(COVERED), 192, delta=1)

    def test_transformed_layer_covers_where_it_is_drawn(self) -> None:
        """A scaled layer above covers its transformed area."""
        self._add_square().transform = QTransform.fromScale(2, 2) * QTransform.fromTranslate(50, 50)
        self.assertEqual(self._cover_at(COVERED), 0)
        self.assertEqual(self._cover_at(QPoint(85, 85)), 255)

    def test_hidden_layers_do_not_cover(self) -> None:
        """A hidden layer, a layer in a hidden group and a layer at zero opacity give no cover."""
        self._add_square().visible = False
        self._add_square().opacity = 0.0
        hidden_group = self._add_top_group()
        self._add_square(hidden_group)
        self.assertEqual(self._cover_at(COVERED), 255)
        hidden_group.visible = False
        self.assertIsNone(render_occlusion_above(self.layer))

    def test_group_opacity(self) -> None:
        """The opacity of a group above scales its cover, and the opacity of the layer's own group doesn't."""
        above = self._add_top_group()
        self._add_square(above)
        self.group.opacity = 0.5
        self.assertEqual(self._cover_at(COVERED), 255)
        above.opacity = 0.5
        self.assertAlmostEqual(self._cover_at(COVERED), 128, delta=1)

    def test_blend_modes(self) -> None:
        """Blended layers give no cover, except inside an isolated Normal group, which covers as a whole."""
        self._add_square().composition_mode = CompositeMode.MULTIPLY
        above = self._add_top_group()
        self._add_square(above).composition_mode = CompositeMode.HUE
        self.assertIsNone(render_occlusion_above(self.layer))
        self._add_square(above).composition_mode = CompositeMode.MULTIPLY
        above.isolate = True
        self.assertEqual(self._cover_at(COVERED), 255)
        above.composition_mode = CompositeMode.MULTIPLY
        self.assertIsNone(render_occlusion_above(self.layer))
