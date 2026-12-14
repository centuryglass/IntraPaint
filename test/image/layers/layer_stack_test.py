"""Tests that a LayerStack, with no selection layer, generation area or rendering, edits its layer tree with undo."""
import sys

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer_stack import LayerStack
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)


class LayerStackTest(IntraPaintTestCase):
    """Builds a bare LayerStack, as a stack of mask layers would."""

    def setUp(self) -> None:
        super().setUp()
        self.layer_stack = LayerStack('masks', self.undo_stack)
        self.root = self.layer_stack.layer_stack

    def _add_image_layer(self, name: str) -> ImageLayer:
        """Inserts a filled image layer above the active layer as one undo step, the way a subclass adds its own
        layer types."""
        pixels = QImage(QSize(4, 4), QImage.Format.Format_ARGB32_Premultiplied)
        pixels.fill(QColor(255, 0, 0))
        image = ImageLayer(pixels, name, self.undo_stack)
        parent, index = self.layer_stack.new_layer_placement()
        self.undo_stack.commit_action(lambda: self.layer_stack.insert_layer_without_undo(image, parent, index),
                                      lambda: self.layer_stack.remove_layer_without_undo(image),
                                      'LayerStackTest.add_image_layer')
        return image

    def test_create_move_remove_and_undo(self) -> None:
        """Groups and layers are created, moved and removed, and undoing each step restores the tree and the active
        layer."""
        self.assertFalse(hasattr(self.layer_stack, 'selection_layer'))
        group = self.layer_stack.create_layer_group('group')
        self.assertIs(group, self.layer_stack.active_layer)
        image = self._add_image_layer('mask')
        self.assertEqual([image], group.child_layers)
        self.assertTrue(self.layer_stack.has_image)

        self.layer_stack.move_layer(image, self.root, 0)
        self.assertEqual([image, group], self.root.child_layers)
        self.assertGreater(image.z_value, group.z_value)

        self.layer_stack.remove_layer(group)
        self.assertEqual([image], self.root.child_layers)
        self.assertIs(image, self.layer_stack.active_layer)
        self.assertEqual({image}, self.layer_stack.selected_layers)

        self.undo_stack.undo()
        self.assertEqual([image, group], self.root.child_layers)
        self.assertIs(group, self.layer_stack.active_layer)
        self.undo_stack.undo()
        self.assertEqual([image], group.child_layers)
        self.undo_stack.undo()
        self.assertEqual([], group.child_layers)
        self.undo_stack.undo()
        self.assertEqual([], self.root.child_layers)
        self.assertIs(self.root, self.layer_stack.active_layer)

    def test_content_changed_is_scheduled_and_flushed(self) -> None:
        """Adding a shown, non-empty layer schedules one content_changed, which `flush_content_changed` sends."""
        emitted: list[None] = []
        self.layer_stack.content_changed.connect(lambda: emitted.append(None))
        self._add_image_layer('mask')
        self._add_image_layer('mask 2')
        self.assertEqual([], emitted)
        self.layer_stack.flush_content_changed()
        self.assertEqual(1, len(emitted))

    def test_copy_holds_layer_only_while_undone(self) -> None:
        """A copied layer costs history memory only while the copy is undone and out of the stack."""
        image = self._add_image_layer('mask')
        self.undo_stack.clear()
        self.layer_stack.copy_layer(image)
        self.assertEqual(self.undo_stack.history_bytes(), 0)
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), image.get_qimage().sizeInBytes())

    def test_remove_holds_layer_only_while_done(self) -> None:
        """A removed layer costs history memory only while the removal is done."""
        image = self._add_image_layer('mask')
        self.undo_stack.clear()
        self.layer_stack.remove_layer(image)
        self.assertEqual(self.undo_stack.history_bytes(), image.get_qimage().sizeInBytes())
        self.undo_stack.undo()
        self.assertEqual(self.undo_stack.history_bytes(), 0)
