"""Tests layer_content_ops.fill_selected, stroke_selection and get_layer_selection_mask.

`FillStrokeSelectionTest` uses a rectangle with a hole, plus a separate square, so the outline has inner and outer
edges. Results are checked against goldens of the painted layer's image, and every operation must be one undo step that
leaves the other layers alone. `CroppedSelectionReadTest` checks that reading only the selected area gives the same
pixels as drawing the whole selection image.
"""
from typing import Iterator
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import StrokePosition, fill_selected, get_layer_selection_mask, \
    selection_space_to_layer, stroke_selection
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.text_rect import TextRect
from intrapaint.util.visual.image_utils import create_transparent_image, image_data_as_numpy_8bit
from intrapaint.util.visual.selection_mode import SelectionMode
from test.image.layers.image_stack_state import ImageStackOpTestCase, StackState, MIN_GEN_AREA, MAX_GEN_AREA

GOLDEN_DIR = 'test/resources/test_images/fill_stroke_selection'
FILL_PNG = f'{GOLDEN_DIR}/fill_selected.png'
STROKE_PNG = {position: f'{GOLDEN_DIR}/stroke_{position.value}.png' for position in StrokePosition}
CONFIRM_RENDER_TEXT = 'intrapaint.image.layers.non_destructive_layer.request_confirmation'

CANVAS = QSize(64, 48)
OUTER = QRect(8, 8, 36, 28)
HOLE = QRect(20, 16, 12, 10)
SQUARE = QRect(50, 6, 8, 8)
# The painted layer sits offset from the canvas, and doesn't cover the canvas's right side:
LAYER_OFFSET = QPoint(4, 2)
LAYER_SIZE = QSize(50, 44)
FILL_COLOR = QColor(255, 0, 0, 160)
STROKE_COLOR = QColor(0, 0, 255)
STROKE_WIDTH = 3


