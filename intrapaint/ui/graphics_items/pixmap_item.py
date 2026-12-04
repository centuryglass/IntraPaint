"""Extends QGraphicsPixmapItem to add alternate composition modes."""
from typing import Optional

from PySide6.QtGui import QPainter, QPixmap, Qt
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.util.visual.geometry_utils import max_axis_scale, transform_needs_smooth_sampling

# Above this zoom, pixmaps are drawn without smoothing so individual pixels stay distinct.
MAX_SMOOTH_ZOOM = 16


class PixmapItem(QGraphicsPixmapItem):
    """Extends QGraphicsPixmapItem to add alternate composition modes."""

    def __init__(self, pixmap: Optional[QPixmap] = None, parent: Optional[QGraphicsItem] = None) -> None:
        super().__init__()
        if pixmap is not None:
            self.setPixmap(pixmap)
        if parent is not None:
            self.setParentItem(parent)
        self.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self._mode = CompositeMode.NORMAL

    @property
    def composition_mode(self) -> CompositeMode:
        """Access the graphic item composition mode."""
        return self._mode

    @composition_mode.setter
    def composition_mode(self, new_mode: CompositeMode) -> None:
        self._mode = new_mode
        self.update()

    def paint(self,
              painter: Optional[QPainter],
              option: Optional[QStyleOptionGraphicsItem],
              widget: Optional[QWidget] = None) -> None:
        """Paints the pixmap using the item's composition mode, smoothing only rotated, skewed or fractional scaling.

        A painter transform that maps pixels onto whole pixels, or zooms past MAX_SMOOTH_ZOOM, draws without smoothing.
        """
        assert painter is not None
        painter.save()
        qt_composite_mode = self._mode.qt_composite_mode()
        if qt_composite_mode is not None:
            painter.setCompositionMode(qt_composite_mode)
        painter_transform = painter.transform()
        if max_axis_scale(painter_transform) > MAX_SMOOTH_ZOOM \
                or not transform_needs_smooth_sampling(painter_transform):
            self.setTransformationMode(Qt.TransformationMode.FastTransformation)
        else:
            self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._paint_pixmap(painter, option, widget)
        painter.restore()

    def _paint_pixmap(self,
                      painter: QPainter,
                      option: Optional[QStyleOptionGraphicsItem],
                      widget: Optional[QWidget]) -> None:
        """Draws the pixmap once paint has set up the painter's composition mode and the transformation mode."""
        super().paint(painter, option, widget)
