"""Tests canvas_ops.resize_canvas, canvas_ops.scale_all_layers and merge_ops.layer_to_image_size: expanding and
cropping the canvas with each LayerResizeMode, scaling the image, and fitting single layers and groups to it, with undo
and redo."""
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QTransform

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.image.layers.canvas_ops import resize_canvas, scale_all_layers
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer_resize_mode import LayerResizeMode
from intrapaint.image.layers.merge_ops import layer_to_image_size
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.text_rect import TextRect
from intrapaint.image.undo_size import held_buffers
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import create_transparent_image, image_data_as_numpy_8bit


def _text_data() -> TextRect:
    text_data = TextRect()
    text_data.text = 'text'
    text_data.size = QSize(24, 16)
    return text_data
from test.image.layers.image_stack_state import CANVAS_SIZE, ImageStackOpTestCase, masked_to_rect, select_rect
from test.render_assertions import full_render

ERROR_DIALOG = 'intrapaint.image.layers.layer_stack.show_error_dialog'
CONFIRM_RENDER_TEXT = 'intrapaint.image.layers.non_destructive_layer.request_confirmation'

EXPANDED_SIZE = QSize(40, 30)
EXPAND_OFFSET = QPoint(4, 2)
CROP_RECT = QRect(6, 4, 16, 12)


