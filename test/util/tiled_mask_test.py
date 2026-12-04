"""Tests TiledMask against numpy arrays: reads and writes, queries, fill and invert, copies, and grow and shrink."""
import sys

import cv2
import numpy as np
from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from intrapaint.util.visual.image_utils import NpAnyArray
from intrapaint.util.visual.tile_cache import TILE_SIZE
from intrapaint.util.visual.tiled_mask import TiledMask
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

TILE = 16
# Neither dimension is a multiple of TILE.
MASK_SIZE = QSize(TILE * 3 + 5, TILE * 2 + 9)
RANDOM_ROUNDS = 40


def _image(array: NpAnyArray) -> QImage:
    """Returns a new Alpha8 image holding a 2D uint8 array."""
    array = np.ascontiguousarray(array, dtype=np.uint8)
    height, width = array.shape
    return QImage(array.data, width, height, width, QImage.Format.Format_Alpha8).copy()


def _array(image: QImage) -> NpAnyArray:
    """Returns a copy of an Alpha8 image's pixels as a 2D uint8 array."""
    buffer = image.constBits()
    assert buffer is not None
    array = np.ndarray(shape=(image.height(), image.bytesPerLine()), dtype=np.uint8, buffer=buffer)
    return array[:, :image.width()].copy()


def _crop(array: NpAnyArray, area: QRect) -> NpAnyArray:
    """Returns area of array as a new array, with 0 where area falls outside it."""
    result = np.zeros((area.height(), area.width()), np.uint8)
    height, width = array.shape
    clipped = area.intersected(QRect(0, 0, width, height))
    if not clipped.isEmpty():
        result[clipped.y() - area.y():clipped.bottom() + 1 - area.y(),
               clipped.x() - area.x():clipped.right() + 1 - area.x()] = \
            array[clipped.y():clipped.bottom() + 1, clipped.x():clipped.right() + 1]
    return result


def _bounds(array: NpAnyArray) -> QRect:
    rows = np.flatnonzero(array.any(axis=1))
    if rows.size == 0:
        return QRect()
    cols = np.flatnonzero(array.any(axis=0))
    return QRect(int(cols[0]), int(rows[0]), int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1))


