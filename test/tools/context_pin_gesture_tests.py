"""Right-button context pin tests shared by every selection tool except the selection brush, which pins its own."""
from PySide6.QtCore import QPoint, Qt

from intrapaint.config.cache import Cache
from intrapaint.tools.context_pin_dragger import CONTEXT_PIN_CONTROL_HINT
from intrapaint.undo_stack import UndoStack

RIGHT = Qt.MouseButton.RightButton


class ContextPinGestureTests:
    """Mixin for `SelectionToolTestCase` subclasses: the right button adds, moves and removes context pins.

    The test case sets `selection_layer` and drives the tool under test with `mouse_drag`, `mouse_press`,
    `mouse_move` and `mouse_release`. The pins sit well apart and inside the 64x48 image.
    """

    # pylint: disable=no-member

    def test_right_click_adds_pin_without_selecting(self) -> None:
        """A right-click away from every pin adds a pin there, selects nothing, and records one undo step."""
        self.mouse_drag([QPoint(20, 20)], RIGHT)
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(20, 20)])
        self.assertTrue(self.selection_layer.is_empty())
        self.assertEqual(UndoStack().undo_count(), 1)
        UndoStack().undo()
        self.assertEqual(self.image_stack.context_pins.points, [])

    def test_right_drag_moves_existing_pin(self) -> None:
        """A right-drag from a pin moves it, leaves other pins alone, and records one undo step."""
        self.image_stack.context_pins.set_points([QPoint(20, 20), QPoint(50, 40)], False)
        self.mouse_drag([QPoint(20, 20), QPoint(30, 25), QPoint(40, 10)], RIGHT)
        self.assertCountEqual(self.image_stack.context_pins.points, [QPoint(50, 40), QPoint(40, 10)])
        self.assertTrue(self.selection_layer.is_empty())
        self.assertEqual(UndoStack().undo_count(), 1)
        UndoStack().undo()
        self.assertCountEqual(self.image_stack.context_pins.points, [QPoint(20, 20), QPoint(50, 40)])

    def test_right_click_on_pin_removes_it(self) -> None:
        """A right-click on an existing pin removes it, as one undo step."""
        self.image_stack.context_pins.set_points([QPoint(20, 20)], False)
        self.mouse_drag([QPoint(20, 20)], RIGHT)
        self.assertEqual(self.image_stack.context_pins.points, [])
        self.assertEqual(UndoStack().undo_count(), 1)
        UndoStack().undo()
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(20, 20)])

    def test_release_off_image_deletes_pin(self) -> None:
        """Dropping a dragged pin outside the image deletes it, as one undo step."""
        self.image_stack.context_pins.set_points([QPoint(20, 20)], False)
        self.mouse_drag([QPoint(20, 20), QPoint(5, 20), QPoint(-20, 20)], RIGHT)
        self.assertEqual(self.image_stack.context_pins.points, [])
        self.assertEqual(UndoStack().undo_count(), 1)
        UndoStack().undo()
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(20, 20)])

    def test_no_pin_editing_or_hint_without_generator(self) -> None:
        """With no image generator loaded, the right button leaves pins alone and the control hint omits pins."""
        pin_hint_start = CONTEXT_PIN_CONTROL_HINT.split('}', 1)[1]
        self.assertIn(pin_hint_start, self.tool.get_input_hint())
        self.cache.set(Cache.IMAGE_GENERATION_AVAILABLE, False)
        self.assertNotIn(pin_hint_start, self.tool.get_input_hint())
        self.mouse_drag([QPoint(20, 20)], RIGHT)
        self.assertEqual(self.image_stack.context_pins.points, [])
        self.image_stack.context_pins.set_points([QPoint(30, 30)], False)
        self.mouse_drag([QPoint(30, 30), QPoint(40, 40)], RIGHT)
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(30, 30)])
        self.assertEqual(UndoStack().undo_count(), 0)

    def test_left_button_adds_no_pin(self) -> None:
        """The left button never touches context pins."""
        self.image_stack.context_pins.set_points([QPoint(20, 20)], False)
        self.mouse_drag([QPoint(20, 20), QPoint(30, 30)])
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(20, 20)])
