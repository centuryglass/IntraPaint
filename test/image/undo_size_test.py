"""Tests held_bytes, which measures the image data an undo step holds."""
import sys

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.text_rect import TextRect
from intrapaint.image.undo_size import held_bytes
from intrapaint.util.visual.tile_cache import TILE_SIZE
from intrapaint.util.visual.tiled_mask import TiledMask, FULL_VALUE
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

LAYER_SIZE = QSize(40, 30)
LAYER_BYTES = LAYER_SIZE.width() * LAYER_SIZE.height() * 4
TILE_BYTES = TILE_SIZE * TILE_SIZE


class HeldBytesTest(IntraPaintTestCase):
    """Tests held_bytes on each type it measures."""

    def test_qimage(self) -> None:
        """An image counts its pixel buffer."""
        image = QImage(LAYER_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        self.assertEqual(held_bytes(image), LAYER_BYTES)
        self.assertEqual(held_bytes(image, image), 2 * LAYER_BYTES)

    def test_tiled_mask(self) -> None:
        """A mask counts only its pixel tiles: empty and full tiles hold no pixels."""
        mask = TiledMask(QSize(TILE_SIZE * 3, TILE_SIZE))
        self.assertEqual(held_bytes(mask), 0)
        partial = QImage(QSize(4, 4), QImage.Format.Format_Alpha8)
        partial.fill(FULL_VALUE)
        mask.write(QRect(0, 0, 4, 4), partial)
        full = QImage(QSize(TILE_SIZE, TILE_SIZE), QImage.Format.Format_Alpha8)
        full.fill(FULL_VALUE)
        mask.write(QRect(TILE_SIZE, 0, TILE_SIZE, TILE_SIZE), full)
        self.assertEqual(mask.pixel_tile_count(), 1)
        self.assertEqual(held_bytes(mask), TILE_BYTES)
        self.assertEqual(held_bytes(mask.copy()), TILE_BYTES)

    def test_image_layer_and_state(self) -> None:
        """An image layer and its saved state each count the layer image."""
        layer = ImageLayer(LAYER_SIZE, 'layer', self.undo_stack)
        self.assertEqual(held_bytes(layer), LAYER_BYTES)
        self.assertEqual(held_bytes(layer.save_state()), LAYER_BYTES)

    def test_group_and_state(self) -> None:
        """A group and its saved state count their children, recursively."""
        group = LayerGroup('group', self.undo_stack)
        inner = LayerGroup('inner', self.undo_stack)
        group.insert_layer(ImageLayer(LAYER_SIZE, 'a', self.undo_stack), 0)
        group.insert_layer(inner, 0)
        inner.insert_layer(ImageLayer(LAYER_SIZE, 'b', self.undo_stack), 0)
        self.assertEqual(held_bytes(group), 2 * LAYER_BYTES)
        self.assertEqual(held_bytes(group.save_state()), 2 * LAYER_BYTES)

    def test_text_layer_and_state(self) -> None:
        """Text layers rebuild their image from text, so they count nothing."""
        layer = TextLayer(TextRect(), self.undo_stack)
        self.assertEqual(held_bytes(layer, layer.save_state()), 0)

    def test_selection_layer(self) -> None:
        """A selection layer counts its mask's pixel tiles."""
        image_stack = ImageStack(QSize(TILE_SIZE * 2, TILE_SIZE), QSize(8, 8), QSize(8, 8), QSize(1024, 1024),
                                 self.undo_stack, self.app_config, self.cache)
        selection_layer = image_stack.selection_layer
        self.assertEqual(held_bytes(selection_layer), 0)
        with selection_layer.borrow_image(QRect(0, 0, 4, 4)) as mask_image:
            assert mask_image is not None
            painter = QPainter(mask_image)
            painter.fillRect(QRect(0, 0, 4, 4), Qt.GlobalColor.black)
            painter.end()
        self.assertEqual(held_bytes(selection_layer), TILE_BYTES)
        self.assertEqual(held_bytes(selection_layer.save_state()), TILE_BYTES)

    def test_other_values(self) -> None:
        """None and values that hold no image data count nothing."""
        self.assertEqual(held_bytes(), 0)
        self.assertEqual(held_bytes(None, 'text', 12), 0)