class FillStrokeSelectionTest(ImageStackOpTestCase):
    """Builds [painted, bottom], where painted is half covered in green, and selects a ring and a square."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(CANVAS, CANVAS, MIN_GEN_AREA, MAX_GEN_AREA, self.undo_stack, self.app_config,
                                      self.cache)
        image = create_transparent_image(LAYER_SIZE)
        painter = QPainter(image)
        painter.fillRect(QRect(0, 0, LAYER_SIZE.width() // 2, LAYER_SIZE.height()), QColor(0, 200, 0))
        painter.end()
        self.painted = self.image_stack.create_layer('painted', image, layer_index=0)
        self.painted.set_transform(QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y()))
        self.bottom = self.add_layer('bottom', 4, CANVAS, min_alpha=80)
        self.image_stack.active_layer = self.painted
        selection_layer = self.image_stack.selection_layer
        with selection_layer.borrow_image() as mask_image:
            assert mask_image is not None
            mask_image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(mask_image)
            painter.fillRect(OUTER, Qt.GlobalColor.red)
            painter.fillRect(SQUARE, Qt.GlobalColor.red)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(HOLE, Qt.GlobalColor.transparent)
            painter.end()
        self.undo_stack.clear()

    def assert_only_layer_changed(self, before: StackState, after: StackState, changed: ImageLayer) -> None:
        """Asserts that every layer but `changed` has the same pixels and properties before and after."""
        self.assertEqual([state.layer for state in before.layers], [state.layer for state in after.layers])
        for before_layer, after_layer in zip(before.layers, after.layers):
            if before_layer.layer is changed:
                continue
            name = before_layer.properties['name']
            self.assertEqual(before_layer.properties, after_layer.properties, name)
            if before_layer.image is not None:
                assert after_layer.image is not None
                self.assert_images_equal(after_layer.image, before_layer.image, name)

    def test_fill_selected(self) -> None:
        """Fill paints the color over the selected part of the active layer only, in one undo step."""
        before, after = self.assert_undo_redo(lambda: fill_selected(self.image_stack, FILL_COLOR))
        self.assert_only_layer_changed(before, after, self.painted)
        self.assert_image_matches_golden(self.painted.image, FILL_PNG)

    def assert_strokes(self, position: StrokePosition) -> None:
        """Asserts that a stroke outlines the selection's outer, hole and square edges on the active layer only."""
        before, after = self.assert_undo_redo(
            lambda: stroke_selection(self.image_stack, STROKE_COLOR, STROKE_WIDTH, position))
        self.assert_only_layer_changed(before, after, self.painted)
        self.assert_image_matches_golden(self.painted.image, STROKE_PNG[position])

    def test_stroke_inside(self) -> None:
        """An inside stroke runs along the selection edge, within the selection."""
        self.assert_strokes(StrokePosition.INSIDE)

    def test_stroke_center(self) -> None:
        """A centered stroke straddles the selection edge."""
        self.assert_strokes(StrokePosition.CENTER)

    def test_stroke_outside(self) -> None:
        """An outside stroke runs along the selection edge, outside the selection."""
        self.assert_strokes(StrokePosition.OUTSIDE)

    def test_stroke_inside_stays_in_selection(self) -> None:
        """An inside stroke paints no pixel outside the selection, and an outside stroke none inside it."""
        selected = image_data_as_numpy_8bit(get_layer_selection_mask(self.image_stack, self.painted))[:, :, 3] > 0
        for position, allowed in ((StrokePosition.INSIDE, selected), (StrokePosition.OUTSIDE, ~selected)):
            with self.subTest(position=position):
                original = image_data_as_numpy_8bit(self.painted.image).copy()
                stroke_selection(self.image_stack, STROKE_COLOR, STROKE_WIDTH, position)
                changed = (image_data_as_numpy_8bit(self.painted.image) != original).any(axis=2)
                self.undo_stack.undo()
                self.assertTrue(changed.any())
                self.assertFalse((changed & ~allowed).any())

    def test_fill_keeps_alpha_lock(self) -> None:
        """Filling an alpha-locked layer recolors its opaque half and leaves its transparent half transparent."""
        self.painted.alpha_locked = True
        self.undo_stack.clear()
        alpha_before = image_data_as_numpy_8bit(self.painted.image)[:, :, 3].copy()
        fill_selected(self.image_stack, QColor(255, 0, 0))
        pixels = image_data_as_numpy_8bit(self.painted.image)
        self.assertTrue((pixels[:, :, 3] == alpha_before).all())
        local_point = OUTER.topLeft() - LAYER_OFFSET
        self.assertEqual(QColor(255, 0, 0), self.painted.image.pixelColor(local_point))

    def test_group_is_not_painted(self) -> None:
        """Fill and stroke do nothing while a group is active."""
        group = self.add_group('group')
        self.image_stack.active_layer = group
        self.undo_stack.clear()
        before = self.capture()
        fill_selected(self.image_stack, FILL_COLOR)
        stroke_selection(self.image_stack, STROKE_COLOR, STROKE_WIDTH, StrokePosition.CENTER)
        self.capture().assert_matches(before, 'group')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_text_layer_renders_to_image_when_confirmed(self) -> None:
        """Filling a text layer asks to render it to an image layer, and does nothing if declined."""
        text_layer = self.image_stack.create_text_layer(TextRect('text'), self.image_stack.layer_stack, 0)
        self.image_stack.active_layer = text_layer
        self.undo_stack.clear()
        with patch(CONFIRM_RENDER_TEXT, return_value=False):
            fill_selected(self.image_stack, FILL_COLOR)
        self.assertIs(text_layer, self.image_stack.active_layer)
        self.assertEqual(0, self.undo_stack.undo_count())
        with patch(CONFIRM_RENDER_TEXT, return_value=True):
            fill_selected(self.image_stack, FILL_COLOR)
        self.assertNotIsInstance(self.image_stack.active_layer, TextLayer)
        self.assertEqual(1, self.undo_stack.undo_count())


# Selections in canvas coordinates: touching two canvas edges, inside the canvas, and nothing.
CROP_CASE_SELECTIONS = {
    'edges': [QRect(0, 0, 14, 10), QRect(54, 30, 10, 18)],
    'middle': [QRect(20, 14, 18, 16)],
    'empty': [],
}
CROP_CASE_LAYER_TRANSFORMS = {
    'offset': QTransform.fromTranslate(LAYER_OFFSET.x(), LAYER_OFFSET.y()),
    'rotated': QTransform().translate(30, 2).rotate(30).scale(1.25, 0.8),
}
SELECTION_OFFSET = QPoint(7, 3)


def _drawn_over(base: QImage, content: QImage) -> QImage:
    image = base.copy()
    painter = QPainter(image)
    painter.drawImage(0, 0, content)
    painter.end()
    return image


def _full_read_fill(image_stack: ImageStack, layer: Layer, color: QColor) -> QImage:
    """Returns the layer image `fill_selected` should leave, built from the whole selection image."""
    fill = image_stack.selection_layer.image
    painter = QPainter(fill)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(fill.rect(), color)
    painter.end()
    return _drawn_over(layer.image, selection_space_to_layer(image_stack, fill, layer))


