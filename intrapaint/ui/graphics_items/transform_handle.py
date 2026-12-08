"""Draggable GraphicsItem used to reposition scene elements."""
import math
from typing import Optional

from PySide6.QtCore import QRectF, Qt, QPointF, QSize, QSizeF, QLineF, Signal
from PySide6.QtGui import QIcon, QPainterPath, QPainter
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget, QGraphicsSceneMouseEvent, \
    QGraphicsObject

from intrapaint.util.shared_constants import MIN_NONZERO, RESOURCES_DIR
from intrapaint.util.visual.geometry_utils import extract_transform_parameters
from intrapaint.util.visual.graphics_scene_utils import (map_scene_item_point_to_view_point,
                                                         get_scene_item_bounds_of_view_rect)

IMAGE_PATH_CORNER_SCALE_ARROW = f'{RESOURCES_DIR}/icons/transform/arrow_corner.svg'
IMAGE_PATH_CORNER_ROTATE_ARROW = f'{RESOURCES_DIR}/icons/transform/arrow_corner_rot.svg'
# Edge icons are drawn along the top-left to bottom-right diagonal, as the corner arrows point, so a handle's arrow
# angle turns them the same way:
IMAGE_PATH_EDGE_SCALE_ARROW = f'{RESOURCES_DIR}/icons/transform/arrow_edge.svg'
IMAGE_PATH_EDGE_SKEW_ARROW = f'{RESOURCES_DIR}/icons/transform/arrow_edge_skew.svg'

TRANSFORM_MODE_SCALE = 'scale'
TRANSFORM_MODE_ROTATE = 'rotate'
HANDLE_SIZE = 10
# The side of the square each arrow icon is drawn in, in view pixels. Its inner corner touches the handle's corner:
ARROW_SIZE = 18
MIN_SCENE_DIM = 5


