"""Tests SelectionLayer: bounds, 1-bit thresholding, select/clear/invert, grow/shrink, outline geometry
and undo of each.

The operation tests pin observable results (the selected pixel mask, pixel values and outline polygons) so a change to
how the layer stores its mask (#26) must reproduce them.
"""
import sys
from unittest import mock
from typing import Callable, Optional

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QRectF
from PySide6.QtGui import QImage, QPainter, QColor, QPainterPath
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer_content_ops import select_layer_content
from intrapaint.image.layers import selection_layer as selection_layer_module
from intrapaint.image.layers.selection_layer import SelectionLayer
from intrapaint.util.visual.image_utils import image_data_as_numpy_8bit
from intrapaint.util.visual.selection_mode import SelectionMode, compose_selection_path
from intrapaint.util.visual.tile_cache import tile_keys
from intrapaint.util.visual.tiled_mask import TiledMask
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

IMAGE_SIZE = QSize(512, 512)
GENERATION_AREA = QRect(100, 100, 200, 200)
SELECTION_BOUNDS = QRect(150, 150, 20, 20)


class SelectionLayerContentBoundsTest(IntraPaintTestCase):
    """Tests SelectionLayer.get_content_bounds across the whole image."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(IMAGE_SIZE, GENERATION_AREA.size(), QSize(8, 8), QSize(1024, 1024),
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.generation_area = GENERATION_AREA
        self.selection_layer = self.image_stack.selection_layer

    def _select(self, bounds: QRect, color: Qt.GlobalColor = Qt.GlobalColor.black) -> None:
        with self.selection_layer.borrow_image() as mask_image:
            painter = QPainter(mask_image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(bounds, color)
            painter.end()

    def test_empty_selection(self) -> None:
        """Nothing selected gives an empty rect."""
        self.assertTrue(self.selection_layer.get_content_bounds().isEmpty())

    def test_single_region(self) -> None:
        """One region gives its exact pixel bounds."""
        self._select(SELECTION_BOUNDS)
        self.assertEqual(self.selection_layer.get_content_bounds(), SELECTION_BOUNDS)

    def test_separate_regions_are_united(self) -> None:
        """Two disjoint regions give the rect covering both, including regions outside the generation area."""
        self._select(QRect(10, 10, 20, 20))
        self._select(QRect(400, 450, 20, 20))
        self.assertEqual(self.selection_layer.get_content_bounds(), QRect(QPoint(10, 10), QPoint(419, 469)))

    def test_region_with_hole(self) -> None:
        """A selection with a hole gives the outer bounds, not the hole's."""
        self._select(QRect(100, 100, 100, 100))
        self._select(QRect(130, 130, 40, 40), Qt.GlobalColor.transparent)
        self.assertEqual(self.selection_layer.get_content_bounds(), QRect(100, 100, 100, 100))


SMALL_SIZE = QSize(32, 32)
SMALL_RECT = QRect(QPoint(), SMALL_SIZE)


def selection_mask(layer: SelectionLayer) -> np.ndarray:
    """Returns a (height, width) bool array of selected pixels."""
    return image_data_as_numpy_8bit(layer.image)[:, :, 3] > 0


def rect_mask(*rects: QRect, size: QSize = SMALL_SIZE) -> np.ndarray:
    """Returns a bool mask with every pixel in rects set."""
    mask = np.zeros((size.height(), size.width()), dtype=bool)
    for rect in rects:
        rect = rect.intersected(QRect(QPoint(), size))
        mask[rect.y():rect.y() + rect.height(), rect.x():rect.x() + rect.width()] = True
    return mask


