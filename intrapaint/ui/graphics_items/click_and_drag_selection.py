"""An object that creates a temporary graphics item used to visualize clicking and dragging to select a region."""
from typing import Optional

from PySide6.QtCore import QRect, QPoint, QPointF, QLineF, QObject, QSizeF
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPen, QBrush, QColor, QTransform, QPolygonF, QPainterPath, QPainter
from PySide6.QtWidgets import QGraphicsScene, QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.util.math_utils import clamp
from intrapaint.util.visual.geometry_utils import closest_point_keeping_aspect_ratio
from intrapaint.util.visual.shape_mode import ShapeMode

DEFAULT_SELECTION_LINE_COLOR = Qt.GlobalColor.black
# In view pixels: the default pen is cosmetic, so the outline keeps its on-screen width at every zoom level.
DEFAULT_SELECTION_LINE_WIDTH = 1.0
DEFAULT_SELECTION_FILL_COLOR = QColor(100, 100, 100)


class _ShapeItem(QGraphicsItem):

    def __init__(self) -> None:
        super().__init__()
        self._mode = ShapeMode.RECTANGLE
        self._pen = QPen()
        self._brush = QBrush()
        self._vertex_count = 3
        self._inner_radius_fraction = 0.5
        self._start_point = QPointF()
        self._end_point = QPointF()
        self._opacity = 1.0

    @property
    def opacity(self) -> float:
        """Overrides brush opacity within the scene."""
        return self._opacity

    @opacity.setter
    def opacity(self, new_value: float) -> None:
        self._opacity = new_value

    def is_empty(self) -> bool:
        """Returns whether the shape currently has zero size and is not drawn in the scene."""
        return self._start_point == self._end_point

    def clear(self) -> None:
        """Resets the shape size to zero."""
        if not self.is_empty():
            self.prepareGeometryChange()
            self._start_point = QPointF()
            self._end_point = QPointF()
            self.update()

    def point_rect(self) -> QRectF:
        """Returns the rectangle defined by the start and end points."""
        return QRectF(self._start_point, self._end_point)

    def set_mode(self, mode: ShapeMode) -> None:
        """Update the type of shape being drawn."""
        if self._mode != mode:
            self._mode = mode
            if not self.is_empty():
                self.prepareGeometryChange()
                self.update()

    def set_start_point(self, start_point: QPointF) -> None:
        """Update the shape's start point."""
        if self._start_point != start_point:
            self._start_point = QPointF(start_point)
            self.prepareGeometryChange()
            self.update()

    def set_end_point(self, end_point: QPointF) -> None:
        """Update the shape's end point."""
        if self._end_point != end_point:
            self._end_point = QPointF(end_point)
            self.prepareGeometryChange()
            self.update()

    def set_pen(self, pen: QPen) -> None:
        """Update the pen used to draw the shape's outline."""
        if self._pen != pen:
            if self._pen.widthF() != pen.widthF() or self._pen.isCosmetic() != pen.isCosmetic():
                self.prepareGeometryChange()
            self._pen = QPen(pen)
            if not self.is_empty():
                self.update()

    def set_brush(self, brush: QBrush):
        """Update the brush used to fill the shape."""
        if self._brush != brush:
            self._brush = QBrush(brush)
            if not self.is_empty():
                self.update()

    def set_vertex_count(self, vertex_count: int):
        """Update the vertex count when drawing in polygon or star mode."""
        if self._vertex_count != vertex_count:
            self._vertex_count = vertex_count
            if self._mode in (ShapeMode.POLYGON, ShapeMode.STAR) and not self.is_empty():
                self.prepareGeometryChange()
                self.update()

    def set_inner_radius_fraction(self, inner_radius_fraction: float) -> None:
        """Update the inner radius fraction when drawing in star mode."""
        if self._inner_radius_fraction != inner_radius_fraction:
            self._inner_radius_fraction = inner_radius_fraction
            if self._mode == ShapeMode.STAR and not self.is_empty():
                self.update()

    def boundingRect(self) -> QRectF:
        """Returns the rectangle within the scene containing all pixels drawn by the outline."""
        if self.is_empty():
            return QRectF(self._start_point, QSizeF(0.0, 0.0))
        if self._pen.isCosmetic():
            # A cosmetic pen's width is in view pixels, plus a pixel of antialiasing:
            line_width = (self._pen.widthF() / 2 + 1) / self._min_view_scale()
        else:
            line_width = self._pen.widthF() / 2
        return self.painter_path().boundingRect().adjusted(-line_width, -line_width, line_width, line_width)

    def _min_view_scale(self) -> float:
        """Returns the smallest number of view pixels one item unit covers in any of the scene's views, or 1.0 when
        there are none.

        A cosmetic outline's bounds change with the view's zoom, but a zoom calls no `prepareGeometryChange`. The
        `ImageGraphicsView` repaints its whole viewport on every update, so stale bounds leave no trails there.
        """
        scene = self.scene()
        scales = []
        for view in [] if scene is None else scene.views():
            device_transform = self.deviceTransform(view.viewportTransform())
            for unit_line in (QLineF(0.0, 0.0, 1.0, 0.0), QLineF(0.0, 0.0, 0.0, 1.0)):
                scales.append(device_transform.map(unit_line).length())
        scales = [scale for scale in scales if scale > 0]
        return min(scales) if len(scales) > 0 else 1.0

    def painter_path(self) -> QPainterPath:
        """Returns the outline's bounds as a shape."""
        rect = QRectF(self._start_point, self._end_point)
        if self._mode == ShapeMode.ELLIPSE:
            path = QPainterPath()
            path.addEllipse(rect.center(), rect.width() / 2, rect.height() / 2)
        elif self._mode == ShapeMode.RECTANGLE:
            path = QPainterPath()
            path.addRect(rect)
        else:
            assert self._mode in (ShapeMode.POLYGON, ShapeMode.STAR), f'Invalid mode {self._mode}'
            line = QLineF(rect.center(), self._start_point)
            initial_angle = line.angle()
            radius = line.length()
            inner_radius = radius * self._inner_radius_fraction
            path = self._mode.painter_path(rect.toAlignedRect(), radius, self._vertex_count, inner_radius,
                                           initial_angle)
        return path

    def shape(self) -> QPainterPath:
        """Returns the outline's bounds as a shape."""
        return self.painter_path()

    def paint(self,
              painter: Optional[QPainter],
              unused_option: Optional[QStyleOptionGraphicsItem],
              unused_widget: Optional[QWidget] = None) -> None:
        """Draws the shape using the provided pen and brush."""
        if painter is None or self.is_empty():
            return
        painter.save()
        path = self.painter_path()
        painter.setOpacity(self._opacity)
        painter.fillPath(path, self._brush)
        painter.setPen(self._pen)
        painter.drawPath(path)
        painter.restore()


