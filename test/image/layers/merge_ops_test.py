"""Tests merge_ops merges: merge_layer_down, merge_group, flatten_layer and merge_all_visible, with undo and redo.

A merge that keeps every pixel's inputs the same must leave the composite unchanged, so most expectations here are the
composite from before the merge.
"""
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QImage, QTransform

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.merge_ops import flatten_layer, layer_is_flat, merge_all_visible, merge_group, \
    merge_layer_down
from intrapaint.image.text_rect import TextRect
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import (image_content_bounds, image_data_as_numpy_8bit,
                                                image_data_as_numpy_8bit_readonly)
from test.image.layers.image_stack_state import CANVAS_SIZE, ImageStackOpTestCase, noise_image

ERROR_DIALOG = 'intrapaint.image.layers.merge_ops.show_error_dialog'
CONFIRM = 'intrapaint.image.layers.merge_ops.request_confirmation'
CONFIRM_RENDER_TEXT = 'intrapaint.image.layers.non_destructive_layer.request_confirmation'

TOP_SIZE = QSize(14, 10)
TOP_OFFSET = QPoint(20, 16)
# A top layer offset that puts part of its content past the base's bounds:
EDGE_OFFSET = QPoint(24, 18)


def _text_data() -> TextRect:
    text_data = TextRect()
    text_data.text = 'text'
    text_data.size = QSize(24, 16)
    return text_data


class MergeTestCase(ImageStackOpTestCase):
    """Adds checks for operations that must not change the composite."""

    def assert_composite_kept(self, operation) -> None:
        """Checks operation with assert_undo_redo, and that it leaves the composite unchanged."""
        before, after = self.assert_undo_redo(operation)
        self.assert_images_equal(after.composite, before.composite, 'composite changed')

    def assert_composite_close(self, operation) -> None:
        """Checks operation with assert_undo_redo, and that it changes no composite channel by more than one.

        Smooth sampling through a transform rounds differently when drawn onto a layer than onto the composite.
        """
        before, after = self.assert_undo_redo(operation)
        difference = (image_data_as_numpy_8bit_readonly(after.composite).astype(int)
                      - image_data_as_numpy_8bit_readonly(before.composite))
        self.assertLessEqual(np.abs(difference).max(), 1, 'composite changed')

    def assert_blocked(self, operation, error_dialog: MagicMock) -> None:
        """Checks that operation shows one error and changes nothing."""
        self.undo_stack.clear()
        before = self.capture()
        operation()
        error_dialog.assert_called_once()
        self.capture().assert_matches(before, 'blocked merge')
        self.assertEqual(0, self.undo_stack.undo_count())


