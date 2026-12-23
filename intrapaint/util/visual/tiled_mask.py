"""An 8-bit mask stored as tiles on the `TileCache` grid, so memory follows the masked area and copies share tiles.

Each tile is absent (every pixel 0), full (every pixel inside the mask 255), or an Alpha8 `QImage` holding its pixels.
Writes normalize tiles back to absent or full when they can, so selecting all, clearing and inverting use no pixel
tiles. Values are 0-255: thresholding to a binary selection is the owner's job.

Hazard: `copy()` shares each pixel tile's `QImage` with the copy, relying on Qt's copy-on-write. Every write to a
tile's pixels must go through `QImage.bits()`, which detaches the image first. Writing through `constBits()`, or
storing the same `QImage` object in two masks, changes every mask that shares it.
"""
from typing import Any, Optional

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QImage

from intrapaint.util.visual.image_utils import NpAnyArray
from intrapaint.util.visual.tile_cache import TILE_SIZE, TileKey, tile_keys, tile_rect

EMPTY_VALUE = 0
FULL_VALUE = 255


def _alpha8_array(image: QImage, writable: bool) -> NpAnyArray:
    """Returns a (height, width) view of an Alpha8 image's pixels, without the padding at the end of each row.

    A writable view detaches the image from any copies first. The view doesn't keep the image alive, so the caller must
    hold a reference to the image while using the view.
    """
    assert image.format() == QImage.Format.Format_Alpha8
    buffer: Any = image.bits() if writable else image.constBits()
    assert buffer is not None, 'Mask image was invalid'
    array = np.ndarray(shape=(image.height(), image.bytesPerLine()), dtype=np.uint8, buffer=buffer)
    return array[:, :image.width()]


def _slice(array: NpAnyArray, rect: QRect, origin: QPoint) -> NpAnyArray:
    """Returns the part of a 2D array covering rect, where array's top left element is at origin."""
    x = rect.x() - origin.x()
    y = rect.y() - origin.y()
    return array[y:y + rect.height(), x:x + rect.width()]