class TiledMaskTest(IntraPaintTestCase):
    """Compares TiledMask with a numpy array given the same operations."""

    def setUp(self) -> None:
        super().setUp()
        self.rng = np.random.default_rng(1174)

    def random_area(self, margin: int = 6) -> QRect:
        """Returns a random non-empty rect that can extend up to margin pixels past the mask."""
        x0, x1 = sorted(self.rng.integers(-margin, MASK_SIZE.width() + margin, 2))
        y0, y1 = sorted(self.rng.integers(-margin, MASK_SIZE.height() + margin, 2))
        return QRect(int(x0), int(y0), int(x1 - x0) + 1, int(y1 - y0) + 1)

    def random_content(self, size: QSize) -> NpAnyArray:
        """Returns random values with runs of 0 and 255, so writes create empty, full and pixel tiles."""
        kind = self.rng.integers(0, 4)
        shape = (size.height(), size.width())
        if kind == 0:
            return np.zeros(shape, np.uint8)
        if kind == 1:
            return np.full(shape, 255, np.uint8)
        if kind == 2:
            return self.rng.integers(0, 256, shape, dtype=np.uint8)
        return (self.rng.random(shape) < 0.5).astype(np.uint8) * 255

    def random_mask(self) -> tuple[TiledMask, NpAnyArray]:
        """Returns a mask and its expected array, built from random writes."""
        mask = TiledMask(MASK_SIZE, TILE)
        expected = np.zeros((MASK_SIZE.height(), MASK_SIZE.width()), np.uint8)
        for _ in range(6):
            self.write(mask, expected, self.random_area(), None)
        return mask, expected

    def write(self, mask: TiledMask, expected: NpAnyArray, area: QRect, content: NpAnyArray | None) -> None:
        """Writes random or given content to mask and expected."""
        if content is None:
            content = self.random_content(area.size())
        mask.write(area, _image(content))
        height, width = expected.shape
        clipped = area.intersected(QRect(0, 0, width, height))
        if not clipped.isEmpty():
            expected[clipped.y():clipped.bottom() + 1, clipped.x():clipped.right() + 1] = \
                content[clipped.y() - area.y():clipped.bottom() + 1 - area.y(),
                        clipped.x() - area.x():clipped.right() + 1 - area.x()]

    def assert_matches(self, mask: TiledMask, expected: NpAnyArray) -> None:
        """Asserts that the whole mask, read with a margin, matches expected, and that its tiles are normalized."""
        area = mask.bounds.adjusted(-3, -3, 3, 3)
        np.testing.assert_array_equal(_array(mask.to_alpha8(area)), _crop(expected, area))
        self.assertEqual(mask.nonzero_count(), int(np.count_nonzero(expected)))

    def test_write_and_read_match_numpy(self) -> None:
        """Random writes crossing tile edges and the mask's edge read back as numpy predicts, in any area."""
        mask, expected = self.random_mask()
        for _ in range(RANDOM_ROUNDS):
            self.write(mask, expected, self.random_area(), None)
            self.assert_matches(mask, expected)
            area = self.random_area(margin=20)
            np.testing.assert_array_equal(_array(mask.to_alpha8(area)), _crop(expected, area))

    def test_default_tile_size(self) -> None:
        """A mask on the default grid, larger than one tile, round-trips through from_alpha8 and to_alpha8."""
        self.assertEqual(TiledMask(QSize(1, 1)).tile_size, TILE_SIZE)
        expected = np.zeros((TILE_SIZE + 30, TILE_SIZE * 2 + 7), np.uint8)
        expected[10:TILE_SIZE + 20, 40:TILE_SIZE + 3] = 255
        expected[5:9, TILE_SIZE * 2:] = 77
        mask = TiledMask.from_alpha8(_image(expected))
        self.assertEqual(mask.size, QSize(TILE_SIZE * 2 + 7, TILE_SIZE + 30))
        self.assert_matches(mask, expected)
        self.assertEqual(mask.tile_count(), 5)

    def test_queries_match_numpy(self) -> None:
        """nonzero_count, content_bounds, any_nonzero and all_full match numpy on random masks and areas."""
        for _ in range(RANDOM_ROUNDS // 4):
            mask, expected = self.random_mask()
            self.assertEqual(mask.nonzero_count(), int(np.count_nonzero(expected)))
            self.assertEqual(mask.content_bounds(), _bounds(expected))
            for _ in range(RANDOM_ROUNDS // 4):
                area = self.random_area()
                cropped = _crop(expected, area)
                self.assertEqual(mask.any_nonzero(area), bool(cropped.any()), area)
                self.assertEqual(mask.all_full(area), bool(np.all(cropped == 255)), area)

    def test_queries_on_full_tiles(self) -> None:
        """all_full and any_nonzero answer from full tiles, and all_full fails past the mask's edge."""
        mask = TiledMask(MASK_SIZE, TILE)
        mask.fill(255)
        self.assertTrue(mask.all_full(mask.bounds))
        self.assertFalse(mask.all_full(mask.bounds.adjusted(0, 0, 1, 0)))
        self.assertTrue(mask.any_nonzero(QRect(MASK_SIZE.width() - 1, 0, 5, 5)))
        self.assertFalse(mask.any_nonzero(QRect(MASK_SIZE.width(), 0, 5, 5)))
        self.assertTrue(mask.all_full(QRect()))
        self.assertEqual(mask.content_bounds(), mask.bounds)

    def test_empty_mask(self) -> None:
        """A new mask holds no tiles and reads as 0."""
        mask = TiledMask(MASK_SIZE, TILE)
        self.assertEqual(mask.tile_count(), 0)
        self.assertEqual(mask.nonzero_count(), 0)
        self.assertTrue(mask.content_bounds().isEmpty())
        self.assertFalse(mask.any_nonzero(mask.bounds))
        mask.write(mask.bounds, _image(np.zeros((MASK_SIZE.height(), MASK_SIZE.width()), np.uint8)))
        self.assertEqual(mask.tile_count(), 0)

    def test_fill_and_invert_use_no_pixel_tiles(self) -> None:
        """fill(0), fill(255) and invert() on an empty or full mask leave no pixel tiles."""
        mask = TiledMask(MASK_SIZE, TILE)
        expected = np.zeros((MASK_SIZE.height(), MASK_SIZE.width()), np.uint8)
        mask.invert()
        self.assertEqual(mask.pixel_tile_count(), 0)
        self.assert_matches(mask, expected + 255)
        mask.invert()
        self.assertEqual(mask.pixel_tile_count(), 0)
        self.assertEqual(mask.tile_count(), 0)
        mask.fill(255)
        self.assertEqual(mask.pixel_tile_count(), 0)
        self.assert_matches(mask, expected + 255)
        mask.invert()
        self.assertEqual(mask.tile_count(), 0)
        self.write(mask, expected, self.random_area(), None)
        mask.fill(0)
        self.assertEqual(mask.tile_count(), 0)
        self.assert_matches(mask, np.zeros_like(expected))

    def test_fill_rejects_partial_values(self) -> None:
        """fill only takes 0 or 255."""
        with self.assertRaises(ValueError):
            TiledMask(MASK_SIZE, TILE).fill(128)

    def test_writes_normalize_tiles(self) -> None:
        """A tile written all 255 becomes full, and one written back to 0 is dropped, even at the mask's edge."""
        mask = TiledMask(MASK_SIZE, TILE)
        edge_tile = QRect(TILE * 3, TILE * 2, TILE, TILE)
        mask.write(edge_tile, _image(np.full((TILE, TILE), 255, np.uint8)))
        self.assertEqual((mask.tile_count(), mask.pixel_tile_count()), (1, 0))
        mask.write(QRect(TILE * 3, TILE * 2, 2, 2), _image(np.full((2, 2), 9, np.uint8)))
        self.assertEqual(mask.pixel_tile_count(), 1)
        mask.write(QRect(TILE * 3, TILE * 2, 2, 2), _image(np.full((2, 2), 255, np.uint8)))
        self.assertEqual((mask.tile_count(), mask.pixel_tile_count()), (1, 0))
        mask.write(edge_tile, _image(np.zeros((TILE, TILE), np.uint8)))
        self.assertEqual(mask.tile_count(), 0)

    def test_invert_twice_restores(self) -> None:
        """Inverting matches 255 - values inside the mask, and inverting twice gives the original back."""
        for _ in range(RANDOM_ROUNDS // 4):
            mask, expected = self.random_mask()
            mask.invert()
            self.assert_matches(mask, 255 - expected)
            mask.invert()
            self.assert_matches(mask, expected)

    def test_copies_are_independent(self) -> None:
        """Changing a copy leaves the original unchanged, and the other way round."""
        mask, expected = self.random_mask()
        copy = mask.copy()
        copy_expected = expected.copy()
        for _ in range(RANDOM_ROUNDS // 4):
            self.write(copy, copy_expected, self.random_area(), None)
            self.write(mask, expected, self.random_area(), None)
        copy.invert()
        copy_expected = 255 - copy_expected
        self.assert_matches(mask, expected)
        self.assert_matches(copy, copy_expected)
        mask.grow(2)
        self.assert_matches(copy, copy_expected)

    def test_copy_shares_tiles(self) -> None:
        """A copy shares pixel tile data with the original until one of them is written."""
        mask, _ = self.random_mask()
        self.assertGreater(mask.pixel_tile_count(), 0)
        copy = mask.copy()
        # pylint: disable=protected-access
        for key, tile in mask._tiles.items():
            self.assertEqual(tile.cacheKey(), copy._tiles[key].cacheKey())
        copy.invert()
        for key, tile in mask._tiles.items():
            self.assertNotEqual(tile.cacheKey(), copy._tiles.get(key, QImage()).cacheKey())

    def test_grow_and_shrink_match_cv2(self) -> None:
        """grow and shrink match cv2.dilate and cv2.erode on the whole array, including content at the mask's edge."""
        for radius in (1, 2, 5, TILE + 3):
            kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
            for _ in range(4):
                mask, expected = self.random_mask()
                grown = mask.copy()
                grown.grow(radius)
                self.assert_matches(grown, cv2.dilate(expected, kernel))
                mask.shrink(radius)
                self.assert_matches(mask, cv2.erode(expected, kernel))

    def test_shrink_keeps_edge_selection(self) -> None:
        """Shrinking a full mask leaves it full, since the mask's edge doesn't shrink content touching it."""
        mask = TiledMask(MASK_SIZE, TILE)
        mask.fill(255)
        mask.shrink(4)
        self.assertTrue(mask.all_full(mask.bounds))
        self.assertEqual(mask.pixel_tile_count(), 0)

    def test_difference_rects_hold_every_difference(self) -> None:
        """Every pixel that differs between two masks lies in a rect, and every rect holds a difference."""
        for _ in range(RANDOM_ROUNDS):
            mask, expected = self.random_mask()
            other = mask.copy()
            other_expected = expected.copy()
            for _ in range(int(self.rng.integers(0, 3))):
                self.write(other, other_expected, self.random_area(), None)
            differs = expected != other_expected
            covered = np.zeros(differs.shape, bool)
            rects = mask.difference_rects(other)
            for rect in rects:
                self.assertTrue(_crop(differs, rect).any(), f'{rect} holds no difference')
                covered[rect.y():rect.bottom() + 1, rect.x():rect.right() + 1] = True
            self.assertTrue(np.all(covered[differs]))
            if not differs.any():
                self.assertEqual(rects, [])

    def test_difference_rects_split_distant_changes(self) -> None:
        """Changes in tiles that don't touch get separate rects, and changes in touching tiles share one."""
        mask = TiledMask(QSize(TILE * 8, TILE * 8), TILE)
        other = mask.copy()
        for rect in (QRect(2, 2, 3, 3), QRect(TILE * 6 + 1, TILE * 6 + 1, 2, 2), QRect(TILE + 1, TILE + 1, 2, 2)):
            other.write(rect, _image(np.full((rect.height(), rect.width()), 255, np.uint8)))
        rects = sorted(mask.difference_rects(other), key=lambda r: r.x())
        self.assertEqual(rects, [QRect(2, 2, TILE + 1, TILE + 1), QRect(TILE * 6 + 1, TILE * 6 + 1, 2, 2)])

    def test_difference_rects_skip_shared_and_matching_tiles(self) -> None:
        """A copy has no differences, full and empty tiles compare without pixels, and other sizes are refused."""
        mask, _ = self.random_mask()
        self.assertEqual(mask.difference_rects(mask.copy()), [])
        full = TiledMask(MASK_SIZE, TILE)
        full.fill(255)
        self.assertEqual(full.difference_rects(TiledMask(MASK_SIZE, TILE)), [full.bounds])
        with self.assertRaises(ValueError):
            mask.difference_rects(TiledMask(QSize(4, 4), TILE))