class MergeLayerDownTest(MergeTestCase):
    """Tests merge_ops.merge_layer_down."""

    def setUp(self) -> None:
        super().setUp()
        self.top = self.add_layer('top', 1, TOP_SIZE, TOP_OFFSET, min_alpha=60)
        self.base = self.add_layer('base', 2, min_alpha=60)
        self.image_stack.active_layer = self.top

    def test_merge_down(self) -> None:
        """The base layer grows to hold both layers, the top layer is removed, and the base becomes active."""
        self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, self.top))
        self.assertEqual([self.base], self.image_stack.layer_stack.child_layers)
        self.assertIs(self.base, self.image_stack.active_layer)
        self.assertEqual(QRect(QPoint(), CANVAS_SIZE).united(QRect(TOP_OFFSET, TOP_SIZE)),
                         self.base.transformed_bounds)

    def test_merge_down_composite_modes(self) -> None:
        """The top layer's opacity and composite mode apply when merging onto the bottom layer."""
        for mode in CompositeMode:
            with self.subTest(mode=mode.name):
                self.undo_stack.clear()
                self.setUp()
                self.top.set_composition_mode(mode)
                self.top.set_opacity(0.6)
                self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, self.top))

    def test_merge_down_onto_translucent_base(self) -> None:
        """The base layer's opacity applies to the base content only, not to the merged top layer."""
        self.base.set_opacity(0.5)
        self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, self.top))
        self.assertEqual(1.0, self.base.opacity)
        self.undo_stack.undo()
        self.assertEqual(0.5, self.base.opacity)

    def test_merge_down_onto_translucent_alpha_locked_base(self) -> None:
        """An alpha-locked base keeps its alpha at its old opacity, with the opacity baked into its pixels."""
        self.base.set_opacity(0.5)
        self.base.set_alpha_locked(True)
        base_alpha = image_data_as_numpy_8bit_readonly(self.base.image)[:, :, 3].astype(int)
        self.assert_undo_redo(lambda: merge_layer_down(self.image_stack, self.top))
        expected_alpha = np.zeros((26, 34))
        expected_alpha[:base_alpha.shape[0], :base_alpha.shape[1]] = base_alpha / 2
        self.assertEqual(1.0, self.base.opacity)
        merged_alpha = image_data_as_numpy_8bit_readonly(self.base.image)[:, :, 3].astype(int)
        self.assertLessEqual(np.abs(merged_alpha - expected_alpha).max(), 1)

    def test_merge_down_transformed(self) -> None:
        """A rotated top layer merges onto a translated base in its rendered position."""
        self.top.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(12, 2))
        self.base.set_transform(QTransform.fromTranslate(-3, 4))
        self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, self.top))
        self.assertEqual(QTransform.fromTranslate(-3, 2), self.base.transform)

    def test_merge_down_smooth_rotation(self) -> None:
        """A top layer rotated off the pixel grid merges with the smooth sampling the composite draws it with."""
        self.top.set_transform(QTransform().rotate(30) * QTransform.fromTranslate(TOP_OFFSET.x(), TOP_OFFSET.y()))
        self.assert_composite_close(lambda: merge_layer_down(self.image_stack, self.top))

    def clear_margin(self, layer: ImageLayer, margin: int) -> None:
        """Makes every pixel of layer within margin of its edges transparent."""
        image = layer.image
        np_image = image_data_as_numpy_8bit(image)
        content = np_image[margin:-margin, margin:-margin].copy()
        np_image[:] = 0
        np_image[margin:-margin, margin:-margin] = content
        layer.image = image

    def rotate_top(self, degrees: float, offset: QPoint) -> None:
        """Rotates the top layer around its center, placed at offset."""
        center_x, center_y = TOP_SIZE.width() / 2, TOP_SIZE.height() / 2
        self.top.set_transform(QTransform.fromTranslate(-center_x, -center_y) * QTransform().rotate(degrees)
                               * QTransform.fromTranslate(offset.x() + center_x, offset.y() + center_y))

    def assert_base_and_content_bounds(self, base_rect: QRect, base_transform: QTransform) -> None:
        """Checks that the merged base covers only its old bounds and its content."""
        old_to_new = base_transform * self.base.transform.inverted()[0]
        old_bounds = map_rect_precise(base_rect, old_to_new).toAlignedRect()
        self.assertEqual(old_bounds.united(image_content_bounds(self.base.image)), self.base.bounds)

    def test_merge_down_rotated_crops_transparent_area(self) -> None:
        """A rotated top layer's transparent area outside the base is cropped from the merged layer."""
        self.clear_margin(self.top, 3)
        self.rotate_top(45, EDGE_OFFSET)
        uncropped = map_rect_precise(self.top.bounds, self.top.transform).toAlignedRect().united(self.base.bounds)
        self.assert_composite_close(lambda: merge_layer_down(self.image_stack, self.top))
        self.assert_base_and_content_bounds(QRect(QPoint(), CANVAS_SIZE), QTransform())
        self.assertNotEqual(QRect(QPoint(), CANVAS_SIZE), self.base.transformed_bounds)
        self.assertTrue(uncropped.contains(self.base.transformed_bounds))
        self.assertNotEqual(uncropped, self.base.transformed_bounds)

    def test_merge_down_axis_aligned_keeps_top_bounds(self) -> None:
        """A top layer aligned with the base keeps its transparent area, flipped or turned a quarter turn."""
        self.clear_margin(self.top, 3)
        for degrees in (0, 90, 180):
            with self.subTest(degrees=degrees):
                self.undo_stack.clear()
                self.setUp()
                self.clear_margin(self.top, 3)
                self.rotate_top(degrees, EDGE_OFFSET)
                top_bounds = map_rect_precise(self.top.bounds, self.top.transform).toAlignedRect()
                self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, self.top))
                self.assertEqual(QRect(QPoint(), CANVAS_SIZE).united(top_bounds), self.base.transformed_bounds)

    def test_merge_down_rotated_repeatedly(self) -> None:
        """Merging down through layers at alternating angles keeps only the base bounds and content each time.

        The second merge resamples content onto the rotated bottom layer, so only its bounds are checked.
        """
        bottom = self.add_layer('bottom', 3, TOP_SIZE, min_alpha=60)
        self.rotate_top(45, TOP_OFFSET)
        self.base.image = noise_image(TOP_SIZE, 2, 60)
        self.base.set_transform(QTransform.fromTranslate(TOP_OFFSET.x(), TOP_OFFSET.y()))
        self.top, rotated_top = bottom, self.top
        self.rotate_top(45, TOP_OFFSET)
        bottom_transform = bottom.transform
        self.top = rotated_top
        self.assert_composite_close(lambda: merge_layer_down(self.image_stack, self.top))
        self.assert_base_and_content_bounds(QRect(QPoint(), TOP_SIZE),
                                            QTransform.fromTranslate(TOP_OFFSET.x(), TOP_OFFSET.y()))
        self.top, self.base = self.base, bottom
        self.assert_undo_redo(lambda: merge_layer_down(self.image_stack, self.top))
        self.assert_base_and_content_bounds(QRect(QPoint(), TOP_SIZE), bottom_transform)

    def test_merge_down_alpha_locked_base(self) -> None:
        """Merging onto an alpha-locked base keeps the base's alpha channel, inside and outside its old bounds."""
        self.base.image = self.base.image.copy(QRect(0, 0, 24, 20))
        self.base.set_alpha_locked(True)
        base_alpha = image_data_as_numpy_8bit_readonly(self.base.image)[:, :, 3].copy()
        self.assert_undo_redo(lambda: merge_layer_down(self.image_stack, self.top))
        expected_alpha = np.zeros((26, 34), dtype=np.uint8)
        expected_alpha[:20, :24] = base_alpha
        np.testing.assert_array_equal(image_data_as_numpy_8bit_readonly(self.base.image)[:, :, 3], expected_alpha)

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_merge_text_layer_down(self, _) -> None:
        """A text layer converts to an image before merging, and undo restores the text layer."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, text_layer))
        self.assertEqual([], self.image_stack.text_layers)
        self.undo_stack.undo()
        self.assertIs(text_layer, self.image_stack.layer_stack.child_layers[0])

    @patch(CONFIRM_RENDER_TEXT, return_value=False)
    def test_merge_text_layer_down_cancelled(self, _) -> None:
        """Declining to convert a text layer cancels the merge."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.undo_stack.clear()
        before = self.capture()
        merge_layer_down(self.image_stack, text_layer)
        self.capture().assert_matches(before, 'cancelled merge')
        self.assertEqual(0, self.undo_stack.undo_count())

    @patch(ERROR_DIALOG)
    def test_merge_down_hidden_blocked(self, error_dialog) -> None:
        """Hidden layers can't be merged, whether the hidden layer is the top or the base."""
        for hidden in (self.top, self.base):
            with self.subTest(hidden=hidden.name):
                error_dialog.reset_mock()
                hidden.set_visible(False)
                self.assert_blocked(lambda: merge_layer_down(self.image_stack, self.top), error_dialog)
                hidden.set_visible(True)

    def test_merge_group_down_does_nothing(self) -> None:
        """A group can't be merged down onto the layer below it."""
        group = self.add_group('group')
        self.image_stack.move_layer(group, self.image_stack.layer_stack, 1)
        self.add_layer('child', 3, parent=group)
        self.undo_stack.clear()
        before = self.capture()
        merge_layer_down(self.image_stack, group)
        self.capture().assert_matches(before, 'merging group down')
        self.assertEqual(0, self.undo_stack.undo_count())

    @patch(ERROR_DIALOG)
    def test_merge_down_onto_locked_blocked(self, error_dialog) -> None:
        """A locked base layer blocks the merge."""
        self.base.set_locked(True)
        self.assert_blocked(lambda: merge_layer_down(self.image_stack, self.top), error_dialog)

    @patch(ERROR_DIALOG)
    def test_merge_down_onto_group_blocked(self, error_dialog) -> None:
        """A group below blocks the merge."""
        group = self.add_group('group')
        self.image_stack.move_layer(group, self.image_stack.layer_stack, 1)
        self.add_layer('child', 3, parent=group)
        self.assert_blocked(lambda: merge_layer_down(self.image_stack, self.top), error_dialog)

    def test_merge_down_bottom_layer_does_nothing(self) -> None:
        """Merging the bottom layer of a group does nothing."""
        self.undo_stack.clear()
        before = self.capture()
        merge_layer_down(self.image_stack, self.base)
        self.capture().assert_matches(before, 'merging bottom layer')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_merge_down_in_group(self) -> None:
        """Merging inside a group merges onto the layer below within the group."""
        group = self.add_group('group')
        top = self.add_layer('inner top', 3, TOP_SIZE, QPoint(2, 2), group, min_alpha=60)
        inner_base = self.add_layer('inner base', 4, QSize(10, 10), QPoint(6, 8), group, min_alpha=60)
        self.assert_composite_kept(lambda: merge_layer_down(self.image_stack, top))
        self.assertEqual([inner_base], group.child_layers)