def outline_mask(layer: SelectionLayer) -> np.ndarray:
    """Rasterizes the outline polygons with the odd-even rule, giving the pixels the outline encloses.

    Outline vertices lie on pixel edges, so an outline that traces the selection exactly rasterizes to the selection.
    """
    image = QImage(layer.size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for polygon in layer.outline:
        path.addPolygon(polygon)
    painter = QPainter(image)
    painter.fillPath(path, Qt.GlobalColor.black)
    painter.end()
    return image_data_as_numpy_8bit(image)[:, :, 3] > 0


class SelectionLayerOperationTestCase(IntraPaintTestCase):
    """Shared setup for selection operation tests: a 32x32 image stack whose generation area covers the image."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(SMALL_SIZE, SMALL_SIZE, QSize(8, 8), QSize(64, 64),
                                      self.undo_stack, self.app_config, self.cache)
        self.selection_layer = self.image_stack.selection_layer
        self.undo_stack.clear()

    def _paint(self, rect: QRect, color: QColor | Qt.GlobalColor = Qt.GlobalColor.black,
               mode: QPainter.CompositionMode = QPainter.CompositionMode.CompositionMode_Source,
               bounded: bool = True) -> None:
        """Fills rect in the selection layer through borrow_image, passing rect as the change bounds if bounded."""
        with self.selection_layer.borrow_image(rect if bounded else None) as image:
            assert image is not None
            painter = QPainter(image)
            painter.setCompositionMode(mode)
            painter.fillRect(rect, color)
            painter.end()

    def assert_mask_equal(self, actual: np.ndarray, expected: np.ndarray, msg: str = '') -> None:
        """Asserts two bool masks match, naming a few differing (y, x) pixels if they don't."""
        if not np.array_equal(actual, expected):
            diff = np.argwhere(actual != expected)
            self.fail(f'{msg} {len(diff)} pixels differ, first (y, x): {diff[:8].tolist()}')

    def assert_selection(self, expected: np.ndarray, msg: str = '') -> None:
        """Asserts the selected pixels, the pixels the outline encloses, and get_selection_bounds all match expected."""
        self.assert_mask_equal(selection_mask(self.selection_layer), expected, f'{msg} selection:')
        self.assert_mask_equal(outline_mask(self.selection_layer), expected, f'{msg} outline:')
        bounds = self.selection_layer.get_selection_bounds()
        if not expected.any():
            self.assertIsNone(bounds, msg)
            self.assertEqual(self.selection_layer.outline, [], msg)
            return
        rows = np.flatnonzero(expected.any(axis=1))
        cols = np.flatnonzero(expected.any(axis=0))
        expected_bounds = QRect(QPoint(int(cols[0]), int(rows[0])), QPoint(int(cols[-1]), int(rows[-1])))
        self.assertEqual(bounds, expected_bounds, msg)
        outline_bounds = QRectF()
        for polygon in self.selection_layer.outline:
            outline_bounds = outline_bounds.united(polygon.boundingRect())
        self.assertEqual(outline_bounds, QRectF(expected_bounds), msg)


class SelectionLayerThresholdTest(SelectionLayerOperationTestCase):
    """Tests that every write leaves the layer 1-bit: any alpha above zero is selected in the selection color."""

    @staticmethod
    def _alpha_gradient(size: QSize = SMALL_SIZE) -> QImage:
        """Returns an image whose alpha is 8 * column with varied colors, so only column 0 is transparent."""
        pixels = np.zeros((size.height(), size.width(), 4), dtype=np.uint8)
        for x in range(size.width()):
            alpha = 8 * x
            pixels[:, x] = (alpha // 2, alpha // 3, alpha, alpha)  # premultiplied BGRA
        return QImage(pixels.data, size.width(), size.height(), QImage.Format.Format_ARGB32_Premultiplied).copy()

    def _assert_thresholded(self, expected: np.ndarray) -> None:
        pixels = image_data_as_numpy_8bit(self.selection_layer.image)
        color = QColor(self.app_config.get(AppConfig.SELECTION_COLOR))
        self.assertTrue(np.all(pixels[expected] == (color.blue(), color.green(), color.red(), 255)))
        self.assertTrue(np.all(pixels[~expected] == 0))
        self.assert_selection(expected)

    def test_set_image_thresholds(self) -> None:
        """set_image selects every pixel with alpha above zero, in the opaque selection color."""
        self.selection_layer.set_image(self._alpha_gradient())
        self._assert_thresholded(rect_mask(QRect(1, 0, 31, 32)))

    def test_image_property_thresholds(self) -> None:
        """Assigning layer.image thresholds the same way."""
        self.selection_layer.image = self._alpha_gradient()
        self._assert_thresholded(rect_mask(QRect(1, 0, 31, 32)))

    def test_borrow_image_thresholds(self) -> None:
        """Content drawn through borrow_image with alpha 1 becomes fully selected."""
        self._paint(QRect(4, 6, 5, 3), QColor(0, 0, 255, 1))
        self._assert_thresholded(rect_mask(QRect(4, 6, 5, 3)))

    def test_borrow_image_thresholds_whole_layer(self) -> None:
        """borrow_image with no change bounds thresholds the whole layer."""
        self._paint(QRect(4, 6, 5, 3), QColor(0, 255, 0, 1), bounded=False)
        self._assert_thresholded(rect_mask(QRect(4, 6, 5, 3)))

    def test_inserted_image_thresholds(self) -> None:
        """An image pasted in with insert_image_content is thresholded inside its bounds."""
        self.selection_layer.insert_image_content(self._alpha_gradient(QSize(8, 8)), QRect(10, 10, 8, 8))
        self._assert_thresholded(rect_mask(QRect(11, 10, 7, 8)))

    def test_select_layer_content(self) -> None:
        """layer_content_ops.select_layer_content selects every pixel of the layer with alpha above zero."""
        layer_image = QImage(SMALL_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        layer_image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer_image)
        painter.fillRect(QRect(3, 3, 6, 6), QColor(255, 255, 255, 1))
        painter.fillRect(QRect(20, 2, 4, 10), Qt.GlobalColor.blue)
        painter.end()
        layer = self.image_stack.create_layer('content', layer_image)
        select_layer_content(self.image_stack, layer)
        self._assert_thresholded(rect_mask(QRect(3, 3, 6, 6), QRect(20, 2, 4, 10)))


class SelectionLayerBooleanTest(SelectionLayerOperationTestCase):
    """Tests select all, clear, invert, and adding or subtracting regions."""

    def test_select_all(self) -> None:
        """select_all selects every pixel, outlined by one polygon around the image."""
        self._paint(QRect(4, 4, 4, 4))
        self.selection_layer.select_all()
        self.assert_selection(rect_mask(SMALL_RECT))
        self.assertEqual(len(self.selection_layer.outline), 1)
        self.assertTrue(self.selection_layer.generation_area_fully_selected())

    def test_clear(self) -> None:
        """clear leaves nothing selected and no outline."""
        self.selection_layer.select_all()
        self.selection_layer.clear()
        self.assert_selection(rect_mask())
        self.assertTrue(self.selection_layer.generation_area_is_empty())

    def test_invert(self) -> None:
        """invert_selection selects exactly the unselected pixels, and inverting twice restores the selection."""
        self._paint(QRect(4, 4, 10, 6))
        self._paint(QRect(20, 20, 3, 3))
        original = selection_mask(self.selection_layer)
        self.selection_layer.invert_selection()
        self.assert_selection(~original)
        self.selection_layer.invert_selection()
        self.assert_selection(original)

    def test_invert_empty_and_full(self) -> None:
        """Inverting nothing selects everything, and inverting everything selects nothing."""
        self.selection_layer.invert_selection()
        self.assert_selection(rect_mask(SMALL_RECT))
        self.selection_layer.invert_selection()
        self.assert_selection(rect_mask())

    def test_add_region(self) -> None:
        """Painting over the selection adds to it, merging overlapping regions into one outline."""
        self._paint(QRect(4, 4, 10, 10), mode=QPainter.CompositionMode.CompositionMode_SourceOver)
        self._paint(QRect(8, 8, 10, 10), mode=QPainter.CompositionMode.CompositionMode_SourceOver)
        self.assert_selection(rect_mask(QRect(4, 4, 10, 10), QRect(8, 8, 10, 10)))
        self.assertEqual(len(self.selection_layer.outline), 1)

    def test_subtract_region(self) -> None:
        """Erasing part of the selection removes those pixels."""
        self._paint(QRect(4, 4, 20, 20))
        self._paint(QRect(10, 0, 4, 32), Qt.GlobalColor.transparent)
        self.assert_selection(rect_mask(QRect(4, 4, 6, 20), QRect(14, 4, 10, 20)))


class SelectionLayerGrowShrinkTest(SelectionLayerOperationTestCase):
    """Tests grow_or_shrink_selection, which grows or shrinks with a square kernel."""

    REGION = QRect(10, 10, 8, 8)

    def _grown(self, num_pixels: int) -> np.ndarray:
        self.selection_layer.clear(False)
        self._paint(self.REGION)
        self.selection_layer.grow_or_shrink_selection(num_pixels)
        return selection_mask(self.selection_layer)

    def test_grow_and_shrink_by_one(self) -> None:
        """Growing or shrinking by one moves every edge of a rectangle by one pixel."""
        self._grown(1)
        self.assert_selection(rect_mask(self.REGION.adjusted(-1, -1, 1, 1)))
        self._grown(-1)
        self.assert_selection(rect_mask(self.REGION.adjusted(1, 1, -1, -1)))

    def test_grow_and_shrink_by_several(self) -> None:
        """Growing or shrinking by n moves every edge of a rectangle by n pixels."""
        for num_pixels in (2, 3, -2, -3):
            expected = rect_mask(self.REGION.adjusted(-num_pixels, -num_pixels, num_pixels, num_pixels))
            self.assert_mask_equal(self._grown(num_pixels), expected, f'n={num_pixels}')

    def test_zero_changes_nothing(self) -> None:
        """A radius of zero leaves the selection as it was."""
        self._grown(0)
        self.assert_selection(rect_mask(self.REGION))

    def test_grow_single_pixel_is_square(self) -> None:
        """Growing one pixel by one selects the 3x3 square around it, corners included."""
        self._paint(QRect(5, 5, 1, 1))
        self.selection_layer.grow_or_shrink_selection(1)
        self.assert_selection(rect_mask(QRect(4, 4, 3, 3)))

    def test_shrink_to_empty(self) -> None:
        """Shrinking a region by half its width removes it."""
        self._grown(-4)
        self.assert_selection(rect_mask())
        self.assertTrue(self.selection_layer.generation_area_is_empty())

    def test_grow_past_image_edge(self) -> None:
        """Growth past the image edge is clipped, and the layer keeps the image size."""
        self._paint(QRect(0, 28, 4, 4))
        self.selection_layer.grow_or_shrink_selection(1)
        self.assert_selection(rect_mask(QRect(0, 27, 5, 5)))
        self.assertEqual(self.selection_layer.size, SMALL_SIZE)

    def test_shrink_treats_outside_as_selected(self) -> None:
        """Shrinking doesn't pull the selection away from the image edge: pixels outside the image count as selected."""
        self.selection_layer.select_all()
        self.selection_layer.grow_or_shrink_selection(-1)
        self.assert_selection(rect_mask(SMALL_RECT))


class SelectionLayerOutlineTest(SelectionLayerOperationTestCase):
    """Tests outline polygons: they trace the edges of selected pixels, one polygon per boundary."""

    def _outline_bounds(self) -> list[QRect]:
        return sorted((polygon.boundingRect().toAlignedRect() for polygon in self.selection_layer.outline),
                      key=lambda rect: (rect.x(), rect.y(), rect.width(), rect.height()))

    def test_single_pixel(self) -> None:
        """One selected pixel gets one polygon around that pixel's edges."""
        self._paint(QRect(20, 20, 1, 1))
        self.assert_selection(rect_mask(QRect(20, 20, 1, 1)))
        self.assertEqual(self._outline_bounds(), [QRect(20, 20, 1, 1)])

    def test_straight_edges_have_only_corner_vertices(self) -> None:
        """A rectangle's polygon has one vertex per corner, not one per boundary pixel."""
        self._paint(QRect(4, 6, 20, 12))
        outline = self.selection_layer.outline
        self.assertEqual(len(outline), 1)
        self.assertLessEqual(outline[0].size(), 5)  # Four corners, plus the closing point if the trace repeats one.

    def test_disjoint_regions(self) -> None:
        """Separate regions get separate polygons."""
        self.selection_layer.set_image(self._image_with(QRect(2, 2, 5, 5), QRect(20, 4, 3, 8)))
        self.assert_selection(rect_mask(QRect(2, 2, 5, 5), QRect(20, 4, 3, 8)))
        self.assertEqual(self._outline_bounds(), [QRect(2, 2, 5, 5), QRect(20, 4, 3, 8)])

    def test_hole(self) -> None:
        """A region with a hole gets an outer polygon and a polygon around the hole."""
        self._paint(QRect(2, 2, 10, 10), bounded=False)
        self._paint(QRect(5, 5, 3, 3), Qt.GlobalColor.transparent, bounded=False)
        self.assert_selection(rect_mask(QRect(2, 2, 10, 10)) & ~rect_mask(QRect(5, 5, 3, 3)))
        self.assertEqual(self._outline_bounds(), [QRect(2, 2, 10, 10), QRect(5, 5, 3, 3)])

    def test_region_touching_edges(self) -> None:
        """A region along the image edges is outlined along those edges."""
        self._paint(QRect(28, 0, 4, 32))
        self.assert_selection(rect_mask(QRect(28, 0, 4, 32)))
        self.assertEqual(self._outline_bounds(), [QRect(28, 0, 4, 32)])

    def test_diagonal_pixels(self) -> None:
        """Pixels touching only at corners are still outlined exactly."""
        self.selection_layer.set_image(self._image_with(QRect(4, 4, 1, 1), QRect(5, 5, 1, 1), QRect(6, 4, 1, 1)))
        self.assert_selection(rect_mask(QRect(4, 4, 1, 1), QRect(5, 5, 1, 1), QRect(6, 4, 1, 1)))

    def test_vertices_match_reference_trace(self) -> None:
        """Outline vertices, in order, match tracing the whole 3x-scaled mask, for full, rectangular and other shapes."""
        cases = {
            'select all': [SMALL_RECT],
            'offset rectangle': [QRect(5, 7, 9, 4)],
            'L shape and rectangle': [QRect(3, 3, 10, 2), QRect(3, 3, 2, 12), QRect(20, 20, 6, 6)],
        }
        for name, rects in cases.items():
            with self.subTest(name):
                self.selection_layer.set_image(self._image_with(*rects))
                mask = np.where(rect_mask(*rects), 255, 0).astype(np.uint8)
                contours, _ = cv2.findContours(np.kron(mask, np.ones((3, 3), dtype=np.uint8)), cv2.RETR_TREE,
                                               cv2.CHAIN_APPROX_SIMPLE)
                expected = sorted(tuple(map(tuple, np.rint(c[:, 0, :] / 3.0).tolist())) for c in contours)
                actual = sorted(tuple((point.x(), point.y()) for point in polygon)
                                for polygon in self.selection_layer.outline)
                self.assertEqual(actual, expected)

    def test_bounded_edit_far_from_other_regions(self) -> None:
        """A bounded edit leaves the outlines of regions far from it alone."""
        self._paint(QRect(1, 1, 3, 3))
        self._paint(QRect(25, 25, 3, 3))
        self.assert_selection(rect_mask(QRect(1, 1, 3, 3), QRect(25, 25, 3, 3)))
        self.assertEqual(len(self.selection_layer.outline), 2)

    def test_bounded_edit_near_region_clipped_by_margin(self) -> None:
        """A bounded edit near a region that extends past the re-traced margin keeps that region's outline whole."""
        self._paint(QRect(0, 20, 30, 3))
        self._paint(QRect(12, 12, 2, 2))
        self.assertEqual(self._outline_bounds(), [QRect(0, 20, 30, 3), QRect(12, 12, 2, 2)])

    def test_bounded_edit_near_region_duplicates_it(self) -> None:
        """A bounded edit near a region doesn't add a second polygon for that region."""
        self._paint(QRect(2, 2, 4, 4))
        self._paint(QRect(12, 12, 2, 2))
        self.assertEqual(self._outline_bounds(), [QRect(2, 2, 4, 4), QRect(12, 12, 2, 2)])

    def test_bounded_edit_near_region_spanning_another(self) -> None:
        """A region inside the bounds of a nearby region, but far from the edit, keeps one whole polygon."""
        corner = (QRect(10, 2, 20, 1), QRect(29, 2, 1, 28))
        self.selection_layer.set_image(self._image_with(*corner, QRect(20, 20, 3, 3)))
        self._paint(QRect(2, 2, 1, 1))
        self.assertEqual(self._outline_bounds(), [QRect(2, 2, 1, 1), QRect(10, 2, 20, 28), QRect(20, 20, 3, 3)])

    def test_bounded_edits_match_full_trace(self) -> None:
        """Outlines built up from bounded edits match tracing the final selection from scratch."""
        self._paint(QRect(0, 20, 30, 3))
        self._paint(QRect(3, 3, 5, 5))
        self._paint(QRect(12, 12, 2, 2))
        self._paint(QRect(6, 6, 8, 2))
        self._paint(QRect(4, 4, 2, 2), Qt.GlobalColor.transparent)
        self._paint(QRect(13, 10, 1, 12))
        incremental = self._outline_bounds()
        self.selection_layer.set_image(self.selection_layer.image)
        self.assertEqual(incremental, self._outline_bounds())

    @staticmethod
    def _image_with(*rects: QRect) -> QImage:
        image = QImage(SMALL_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        for rect in rects:
            painter.fillRect(rect, Qt.GlobalColor.black)
        painter.end()
        return image


class SelectionLayerSmallGridOutlineTest(SelectionLayerOutlineTest):
    """Repeats the outline tests with a 4-pixel outline grid, so regions and bounded edits span several grid cells."""

    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(selection_layer_module, 'OUTLINE_GRID_CELL_SIZE', 4)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_edit_joining_regions_across_cells(self) -> None:
        """A small edit joining two regions that extend past the re-traced margin gives them one whole outline."""
        self.selection_layer.set_image(self._image_with(QRect(0, 10, 14, 2), QRect(16, 10, 16, 2)))
        self._paint(QRect(14, 10, 2, 2))
        self.assert_selection(rect_mask(QRect(0, 10, 32, 2)))
        self.assertEqual(self._outline_bounds(), [QRect(0, 10, 32, 2)])


class SelectionLayerUndoTest(SelectionLayerOperationTestCase):
    """Tests that each selection operation is one undo step that undo and redo restore exactly."""

    INITIAL = QRect(6, 6, 10, 10)

    def _assert_undo_redo(self, operation: Callable[[], None], expected_after: Optional[np.ndarray] = None) -> None:
        self._paint(self.INITIAL, bounded=False)
        self.undo_stack.clear()
        before = selection_mask(self.selection_layer)
        operation()
        after = selection_mask(self.selection_layer)
        if expected_after is not None:
            self.assert_mask_equal(after, expected_after, 'after operation:')
        self.assertFalse(np.array_equal(before, after), 'operation changed nothing')
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assert_selection(before, 'after undo:')
        self.undo_stack.redo()
        self.assert_selection(after, 'after redo:')

    def test_select_all(self) -> None:
        """select_all undoes to the previous selection."""
        self._assert_undo_redo(self.selection_layer.select_all, rect_mask(SMALL_RECT))

    def test_clear(self) -> None:
        """clear undoes to the previous selection."""
        self._assert_undo_redo(self.selection_layer.clear, rect_mask())

    def test_invert(self) -> None:
        """invert_selection undoes to the previous selection."""
        self._assert_undo_redo(self.selection_layer.invert_selection, ~rect_mask(self.INITIAL))

    def test_grow(self) -> None:
        """Growing undoes to the previous selection."""
        self._assert_undo_redo(lambda: self.selection_layer.grow_or_shrink_selection(1),
                               rect_mask(self.INITIAL.adjusted(-1, -1, 1, 1)))

    def test_shrink(self) -> None:
        """Shrinking undoes to the previous selection."""
        self._assert_undo_redo(lambda: self.selection_layer.grow_or_shrink_selection(-1),
                               rect_mask(self.INITIAL.adjusted(1, 1, -1, -1)))

    def test_add_region(self) -> None:
        """A bounded borrow_image edit undoes to the previous selection."""
        self._assert_undo_redo(lambda: self._paint(QRect(12, 12, 10, 10)),
                               rect_mask(self.INITIAL, QRect(12, 12, 10, 10)))

    def test_subtract_region(self) -> None:
        """A bounded erase undoes to the previous selection."""
        self._assert_undo_redo(lambda: self._paint(QRect(8, 8, 4, 4), Qt.GlobalColor.transparent),
                               rect_mask(self.INITIAL) & ~rect_mask(QRect(8, 8, 4, 4)))

    def test_insert_image_content(self) -> None:
        """A pasted image undoes to the previous selection."""
        pasted = QImage(QSize(4, 4), QImage.Format.Format_ARGB32_Premultiplied)
        pasted.fill(QColor(0, 0, 0, 1))
        self._assert_undo_redo(lambda: self.selection_layer.insert_image_content(pasted, QRect(27, 27, 4, 4)),
                               rect_mask(self.INITIAL, QRect(27, 27, 4, 4)))

    def test_undo_edit_near_region(self) -> None:
        """Undoing a bounded edit that doesn't touch a nearby region keeps that region's outline exact."""
        self._assert_undo_redo(lambda: self._paint(QRect(20, 20, 4, 4)), rect_mask(self.INITIAL, QRect(20, 20, 4, 4)))

    def test_select_layer_content(self) -> None:
        """layer_content_ops.select_layer_content undoes to the previous selection."""
        layer_image = QImage(SMALL_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        layer_image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer_image)
        painter.fillRect(QRect(1, 1, 3, 3), Qt.GlobalColor.red)
        painter.end()
        layer = self.image_stack.create_layer('content', layer_image)
        self._assert_undo_redo(lambda: select_layer_content(self.image_stack, layer), rect_mask(QRect(1, 1, 3, 3)))


class SelectionLayerComposeTest(SelectionLayerOperationTestCase):
    """Tests `compose_path` and `compose` against `compose_selection_path` on a whole selection image."""

    INITIAL = QRect(6, 6, 10, 10)

    def _shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(QRectF(10, 3, 15, 12))
        return path

    def _expected(self, mode: SelectionMode) -> np.ndarray:
        image = self.selection_layer.image
        compose_selection_path(image, self._shape(), QColor(Qt.GlobalColor.red), mode)
        return image_data_as_numpy_8bit(image)[:, :, 3] > 0

    def test_compose_path_matches_whole_image_compose(self) -> None:
        """Each mode selects the same pixels as composing the path over the whole selection image, as one undo step
        that undoes and redoes exactly."""
        for mode in SelectionMode:
            with self.subTest(mode=mode):
                self.selection_layer.clear(False)
                self._paint(self.INITIAL)
                self.undo_stack.clear()
                before = selection_mask(self.selection_layer)
                expected = self._expected(mode)
                self.selection_layer.compose_path(self._shape(), mode)
                self.assert_selection(expected, f'{mode}:')
                self.assertEqual(self.undo_stack.undo_count(), 1)
                self.undo_stack.undo()
                self.assert_selection(before, f'{mode} after undo:')
                self.undo_stack.redo()
                self.assert_selection(expected, f'{mode} after redo:')

    def test_compose_clips_to_layer(self) -> None:
        """Content that extends past the layer changes only the part inside it."""
        content = QImage(QSize(10, 10), QImage.Format.Format_ARGB32_Premultiplied)
        content.fill(Qt.GlobalColor.black)
        self.selection_layer.compose(content, QRect(-4, 26, 10, 10), SelectionMode.ADD)
        self.assert_selection(rect_mask(QRect(0, 26, 6, 6)))

    def test_empty_shape_replace_clears(self) -> None:
        """Replacing with an empty shape deselects everything, and intersecting with one does too."""
        for mode in (SelectionMode.REPLACE, SelectionMode.INTERSECT):
            with self.subTest(mode=mode):
                self._paint(self.INITIAL)
                self.selection_layer.compose(QImage(), QRect(), mode)
                self.assertTrue(self.selection_layer.is_empty())

    def test_mask_snapshot_is_independent(self) -> None:
        """A snapshot keeps its content when the selection changes afterwards."""
        self._paint(self.INITIAL)
        snapshot = self.selection_layer.mask_snapshot()
        self._paint(QRect(8, 8, 4, 4), Qt.GlobalColor.transparent)
        self.assertEqual(snapshot.nonzero_count(), self.INITIAL.width() * self.INITIAL.height())


class SelectionLayerStorageTest(SelectionLayerOperationTestCase):
    """Tests the tiled mask storage behind the layer's ARGB32 facade."""

    def test_mask_is_stored_in_tiles(self) -> None:
        """The stored mask is a `TiledMask`, while the images the layer hands out are ARGB32_Premultiplied."""
        self._paint(QRect(4, 4, 8, 8))
        self.assertIsInstance(self.selection_layer._mask, TiledMask)
        self.assertEqual(self.selection_layer._mask.pixel_tile_count(), 1)
        self.assertEqual(self.selection_layer.image.format(), QImage.Format.Format_ARGB32_Premultiplied)
        self.assertEqual(self.selection_layer.mask_image.format(), QImage.Format.Format_ARGB32_Premultiplied)

    def test_images_use_selection_color_at_full_alpha(self) -> None:
        """Selected pixels read back as the opaque selection color, and the rest as transparent black."""
        self.app_config.set(AppConfig.SELECTION_COLOR, '#5500ff00')
        self._paint(QRect(4, 4, 8, 8), QColor(0, 0, 0, 3))
        image = self.selection_layer.image
        self.assertEqual(image.pixelColor(5, 5), QColor(0, 255, 0, 255))
        self.assertEqual(image.pixel(0, 0), 0)

    def test_no_pixmap_is_built_for_the_layer_item(self) -> None:
        """The selection layer's graphics item holds no pixmap."""
        from intrapaint.ui.graphics_items.layer_graphics_item import LayerGraphicsItem
        item = LayerGraphicsItem(self.selection_layer)
        self._paint(QRect(4, 4, 8, 8))
        self.assertTrue(item.pixmap().isNull())
        item.disconnect_layer()

    def test_operations_keep_selected_count(self) -> None:
        """Select-all, invert, grow, shrink and clear leave the running count matching the mask."""
        def assert_count() -> None:
            self.assertEqual(self.selection_layer._selected_count, int(selection_mask(self.selection_layer).sum()))
            self.assertEqual(self.selection_layer.is_empty(), self.selection_layer._selected_count == 0)

        self._paint(QRect(4, 4, 8, 8))
        assert_count()
        self.selection_layer.grow_or_shrink_selection(2)
        assert_count()
        self.selection_layer.grow_or_shrink_selection(-1)
        assert_count()
        self.selection_layer.invert_selection()
        assert_count()
        self._paint(QRect(0, 0, 3, 3), Qt.GlobalColor.transparent)
        assert_count()
        self.selection_layer.select_all()
        assert_count()
        self.assertTrue(self.selection_layer.generation_area_fully_selected())
        self.selection_layer.clear()
        assert_count()
        self.assertTrue(self.selection_layer.is_empty())

    def test_invert_twice_is_identity(self) -> None:
        """Inverting twice restores the selection."""
        self._paint(QRect(4, 4, 8, 8))
        self._paint(QRect(20, 3, 5, 9))
        before = selection_mask(self.selection_layer)
        self.selection_layer.invert_selection()
        self.assert_mask_equal(selection_mask(self.selection_layer), ~before)
        self.selection_layer.invert_selection()
        self.assert_selection(before)

    def test_grow_then_shrink_contains_original(self) -> None:
        """Shrinking a grown selection covers everything that was selected originally."""
        self._paint(QRect(4, 4, 8, 8))
        self._paint(QRect(14, 14, 3, 3))
        before = selection_mask(self.selection_layer)
        self.selection_layer.grow_or_shrink_selection(2)
        self.selection_layer.grow_or_shrink_selection(-2)
        self.assertTrue(np.all(selection_mask(self.selection_layer)[before]))

    def test_is_empty_within_bounds(self) -> None:
        """is_empty with bounds checks only that area."""
        self._paint(QRect(4, 4, 8, 8))
        self.assertFalse(self.selection_layer.is_empty(QRect(0, 0, 6, 6)))
        self.assertTrue(self.selection_layer.is_empty(QRect(16, 16, 8, 8)))


class SelectionLayerScalingTest(IntraPaintTestCase):
    """Guards against edit costs that grow with the canvas, by checking how much of the mask each step processes."""

    CANVAS_SIZE = QSize(4000, 4000)
    EDIT_SIZE = 30
    # Each retrace covers an edit, OUTLINE_RETRACE_MARGIN on every side, and any outline polygons that touch it.
    MAX_RETRACE_SIDE = 200

    def test_small_edit_and_select_all_on_large_canvas(self) -> None:
        """Small brush edits on a 4000x4000 canvas process only their neighborhood, and select-all traces nothing.

        The edits are ellipses because a fully selected traced area takes the rectangle shortcut without tracing.
        """
        image_stack = ImageStack(self.CANVAS_SIZE, QSize(512, 512), QSize(8, 8), QSize(8000, 8000),
                                 self.undo_stack, self.app_config, self.cache)
        selection_layer = image_stack.selection_layer
        with mock.patch.object(cv2, 'findContours', wraps=cv2.findContours) as find_contours, \
                mock.patch('intrapaint.image.layers.selection_layer._binary_mask',
                           wraps=selection_layer_module._binary_mask) as binary_mask:
            for i in range(5):
                bounds = QRect(100 + i * 40, 100, self.EDIT_SIZE, self.EDIT_SIZE)
                with selection_layer.borrow_image(bounds) as image:
                    assert image is not None
                    painter = QPainter(image)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    painter.fillRect(bounds, Qt.GlobalColor.transparent)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(Qt.GlobalColor.black)
                    painter.drawEllipse(bounds)
                    painter.end()
            self.assertEqual(find_contours.call_count, 5)
            for call in find_contours.call_args_list:
                traced_height, traced_width = call.args[0].shape
                # The traced mask is scaled by 3, so contour points land on pixel edges.
                self.assertLessEqual(max(traced_width, traced_height), 3 * self.MAX_RETRACE_SIDE)
            self.assertEqual(binary_mask.call_count, 5)
            for call in binary_mask.call_args_list:
                self.assertEqual(call.args[0].size(), QSize(self.EDIT_SIZE, self.EDIT_SIZE))
            self.assertEqual(len(selection_layer.outline), 5)

            find_contours.reset_mock()
            selection_layer.select_all()
            find_contours.assert_not_called()
        self.assertTrue(selection_layer.generation_area_fully_selected())
        outline = selection_layer.outline
        self.assertEqual(len(outline), 1)
        self.assertEqual(outline[0].boundingRect().toAlignedRect(), QRect(QPoint(), self.CANVAS_SIZE))

    def test_invert_and_grow_on_large_canvas(self) -> None:
        """Inverting and growing small edits on a large canvas keep pixel tiles only near the edits, and growing
        re-traces only around them."""
        image_stack = ImageStack(self.CANVAS_SIZE, QSize(512, 512), QSize(8, 8), QSize(8000, 8000),
                                 self.undo_stack, self.app_config, self.cache)
        selection_layer = image_stack.selection_layer
        edits = [QRect(100 + i * 600, 100, self.EDIT_SIZE, self.EDIT_SIZE) for i in range(5)]
        for bounds in edits:
            path = QPainterPath()
            path.addEllipse(QRectF(bounds))
            selection_layer.compose_path(path, SelectionMode.ADD)
        mask = selection_layer._mask
        tiles_after_edits = mask.pixel_tile_count()
        self.assertLessEqual(tiles_after_edits, 4 * len(edits))

        with mock.patch.object(cv2, 'findContours', wraps=cv2.findContours) as find_contours:
            selection_layer.grow_or_shrink_selection(3)
            self.assertEqual(find_contours.call_count, len(edits))
            for call in find_contours.call_args_list:
                traced_height, traced_width = call.args[0].shape
                self.assertLessEqual(max(traced_width, traced_height), 3 * self.MAX_RETRACE_SIDE)
        self.assertLessEqual(selection_layer._mask.pixel_tile_count(), 4 * len(edits))

        selection_layer.invert_selection()
        self.assertLessEqual(selection_layer._mask.pixel_tile_count(), 4 * len(edits))
        self.assertFalse(selection_layer.is_empty(QRect(2000, 2000, 10, 10)))
        self.assertTrue(selection_layer.is_empty(QRect(110, 110, 4, 4)))


class SelectionLayerMemoryTest(IntraPaintTestCase):
    """Checks that the mask holds pixel tiles only where the selection has edges."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(QSize(8000, 8000), QSize(512, 512), QSize(8, 8), QSize(8000, 8000),
                                      self.undo_stack, self.app_config, self.cache)
        self.selection_layer = self.image_stack.selection_layer

    def test_select_all_holds_no_pixel_tiles(self) -> None:
        """Selecting all of an 8000x8000 canvas stores only full tiles."""
        self.selection_layer.select_all()
        self.assertEqual(self.selection_layer._mask.pixel_tile_count(), 0)
        self.assertEqual(self.selection_layer._mask.nonzero_count(), 8000 * 8000)
        self.assertTrue(self.selection_layer.generation_area_fully_selected())

    def test_small_dab_holds_only_its_tiles(self) -> None:
        """A small bounded edit stores pixels only for the tiles it touches."""
        bounds = QRect(1000, 1000, 20, 20)
        with self.selection_layer.borrow_image(bounds) as image:
            assert image is not None
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(bounds, Qt.GlobalColor.transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.GlobalColor.black)
            painter.drawEllipse(bounds)
            painter.end()
        mask = self.selection_layer._mask
        self.assertEqual(mask.pixel_tile_count(), len(tile_keys(bounds, mask.tile_size)))

    def test_select_all_and_clear_undo_steps_hold_no_pixel_tiles(self) -> None:
        """Ten select-all and clear undo steps, undone and redone, never store pixels."""
        for _ in range(5):
            self.selection_layer.select_all()
            self.selection_layer.clear()
        for _ in range(10):
            self.undo_stack.undo()
            self.assertEqual(self.selection_layer._mask.pixel_tile_count(), 0)
        for _ in range(10):
            self.undo_stack.redo()
            self.assertEqual(self.selection_layer._mask.pixel_tile_count(), 0)
        self.assertTrue(self.selection_layer.is_empty())