class TiledMask:
    """A mask of 0-255 values covering a fixed size, stored in tiles that are absent, full or hold pixels.

    Pixels outside the mask's size always read as 0, and writes outside it are ignored. Edge tiles keep the full tile
    size; their pixels outside the mask stay 0, and "full" means every pixel inside the mask is 255.
    """

    def __init__(self, size: QSize, tile_size: int = TILE_SIZE) -> None:
        if tile_size < 1:
            raise ValueError(f'Tile size must be positive, got {tile_size}')
        if size.width() < 0 or size.height() < 0:
            raise ValueError(f'Mask size must not be negative, got {size}')
        self._size = QSize(size)
        self._tile_size = tile_size
        self._tiles: dict[TileKey, QImage] = {}
        self._counts: dict[TileKey, int] = {}  # Nonzero pixels in each pixel tile.
        self._full: set[TileKey] = set()

    @classmethod
    def from_alpha8(cls, image: QImage, tile_size: int = TILE_SIZE) -> 'TiledMask':
        """Returns a mask the size of an Alpha8 image, holding its values."""
        mask = cls(image.size(), tile_size)
        mask.write(QRect(QPoint(), image.size()), image)
        return mask

    @property
    def size(self) -> QSize:
        """Returns the mask's width and height."""
        return QSize(self._size)

    @property
    def tile_size(self) -> int:
        """Returns the width and height of every tile."""
        return self._tile_size

    @property
    def bounds(self) -> QRect:
        """Returns the rectangle the mask covers, at the origin."""
        return QRect(QPoint(), self._size)

    def copy(self) -> 'TiledMask':
        """Returns a copy that shares pixel tiles with this mask until either one writes to them."""
        mask = TiledMask(self._size, self._tile_size)
        # pylint: disable=protected-access  # Fills in a new instance of this class.
        mask._tiles = {key: QImage(image) for key, image in self._tiles.items()}
        mask._counts = dict(self._counts)
        mask._full = set(self._full)
        return mask

    def tile_count(self) -> int:
        """Returns the number of tiles that aren't empty."""
        return len(self._tiles) + len(self._full)

    def pixel_tile_count(self) -> int:
        """Returns the number of tiles that hold pixels."""
        return len(self._tiles)

    def buffer_sizes(self) -> dict[int, int]:
        """Returns the size in bytes of each pixel tile's buffer by its `QImage.cacheKey`, which copies share."""
        return {tile.cacheKey(): tile.sizeInBytes() for tile in self._tiles.values()}

    # Reading:

    def to_alpha8(self, area: QRect) -> QImage:
        """Returns the values within area as a new Alpha8 image, with 0 outside the mask."""
        image = QImage(area.size(), QImage.Format.Format_Alpha8)
        if area.isEmpty():
            return image
        image.fill(EMPTY_VALUE)
        target = _alpha8_array(image, True)
        clipped = area.intersected(self.bounds)
        for key in self._keys(clipped):
            part = clipped.intersected(self._tile_rect(key))
            if key in self._full:
                _slice(target, part, area.topLeft())[...] = FULL_VALUE
            elif key in self._tiles:
                tile = self._tiles[key]
                _slice(target, part, area.topLeft())[...] = _slice(_alpha8_array(tile, False), part,
                                                                    self._tile_rect(key).topLeft())
        return image

    def nonzero_count(self) -> int:
        """Returns the number of pixels with a nonzero value."""
        full_count = sum(self._area_of(self._valid_rect(key)) for key in self._full)
        return full_count + sum(self._counts.values())

    def content_bounds(self) -> QRect:
        """Returns the smallest rectangle holding every nonzero pixel, or an empty rect if there are none."""
        bounds = QRect()
        for key in self._full:
            bounds = bounds.united(self._valid_rect(key))
        for key, tile in self._tiles.items():
            array = _alpha8_array(tile, False)
            rows = np.flatnonzero(array.any(axis=1))
            cols = np.flatnonzero(array.any(axis=0))
            origin = self._tile_rect(key).topLeft()
            bounds = bounds.united(QRect(origin.x() + int(cols[0]), origin.y() + int(rows[0]),
                                         int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1)))
        return bounds

    def any_nonzero(self, area: QRect) -> bool:
        """Returns whether any pixel within area is nonzero."""
        clipped = area.intersected(self.bounds)
        for key in self._keys(clipped):
            if key in self._full:
                return True
            tile = self._tiles.get(key)
            if tile is None:
                continue
            part = clipped.intersected(self._tile_rect(key))
            if part == self._valid_rect(key):
                return True  # Normalized pixel tiles always hold a nonzero pixel.
            if _slice(_alpha8_array(tile, False), part, self._tile_rect(key).topLeft()).any():
                return True
        return False

    def all_full(self, area: QRect) -> bool:
        """Returns whether every pixel within area is 255. Pixels outside the mask count as 0, and an empty area is
        all full."""
        if area.isEmpty():
            return True
        if not self.bounds.contains(area):
            return False
        for key in self._keys(area):
            if key in self._full:
                continue
            tile = self._tiles.get(key)
            if tile is None:
                return False
            part = area.intersected(self._tile_rect(key))
            if not np.all(_slice(_alpha8_array(tile, False), part, self._tile_rect(key).topLeft()) == FULL_VALUE):
                return False
        return True

    def difference_rects(self, other: 'TiledMask') -> list[QRect]:
        """Returns rectangles holding every pixel whose value differs from other's, one per group of changed tiles that
        touch each other, including diagonally. The list is empty if the masks match.

        Tiles that are absent or full in both masks, or that share pixels since a `copy()`, are not compared pixel by
        pixel.

        Raises
        ------
        ValueError
            If the masks differ in size or tile size.
        """
        if other.size != self._size or other.tile_size != self._tile_size:
            raise ValueError(f'Cannot compare a {self._size} mask with tile size {self._tile_size} to a {other.size}'
                             f' mask with tile size {other.tile_size}')
        # pylint: disable=protected-access  # Reads another instance of this class.
        changed: dict[TileKey, QRect] = {}
        for key in self._tiles.keys() | self._full | other._tiles.keys() | other._full:
            tile = self._tiles.get(key)
            other_tile = other._tiles.get(key)
            if tile is None and other_tile is None:
                if (key in self._full) != (key in other._full):
                    changed[key] = self._valid_rect(key)
                continue
            if tile is not None and other_tile is not None and tile.cacheKey() == other_tile.cacheKey():
                continue
            differs = self._tile_values(key) != other._tile_values(key)
            rows = np.flatnonzero(differs.any(axis=1))
            if rows.size == 0:
                continue
            cols = np.flatnonzero(differs.any(axis=0))
            valid = self._valid_rect(key)  # Its top left is the tile's.
            changed[key] = QRect(valid.x() + int(cols[0]), valid.y() + int(rows[0]),
                                 int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1))
        rects: list[QRect] = []
        while changed:
            key, rect = changed.popitem()
            pending = [key]
            while pending:
                x, y = pending.pop()
                for neighbor in ((x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                    neighbor_rect = changed.pop(neighbor, None)
                    if neighbor_rect is not None:
                        rect = rect.united(neighbor_rect)
                        pending.append(neighbor)
            rects.append(rect)
        return rects

    # Writing:

    def write(self, area: QRect, content: QImage) -> None:
        """Replaces the values within area with an Alpha8 image of the same size. Content outside the mask is ignored.
        """
        if content.format() != QImage.Format.Format_Alpha8:
            raise ValueError(f'Mask content must be Alpha8, got {content.format()}')
        if content.size() != area.size():
            raise ValueError(f'Content size {content.size()} does not match area size {area.size()}')
        clipped = area.intersected(self.bounds)
        if clipped.isEmpty():
            return
        source = _alpha8_array(content, False)
        for key in self._keys(clipped):
            part = clipped.intersected(self._tile_rect(key))
            values = _slice(source, part, area.topLeft())
            if part == self._valid_rect(key):
                self._replace_tile(key, values)
                continue
            if key not in self._tiles and key not in self._full and not values.any():
                continue
            tile = self._pixel_tile(key)
            _slice(_alpha8_array(tile, True), part, self._tile_rect(key).topLeft())[...] = values
            self._normalize(key)

    def fill(self, value: int) -> None:
        """Sets every pixel to 0 or 255, using no pixel tiles.

        Raises
        ------
        ValueError
            If value is neither 0 nor 255.
        """
        if value not in (EMPTY_VALUE, FULL_VALUE):
            raise ValueError(f'Fill value must be {EMPTY_VALUE} or {FULL_VALUE}, got {value}')
        self._tiles.clear()
        self._counts.clear()
        self._full = set(self._keys(self.bounds)) if value == FULL_VALUE else set()

    def invert(self) -> None:
        """Replaces every pixel value v inside the mask with 255 - v."""
        empty = set(self._keys(self.bounds)) - self._full - self._tiles.keys()
        self._full = empty
        for key in list(self._tiles):
            valid = self._valid_rect(key)
            values = _slice(_alpha8_array(self._tiles[key], True), valid, self._tile_rect(key).topLeft())
            np.subtract(FULL_VALUE, values, out=values)
            self._normalize(key)

    def grow(self, radius: int) -> None:
        """Dilates the mask with a square kernel of size 2 * radius + 1. Pixels outside the mask count as 0."""
        self._morph(radius, True)

    def shrink(self, radius: int) -> None:
        """Erodes the mask with a square kernel of size 2 * radius + 1. Pixels outside the mask count as 255, so the
        mask's edge doesn't shrink content that touches it."""
        self._morph(radius, False)

    # Internals:

    def _morph(self, radius: int, grow: bool) -> None:
        """Dilates or erodes the nonzero area padded by radius, then cuts the result back into tiles."""
        if radius < 0:
            raise ValueError(f'Radius must not be negative, got {radius}')
        content = self.content_bounds()
        if radius == 0 or content.isEmpty():
            return
        # The padding keeps erosion from treating the crop's edge as set where the crop is inside the mask.
        area = content.adjusted(-radius, -radius, radius, radius).intersected(self.bounds)
        image = self.to_alpha8(area)
        array = np.ascontiguousarray(_alpha8_array(image, False))
        kernel: NpAnyArray = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
        result = cv2.dilate(array, kernel) if grow else cv2.erode(array, kernel)
        height, width = result.shape
        self.write(area, QImage(result.data, width, height, width, QImage.Format.Format_Alpha8).copy())

    def _keys(self, area: QRect) -> list[TileKey]:
        return tile_keys(area, self._tile_size)

    def _tile_rect(self, key: TileKey) -> QRect:
        return tile_rect(key, self._tile_size)

    def _valid_rect(self, key: TileKey) -> QRect:
        """Returns the part of a tile inside the mask."""
        return self._tile_rect(key).intersected(self.bounds)

    @staticmethod
    def _area_of(rect: QRect) -> int:
        return rect.width() * rect.height()

    def _tile_values(self, key: TileKey) -> NpAnyArray:
        """Returns a read-only array of a tile's values inside the mask, whether the tile is absent, full or holds
        pixels."""
        valid = self._valid_rect(key)
        tile = self._tiles.get(key)
        if tile is not None:
            return _slice(_alpha8_array(tile, False), valid, self._tile_rect(key).topLeft())
        value = FULL_VALUE if key in self._full else EMPTY_VALUE
        return np.full((valid.height(), valid.width()), value, np.uint8)

    def _pixel_tile(self, key: TileKey) -> QImage:
        """Returns a tile's pixel image, creating it from an absent or full tile if needed."""
        tile: Optional[QImage] = self._tiles.get(key)
        if tile is not None:
            return tile
        tile = QImage(self._tile_size, self._tile_size, QImage.Format.Format_Alpha8)
        tile.fill(EMPTY_VALUE)
        if key in self._full:
            self._full.discard(key)
            _slice(_alpha8_array(tile, True), self._valid_rect(key), self._tile_rect(key).topLeft())[...] = FULL_VALUE
        self._tiles[key] = tile
        return tile

    def _replace_tile(self, key: TileKey, values: NpAnyArray) -> None:
        """Replaces all of a tile's pixels inside the mask with values, the size of the tile's valid area."""
        self._tiles.pop(key, None)
        self._counts.pop(key, None)
        self._full.discard(key)
        count = int(np.count_nonzero(values))
        if count == 0:
            return
        if count == values.size and np.all(values == FULL_VALUE):
            self._full.add(key)
            return
        tile = QImage(self._tile_size, self._tile_size, QImage.Format.Format_Alpha8)
        tile.fill(EMPTY_VALUE)
        _slice(_alpha8_array(tile, True), self._valid_rect(key), self._tile_rect(key).topLeft())[...] = values
        self._tiles[key] = tile
        self._counts[key] = count

    def _normalize(self, key: TileKey) -> None:
        """Updates a pixel tile's count, dropping it if it is all 0 and moving it to the full set if it is all 255."""
        values = _slice(_alpha8_array(self._tiles[key], False), self._valid_rect(key), self._tile_rect(key).topLeft())
        count = int(np.count_nonzero(values))
        if count == 0:
            del self._tiles[key]
            self._counts.pop(key, None)
        elif count == values.size and np.all(values == FULL_VALUE):
            del self._tiles[key]
            self._counts.pop(key, None)
            self._full.add(key)
        else:
            self._counts[key] = count
