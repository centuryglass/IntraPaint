"""Tests which transformation mode PixmapItem picks for the painter transforms the canvas can use."""
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QStyleOptionGraphicsItem

from intrapaint.ui.graphics_items.pixmap_item import PixmapItem
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

SMOOTH = Qt.TransformationMode.SmoothTransformation
FAST = Qt.TransformationMode.FastTransformation
TRANSLATIONS = ((0.0, 0.0), (7.0, 11.0), (54.0, 132.0), (213.5, 87.25), (399.0, 398.0))


class PixmapItemTest(IntraPaintTestCase):
    """Paints a PixmapItem through rotated, scaled and translated painters and checks its transformation mode."""

    def setUp(self) -> None:
        super().setUp()
        pixmap = QPixmap(QSize(8, 8))
        pixmap.fill(Qt.GlobalColor.red)
        self.item = PixmapItem(pixmap)
        self.target = QImage(QSize(16, 16), QImage.Format.Format_ARGB32_Premultiplied)

    def mode_for(self, layer_transform: QTransform, zoom: float, translation: tuple[float, float]) -> \
            Qt.TransformationMode:
        """Paints the item through a layer transform, then a view zoom and translation, and returns the mode used."""
        painter = QPainter(self.target)
        painter.setTransform(layer_transform * QTransform.fromScale(zoom, zoom)
                             * QTransform.fromTranslate(*translation))
        self.item.paint(painter, QStyleOptionGraphicsItem(), None)
        painter.end()
        return self.item.transformationMode()

    def test_rotated_layer_is_smooth(self) -> None:
        """A layer rotated 30 degrees draws smooth at whole-number zooms, wherever it sits."""
        for zoom in (1.0, 2.0):
            for translation in TRANSLATIONS:
                with self.subTest(zoom=zoom, translation=translation):
                    self.assertEqual(SMOOTH, self.mode_for(QTransform().rotate(30), zoom, translation))

    def test_pixel_exact_layer_is_fast(self) -> None:
        """Unrotated and right-angle layers draw without smoothing at whole-number zooms."""
        for label, layer_transform in (('unrotated', QTransform()), ('rotate 90', QTransform().rotate(90))):
            for zoom in (1.0, 2.0):
                for translation in TRANSLATIONS:
                    with self.subTest(label, zoom=zoom, translation=translation):
                        self.assertEqual(FAST, self.mode_for(layer_transform, zoom, translation))

    def test_fractional_zoom_is_smooth(self) -> None:
        """An unrotated layer draws smooth at a fractional zoom."""
        self.assertEqual(SMOOTH, self.mode_for(QTransform(), 1.5, (3.0, 4.0)))

    def test_high_zoom_is_fast(self) -> None:
        """Any layer draws without smoothing above 16x zoom, whatever its rotation."""
        for label, layer_transform in (('unrotated', QTransform()), ('rotate 30', QTransform().rotate(30)),
                                       ('rotate 90', QTransform().rotate(90))):
            with self.subTest(label):
                self.assertEqual(FAST, self.mode_for(layer_transform, 17.5, (5.0, 6.0)))
