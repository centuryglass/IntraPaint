"""Connects a libmypaint image tile to a region in an ImageLayer."""
from ctypes import sizeof, memset
from typing import Optional

import numpy as np
from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QImage

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.mypaint.libmypaint import TilePixelBuffer, c_uint16_p
from intrapaint.image.mypaint.numpy_image_utils import (pixel_data_as_numpy_16bit, numpy_8bit_to_16bit,
                                                        numpy_16bit_to_8bit)
from intrapaint.util.visual.image_utils import (NpAnyArray, image_data_as_numpy_8bit, numpy_intersect,
                                                numpy_bounds_index, NpUInt8Array, ARGB32_ALPHA)


class MyPaintLayerTile:
    """Connects a libmypaint image tile to an ImageLayer."""

    def __init__(self,
                 tile_buffer: TilePixelBuffer,  # type: ignore
                 layer: Optional[ImageLayer] = None,
                 bounds: QRect = QRect(),
                 clear_buffer: bool = True):
        """Initialize tile data."""
        self._layer: Optional[ImageLayer] = None
        self._base_bounds = QRect()
        self._bounds = QRect()
        self._pixels: TilePixelBuffer = tile_buffer  # type: ignore
        self._buffer_pointer = c_uint16_p(tile_buffer)
        self._mask: Optional[NpUInt8Array] = None
        if clear_buffer:
            self.clear()
        self.set_layer(layer, bounds)

    def set_layer(self, layer: Optional[ImageLayer], bounds: Optional[QRect] = None) -> None:
        """Connects this tile to a specific place within an image layer, loading that layer's image data, or clearing
           the tile if the layer is None."""
        if layer is not None:
            assert bounds is not None and bounds.isValid() and not bounds.isEmpty(), f'invalid bounds {bounds}'
        if bounds is not None:
            self._base_bounds = bounds
        if layer is not None and bounds is not None:
            bounds = bounds.intersected(layer.bounds)
            assert not bounds.isEmpty(), f'invalid bounds {bounds} (from {self._base_bounds})'
        elif layer is None:
            bounds = QRect()
        if layer == self._layer and bounds == self._bounds:
            return
        if self._layer is not None:
            self.disconnect_layer_signals()
        self._layer = layer
        self._bounds = bounds
        self.connect_layer_signals()
        if layer is None:
            self.clear()
        else:
            self.load_pixels_from_layer()

    def _image_and_pixel_intersect_arrays(self, np_image: NpAnyArray) -> tuple[NpAnyArray, NpAnyArray]:
        """Given an image array cropped to bounds, return a converted image array and an array into the pixel buffer,
        cropped so that both are equal size."""
        np_pixels = pixel_data_as_numpy_16bit(self._pixels)
        img_intersect, pixel_intersect = numpy_intersect(np_image, np_pixels)
        assert img_intersect is not None and pixel_intersect is not None
        return img_intersect, pixel_intersect

    def load_pixels_from_layer(self) -> None:
        """Overwrite the tile's MyPaint pixel buffer with pixel data from the connected image layer."""
        if self._layer is None or self._bounds.isEmpty():
            return
        np_image = numpy_8bit_to_16bit(numpy_bounds_index(self._layer.image_bits_readonly, self._bounds))
        np_image, np_pixels = self._image_and_pixel_intersect_arrays(np_image)

        np.copyto(np_pixels, np_image)

    def write_pixels_to_layer_image(self, layer_image: QImage) -> None:
        """Write image data from the MyPaint pixel buffer into a layer image."""
        if self._layer is None or self._bounds.isEmpty() or self._layer.locked or self._layer.parent_locked:
            return
        np_image = numpy_bounds_index(image_data_as_numpy_8bit(layer_image), self._bounds)
        np_image, np_pixels = self._image_and_pixel_intersect_arrays(np_image)
        np_pixels = numpy_16bit_to_8bit(np_pixels)
        if self._mask is not None:
            _, np_mask = numpy_intersect(np_image, self._mask)
        else:
            np_mask = None
        if np_mask is not None:
            change_mask = np_mask[..., ARGB32_ALPHA] > 0
            np_image[change_mask] = np_pixels[change_mask]
        else:
            np.copyto(np_image, np_pixels)

    def connect_layer_signals(self) -> None:
        """Connect to layer lock changes, to reload image content when the layer is unlocked. The surface reloads
           tiles when layer content changes, see MyPaintLayerSurface._layer_content_change_slot."""
        if self._layer is not None:
            self._layer.lock_changed.connect(self._layer_lock_change_slot)

    def disconnect_layer_signals(self) -> None:
        """Disconnect layer lock changes."""
        if self._layer is not None:
            self._layer.lock_changed.disconnect(self._layer_lock_change_slot)

    @property
    def bounds(self) -> QRect:
        """Accesses the tile's bounds within the layer."""
        return QRect(self._bounds)

    @property
    def mask(self) -> Optional[NpUInt8Array]:
        """If not None, only content covered by sections of the mask with alpha > 0 will be shown or copied."""
        return self._mask

    @mask.setter
    def mask(self, mask: Optional[NpUInt8Array]) -> None:
        if mask is None and self._mask is None:
            return
        if mask is not None:
            assert mask.shape[0] == self.size.height() and mask.shape[1] == self.size.width(), \
                f'Tile size = {self.size}, mask shape = {mask.shape}'
        if self._mask is not None:  # Clear hidden changes suppressed by the old mask:
            self.load_pixels_from_layer()
        self._mask = mask

    @property
    def size(self) -> QSize:
        """Returns the tile's size in pixels."""
        return self._bounds.size()

    @property
    def pixel_buffer(self) -> TilePixelBuffer:  # type: ignore
        """Access the tile's libmypaint pixel buffer."""
        return self._pixels

    @property
    def buffer_pointer(self) -> c_uint16_p:  # type: ignore
        """Returns a pointer to the tile's pixel buffer, for passing to libmypaint."""
        return self._buffer_pointer

    def clear(self) -> None:
        """Clear all image data."""
        memset(self._pixels, 0, sizeof(self._pixels))

    def _layer_lock_change_slot(self, layer: Layer, locked: bool) -> None:
        """Reset the pixel buffer on unlock"""
        assert self._layer is not None
        assert layer == self._layer or (isinstance(layer, LayerGroup) and layer.contains_recursive(self._layer))
        if not locked:
            self.load_pixels_from_layer()