class ClickAndDragSelection(QObject):
    """An object that creates a temporary graphics item used to visualize clicking and dragging to select a region."""

    def __init__(self, scene: QGraphicsScene, key_config: KeyConfig) -> None:
        """Adds the selection shape to `scene`. `KeyConfig.FIXED_ASPECT_MODIFIER` in `key_config` keeps a square."""
        super().__init__()
        self._scene = scene
        # The tools that own this object connect to key_config, so a strong reference would form a cycle:
        self._key_config = ConfigRef(key_config)
        self._selection_shape = _ShapeItem()
        self._scene.addItem(self._selection_shape)
        self._mode = ShapeMode.RECTANGLE
        self._pen: QPen = QPen(DEFAULT_SELECTION_LINE_COLOR, DEFAULT_SELECTION_LINE_WIDTH)
        self._pen.setCosmetic(True)
        self._selection_shape.set_pen(self._pen)
        self._brush: QBrush = QBrush(DEFAULT_SELECTION_FILL_COLOR, Qt.BrushStyle.Dense5Pattern)
        self._last_bounds: Optional[QRect] = None
        self._transform = QTransform()
        self._aspect_ratio: Optional[float] = None
        self._inner_radius_fraction = 0.5
        self._vertex_count = 5
        self._selecting = False
        self._aspect_modifier_needs_fresh_press = False
        self._aspect_modifier_suppressed = False

    @property
    def opacity(self) -> float:
        """Overrides brush opacity within the scene."""
        return self._selection_shape.opacity

    @opacity.setter
    def opacity(self, new_value: float) -> None:
        self._selection_shape.opacity = new_value

    @property
    def mode(self) -> ShapeMode:
        """Return the active selection mode."""
        return self._mode

    @mode.setter
    def mode(self, new_mode: ShapeMode) -> None:
        if new_mode == self._mode:
            return
        self._mode = new_mode
        self._selection_shape.set_mode(new_mode)

    @property
    def vertex_count(self) -> int:
        """Accesses the vertex count used when the mode is POLYGON or STAR."""
        return self._vertex_count

    @vertex_count.setter
    def vertex_count(self, count: int) -> None:
        count = max(count, 3)
        if self._vertex_count == count:
            return
        self._vertex_count = count
        self._selection_shape.set_vertex_count(count)

    @property
    def inner_radius_fraction(self) -> float:
        """Accesses the inner point radius used when the mode is STAR."""
        return self._inner_radius_fraction

    @inner_radius_fraction.setter
    def inner_radius_fraction(self, radius: float) -> None:
        radius = float(clamp(radius, 0.01, 1.0))
        if self._inner_radius_fraction == radius:
            return
        self._inner_radius_fraction = radius
        self._selection_shape.set_inner_radius_fraction(radius)

    def set_aspect_ratio(self, aspect_ratio: Optional[float]) -> None:
        """Set or clear a fixed aspect ratio for selection."""
        self._aspect_ratio = aspect_ratio

    @property
    def aspect_modifier_needs_fresh_press(self) -> bool:
        """Whether a fixed aspect modifier held when a selection starts is ignored until it is released and pressed
           again. Tools that give the modifier another meaning at the press set this."""
        return self._aspect_modifier_needs_fresh_press

    @aspect_modifier_needs_fresh_press.setter
    def aspect_modifier_needs_fresh_press(self, needs_fresh_press: bool) -> None:
        self._aspect_modifier_needs_fresh_press = needs_fresh_press

    @property
    def selecting(self) -> bool:
        """Return whether a selection is currently in-progress."""
        return self._selecting

    @property
    def transform(self) -> QTransform:
        """Access the transformation applied to the selection graphics item."""
        return QTransform(self._transform)

    @transform.setter
    def transform(self, transform: QTransform) -> None:
        """Sets the transformation applied to the selection."""
        if transform == self._transform:
            return
        assert transform.isInvertible()
        self._transform = QTransform(transform)
        self._selection_shape.setTransform(self._transform)

    def start_selection(self, start_point: QPoint) -> None:
        """Start a new selection.

        Parameters:
        -----------
        start_point: QPoint
            The initial selection point, as an untransformed scene coordinate.
        """
        start_point = self._transform.inverted()[0].map(start_point)
        self._selection_shape.clear()
        self._selection_shape.set_start_point(QPointF(start_point))
        self._selection_shape.set_end_point(QPointF(start_point))
        self._aspect_modifier_suppressed = self._aspect_modifier_needs_fresh_press \
            and self._key_config().modifier_held(KeyConfig.FIXED_ASPECT_MODIFIER)
        self._selecting = True

    def drag_to(self, drag_point: QPoint) -> None:
        """Continue a selection.

        Parameters:
        -----------
        drag_point: QPoint
            The point where the mouse is currently placed, as an untransformed scene coordinate.
        """
        drag_point = self._transform.inverted()[0].map(drag_point)
        if not self.selecting:
            self.start_selection(drag_point)
            return
        assert self._selection_shape is not None
        rect = self._selection_shape.point_rect()
        aspect_modifier_held = self._key_config().modifier_held(KeyConfig.FIXED_ASPECT_MODIFIER)
        if not aspect_modifier_held:
            self._aspect_modifier_suppressed = False
        if self._aspect_ratio is not None:
            bottom_right = closest_point_keeping_aspect_ratio(QPointF(drag_point), rect.topLeft(),
                                                              self._aspect_ratio).toPoint()
        elif aspect_modifier_held and not self._aspect_modifier_suppressed:
            bottom_right = closest_point_keeping_aspect_ratio(QPointF(drag_point), rect.topLeft(),
                                                              1.0).toPoint()
        else:
            bottom_right = drag_point
        self._selection_shape.set_end_point(QPointF(bottom_right))

    def end_selection(self, end_point: QPoint) -> QPolygonF:
        """Finish a selection, and return the selected rectangle in the scene.
        Parameters:
        -----------
        end_point: QPoint
            The point where the selection finished, as an untransformed scene coordinate.
        Returns:
        -------
        QPolygonF
            The final selected rectangle or ellipse, transformed back into scene coordinates.
        """
        assert self._selection_shape is not None
        self.drag_to(end_point)
        shape = QPolygonF(self._selection_shape.painter_path().toFillPolygon(self._transform))
        self._last_bounds = shape.boundingRect().toAlignedRect()
        self._selection_shape.clear()
        self._selecting = False
        return shape

    def shape_bounds(self) -> QRectF:
        """Returns the bounds of the shape being dragged, without its outline, in the item's coordinates, which pens
        and brushes set with `set_pen` and `set_brush` paint in."""
        return self._selection_shape.painter_path().boundingRect()

    def set_pen(self, pen: QPen) -> None:
        """Set the selection item's line drawing pen."""
        self._pen = QPen(pen)
        self._selection_shape.set_pen(self._pen)

    def set_brush(self, brush: QBrush) -> None:
        """set the selection item's fill brush."""
        self._brush = QBrush(brush)
        self._selection_shape.set_brush(self._brush)