class ResizeCanvasTest(ImageStackOpTestCase):
    """Tests canvas_ops.resize_canvas on a canvas-sized layer, and a smaller layer inside a group."""

    def setUp(self) -> None:
        super().setUp()
        self.full = self.add_layer('full', 1, min_alpha=120)
        self.group = self.add_group('group')
        self.small = self.add_layer('small', 2, QSize(10, 8), QPoint(3, 5), self.group)
        select_rect(self.image_stack, QRect(2, 2, 12, 10))

    def _expanded(self, mode: LayerResizeMode) -> None:
        old_composite = full_render(self.image_stack)
        old_selection_bounds = self.image_stack.selection_layer.get_content_bounds()
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            EXPANDED_SIZE, EXPAND_OFFSET.x(), EXPAND_OFFSET.y(), mode, False))
        self.assertEqual(EXPANDED_SIZE, after.size)
        expected = create_transparent_image(EXPANDED_SIZE)
        painter = QPainter(expected)
        painter.drawImage(EXPAND_OFFSET, old_composite)
        painter.end()
        self.assert_images_equal(after.composite, expected)
        self.assertEqual(QRect(QPoint(), EXPANDED_SIZE), self.image_stack.selection_layer.transformed_bounds)
        self.assertEqual(old_selection_bounds.translated(EXPAND_OFFSET),
                         self.image_stack.selection_layer.get_content_bounds())

    def test_expand_resize_all(self) -> None:
        """RESIZE_ALL grows every image layer to the new canvas, keeping content at the offset."""
        self._expanded(LayerResizeMode.RESIZE_ALL)
        canvas = QRect(QPoint(), EXPANDED_SIZE)
        self.assertEqual(canvas, self.full.transformed_bounds)
        self.assertEqual(canvas, self.small.transformed_bounds)

    def test_expand_full_image_layers_only(self) -> None:
        """FULL_IMAGE_LAYERS_ONLY grows only layers that covered the old canvas, and moves the rest."""
        self._expanded(LayerResizeMode.FULL_IMAGE_LAYERS_ONLY)
        self.assertEqual(QRect(QPoint(), EXPANDED_SIZE), self.full.transformed_bounds)
        self.assertEqual(QRect(QPoint(3, 5) + EXPAND_OFFSET, QSize(10, 8)), self.small.transformed_bounds)

    def test_expand_resize_none(self) -> None:
        """RESIZE_NONE moves every layer by the offset without resizing it."""
        self._expanded(LayerResizeMode.RESIZE_NONE)
        self.assertEqual(QRect(EXPAND_OFFSET, CANVAS_SIZE), self.full.transformed_bounds)
        self.assertEqual(QRect(QPoint(3, 5) + EXPAND_OFFSET, QSize(10, 8)), self.small.transformed_bounds)

    def test_crop_layers(self) -> None:
        """Cropping with crop_layers cuts every layer to the new canvas, and the composite to the crop rectangle."""
        old_composite = full_render(self.image_stack)
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assert_images_equal(after.composite, old_composite.copy(CROP_RECT))
        canvas = QRect(QPoint(), CROP_RECT.size())
        self.assertEqual(canvas, self.full.transformed_bounds)
        self.assertEqual(QRect(3, 5, 10, 8).translated(-CROP_RECT.topLeft()).intersected(canvas),
                         self.small.transformed_bounds)
        self.assertEqual(QRect(QPoint(), CROP_RECT.size()), self.image_stack.selection_layer.transformed_bounds)
        self.assertEqual(QRect(2, 2, 12, 10).translated(-CROP_RECT.topLeft()).intersected(canvas),
                         self.image_stack.selection_layer.get_content_bounds())

    def test_crop_without_cropping_layers(self) -> None:
        """Without crop_layers, layers keep their content outside the new canvas."""
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, False))
        self.assertEqual(QRect(-CROP_RECT.topLeft(), CANVAS_SIZE), self.full.transformed_bounds)
        self.assertEqual(CANVAS_SIZE, self.full.size)
        self.assertEqual(CROP_RECT.size(), after.size)

    def test_crop_transformed_layer(self) -> None:
        """A layer rotated by a multiple of 90 degrees is cropped in place, keeping its rotation."""
        rotated = self.add_layer('rotated', 3, QSize(12, 20))
        rotated.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(26, 2))
        self.assertEqual(QRect(6, 2, 20, 12), rotated.transformed_bounds)
        old_composite = full_render(self.image_stack)
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assert_images_equal(after.composite, old_composite.copy(CROP_RECT))
        self.assertEqual(QRect(0, 0, 16, 10), rotated.transformed_bounds)
        self.assertEqual((0.0, 1.0, -1.0, 0.0), (rotated.transform.m11(), rotated.transform.m12(),
                                                 rotated.transform.m21(), rotated.transform.m22()))

    def test_crop_deletes_layer_outside_canvas(self) -> None:
        """Cropping deletes a layer left with no area, and undo puts it back connected to the stack."""
        self.app_config.set(AppConfig.WARN_WHEN_CROP_DELETES_LAYERS, False)
        outside = self.add_layer('outside', 4, QSize(4, 4), QPoint(26, 18))
        self.image_stack.move_layer(outside, self.image_stack.layer_stack, 0)
        before, _ = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(outside))
        self.undo_stack.undo()
        self.capture().assert_matches(before, 'undo')
        # The restored layer's edits must still reach the composite:
        with outside.borrow_image() as image:
            assert image is not None
            image.fill(Qt.GlobalColor.blue)
        self.image_stack.flush_render()
        self.assertEqual(QColor(Qt.GlobalColor.blue), self.image_stack.qimage().pixelColor(27, 19))

    def test_crop_holds_deleted_layer_while_done(self) -> None:
        """A crop's undo step holds the saved layer states, which share their buffers with the layers it deleted."""
        self.app_config.set(AppConfig.WARN_WHEN_CROP_DELETES_LAYERS, False)
        outside = self.add_layer('outside', 4, QSize(4, 4), QPoint(26, 18))
        self.image_stack.move_layer(outside, self.image_stack.layer_stack, 0)
        state_buffers = held_buffers(self.image_stack.layer_stack.save_state())
        layer_buffers = held_buffers(outside)
        # The saved state shares the deleted layer's buffer, so holding the layer too adds nothing:
        self.assertLessEqual(layer_buffers.items(), state_buffers.items())
        state_bytes = sum(state_buffers.values())
        self.undo_stack.clear()
        resize_canvas(self.image_stack, CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(),
                      LayerResizeMode.RESIZE_NONE, True)
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(outside))
        self.assertEqual(self.undo_stack.history_bytes(), state_bytes)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), state_bytes)
        self.undo_stack.redo()
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(outside))

    @patch(ERROR_DIALOG)
    def test_crop_blocked_by_locked_layer(self, error_dialog) -> None:
        """Cropping a locked layer shows an error and changes nothing."""
        self.small.set_locked(True)
        self.undo_stack.clear()
        before = self.capture()
        resize_canvas(self.image_stack, CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(),
                      LayerResizeMode.RESIZE_NONE, True)
        error_dialog.assert_called_once()
        self.capture().assert_matches(before, 'blocked crop')
        self.assertEqual(0, self.undo_stack.undo_count())

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_crop_converts_text_layer(self, _) -> None:
        """Cropping through a text layer converts it to an image layer, which undo turns back into the text layer."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(text_layer))
        self.assertEqual([], self.image_stack.text_layers)
        self.undo_stack.undo()
        self.assertIsInstance(self.image_stack.layer_stack.child_layers[0], TextLayer)
        self.assertIs(text_layer, self.image_stack.layer_stack.child_layers[0])

    def test_expand_right_angle_rotated_layer(self) -> None:
        """RESIZE_ALL grows a layer rotated by 90 degrees to the new canvas without changing its pixels."""
        rotated = self.add_layer('rotated', 3, QSize(12, 20), min_alpha=60)
        rotated.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(26, 2))
        self.image_stack.move_layer(rotated, self.image_stack.layer_stack, 0)
        self._expanded(LayerResizeMode.RESIZE_ALL)
        self.assertEqual(QRect(QPoint(), EXPANDED_SIZE), rotated.transformed_bounds)

    def test_expand_rotated_layer(self) -> None:
        """RESIZE_ALL leaves a layer rotated by 30 degrees at its size and rotation, moving it with the canvas."""
        rotated = self.add_layer('rotated', 3, QSize(10, 10))
        rotation = QTransform().rotate(30) * QTransform.fromTranslate(16, 4)
        rotated.set_transform(rotation)
        self.image_stack.move_layer(rotated, self.image_stack.layer_stack, 0)
        self._expanded(LayerResizeMode.RESIZE_ALL)
        self.assertEqual(QSize(10, 10), rotated.size)
        self.assertEqual(rotation * QTransform.fromTranslate(EXPAND_OFFSET.x(), EXPAND_OFFSET.y()), rotated.transform)

    def _assert_covers_canvas(self, layer: ImageLayer) -> None:
        """Checks that a layer covers the canvas, extending past each edge by less than one layer pixel."""
        inverse, _ = layer.transform.inverted()
        canvas = map_rect_precise(self.image_stack.bounds, inverse)
        bounds = layer.bounds
        for overhang in (canvas.left() - bounds.x(), canvas.top() - bounds.y(),
                         bounds.x() + bounds.width() - canvas.right(), bounds.y() + bounds.height() - canvas.bottom()):
            self.assertGreater(overhang, -1e-5)
            self.assertLess(overhang, 1.0)

    def _assert_same_scale(self, expected: QTransform, layer: ImageLayer) -> None:
        """Checks that a layer's transform differs from another only by translation."""
        transform = layer.transform
        self.assertEqual((expected.m11(), expected.m12(), expected.m21(), expected.m22()),
                         (transform.m11(), transform.m12(), transform.m21(), transform.m22()))

    def test_expand_fractionally_scaled_layer(self) -> None:
        """RESIZE_ALL expands a layer at a fractional scale over the canvas, keeping its scale and pixels. Only the
        composite along the layer's old edge changes."""
        self.image_stack.remove_layer(self.full)
        self.image_stack.remove_layer(self.group)
        scaled = self.add_layer('scaled', 3, QSize(10, 10))
        scale = QTransform.fromScale(1.5, 1.5) * QTransform.fromTranslate(5, 3)
        scaled.set_transform(scale)
        old_image = scaled.image
        old_composite = full_render(self.image_stack)
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            EXPANDED_SIZE, EXPAND_OFFSET.x(), EXPAND_OFFSET.y(), LayerResizeMode.RESIZE_ALL, False))
        self._assert_same_scale(scale, scaled)
        self._assert_covers_canvas(scaled)

        moved_scale = scale * QTransform.fromTranslate(EXPAND_OFFSET.x(), EXPAND_OFFSET.y())
        old_origin = scaled.transform.inverted()[0].map(moved_scale.map(QPointF()))
        old_bounds = QRect(QPoint(round(old_origin.x()), round(old_origin.y())), old_image.size())
        self.assert_images_equal(scaled.image.copy(old_bounds), old_image)

        interior = QRect(5, 3, 15, 15).adjusted(2, 2, -2, -2)
        self.assert_images_equal(after.composite.copy(interior.translated(EXPAND_OFFSET)),
                                 old_composite.copy(interior))
        outside = QRect(5, 3, 15, 15).translated(EXPAND_OFFSET).adjusted(-1, -1, 1, 1)
        self.assert_images_equal(after.composite, masked_to_rect(after.composite, outside))

    def test_expand_full_image_scaled_layer_repeatedly(self) -> None:
        """FULL_IMAGE_LAYERS_ONLY keeps expanding a scaled layer whose pixels don't line up with the canvas edges,
        without flattening it when cropping is on."""
        self.image_stack.remove_layer(self.full)
        self.image_stack.remove_layer(self.group)
        width, height = CANVAS_SIZE.width(), CANVAS_SIZE.height()
        cases = [
            ('1.6', QSize(20, 15), QTransform.fromScale(1.6, 1.6)),
            ('whole number', QSize(16, 12), QTransform.fromScale(2, 2)),
            ('flipped', QSize(20, 15), QTransform.fromScale(-1.6, 1.6) * QTransform.fromTranslate(width, 0)),
            ('turned', QSize(15, 20), QTransform.fromScale(1.6, 1.6) * QTransform(0, 1, -1, 0, width, 0)),
            ('downscaled', QSize(40, 30), QTransform.fromScale(0.8, 0.8)),
        ]
        for crop_layers in (False, True):
            for label, size, transform in cases:
                with self.subTest(label, crop_layers=crop_layers):
                    scaled = self.add_layer('scaled', 3, size)
                    scaled.set_transform(transform)
                    self.assertEqual(QRect(QPoint(), CANVAS_SIZE), scaled.transformed_bounds)
                    # Uneven growth, then growth on one side at a time:
                    for step, (dx, dy, dw, dh) in enumerate(((3, 1, 7, 5), (0, 0, 5, 0), (5, 0, 5, 0), (0, 3, 0, 3))):
                        new_size = self.image_stack.size + QSize(dw, dh)
                        resize_canvas(self.image_stack, new_size, dx, dy, LayerResizeMode.FULL_IMAGE_LAYERS_ONLY,
                                      crop_layers)
                        with self.subTest(step=step):
                            self._assert_same_scale(transform, scaled)
                            self._assert_covers_canvas(scaled)
                    self.image_stack.remove_layer(scaled)
                    resize_canvas(self.image_stack, QSize(width, height), 0, 0, LayerResizeMode.RESIZE_NONE, False)

    def test_crop_fractionally_scaled_layer(self) -> None:
        """Cropping through a layer at a fractional scale bakes its scale into its pixels, leaving the cropped
        composite unchanged."""
        scaled = self.add_layer('scaled', 3, QSize(10, 10), min_alpha=60)
        scaled.set_transform(QTransform.fromScale(1.5, 1.5) * QTransform.fromTranslate(12, 8))
        self.image_stack.move_layer(scaled, self.image_stack.layer_stack, 0)
        old_composite = full_render(self.image_stack)
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assert_images_equal(after.composite, old_composite.copy(CROP_RECT))
        self._assert_same_scale(QTransform(), scaled)

    def _assert_expand_keeps_skewed_layer(self, mode: LayerResizeMode) -> None:
        """Expands the canvas over an unrotated, skewed layer whose bounds fill the canvas, and checks that it keeps
        its size and skew, moving with the canvas."""
        size = QSize(CANVAS_SIZE.width() - CANVAS_SIZE.height() // 2, CANVAS_SIZE.height())
        skewed = self.add_layer('skewed', 3, size)
        skew = QTransform().shear(0.5, 0.0)
        skewed.set_transform(skew)
        self.assertEqual(QRect(QPoint(), CANVAS_SIZE), skewed.transformed_bounds)
        self.image_stack.move_layer(skewed, self.image_stack.layer_stack, 0)
        self._expanded(mode)
        self.assertEqual(size, skewed.size)
        self.assertEqual(skew * QTransform.fromTranslate(EXPAND_OFFSET.x(), EXPAND_OFFSET.y()), skewed.transform)

    def test_expand_all_keeps_skewed_layer(self) -> None:
        """RESIZE_ALL leaves a skewed layer at 0 degrees at its size and skew."""
        self._assert_expand_keeps_skewed_layer(LayerResizeMode.RESIZE_ALL)

    def test_expand_full_image_layers_keeps_skewed_layer(self) -> None:
        """FULL_IMAGE_LAYERS_ONLY leaves a skewed layer that fills the canvas at its size and skew."""
        self._assert_expand_keeps_skewed_layer(LayerResizeMode.FULL_IMAGE_LAYERS_ONLY)

    def test_crop_rotated_layer(self) -> None:
        """Cropping through a layer rotated by 45 degrees bakes its rotation into its pixels, leaving the cropped
        composite unchanged."""
        rotated = self.add_layer('rotated', 3, QSize(10, 10), min_alpha=60)
        rotated.set_transform(QTransform().rotate(45) * QTransform.fromTranslate(16, 4))
        self.image_stack.move_layer(rotated, self.image_stack.layer_stack, 0)
        old_composite = full_render(self.image_stack)
        _, after = self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assert_images_equal(after.composite, old_composite.copy(CROP_RECT))
        self.assertEqual(QTransform.fromTranslate(rotated.transform.dx(), rotated.transform.dy()), rotated.transform)

    def test_crop_moves_selection_and_context_pins(self) -> None:
        """Cropping moves the selection's pixels with the canvas, drops context pins left outside it, and undo
        restores both."""
        selection_layer = self.image_stack.selection_layer
        old_selection = masked_to_rect(selection_layer.image, CROP_RECT).copy(CROP_RECT)
        self.image_stack.context_pins.set_points([QPoint(8, 8), QPoint(30, 20)], False)
        self.assert_undo_redo(lambda: resize_canvas(self.image_stack,
            CROP_RECT.size(), -CROP_RECT.x(), -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True))
        self.assert_images_equal(selection_layer.image, old_selection)
        self.assertEqual([QPoint(2, 4)], self.image_stack.context_pins.points)
        self.undo_stack.undo()
        self.assertEqual([QPoint(8, 8), QPoint(30, 20)], self.image_stack.context_pins.points)


class ScaleAllLayersTest(ImageStackOpTestCase):
    """Tests canvas_ops.scale_all_layers."""

    def test_undo_restores_generation_area(self) -> None:
        """Undoing a crop or a reduced image size brings back a generation area that no longer fit, and redo fits it
        again."""
        image_stack = self.image_stack
        image_stack.generation_area = image_stack.bounds
        area = image_stack.generation_area
        half = CANVAS_SIZE / 2
        for name, action in (('crop', lambda: resize_canvas(image_stack, CROP_RECT.size(), -CROP_RECT.x(),
                                                            -CROP_RECT.y(), LayerResizeMode.RESIZE_NONE, True)),
                             ('scale', lambda: scale_all_layers(image_stack, half.width(), half.height()))):
            with self.subTest(action=name):
                action()
                reduced = image_stack.generation_area
                self.assertNotEqual(reduced.size(), area.size())
                self.undo_stack.undo()
                self.assertEqual(image_stack.generation_area, area)
                self.assertEqual(self.cache.get(Cache.EDIT_SIZE), area.size())
                self.undo_stack.redo()
                self.assertEqual(image_stack.generation_area, reduced)
                self.undo_stack.undo()

    def test_scale_all_layers_is_one_undo_step(self) -> None:
        """Scaling the image is undone in one step, restoring the image size and every layer's content."""
        layers = [self.add_layer(f'layer {i}', i) for i in range(2)]
        self.undo_stack.clear()
        initial_images = [layer.image for layer in layers]
        scale_all_layers(self.image_stack, 20, 10, Image.Resampling.NEAREST)
        self.assertEqual(self.image_stack.size, QSize(20, 10))
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assertEqual(self.image_stack.size, CANVAS_SIZE)
        for layer, initial_image in zip(layers, initial_images):
            self.assert_images_equal(layer.image, initial_image)

    def _assert_layer_bounds_scale(self, transform: QTransform, size: QSize) -> None:
        """Scales the image to size with resampling, checking that the layer's bounds scale with the canvas."""
        layer = self.add_layer('layer', 1, QSize(16, 8))
        layer.set_transform(transform)
        old_bounds = layer.transformed_bounds
        x_scale = size.width() / CANVAS_SIZE.width()
        y_scale = size.height() / CANVAS_SIZE.height()
        expected = QRect(round(old_bounds.x() * x_scale), round(old_bounds.y() * y_scale),
                         round(old_bounds.width() * x_scale), round(old_bounds.height() * y_scale))
        self.assert_undo_redo(lambda: scale_all_layers(self.image_stack, size.width(), size.height(),
                                                       Image.Resampling.NEAREST))
        self.assertEqual(expected, layer.transformed_bounds)

    def test_resampled_scale_moves_translated_layer(self) -> None:
        """Resampling a translated layer scales its offset with the canvas."""
        self._assert_layer_bounds_scale(QTransform.fromTranslate(4, 6), CANVAS_SIZE * 2)

    def test_resampled_scale_keeps_rotated_layer_in_place(self) -> None:
        """Resampling a rotated layer scales its bounds with the canvas, with each axis taking the canvas axis it
        lies along."""
        rotation = QTransform.fromTranslate(-8, -4) * QTransform().rotate(90) * QTransform.fromTranslate(12, 10)
        self._assert_layer_bounds_scale(rotation, QSize(CANVAS_SIZE.width() * 2, CANVAS_SIZE.height() * 3))

    def _assert_selection_scaled(self, size: QSize, expected_bounds: QRect) -> None:
        """Selects a rectangle, scales the image to size, and checks the selection mask under undo and redo."""
        self.add_layer('layer', 1)
        select_rect(self.image_stack, QRect(2, 2, 12, 10))
        selection_layer = self.image_stack.selection_layer
        self.assert_undo_redo(lambda: scale_all_layers(self.image_stack, size.width(), size.height()))
        self.assertEqual(QRect(QPoint(), size), selection_layer.transformed_bounds)
        self.assertEqual(expected_bounds, selection_layer.get_content_bounds())
        alpha_values = set(image_data_as_numpy_8bit(selection_layer.image)[:, :, 3].ravel().tolist())
        self.assertLessEqual(len(alpha_values), 2, 'selection mask should stay binary')

    def test_scale_up_scales_selection(self) -> None:
        """A whole-number upscale scales the selection mask exactly."""
        self._assert_selection_scaled(CANVAS_SIZE * 2, QRect(4, 4, 24, 20))

    def test_fractional_scale_keeps_selection_binary(self) -> None:
        """A fractional scale samples the nearest mask pixel, so the selection stays binary."""
        self._assert_selection_scaled(QSize(48, 36), QRect(3, 3, 18, 15))

    def test_scale_down_scales_selection(self) -> None:
        """Downscaling shrinks the selection mask with the image."""
        self._assert_selection_scaled(CANVAS_SIZE / 2, QRect(1, 1, 6, 5))


class LayerToImageSizeTest(ImageStackOpTestCase):
    """Tests merge_ops.layer_to_image_size on image, transformed and text layers, and on groups."""

    def setUp(self) -> None:
        super().setUp()
        self.group = self.add_group('group')
        self.small = self.add_layer('small', 1, QSize(10, 8), QPoint(3, 5), self.group, min_alpha=60)
        self.overflow = self.add_layer('overflow', 2, QSize(20, 20), QPoint(20, 12), self.group, min_alpha=60)
        self.full = self.add_layer('full', 3, min_alpha=60)

    def assert_fits_canvas(self, layer) -> None:
        """Resizes layer as one undo step, checking that the composite is unchanged and the layer fills the canvas
        with no transform."""
        self.assert_composite_kept(lambda: layer_to_image_size(self.image_stack, layer))
        self.assertEqual(QRect(QPoint(), CANVAS_SIZE), layer.bounds)
        self.assertTrue(layer.transform.isIdentity())

    def assert_composite_kept(self, operation) -> None:
        """Checks operation with assert_undo_redo, and that it leaves the composite unchanged."""
        before, after = self.assert_undo_redo(operation)
        self.assert_images_equal(after.composite, before.composite, 'composite changed')

    def assert_no_change(self, operation) -> None:
        """Checks that operation adds no undo step and changes nothing."""
        self.undo_stack.clear()
        before = self.capture()
        operation()
        self.capture().assert_matches(before, 'unchanged')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_grow_layer(self) -> None:
        """A small offset layer grows to the canvas, keeping its pixels in place."""
        self.assert_fits_canvas(self.small)

    def test_crop_layer(self) -> None:
        """A layer extending past the canvas loses its content outside the canvas."""
        self.assert_fits_canvas(self.overflow)

    def test_rotated_layer(self) -> None:
        """A rotated layer's rotation is baked into its pixels, which render the same as before."""
        self.small.set_transform(QTransform().rotate(30) * QTransform.fromTranslate(16, 4))
        self.assert_fits_canvas(self.small)

    def test_canvas_sized_layer_does_nothing(self) -> None:
        """A layer that already fills the canvas is left alone, with no error."""
        with patch(ERROR_DIALOG) as error_dialog:
            self.assert_no_change(lambda: layer_to_image_size(self.image_stack, self.full))
        error_dialog.assert_not_called()

    @patch(ERROR_DIALOG)
    def test_locked_layer_blocked(self, error_dialog) -> None:
        """A locked layer shows an error and changes nothing."""
        self.small.set_locked(True)
        self.assert_no_change(lambda: layer_to_image_size(self.image_stack, self.small))
        error_dialog.assert_called_once()

    @patch(ERROR_DIALOG)
    def test_group(self, error_dialog) -> None:
        """A group resizes each unlocked image layer it holds in one undo step, skipping locked and canvas-sized
        layers."""
        self.full.set_transform(QTransform())
        self.image_stack.move_layer(self.full, self.group, 0)
        locked = self.add_layer('locked', 4, QSize(6, 6), QPoint(1, 1), self.group)
        locked.set_locked(True)
        self.assert_composite_kept(lambda: layer_to_image_size(self.image_stack, self.group))
        error_dialog.assert_not_called()
        canvas = QRect(QPoint(), CANVAS_SIZE)
        self.assertEqual([canvas, canvas, canvas, QRect(1, 1, 6, 6)],
                         [layer.transformed_bounds for layer in self.group.child_layers])

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_text_layer_outside_canvas(self, _) -> None:
        """A text layer reaching past the canvas converts to an image layer, which undo turns back into text."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        text_layer.set_transform(QTransform.fromTranslate(16, 12))
        self.assert_composite_kept(lambda: layer_to_image_size(self.image_stack, text_layer))
        converted = self.image_stack.layer_stack.child_layers[0]
        self.assertIsInstance(converted, ImageLayer)
        self.assertEqual(QRect(QPoint(), CANVAS_SIZE), converted.transformed_bounds)
        self.undo_stack.undo()
        self.assertIs(text_layer, self.image_stack.layer_stack.child_layers[0])

    @patch(CONFIRM_RENDER_TEXT, return_value=False)
    def test_text_layer_conversion_declined(self, _) -> None:
        """Declining to convert a text layer leaves it unchanged."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        text_layer.set_transform(QTransform.fromTranslate(16, 12))
        self.assert_no_change(lambda: layer_to_image_size(self.image_stack, text_layer))

    @patch(CONFIRM_RENDER_TEXT)
    def test_text_layer_inside_canvas(self, confirm) -> None:
        """A text layer inside the canvas is left alone without asking to convert it."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.assert_no_change(lambda: layer_to_image_size(self.image_stack, text_layer))
        confirm.assert_not_called()


if __name__ == '__main__':
    unittest.main()