def _full_read_stroke(image_stack: ImageStack, layer: Layer, width: int, position: StrokePosition) -> QImage:
    """Returns the layer image `stroke_selection` should leave, stroked over the whole selection image."""
    selection_layer = image_stack.selection_layer
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for polygon in selection_layer.outline:
        points = [point for i, point in enumerate(polygon) if point != polygon[i - 1]]
        if len(points) >= 2:
            path.addPolygon(QPolygonF(points).translated(-selection_layer.position.x(), -selection_layer.position.y()))
            path.closeSubpath()
    stroke = create_transparent_image(selection_layer.size)
    painter = QPainter(stroke)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen_width = width if position == StrokePosition.CENTER else width * 2
    painter.strokePath(path, QPen(STROKE_COLOR, pen_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap,
                                  Qt.PenJoinStyle.MiterJoin))
    if position != StrokePosition.CENTER:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn
                                   if position == StrokePosition.INSIDE
                                   else QPainter.CompositionMode.CompositionMode_DestinationOut)
        painter.drawImage(0, 0, selection_layer.image)
    painter.end()
    return _drawn_over(layer.image, selection_space_to_layer(image_stack, stroke, layer))


class CroppedSelectionReadTest(ImageStackOpTestCase):
    """Compares results read from the selected area with results drawn from the whole selection image.

    Each case combines a selection from `CROP_CASE_SELECTIONS`, a painted layer transform, and a selection layer that
    is either aligned with the canvas or offset from it.
    """

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(CANVAS, CANVAS, MIN_GEN_AREA, MAX_GEN_AREA, self.undo_stack, self.app_config,
                                      self.cache)
        self.painted = self.add_layer('painted', 2, LAYER_SIZE)
        self.group = self.add_group('group')
        self.add_layer('grouped', 3, QSize(20, 16), QPoint(36, 28), parent=self.group)
        self.image_stack.active_layer = self.painted

    def _set_case(self, rects: list[QRect], layer_transform: QTransform, offset_selection: bool) -> None:
        self.painted.set_transform(layer_transform)
        offset = SELECTION_OFFSET if offset_selection else QPoint()
        self.image_stack.selection_layer.set_transform(QTransform.fromTranslate(offset.x(), offset.y()))
        selection_layer = self.image_stack.selection_layer
        selection_layer.clear()
        for rect in rects:
            selection_layer.compose_path(self._rect_path(rect.translated(-selection_layer.position)),
                                         SelectionMode.ADD)
        self.undo_stack.clear()

    @staticmethod
    def _rect_path(rect: QRect) -> QPainterPath:
        path = QPainterPath()
        path.addRect(rect)
        return path

    def _cases(self) -> Iterator[None]:
        for selection_name, rects in CROP_CASE_SELECTIONS.items():
            for transform_name, transform in CROP_CASE_LAYER_TRANSFORMS.items():
                for offset_selection in (False, True):
                    with self.subTest(selection=selection_name, layer=transform_name, offset=offset_selection):
                        self._set_case(rects, transform, offset_selection)
                        yield

    def test_selection_mask_matches_full_read(self) -> None:
        """A layer's or group's selection mask matches the whole selection drawn into its coordinates."""
        for _ in self._cases():
            for layer in (self.painted, self.group):
                expected = selection_space_to_layer(self.image_stack, self.image_stack.selection_layer.image, layer)
                self.assert_images_equal(get_layer_selection_mask(self.image_stack, layer), expected, layer.name)

    def test_fill_matches_full_read(self) -> None:
        """Fill paints the same pixels as a fill of the whole selection image."""
        for _ in self._cases():
            expected = _full_read_fill(self.image_stack, self.painted, FILL_COLOR)
            fill_selected(self.image_stack, FILL_COLOR)
            self.assert_images_equal(self.painted.image, expected)
            self.undo_stack.undo()

    def test_stroke_matches_full_read(self) -> None:
        """Each stroke position paints the same pixels as a stroke over the whole selection image, with narrow and
        wide lines."""
        for _ in self._cases():
            for position in StrokePosition:
                for width in (STROKE_WIDTH, 9):
                    expected = _full_read_stroke(self.image_stack, self.painted, width, position)
                    stroke_selection(self.image_stack, STROKE_COLOR, width, position)
                    self.assert_images_equal(self.painted.image, expected, f'{position.value}, width {width}')
                    if self.undo_stack.undo_count() > 0:
                        self.undo_stack.undo()