class MergeGroupTest(MergeTestCase):
    """Tests merge_ops.merge_group and flatten_layer on groups, checking exact pixels."""

    def setUp(self) -> None:
        super().setUp()
        self.group = self.add_group('group')
        self.child_a = self.add_layer('a', 1, QSize(16, 12), QPoint(2, 3), self.group, min_alpha=60)
        self.child_b = self.add_layer('b', 2, QSize(18, 14), QPoint(10, 8), self.group, min_alpha=60)

    def _assert_merges_to_one_layer(self) -> ImageLayer:
        self.assert_composite_kept(lambda: merge_group(self.image_stack, self.group))
        merged = self.image_stack.layer_stack.child_layers[0]
        assert isinstance(merged, ImageLayer)
        self.assertEqual('group', merged.name)
        return merged

    @staticmethod
    def content_bounds(layer: ImageLayer) -> QRect:
        """Returns the canvas bounds of a layer's non-transparent pixels."""
        return image_content_bounds(layer.image).translated(layer.transformed_bounds.topLeft())

    def test_merge_group(self) -> None:
        """A group of offset translucent layers merges to one layer covering the group's bounds."""
        merged = self._assert_merges_to_one_layer()
        self.assertEqual(self.group.bounds, merged.transformed_bounds)

    def test_merge_group_child_modes(self) -> None:
        """Child opacity and composite modes are applied by the merge."""
        for mode in CompositeMode:
            with self.subTest(mode=mode.name):
                self.undo_stack.clear()
                self.setUp()
                self.child_a.set_composition_mode(mode)
                self.child_a.set_opacity(0.7)
                self._assert_merges_to_one_layer()

    def test_merge_group_opacity_and_isolate(self) -> None:
        """Group opacity applies to the merged layer's pixels, for isolated and non-isolated groups."""
        for isolate in (False, True):
            with self.subTest(isolate=isolate):
                self.undo_stack.clear()
                self.setUp()
                self.group.set_isolate(isolate)
                self.group.set_opacity(0.5)
                self._assert_merges_to_one_layer()

    def test_merge_nested_group(self) -> None:
        """Nested groups and their children merge into the outer group's layer."""
        inner = self.add_group('inner', self.group)
        self.add_layer('inner child', 3, QSize(8, 8), QPoint(20, 1), inner, min_alpha=60)
        inner.set_opacity(0.6)
        merged = self._assert_merges_to_one_layer()
        self.assertEqual(QRect(2, 1, 26, 21), merged.transformed_bounds)

    def test_merge_group_with_hidden_child(self) -> None:
        """A hidden child isn't drawn into the merged layer."""
        self.child_b.set_visible(False)
        merged = self._assert_merges_to_one_layer()
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(self.child_b))
        self.assertEqual(self.child_a.transformed_bounds, self.content_bounds(merged))

    def test_merge_group_over_opaque_layer(self) -> None:
        """A group over an opaque layer merges without taking in the layer beneath."""
        base = self.add_layer('base', 3)
        merged = self._assert_merges_to_one_layer()
        self.assertEqual([merged, base], self.image_stack.layer_stack.child_layers)

    def test_merge_layer_stack_does_nothing(self) -> None:
        """merge_group ignores the root layer stack and non-group layers."""
        self.undo_stack.clear()
        before = self.capture()
        merge_group(self.image_stack, self.image_stack.layer_stack)
        merge_group(self.image_stack, self.child_a)
        self.capture().assert_matches(before, 'ignored merge')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_flatten_image_layer(self) -> None:
        """Flattening a translucent, transformed layer over an opaque layer bakes its opacity and transform in."""
        layer = self.add_layer('flattened', 4, QSize(10, 12), min_alpha=60)
        self.image_stack.move_layer(layer, self.image_stack.layer_stack, 0)
        self.add_layer('base', 3)
        layer.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(20, 4))
        layer.set_opacity(0.5)
        self.assert_composite_kept(lambda: flatten_layer(self.image_stack, layer))
        flattened = self.image_stack.layer_stack.child_layers[0]
        assert isinstance(flattened, ImageLayer)
        self.assertTrue(layer_is_flat(flattened))

    def test_layer_is_flat(self) -> None:
        """Only a group with no children, or an image layer at full opacity in Normal mode with a whole-pixel offset,
        is flat."""
        self.assertTrue(layer_is_flat(self.child_a))
        self.assertFalse(layer_is_flat(self.group))
        self.assertTrue(layer_is_flat(self.add_group('empty')))
        for change, undo in ((lambda: self.child_a.set_opacity(0.5), lambda: self.child_a.set_opacity(1.0)),
                             (lambda: self.child_a.set_composition_mode(CompositeMode.MULTIPLY),
                              lambda: self.child_a.set_composition_mode(CompositeMode.NORMAL)),
                             (lambda: self.child_a.set_transform(QTransform.fromTranslate(2.5, 3)),
                              lambda: self.child_a.set_transform(QTransform.fromTranslate(2, 3))),
                             (lambda: self.child_a.set_transform(QTransform().rotate(90)),
                              lambda: self.child_a.set_transform(QTransform.fromTranslate(2, 3)))):
            change()
            self.assertFalse(layer_is_flat(self.child_a))
            undo()
            self.assertTrue(layer_is_flat(self.child_a))

    def test_flatten_layer_in_group(self) -> None:
        """A translucent layer inside a group flattens in place within the group."""
        self.child_b.image = noise_image(self.child_b.size, 5)
        self.child_a.set_opacity(0.5)
        self.assert_composite_kept(lambda: flatten_layer(self.image_stack, self.child_a))
        flattened = self.group.child_layers[0]
        assert isinstance(flattened, ImageLayer)
        self.assertEqual([flattened, self.child_b], self.group.child_layers)
        self.assertTrue(layer_is_flat(flattened))

    def test_flatten_text_layer(self) -> None:
        """Flattening a text layer replaces it with an image layer, which undo turns back into the text layer."""
        self.group.set_visible(False)
        self.add_layer('base', 3)
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.assert_composite_kept(lambda: flatten_layer(self.image_stack, text_layer))
        self.assertEqual([], self.image_stack.text_layers)
        self.assertIsInstance(self.image_stack.layer_stack.child_layers[0], ImageLayer)
        self.undo_stack.undo()
        self.assertIs(text_layer, self.image_stack.layer_stack.child_layers[0])

    def test_flatten_over_translucent_layer(self) -> None:
        """Flattening a translucent layer over translucent content leaves the composite within 8-bit rounding."""
        self.child_a.set_opacity(0.5)
        before, after = self.assert_undo_redo(lambda: flatten_layer(self.image_stack, self.child_a))
        def pixels(image: QImage) -> np.ndarray:
            return image_data_as_numpy_8bit(image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)).astype(int)

        max_difference = np.abs(pixels(before.composite) - pixels(after.composite)).max()
        self.assertLessEqual(max_difference, 2)

    @patch(ERROR_DIALOG)
    def test_flatten_hidden_layer_blocked(self, error_dialog) -> None:
        """A hidden layer or group can't be flattened, since its rendered content is empty."""
        self.child_a.set_opacity(0.5)
        for hidden in (self.child_a, self.group):
            with self.subTest(hidden=hidden.name):
                error_dialog.reset_mock()
                hidden.set_visible(False)
                self.assert_blocked(lambda: flatten_layer(self.image_stack, hidden), error_dialog)
                hidden.set_visible(True)


