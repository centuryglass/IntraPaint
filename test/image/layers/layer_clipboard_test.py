"""Tests `LayerClipboard` copy, cut and paste, and clearing selected content, with image layers, transformed layers and
groups.

Pasted content is checked by rendering: with the source hidden, the pasted layer must render the same pixels the
source rendered inside the selection.
"""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import clear_selected
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.text_rect import TextRect
from test.image.layers.image_stack_state import ImageStackOpTestCase, masked_to_rect, noise_image, select_rect
from test.render_assertions import full_render

SELECTED = QRect(5, 4, 15, 12)
CONFIRM_RENDER_TEXT = 'intrapaint.image.layers.non_destructive_layer.request_confirmation'


class CopyPasteTest(ImageStackOpTestCase):
    """Builds [top, group [inner a, inner b], bottom] with a rectangular selection."""

    def setUp(self) -> None:
        super().setUp()
        self.top, self.group, self.inner_a, self.inner_b, self.bottom = self.add_nested_layers()
        self.stack = self.image_stack.layer_stack
        select_rect(self.image_stack, SELECTED)

    def render_alone(self, layer: Layer) -> QImage:
        """Returns the canvas render with every other top-level layer hidden."""
        hidden = [other for other in self.stack.child_layers if other is not layer and other.visible]
        for other in hidden:
            other.set_visible(False)
        image = full_render(self.image_stack)
        for other in hidden:
            other.set_visible(True)
        return image

    def paste(self) -> ImageLayer:
        """Pastes as one undo step, checked with undo and redo, and returns the pasted layer."""
        _, after = self.assert_undo_redo(self.image_stack.clipboard.paste)
        pasted = after.active_layer
        assert isinstance(pasted, ImageLayer)
        self.assertEqual('Paste layer', pasted.name)
        return pasted

    def assert_copy_pastes(self, source: Layer) -> ImageLayer:
        """Copies source's selected content and pastes it above the top layer, checking the pasted layer renders the
        pixels source rendered inside the selection."""
        expected = masked_to_rect(self.render_alone(source), SELECTED)
        self.undo_stack.clear()
        before = self.capture()
        self.image_stack.clipboard.copy_selected(source)
        self.capture().assert_matches(before, 'copy')
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        self.assertEqual(0, self.stack.get_layer_index(pasted))
        self.assert_images_equal(self.render_alone(pasted), expected)
        return pasted

    def test_copy_paste_image_layer(self) -> None:
        """Pasting a layer's selected content adds a layer above it, cropped to the copied content."""
        pasted = self.assert_copy_pastes(self.top)
        self.assertEqual(SELECTED.intersected(self.top.transformed_bounds), pasted.transformed_bounds)

    def test_copy_merged_pastes_visible_composite_in_selection(self) -> None:
        """Copy merged copies every visible layer combined inside the selection, skipping hidden layers."""
        self.bottom.set_visible(False)
        expected = masked_to_rect(full_render(self.image_stack), SELECTED)
        copied = self.image_stack.clipboard.copy_merged()
        self.assertIsNotNone(copied)
        self.undo_stack.clear()
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        self.assertEqual(CompositeMode.NORMAL, pasted.composition_mode)
        self.assertEqual(1.0, pasted.opacity)
        for layer in list(self.stack.child_layers):
            if layer is not pasted:
                layer.set_visible(False)
        self.assert_images_equal(full_render(self.image_stack), expected)

    def test_copy_merged_offset_selection_at_canvas_edge(self) -> None:
        """Copy merged copies the composite where a selection offset from the canvas overlaps the canvas corner."""
        selection_layer = self.image_stack.selection_layer
        selection_layer.set_transform(QTransform.fromTranslate(-4, -3))
        select_rect(self.image_stack, QRect(-10, -10, 20, 18))
        expected = masked_to_rect(full_render(self.image_stack), QRect(0, 0, 10, 8))
        self.assertIsNotNone(self.image_stack.clipboard.copy_merged())
        self.undo_stack.clear()
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        for layer in list(self.stack.child_layers):
            if layer is not pasted:
                layer.set_visible(False)
        self.assert_images_equal(full_render(self.image_stack), expected)

    def test_copy_merged_without_selection_copies_whole_image(self) -> None:
        """With nothing selected, Copy merged copies the whole visible composite."""
        self.image_stack.selection_layer.clear()
        expected = full_render(self.image_stack)
        self.image_stack.clipboard.copy_merged()
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        for layer in list(self.stack.child_layers):
            if layer is not pasted:
                layer.set_visible(False)
        self.assert_images_equal(full_render(self.image_stack), masked_to_rect(expected, expected.rect()))

    def test_copy_paste_transformed_layer(self) -> None:
        """A rotated, translucent layer's copy keeps its rotation and opacity, and renders the same selected pixels."""
        self.top.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(16, 1))
        self.top.set_opacity(0.7)
        pasted = self.assert_copy_pastes(self.top)
        self.assertEqual(self.top.transform.m12(), pasted.transform.m12())
        self.assertEqual(0.7, pasted.opacity)

    def test_copy_paste_keeps_opacity_and_mode(self) -> None:
        """A pasted layer keeps the copied layer's opacity and composite mode, in every mode."""
        for mode in CompositeMode:
            with self.subTest(mode=mode.name):
                self.undo_stack.clear()
                self.setUp()
                self.top.set_opacity(0.5)
                self.top.set_composition_mode(mode)
                pasted = self.assert_copy_pastes(self.top)
                self.assertEqual((0.5, mode), (pasted.opacity, pasted.composition_mode))

    def test_cut_paste_translucent_blended_layer(self) -> None:
        """Cutting and pasting a translucent layer in a non-Normal mode restores the composite exactly."""
        self.top.set_opacity(0.4)
        self.top.set_composition_mode(CompositeMode.MULTIPLY)
        self.image_stack.active_layer = self.top
        original = full_render(self.image_stack)
        self.assert_undo_redo(lambda: self.image_stack.clipboard.cut_selected(self.top))
        pasted = self.paste()
        self.assertEqual((0.4, CompositeMode.MULTIPLY), (pasted.opacity, pasted.composition_mode))
        self.assert_images_equal(full_render(self.image_stack), original)

    def test_copy_paste_group(self) -> None:
        """A group's copy is its rendered content, with the group's opacity and its children's modes applied."""
        self.group.set_opacity(0.6)
        self.inner_a.set_composition_mode(CompositeMode.DIFFERENCE)
        self.group.set_composition_mode(CompositeMode.SCREEN)
        pasted = self.assert_copy_pastes(self.group)
        # The group's opacity and mode are already in the rendered pixels:
        self.assertEqual((1.0, CompositeMode.NORMAL), (pasted.opacity, pasted.composition_mode))

    def test_paste_into_group_above_active_layer(self) -> None:
        """Pasting while a layer in a group is active puts the pasted layer above it in the group."""
        self.image_stack.clipboard.copy_selected(self.top)
        self.image_stack.active_layer = self.inner_b
        pasted = self.paste()
        self.assertEqual([self.inner_a, pasted, self.inner_b], self.group.child_layers)

    def test_paste_nothing_copied(self) -> None:
        """Paste does nothing before anything is copied."""
        self.undo_stack.clear()
        before = self.capture()
        self.image_stack.clipboard.paste()
        self.capture().assert_matches(before, 'paste')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_cut_returns_removed_content(self) -> None:
        """A cut returns the content it removed, matching what paste puts in the new layer."""
        removed = self.image_stack.clipboard.cut_selected(self.top)
        assert removed is not None
        pasted = self.paste()
        self.assert_images_equal(removed, pasted.image)

    def test_clear_leaves_copy_buffer(self) -> None:
        """clear_selected copies nothing: paste afterwards still pastes the earlier copy."""
        self.image_stack.clipboard.copy_selected(self.bottom)
        self.assertTrue(clear_selected(self.image_stack, self.top))
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        self.assertEqual(SELECTED.intersected(self.bottom.transformed_bounds), pasted.transformed_bounds)

    def test_paste_image(self) -> None:
        """paste_image creates a layer with the given image at the given transform, in one undo step."""
        image = noise_image(QSize(10, 8), 5)
        _, after = self.assert_undo_redo(lambda: self.image_stack.clipboard.paste_image(image, QTransform.fromTranslate(3, 4)))
        pasted = after.active_layer
        assert isinstance(pasted, ImageLayer)
        self.assertEqual('Paste layer', pasted.name)
        self.assert_images_equal(pasted.image, image)
        self.assertEqual(QRect(3, 4, 10, 8), pasted.transformed_bounds)

    def test_cut_paste_image_layer(self) -> None:
        """Cutting clears the selected pixels in one undo step, and pasting the cut content restores the composite."""
        original = full_render(self.image_stack)
        before_top = self.render_alone(self.top)
        self.image_stack.active_layer = self.top
        self.assert_undo_redo(lambda: self.image_stack.clipboard.cut_selected(self.top))
        self.assert_images_equal(self.render_alone(self.top), self._cleared(before_top, SELECTED))
        self.paste()
        self.assert_images_equal(full_render(self.image_stack), original)

    def test_cut_paste_group(self) -> None:
        """Cutting from a group clears the selection from every child, and pasting puts the group's pixels back."""
        self.group.set_opacity(0.6)
        self.inner_a.set_composition_mode(CompositeMode.MULTIPLY)
        self.top.set_visible(False)
        self.bottom.set_visible(False)
        original = full_render(self.image_stack)
        self.assert_undo_redo(lambda: self.image_stack.clipboard.cut_selected(self.group))
        self.assert_images_equal(full_render(self.image_stack), self._cleared(original, SELECTED))
        self.image_stack.active_layer = self.top
        self.paste()
        self.assert_images_equal(full_render(self.image_stack), original)

    def test_clear_selected_rotated_child(self) -> None:
        """Clearing from a group clears a rotated child's pixels inside the selection only."""
        self.inner_b.set_transform(QTransform().rotate(90) * QTransform.fromTranslate(24, 2))
        before_group = self.render_alone(self.group)
        self.assert_undo_redo(lambda: clear_selected(self.image_stack, self.group))
        self.assert_images_equal(self.render_alone(self.group), self._cleared(before_group, SELECTED))

    def test_copy_with_mask(self) -> None:
        """copy_selected with an explicit mask copies the masked pixels instead of the selection."""
        mask_rect = QRect(1, 1, 6, 4)
        mask = QImage(self.top.size, QImage.Format.Format_ARGB32_Premultiplied)
        mask.fill(Qt.GlobalColor.transparent)
        painter = QPainter(mask)
        painter.fillRect(mask_rect, Qt.GlobalColor.black)
        painter.end()
        copied = self.image_stack.clipboard.copy_selected(self.top, mask)
        assert copied is not None
        self.assert_images_equal(copied, self.top.image.copy(mask_rect))
        pasted = self.paste()
        self.assertEqual(mask_rect.translated(self.top.transformed_bounds.topLeft()), pasted.transformed_bounds)

    def _add_text_layer(self) -> TextLayer:
        text_data = TextRect()
        text_data.text = 'text'
        text_data.size = QSize(24, 16)
        return self.image_stack.create_text_layer(text_data, self.stack, 0)

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_cut_paste_text_layer(self, _) -> None:
        """Cutting from a text layer converts it to an image layer in one undo step, and pasting the cut content
        restores the composite."""
        text_layer = self._add_text_layer()
        original = full_render(self.image_stack)
        self.assert_undo_redo(lambda: self.image_stack.clipboard.cut_selected(text_layer))
        self.assertEqual([], self.image_stack.text_layers)
        self.image_stack.active_layer = self.stack.child_layers[0]
        self.paste()
        self.assert_images_equal(full_render(self.image_stack), original)

    @patch(CONFIRM_RENDER_TEXT, return_value=False)
    def test_cut_text_layer_declined(self, _) -> None:
        """Declining to convert a text layer cancels the cut, and keeps the earlier copy for paste."""
        text_layer = self._add_text_layer()
        self.image_stack.clipboard.copy_selected(self.top)
        self.undo_stack.clear()
        before = self.capture()
        self.assertIsNone(self.image_stack.clipboard.cut_selected(text_layer))
        self.capture().assert_matches(before, 'declined cut')
        self.assertEqual(0, self.undo_stack.undo_count())
        self.image_stack.active_layer = self.top
        pasted = self.paste()
        self.assertEqual(SELECTED.intersected(self.top.transformed_bounds), pasted.transformed_bounds)

    @patch(CONFIRM_RENDER_TEXT)
    def test_cut_text_layer_nothing_selected(self, confirm) -> None:
        """Cutting from a text layer with no content in the selection leaves it unchanged without asking, and
        returns None."""
        text_layer = self._add_text_layer()
        select_rect(self.image_stack, QRect(28, 20, 4, 4))
        self.undo_stack.clear()
        before = self.capture()
        self.assertIsNone(self.image_stack.clipboard.cut_selected(text_layer))
        self.capture().assert_matches(before, 'empty cut')
        self.assertEqual(0, self.undo_stack.undo_count())
        confirm.assert_not_called()

    def _add_text_to_group(self) -> TextLayer:
        """Adds a text layer to the group, where the selection covers its text."""
        text_layer = self._add_text_layer()
        self.image_stack.move_layer(text_layer, self.group, 0)
        return text_layer

    @patch(CONFIRM_RENDER_TEXT, return_value=True)
    def test_cut_group_holding_text(self, _) -> None:
        """Cutting from a group converts the text layers it clears, in one undo step, and clears the whole selection."""
        self._add_text_to_group()
        self.top.set_visible(False)
        self.bottom.set_visible(False)
        expected = self._cleared(full_render(self.image_stack), SELECTED)
        self.assert_undo_redo(lambda: self.image_stack.clipboard.cut_selected(self.group))
        self.assertEqual([], self.image_stack.text_layers)
        self.assert_images_equal(full_render(self.image_stack), expected)

    @patch(CONFIRM_RENDER_TEXT, return_value=False)
    def test_clear_group_holding_text_declined(self, _) -> None:
        """Declining to convert a group's text layers leaves the whole group unchanged."""
        self._add_text_to_group()
        self.undo_stack.clear()
        before = self.capture()
        self.assertFalse(clear_selected(self.image_stack, self.group))
        self.capture().assert_matches(before, 'declined clear')
        self.assertEqual(0, self.undo_stack.undo_count())

    @patch(CONFIRM_RENDER_TEXT)
    def test_clear_group_keeps_unaffected_text(self, confirm) -> None:
        """Clearing a group keeps a text layer that is locked, or has no text in the selection, without asking."""
        text_layer = self._add_text_to_group()
        for name, locked, selection in (('locked', True, SELECTED), ('not selected', False, QRect(28, 20, 4, 4))):
            with self.subTest(name):
                text_layer.set_locked(locked)
                select_rect(self.image_stack, selection)
                self.assertTrue(clear_selected(self.image_stack, self.group))
                self.assertEqual([text_layer], self.image_stack.text_layers)
        confirm.assert_not_called()

    def test_empty_group(self) -> None:
        """Copying, cutting and clearing an empty group change nothing and keep the earlier copy. So do the same
        commands with no layers left, when the layer stack is active."""
        clipboard = self.image_stack.clipboard
        clipboard.copy_selected(self.top)
        empty_group = self.image_stack.create_layer_group('empty')
        self.image_stack.active_layer = empty_group
        for name in ('empty group', 'no layers'):
            if name == 'no layers':
                for layer in list(self.stack.child_layers):
                    self.image_stack.remove_layer(layer)
                self.assertIs(self.stack, self.image_stack.active_layer)
            with self.subTest(name):
                self.undo_stack.clear()
                before = self.capture()
                self.assertTrue(clipboard.copy_selected().isNull())
                self.assertIsNone(clipboard.cut_selected())
                self.assertTrue(clear_selected(self.image_stack))
                self.capture().assert_matches(before, name)
                self.assertEqual(0, self.undo_stack.undo_count())
        pasted = self.paste()
        self.assertEqual(SELECTED.intersected(self.top.transformed_bounds), pasted.transformed_bounds)

    @staticmethod
    def _cleared(image: QImage, rect: QRect) -> QImage:
        cleared = image.copy()
        painter = QPainter(cleared)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.fillRect(rect, Qt.GlobalColor.transparent)
        painter.end()
        return cleared


if __name__ == '__main__':
    unittest.main()
