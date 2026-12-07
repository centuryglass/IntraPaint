"""Shape preview for the shape tool panel: one sample shape drawn with the tool's current settings.

The shape is drawn over a transparency tile background.

`ShapePreview` is a `BrushPreview` over the shape tool's `Cache` values. It draws with `QPainter` and the same pen and
brush settings the shape tool reads, and paints through `paint_shape` as the tool does, so it shows what a drag would
paint. The shape tool's `Cache` color sources are resolved by `intrapaint.controller.color_controller`.
"""
from collections.abc import Hashable
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller
from intrapaint.ui.input_fields.fill_style_combo_box import FillStyleComboBox
from intrapaint.ui.input_fields.pen_join_style_combo_box import PenJoinStyleComboBox
from intrapaint.ui.input_fields.pen_style_combo_box import PenStyleComboBox
from intrapaint.ui.panel.tool_control_panels.brush_preview import BrushPreview
from intrapaint.util.visual.image_utils import tile_pattern_fill
from intrapaint.util.visual.shape_mode import ShapeMode

PREVIEW_MIN_SIZE = QSize(120, 90)
PREVIEW_MAX_SIZE = QSize(300, 200)
PREVIEW_MARGIN = 6
PREVIEW_CHECKER_TILE_SIZE = 6
# The shape never takes more than this share of the preview's shorter side beyond the margin, so a wide outline leaves
# room for the shape's interior:
MAX_OUTLINE_INSET_FRACTION = 0.35
# A vertex at the top reads as an upright polygon or star:
UPRIGHT_ANGLE = 90.0


def _cache_keys() -> tuple[str, ...]:
    """Returns the `Cache` keys the preview depends on. The key constants exist only once `Cache` has been
    constructed, so they can't be module constants."""
    return (Cache.SHAPE_TOOL_MODE, Cache.SHAPE_TOOL_VERTEX_COUNT, Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION,
            Cache.SHAPE_TOOL_LINE_WIDTH, Cache.SHAPE_TOOL_LINE_STYLE, Cache.SHAPE_TOOL_DASH_PATTERN,
            Cache.SHAPE_TOOL_LINE_JOIN_STYLE, Cache.SHAPE_TOOL_LINE_COLOR, Cache.SHAPE_TOOL_LINE_SOURCE,
            Cache.SHAPE_TOOL_FILL_COLOR, Cache.SHAPE_TOOL_FILL_SOURCE, Cache.SHAPE_TOOL_FILL_PATTERN,
            Cache.SHAPE_TOOL_ANTIALIAS, Cache.LAST_BRUSH_COLOR, Cache.BACKGROUND_COLOR, Cache.GRADIENT,
            Cache.GRADIENT_SECONDARY)


def parse_dash_pattern(pattern_str: str) -> list[float]:
    """Returns the whole numbers in a space-separated dash pattern, ignoring anything else."""
    return [float(num) for num in pattern_str.split(' ') if num.isnumeric()]


def shape_pen(cache: Cache) -> QPen:
    """Returns the pen the shape tool draws outlines with, from the shape tool's `Cache` values."""
    pen = QPen()
    try:
        pen.setStyle(PenStyleComboBox.get_pen_style(cache.get(Cache.SHAPE_TOOL_LINE_STYLE)))
    except KeyError:
        pen.setStyle(Qt.PenStyle.SolidLine)
    pen.setColor(color_controller.shape_line_color(cache))
    pen.setWidth(cache.get(Cache.SHAPE_TOOL_LINE_WIDTH))
    if pen.style() == Qt.PenStyle.CustomDashLine:
        dash_pattern = parse_dash_pattern(cache.get(Cache.SHAPE_TOOL_DASH_PATTERN))
        if len(dash_pattern) > 0 and len(dash_pattern) % 2 == 0:
            pen.setDashPattern(dash_pattern)
    try:
        pen.setJoinStyle(PenJoinStyleComboBox.get_join_style(cache.get(Cache.SHAPE_TOOL_LINE_JOIN_STYLE)))
    except KeyError:
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def shape_brush(cache: Cache) -> QBrush:
    """Returns the brush the shape tool fills with, from the shape tool's `Cache` values."""
    brush = QBrush()
    try:
        brush.setStyle(FillStyleComboBox.get_style(cache.get(Cache.SHAPE_TOOL_FILL_PATTERN)))
    except KeyError:
        brush.setStyle(Qt.BrushStyle.SolidPattern)
    brush.setColor(color_controller.shape_fill_color(cache))
    return brush


def fitted_shape_brush(cache: Cache, brush: QBrush, bounds: QRectF) -> QBrush:
    """Returns the brush that fills a shape with these bounds: the main gradient fitted to them while the fill source is
    Gradient, or else `brush`. A gradient brush has no pattern, so `paint_shape` applies the pattern separately."""
    gradient = color_controller.shape_fill_gradient(cache)
    if gradient is None:
        return brush
    return gradient.brush(bounds, color_controller.foreground(cache), color_controller.background(cache))


def fitted_shape_pen(cache: Cache, pen: QPen, bounds: QRectF) -> QPen:
    """Returns the pen that outlines a shape with these bounds: `pen` with the secondary gradient as its brush, fitted
    to the bounds grown by half the line width, while the line source is Gradient, or else `pen`."""
    gradient = color_controller.shape_line_gradient(cache)
    if gradient is None:
        return pen
    fitted = QPen(pen)
    margin = pen.width() / 2
    fitted.setBrush(gradient.brush(bounds.adjusted(-margin, -margin, margin, margin),
                                   color_controller.foreground(cache), color_controller.background(cache)))
    return fitted