class MergeAllVisibleTest(MergeTestCase):
    """Tests merge_ops.merge_all_visible beyond test_merge_all_visible in image_stack_test.py."""

    def setUp(self) -> None:
        super().setUp()
        self.top = self.add_layer('top', 1, TOP_SIZE, TOP_OFFSET, min_alpha=60)
        self.hidden = self.add_layer('hidden', 2, QSize(6, 6), QPoint(-4, -4))
        self.hidden.set_visible(False)
        self.group = self.add_group('group')
        self.child = self.add_layer('child', 3, QSize(16, 12), QPoint(-2, 3), self.group, min_alpha=60)
        self.child.set_composition_mode(CompositeMode.MULTIPLY)
        self.child_base = self.add_layer('child base', 4, QSize(12, 12), QPoint(4, 2), self.group, min_alpha=60)
        self.group.set_opacity(0.6)
        self.bottom = self.add_layer('bottom', 5, min_alpha=60)

    def test_merge_all_visible_with_group(self) -> None:
        """Visible layers and groups merge into one layer below the hidden layer, matching the old composite."""
        self.assert_composite_kept(lambda: merge_all_visible(self.image_stack))
        merged = self.image_stack.active_layer
        self.assertEqual([self.hidden, merged], self.image_stack.layer_stack.child_layers)
        assert isinstance(merged, ImageLayer)
        self.assertEqual(QRect(QPoint(-2, 0), QSize(36, 26)),
                         image_content_bounds(merged.image).translated(merged.transformed_bounds.topLeft()))

    @patch(CONFIRM, return_value=True)
    def test_merge_all_visible_drops_hidden_child(self, confirm) -> None:
        """A hidden layer inside a merged group is deleted once the user confirms."""
        self.child_base.set_visible(False)
        self.assert_composite_kept(lambda: merge_all_visible(self.image_stack))
        confirm.assert_called_once()
        self.assertFalse(self.image_stack.layer_stack.contains_recursive(self.child_base))

    @patch(CONFIRM, return_value=False)
    def test_merge_all_visible_hidden_child_cancelled(self, _) -> None:
        """Declining to delete a hidden child cancels the merge."""
        self.child_base.set_visible(False)
        self.undo_stack.clear()
        before = self.capture()
        merge_all_visible(self.image_stack)
        self.capture().assert_matches(before, 'cancelled merge')
        self.assertEqual(0, self.undo_stack.undo_count())

    @patch(ERROR_DIALOG)
    def test_merge_all_visible_locked_blocked(self, error_dialog) -> None:
        """A locked layer inside a visible group blocks the merge."""
        self.child.set_locked(True)
        self.assert_blocked(lambda: merge_all_visible(self.image_stack), error_dialog)

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_merge_all_visible_with_text_layer(self, _) -> None:
        """A visible text layer is rendered into the merged layer."""
        text_layer = self.image_stack.create_text_layer(_text_data(), self.image_stack.layer_stack, 0)
        self.assert_composite_kept(lambda: merge_all_visible(self.image_stack))
        self.assertEqual([], self.image_stack.text_layers)
        self.undo_stack.undo()
        self.assertIs(text_layer, self.image_stack.layer_stack.child_layers[0])


if __name__ == '__main__':
    unittest.main()
