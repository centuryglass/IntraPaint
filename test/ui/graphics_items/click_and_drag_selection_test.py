"""Tests that a dragged selection's default outline keeps its on-screen width at every zoom level."""
import sys

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import QApplication, QGraphicsScene, QGraphicsView

from intrapaint.ui.graphics_items.click_and_drag_selection import ClickAndDragSelection, \
    DEFAULT_SELECTION_LINE_WIDTH
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

VIEW_SIZE = 300
BACKGROUND = QColor(0, 0, 255)


class ClickAndDragSelectionTest(IntraPaintTestCase):
    """The default pen is cosmetic, so zooming in does not thicken it, while a pen a tool sets keeps its own width."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = QGraphicsScene()
        self.scene.setSceneRect(0, 0, VIEW_SIZE, VIEW_SIZE)
        self.view = QGraphicsView(self.scene)
        self.view.setFixedSize(VIEW_SIZE, VIEW_SIZE)
        self.selection = ClickAndDragSelection(self.scene, self.key_config)
        self.selection.set_brush(QColor(0, 0, 0, 0))

    def _left_edge_columns(self, top_left: QPoint, bottom_right: QPoint, zoom: float) -> list[int]:
        """Drags out a rectangle and renders it at `zoom` with the rectangle's center in the middle, returning the
        columns its outline covers on the row through the middle of its left edge."""
        self.selection.start_selection(top_left)
        self.selection.drag_to(bottom_right)
        center = QRectF(top_left, bottom_right).center()
        source_size = VIEW_SIZE / zoom
        source = QRectF(center.x() - source_size / 2, center.y() - source_size / 2, source_size, source_size)
        image = QImage(VIEW_SIZE, VIEW_SIZE, QImage.Format.Format_ARGB32)
        image.fill(BACKGROUND)
        painter = QPainter(image)
        self.scene.render(painter, QRectF(image.rect()), source)
        painter.end()
        row = VIEW_SIZE // 2
        return [x for x in range(VIEW_SIZE // 2) if image.pixelColor(x, row) != BACKGROUND]

    def test_default_outline_width_does_not_scale_with_zoom(self) -> None:
        unzoomed = self._left_edge_columns(QPoint(50, 50), QPoint(250, 250), 1.0)
        self.assertGreater(len(unzoomed), 0, 'the unzoomed outline was not drawn')
        zoomed = self._left_edge_columns(QPoint(140, 140), QPoint(160, 160), 10.0)
        self.assertEqual(len(unzoomed), len(zoomed))

    def test_tool_pen_scales_with_zoom(self) -> None:
        self.selection.set_pen(QPen(Qt.GlobalColor.black, 2.0))
        zoomed = self._left_edge_columns(QPoint(140, 140), QPoint(160, 160), 10.0)
        self.assertEqual(20, len(zoomed))

    def test_bounds_cover_default_outline_when_zoomed_out(self) -> None:
        scale = 0.25
        self.view.setTransform(QTransform.fromScale(scale, scale))
        self.selection.start_selection(QPoint(50, 50))
        self.selection.drag_to(QPoint(250, 250))
        bounds = self.scene.itemsBoundingRect()
        half_width = DEFAULT_SELECTION_LINE_WIDTH / 2 / scale
        self.assertLessEqual(bounds.left(), 50 - half_width)
        self.assertGreaterEqual(bounds.right(), 250 + half_width)