def paint_shape(painter: QPainter, path: QPainterPath, cache: Cache, pen: QPen, brush: QBrush) -> None:
    """Fills and outlines a path as the shape tool does, with `pen` and `brush` from `shape_pen` and `shape_brush` and
    gradients fitted to the path's bounds. The painter's antialiasing hint applies.

    A patterned gradient fill is painted into a temporary image covering the path's bounds and masked with the pattern.
    The pattern is aligned to the painter's logical origin.
    """
    bounds = path.boundingRect()
    fill_brush = fitted_shape_brush(cache, brush, bounds)
    if fill_brush.gradient() is not None and brush.style() != Qt.BrushStyle.SolidPattern:
        image_bounds = bounds.toAlignedRect()
        if not image_bounds.isEmpty():
            image = QImage(image_bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            image_painter = QPainter(image)
            image_painter.setRenderHints(painter.renderHints())
            image_painter.translate(-image_bounds.x(), -image_bounds.y())
            image_painter.fillPath(path, fill_brush)
            image_painter.resetTransform()
            image_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            image_painter.setBrushOrigin(-image_bounds.x(), -image_bounds.y())
            image_painter.fillRect(QRect(QPoint(), image_bounds.size()), QBrush(Qt.GlobalColor.black, brush.style()))
            image_painter.end()
            painter.drawImage(image_bounds.topLeft(), image)
    else:
        painter.fillPath(path, fill_brush)
    if pen.width() > 0:
        painter.setPen(fitted_shape_pen(cache, pen, bounds))
        painter.drawPath(path)


class ShapePreview(BrushPreview):
    """Previews the shape the tool would draw: its type, outline and fill, over a transparency tile background.

    Where the shape has no fixed proportions, the ellipse and rectangle fill the preview and the polygon and star fit
    a circle inside it, as a drag would size them.
    """

    def __init__(self, cache: Cache, parent: Optional[QWidget] = None, render_timer: Optional[QTimer] = None) -> None:
        super().__init__(cache, _cache_keys(), parent, render_timer)
        self.setMinimumSize(PREVIEW_MIN_SIZE)
        self.setMaximumSize(PREVIEW_MAX_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest size the preview is drawn at."""
        return PREVIEW_MIN_SIZE

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest size the preview is drawn at."""
        return PREVIEW_MIN_SIZE

    def _inputs(self) -> Hashable:
        cache = self.cache
        pen = shape_pen(cache)
        brush = shape_brush(cache)
        return (cache.get(Cache.SHAPE_TOOL_MODE), cache.get(Cache.SHAPE_TOOL_VERTEX_COUNT),
                cache.get(Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION), pen.width(), int(pen.style().value),
                tuple(pen.dashPattern()), int(pen.joinStyle().value), pen.color().name(pen.color().NameFormat.HexArgb),
                int(brush.style().value), brush.color().name(brush.color().NameFormat.HexArgb),
                bool(cache.get(Cache.SHAPE_TOOL_ANTIALIAS)), cache.get(Cache.SHAPE_TOOL_LINE_SOURCE),
                cache.get(Cache.SHAPE_TOOL_FILL_SOURCE), cache.get(Cache.GRADIENT), cache.get(Cache.GRADIENT_SECONDARY))

    def _render(self, size: QSize) -> QImage:
        """Draws the sample shape with the shape tool's pen and brush over the transparency tiles."""
        cache = self.cache
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(image)
        tile_pattern_fill(painter, image.rect(), PREVIEW_CHECKER_TILE_SIZE, Qt.GlobalColor.lightGray,
                          Qt.GlobalColor.darkGray)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, bool(cache.get(Cache.SHAPE_TOOL_ANTIALIAS)))
        try:
            mode = ShapeMode.from_text(cache.get(Cache.SHAPE_TOOL_MODE))
        except ValueError:
            mode = ShapeMode.ELLIPSE
        pen = shape_pen(cache)
        brush = shape_brush(cache)
        bounds = self._shape_bounds(size, pen.width())
        if bounds.width() > 0 and bounds.height() > 0:
            paint_shape(painter, self._shape_path(mode, bounds), cache, pen, brush)
        painter.end()
        return image

    @staticmethod
    def _shape_bounds(size: QSize, line_width: int) -> QRect:
        """Returns the rectangle the shape is drawn in: the preview less its margin and half the outline's width."""
        shorter = min(size.width(), size.height())
        inset = min(PREVIEW_MARGIN + line_width / 2, shorter * MAX_OUTLINE_INSET_FRACTION)
        return QRectF(0, 0, size.width(), size.height()).adjusted(inset, inset, -inset, -inset).toAlignedRect()

    def _shape_path(self, mode: ShapeMode, bounds: QRect) -> QPainterPath:
        cache = self.cache
        if mode == ShapeMode.ELLIPSE:
            # A drag draws an ellipse over the whole rectangle, where `ShapeMode.painter_path` draws a circle:
            path = QPainterPath()
            path.addEllipse(QRectF(bounds))
            return path
        radius = min(bounds.width(), bounds.height()) / 2
        inner_radius = radius * cache.get(Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION)
        return mode.painter_path(bounds, radius, cache.get(Cache.SHAPE_TOOL_VERTEX_COUNT), inner_radius,
                                 UPRIGHT_ANGLE)
