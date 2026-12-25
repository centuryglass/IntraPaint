"""A pixmap item that moves beneath a mask fixed in the scene, for previews of a layer with others above it."""
import math
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsPixmapItem, QStyleOptionGraphicsItem, QWidget

from intrapaint.ui.graphics_items.pixmap_item import MAX_SMOOTH_ZOOM
from intrapaint.util.visual.geometry_utils import max_axis_scale, transform_needs_smooth_sampling


class OccludedPixmapItem(QGraphicsPixmapItem):
    """Draws a pixmap with a scene-space mask's alpha removed from it.

    The mask stays in place in the scene, whatever the item's transform. Each paint clips the visible part of the
    pixmap in a buffer no larger than the painted device, so its cost doesn't grow with the size of the mask.
    """

    def __init__(self, pixmap: QPixmap, mask: QImage, mask_scene_pos: QPoint) -> None:
        super().__init__(pixmap)
        self._mask = QPixmap.fromImage(mask, Qt.ImageConversionFlag.NoOpaqueDetection)
        self._mask_scene_pos = QPoint(mask_scene_pos)

    def paint(self, painter: Optional[QPainter], option: Optional[QStyleOptionGraphicsItem],
              widget: Optional[QWidget] = None) -> None:
        """Paints the pixmap, minus the parts the mask covers."""
        assert painter is not None
        scene_to_item, invertible = self.sceneTransform().inverted()
        if not invertible:
            return  # The item is flattened to nothing.
        mask_bounds = QRectF(self._mask.rect().translated(self._mask_scene_pos))
        if not self.sceneBoundingRect().intersects(mask_bounds):
            super().paint(painter, option, widget)
            return

        # The buffer matches device pixels one to one, so drawing it back needs no resampling:
        pixel_ratio = painter.device().devicePixelRatioF()
        to_pixels = painter.worldTransform() * QTransform.fromScale(pixel_ratio, pixel_ratio)
        viewport = painter.viewport()
        device_area = QRect(0, 0, math.ceil((viewport.x() + viewport.width()) * pixel_ratio),
                            math.ceil((viewport.y() + viewport.height()) * pixel_ratio))
        area = to_pixels.mapRect(self.boundingRect()).toAlignedRect().intersected(device_area)
        if area.isEmpty():
            return
        buffer = QPixmap(area.size())
        buffer.fill(Qt.GlobalColor.transparent)
        to_buffer = to_pixels * QTransform.fromTranslate(-area.x(), -area.y())
        buffer_painter = QPainter(buffer)
        buffer_painter.setTransform(to_buffer)
        super().paint(buffer_painter, option, widget)
        mask_transform = scene_to_item * to_buffer
        buffer_painter.setTransform(mask_transform)
        # The same sampling PixmapItem uses for the composite, so the mask lines up with the content it comes from:
        buffer_painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                                     transform_needs_smooth_sampling(mask_transform)
                                     and max_axis_scale(mask_transform) <= MAX_SMOOTH_ZOOM)
        buffer_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        buffer_painter.drawPixmap(self._mask_scene_pos, self._mask)
        buffer_painter.end()

        painter.save()
        painter.setWorldTransform(QTransform.fromScale(1.0 / pixel_ratio, 1.0 / pixel_ratio))
        painter.drawPixmap(area.topLeft(), buffer)
        painter.restore()