class TransformHandle(QGraphicsObject):
    """Small square the user can drag to adjust the item properties."""

    clicked = Signal(str, QPointF)
    dragged = Signal(str, QPointF, QPointF)

    def __init__(self, parent: QGraphicsItem, handle_id: str, base_arrow_angle: int = 0,
                 draw_arrows: bool = True, scale_icon_path: str = IMAGE_PATH_CORNER_SCALE_ARROW,
                 rotate_icon_path: str = IMAGE_PATH_CORNER_ROTATE_ARROW) -> None:
        super().__init__(parent)
        self.setZValue(parent.zValue() + 2)
        self._draw_arrows = draw_arrows
        self._base_arrow_angle = base_arrow_angle
        self._drawn_angle = 0
        self._handle_id = handle_id
        self.setToolTip(handle_id)
        self._last_pos = None
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self._brush = Qt.GlobalColor.black
        self._pen = Qt.GlobalColor.white
        self._rect = QRectF()
        self._arrow_icon = QIcon(scale_icon_path)
        self._rot_arrow_icon = QIcon(rotate_icon_path)
        self._icon = self._arrow_icon

    @property
    def drawn_angle(self) -> int:
        """Accesses the angle used when drawing the handle square."""
        return self._drawn_angle

    @drawn_angle.setter
    def drawn_angle(self, angle: int) -> None:
        self._drawn_angle = angle
        self.update()

    @property
    def handle_id(self) -> str:
        """Returns the handle's id string."""
        return self._handle_id

    def rect(self) -> QRectF:
        """Gets the handle's rough placement in local coordinates"""
        return self._rect

    def setRect(self, rect: QRectF) -> None:
        """Sets the handle's rough placement in local coordinates"""
        self.prepareGeometryChange()
        if rect.width() < MIN_NONZERO:
            rect.setWidth(MIN_NONZERO)
        if rect.height() < MIN_NONZERO:
            rect.setHeight(MIN_NONZERO)
        self._rect = rect

    def scene_pos(self) -> QPointF:
        """Returns the handle's placement in the scene."""
        scene = self.scene()
        assert scene is not None
        scene_pos = self.mapToScene(self._rect.center())
        assert isinstance(scene_pos, QPointF)
        return scene_pos

    def move_rect_center(self, center: QPointF) -> None:
        """Moves the handle rectangle so that it is centered on a given point in local coordinates."""
        self.setRect(_get_handle_rect(center))

    def set_mode_icon(self, mode: str) -> None:
        """Sets the appropriate icon for the given mode."""
        if mode == TRANSFORM_MODE_ROTATE:
            self._icon = self._rot_arrow_icon
        elif mode == TRANSFORM_MODE_SCALE:
            self._icon = self._arrow_icon
        else:
            raise ValueError(f'Invalid mode {mode}')
        self.update()

    def boundingRect(self) -> QRectF:
        """Ensure handle bounds within the scene are large enough for the handle to remain clickable within extreme
           transforms."""
        if self.scene() is None:
            return self._rect
        bounds = self._adjusted_bounds()
        bounds = bounds.united(self._arrow_bounds(bounds))
        return bounds.united(self._arrow_paint_bounds()) if self._draw_arrows else bounds

    def shape(self) -> QPainterPath:
        """Returns the outline's bounds as a shape."""
        path = QPainterPath()
        bounds = self._adjusted_bounds()
        path.addRect(QRectF(bounds))
        path.addRect(QRectF(self._arrow_bounds(bounds)))
        return path

    def _get_parent_transform_params(self) -> tuple[float, float, float]:
        parent = self.parentItem()
        assert parent is not None
        params = extract_transform_parameters(parent.transform(), parent.boundingRect().center())
        return params.x_scale, params.y_scale, params.rotation

    def paint(self,
              painter: Optional[QPainter],
              unused_option: Optional[QStyleOptionGraphicsItem],
              unused_widget: Optional[QWidget] = None) -> None:
        """When painting, ignore all transformations besides center point translation."""
        assert painter is not None
        painter.save()
        try:
            transform = painter.transform()
            inverse = transform.inverted()[0]
            painter.setTransform(inverse, True)
            pos = transform.map(self.rect().center())
            painter.translate(pos)
            painter.rotate(self._drawn_angle)
            rect = _get_handle_rect(QPointF())
            painter.fillRect(rect, self._brush)
            painter.setPen(self._pen)
            painter.drawRect(rect)
            painter.rotate(-self.drawn_angle)

            if self._draw_arrows and self.parentItem() is not None and self.isEnabled():
                device = painter.device()
                pixel_ratio = device.devicePixelRatioF() if device is not None else 1.0
                arrow_pixmap = self._icon.pixmap(QSize(ARROW_SIZE, ARROW_SIZE), pixel_ratio)
                arrow_bounds = QRectF(rect.topLeft() - QPointF(ARROW_SIZE, ARROW_SIZE), QSizeF(ARROW_SIZE, ARROW_SIZE))
                # get base rotation:

                scale_x, scale_y, angle = self._get_parent_transform_params()
                if scale_x < 0 or scale_y < 0:
                    angle *= -1
                    angle += -(self._base_arrow_angle + 135) + (90 if scale_x < 0 else 270)
                else:
                    angle += 135 + self._base_arrow_angle
                painter.rotate(angle)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(arrow_bounds, arrow_pixmap, QRectF(arrow_pixmap.rect()))
        except AssertionError:
            pass  # Occasionally happens while the parent is being removed, just skip painting if this happens.
        painter.restore()

    def _adjusted_bounds(self) -> QRectF:
        """Ensure that bounds within the scene don't go beneath a given size, regardless of the transformation."""
        view_pos = map_scene_item_point_to_view_point(self._rect.center(), self)
        view_rect = _get_handle_rect(view_pos)
        if view_rect.width() < MIN_SCENE_DIM:
            view_rect.adjust(-(MIN_SCENE_DIM - view_rect.width()) / 2, 0.0, (MIN_SCENE_DIM - view_rect.width()) / 2,
                             0.0)
        if view_rect.height() < MIN_SCENE_DIM:
            view_rect.adjust(0.0, -(MIN_SCENE_DIM - view_rect.height()) / 2, 0.0,
                             (MIN_SCENE_DIM - view_rect.height()) / 2)
        adjusted_rect = get_scene_item_bounds_of_view_rect(view_rect, self)
        return adjusted_rect

    def _arrow_paint_bounds(self) -> QRectF:
        """Returns scene bounds covering the arrow at any angle: a view square around the circle it can rotate in."""
        view_pos = map_scene_item_point_to_view_point(self._rect.center(), self)
        radius = math.sqrt(2) * (HANDLE_SIZE / 2 + ARROW_SIZE) + 1
        view_rect = QRectF(view_pos - QPointF(radius, radius), QSizeF(radius * 2, radius * 2))
        return get_scene_item_bounds_of_view_rect(view_rect, self)

    def _arrow_bounds(self, adjusted_bounds: Optional[QRectF] = None) -> QRectF:
        if adjusted_bounds is None:
            adjusted_bounds = self._adjusted_bounds()
        radius = math.sqrt(adjusted_bounds.width()**2 + adjusted_bounds.height()**2)
        offset_vector = QLineF(0, 0, radius, 0)
        offset_vector.setAngle(-self._base_arrow_angle)
        return adjusted_bounds.translated(offset_vector.p2().x(), offset_vector.p2().y())

    def mousePressEvent(self, event: Optional[QGraphicsSceneMouseEvent]) -> None:
        """Select the clicked handle, start sending handle position changes."""
        assert event is not None
        super().mousePressEvent(event)
        self.setSelected(True)
        self.clicked.emit(self._handle_id, event.scenePos())

    def mouseMoveEvent(self, event: Optional[QGraphicsSceneMouseEvent]) -> None:
        """Continue sending handle position changes."""
        assert event is not None
        if not self.isSelected():
            self.parentItem().mouseMoveEvent(event)
            return
        self.dragged.emit(self._handle_id, event.scenePos(), event.lastScenePos())

    def mouseReleaseEvent(self, event: Optional[QGraphicsSceneMouseEvent]) -> None:
        """Send the final handle position change to the transformation outline, and deselect the handle."""
        assert event is not None
        if not self.isSelected():
            self.parentItem().mouseMoveEvent(event)
            return
        self.dragged.emit(self._handle_id, event.scenePos(), event.lastScenePos())
        self.setSelected(False)


def _get_handle_rect(pos: QPointF) -> QRectF:
    return QRectF(pos - QPointF(HANDLE_SIZE / 2, HANDLE_SIZE / 2), QSizeF(HANDLE_SIZE, HANDLE_SIZE))
