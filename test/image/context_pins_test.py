"""Tests ContextPins: editing pins with undo, how pins stretch `image_stack_queries.selection_gen_area`, and how
canvas geometry changes and loading move or clear them."""
import sys

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.image.layers.canvas_ops import resize_canvas, scale_all_layers
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.image_stack_queries import selection_gen_area
from intrapaint.image.layers.layer_resize_mode import LayerResizeMode
from intrapaint.undo_stack import UndoStack
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

IMAGE_SIZE = QSize(512, 512)
GENERATION_AREA = QRect(100, 100, 200, 200)
SELECTION_BOUNDS = QRect(150, 150, 20, 20)


class ContextPinsTest(IntraPaintTestCase):
    """Tests an image stack's context pins, and how they stretch the inpainting crop."""

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.INPAINT_FULL_RES_PADDING, 0)
        self.app_config.set(AppConfig.MASK_BLUR, 0)
        self.image_stack = ImageStack(IMAGE_SIZE, GENERATION_AREA.size(), QSize(8, 8), QSize(1024, 1024),
                                      UndoStack(), self.app_config, self.cache)
        self.image_stack.generation_area = GENERATION_AREA
        self.selection_layer = self.image_stack.selection_layer
        self.pins_changed = self.connect_mock(self.image_stack.context_pins.changed)
        UndoStack().clear()

    def _select(self, bounds: QRect) -> None:
        with self.selection_layer.borrow_image() as mask_image:
            painter = QPainter(mask_image)
            painter.fillRect(bounds, Qt.GlobalColor.black)
            painter.end()

    def test_selection_bounds_cover_whole_image(self) -> None:
        """get_selection_bounds includes selected pixels outside the generation area, and is None when empty."""
        self.assertIsNone(self.selection_layer.get_selection_bounds())
        self._select(SELECTION_BOUNDS)
        self._select(QRect(400, 20, 10, 10))
        self.assertEqual(self.selection_layer.get_selection_bounds(), QRect(QPoint(150, 20), QPoint(409, 169)))

    def test_crop_grows_to_fit_mask_blur_band(self) -> None:
        """Context below the blur band's width is raised to it, measured at the grown crop's scale."""
        self.cache.set(Cache.GENERATION_SIZE, QSize(100, 100))
        self.app_config.set(AppConfig.MASK_BLUR, 4)  # Band reaches 10 generation px.
        self._select(SELECTION_BOUNDS)
        crop = selection_gen_area(self.image_stack)
        assert crop is not None
        # The band is ceil(10 * crop width / 100) image pixels, and context grows to match it.
        margin = SELECTION_BOUNDS.left() - crop.left()
        self.assertEqual(crop.width(), crop.height())
        self.assertEqual(margin, 3)
        self.assertLessEqual(-(-10 * crop.width() // 100), margin)

    def test_no_pins_crops_to_selection(self) -> None:
        """Without pins, a square selection inside a square area crops to the selection."""
        self._select(SELECTION_BOUNDS)
        self.assertEqual(selection_gen_area(self.image_stack), SELECTION_BOUNDS)

    def test_one_sided_pin_stretches_crop(self) -> None:
        """A pin to one side stretches the crop to include it, then the crop grows to the area's aspect ratio."""
        self._select(SELECTION_BOUNDS)
        self.image_stack.context_pins.add(QPoint(200, 160))
        self.assertEqual(selection_gen_area(self.image_stack), QRect(QPoint(150, 135), QPoint(200, 185)))
        self.assertEqual(selection_gen_area(self.image_stack, include_context_pins=False), SELECTION_BOUNDS)

    def test_pin_outside_area_clamps_to_area_edge(self) -> None:
        """A pin outside the generation area stretches the crop only as far as the area's edge."""
        self._select(SELECTION_BOUNDS)
        self.image_stack.context_pins.add(QPoint(50, 160))
        self.assertEqual(selection_gen_area(self.image_stack), QRect(QPoint(100, 125), QPoint(169, 194)))

    def test_pins_without_selection_give_no_crop(self) -> None:
        """Pins alone don't make a crop: they only count while something is selected."""
        self.image_stack.context_pins.add(QPoint(120, 120))
        self.image_stack.context_pins.add(QPoint(250, 250))
        self.assertIsNone(selection_gen_area(self.image_stack))

    def test_pins_count_with_context_limit_ignored(self) -> None:
        """With ignore_config, pins stretch the crop even while the context limit is off."""
        self.cache.set(Cache.INPAINT_FULL_RES, False)
        self._select(SELECTION_BOUNDS)
        self.image_stack.context_pins.add(QPoint(200, 160))
        self.assertIsNone(selection_gen_area(self.image_stack))
        self.assertEqual(selection_gen_area(self.image_stack, True), QRect(QPoint(150, 135), QPoint(200, 185)))

    def test_add_remove_clear_undo_redo(self) -> None:
        """Adding, removing and clearing pins are each one undoable step."""
        first = QPoint(10, 10)
        second = QPoint(20, 20)
        undo_stack = UndoStack()
        self.image_stack.context_pins.add(first)
        self.image_stack.context_pins.add(second)
        self.assertEqual(self.image_stack.context_pins.points, [first, second])
        self.image_stack.context_pins.remove(first)
        self.assertEqual(self.image_stack.context_pins.points, [second])
        self.image_stack.context_pins.clear()
        self.assertEqual(self.image_stack.context_pins.points, [])
        self.assertEqual(undo_stack.undo_count(), 4)

        undo_stack.undo()
        self.assertEqual(self.image_stack.context_pins.points, [second])
        undo_stack.undo()
        self.assertEqual(self.image_stack.context_pins.points, [first, second])
        undo_stack.undo()
        self.assertEqual(self.image_stack.context_pins.points, [first])
        undo_stack.redo()
        undo_stack.redo()
        self.assertEqual(self.image_stack.context_pins.points, [second])
        self.pins_changed.assert_called_with([second])

    def test_duplicate_pin_adds_nothing(self) -> None:
        """Adding a pin where one already is changes nothing and records no undo step."""
        self.image_stack.context_pins.add(QPoint(10, 10))
        self.image_stack.context_pins.add(QPoint(10, 10))
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(10, 10)])
        self.assertEqual(UndoStack().undo_count(), 1)
        self.assertEqual(self.pins_changed.call_count, 1)

    def test_select_none_keeps_pins(self) -> None:
        """Clearing the selection leaves pins in place."""
        self._select(SELECTION_BOUNDS)
        self.image_stack.context_pins.add(QPoint(10, 10))
        self.selection_layer.clear()
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(10, 10)])

    def test_resize_canvas_moves_and_drops_pins(self) -> None:
        """Resizing the canvas moves pins with the image content and drops the ones left outside, undoably."""
        pins = [QPoint(10, 10), QPoint(100, 100), QPoint(400, 400)]
        self.image_stack.context_pins.set_points(pins)
        resize_canvas(self.image_stack, QSize(300, 300), -50, -50, LayerResizeMode.RESIZE_NONE, False)
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(50, 50)])
        UndoStack().undo()
        self.assertEqual(self.image_stack.context_pins.points, pins)

    def test_scale_moves_pins(self) -> None:
        """Scaling the image scales pin positions, undoably."""
        pins = [QPoint(10, 20), QPoint(511, 511)]
        self.image_stack.context_pins.set_points(pins)
        scale_all_layers(self.image_stack, 256, 1024)
        self.assertEqual(self.image_stack.context_pins.points, [QPoint(5, 40), QPoint(255, 1022)])
        UndoStack().undo()
        self.assertEqual(self.image_stack.context_pins.points, pins)

    def test_load_image_clears_pins(self) -> None:
        """Loading a new image removes pins."""
        self.image_stack.context_pins.set_points([QPoint(10, 10)])
        new_image = QImage(QSize(256, 256), QImage.Format.Format_ARGB32_Premultiplied)
        new_image.fill(Qt.GlobalColor.white)
        self.image_stack.load_image(new_image)
        self.assertEqual(self.image_stack.context_pins.points, [])
