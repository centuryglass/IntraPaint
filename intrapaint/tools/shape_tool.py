"""Draws various geometric shapes, with solid, patterned or gradient fills and solid or gradient outlines.

A gradient fill or outline is fitted to the shape's bounds (`Gradient.brush`), so the drag preview's brush and pen are
rebuilt as the drag changes the shape. The drag preview shows a patterned gradient fill as the plain gradient. The drawn
shape goes through `paint_shape`, which applies the pattern.
"""
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QBrush, QPainterPath, QPen, QPainterPathStroker, QPolygonF
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.tools.base_tool import BaseTool, ToolGroup
from intrapaint.tools.shape_drag_tool import ShapeDragTool
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.input_fields.fill_style_combo_box import FillStyleComboBox
from intrapaint.ui.input_fields.pen_join_style_combo_box import PenJoinStyleComboBox
from intrapaint.ui.input_fields.pen_style_combo_box import PenStyleComboBox
from intrapaint.ui.panel.tool_control_panels.shape_preview import (fitted_shape_brush, fitted_shape_pen,
                                                                   paint_shape, parse_dash_pattern)
from intrapaint.ui.panel.tool_control_panels.shape_tool_panel import ShapeToolPanel
from intrapaint.undo_actions import UndoAction
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.shape_mode import ShapeMode
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text, right_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.shape_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_SHAPE_TOOL = f'{RESOURCES_DIR}/icons/tools/shape_icon.svg'

SHAPE_TOOL_LABEL = _tr('Draw shapes')
SHAPE_TOOL_TOOLTIP = _tr('Create rectangles, ellipses, and other polygons')
SHAPE_TOOL_CONTROL_HINT = _tr('{left_mouse_icon}, drag: draw shape')
PREVIEW_OPACITY = 0.7


class ShapeTool(ShapeDragTool):
    """Draws various geometric shapes."""

    TOOL_GROUP = ToolGroup.EDIT
    HELP_ID = HelpIds.TOOL_SHAPE

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.SHAPE_TOOL_KEY, SHAPE_TOOL_LABEL, SHAPE_TOOL_TOOLTIP, QIcon(ICON_PATH_SHAPE_TOOL),
                         image_viewer, cache, key_config)
        self._image_stack = image_stack
        self._app_config = ConfigRef(app_config)
        self._control_panel: Optional[ShapeToolPanel] = None
        self._selection_handler.opacity = PREVIEW_OPACITY
        self._layer: Optional[ImageLayer] = None
        image_stack.active_layer_changed.connect(self._active_layer_change_slot)
        self._active_layer_change_slot(image_stack.active_layer)

        # load mode:
        try:
            self._selection_handler.mode = ShapeMode.from_text(cache.get(Cache.SHAPE_TOOL_MODE))
        except ValueError:
            self._selection_handler.mode = ShapeMode.ELLIPSE
        self._selection_handler.inner_radius_fraction = cache.get(Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION)
        self._selection_handler.vertex_count = cache.get(Cache.SHAPE_TOOL_VERTEX_COUNT)

        # load brush:
        self._brush = QBrush()
        try:
            self._brush.setStyle(FillStyleComboBox.get_style(cache.get(Cache.SHAPE_TOOL_FILL_PATTERN)))
        except KeyError:
            self._brush.setStyle(Qt.BrushStyle.SolidPattern)
        self._brush.setColor(color_controller.shape_fill_color(self.cache))

        # load pen:
        self._pen = QPen()
        try:
            self._pen.setStyle(PenStyleComboBox.get_pen_style(cache.get(Cache.SHAPE_TOOL_LINE_STYLE)))
        except KeyError:
            self._pen.setStyle(Qt.PenStyle.SolidLine)
        self._pen.setColor(color_controller.shape_line_color(self.cache))
        self._pen.setWidth(cache.get(Cache.SHAPE_TOOL_LINE_WIDTH))
        if self._pen.style() == Qt.PenStyle.CustomDashLine:
            dash_pattern = parse_dash_pattern(cache.get(Cache.SHAPE_TOOL_DASH_PATTERN))
            if len(dash_pattern) > 0 and (len(dash_pattern) % 2) == 0:
                self._pen.setDashPattern(dash_pattern)
        try:
            self._pen.setJoinStyle(PenJoinStyleComboBox.get_join_style(cache.get(Cache.SHAPE_TOOL_LINE_JOIN_STYLE)))
        except KeyError:
            self._pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._update_preview()

        for key, handler in ((Cache.SHAPE_TOOL_MODE, self._shape_mode_update_slot),
                             (Cache.SHAPE_TOOL_VERTEX_COUNT, self._shape_mode_vertex_count_update_slot),
                             (Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION,
                              self._shape_mode_inner_radius_fraction_update_slot),
                             (Cache.SHAPE_TOOL_LINE_COLOR, self._line_color_update_slot),
                             (Cache.SHAPE_TOOL_LINE_SOURCE, self._line_color_update_slot),
                             (Cache.LAST_BRUSH_COLOR, self._foreground_update_slot),
                             (Cache.BACKGROUND_COLOR, self._background_update_slot),
                             (Cache.SHAPE_TOOL_LINE_STYLE, self._line_style_update_slot),
                             (Cache.SHAPE_TOOL_LINE_JOIN_STYLE, self._line_join_style_update_slot),
                             (Cache.SHAPE_TOOL_DASH_PATTERN, self._dash_pattern_update_slot),
                             (Cache.SHAPE_TOOL_LINE_WIDTH, self._line_width_update_slot),
                             (Cache.SHAPE_TOOL_FILL_PATTERN, self._fill_pattern_update_slot),
                             (Cache.SHAPE_TOOL_FILL_COLOR, self._fill_color_update_slot),
                             (Cache.SHAPE_TOOL_FILL_SOURCE, self._fill_color_update_slot),
                             (Cache.GRADIENT, self._gradient_update_slot),
                             (Cache.GRADIENT_SECONDARY, self._gradient_update_slot)):
            cache.connect(self, key, handler)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        shape_selection_hint = SHAPE_TOOL_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text(),
                                                              right_mouse_icon=right_button_hint_text())
        fixed_aspect_hint = BaseTool.fixed_aspect_hint(self.key_config)
        return f'{shape_selection_hint}<br/>{fixed_aspect_hint}<br/>{super().get_input_hint()}'

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        if self._control_panel is None:
            self._control_panel = ShapeToolPanel(self._app_config(), self.cache)
            self._control_panel.setEnabled(self._layer is not None and not self._layer.locked
                                           and not self._layer.parent_locked)
        return self._control_panel

    def _can_start_drag(self) -> bool:
        """Returns whether the active layer can be drawn on."""
        return self.validate_layer(self._layer)

    def _prepare_drag(self) -> None:
        """Previews the drag with the fill brush."""
        self._update_preview()

    def _drag_moved(self) -> None:
        """Refits preview gradients to the changed shape."""
        if color_controller.shape_fill_gradient(self.cache) is not None \
                or color_controller.shape_line_gradient(self.cache) is not None:
            self._update_preview()

    def _update_preview(self) -> None:
        """Gives the preview the current brush and pen, fitted to the dragged shape's bounds."""
        bounds = self._selection_handler.shape_bounds()
        self._selection_handler.set_brush(fitted_shape_brush(self.cache, self._brush, bounds))
        self._selection_handler.set_pen(fitted_shape_pen(self.cache, self._pen, bounds))

    def _finish_drag(self, shape: QPolygonF) -> None:
        """Draws the finished shape onto the active layer."""
        path = QPainterPath()
        path.addPolygon(shape)
        if not isinstance(self._layer, ImageLayer):
            return
        line_width = self._pen.width()
        if line_width > 0:
            stroke_creator = QPainterPathStroker(self._pen)
            stroked_path = stroke_creator.createStroke(path)
            bounds = stroked_path.boundingRect().toAlignedRect()
        else:
            bounds = path.boundingRect().toAlignedRect()
        intersect_bounds = bounds.intersected(self._layer.bounds)
        if not intersect_bounds.isEmpty():
            with self._image_stack.undo_stack.combining_actions(UndoAction.DRAW_SHAPE), \
                    self._layer.borrow_image(intersect_bounds) as layer_image:
                painter = QPainter(layer_image)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, self.cache.get(Cache.SHAPE_TOOL_ANTIALIAS))
                painter.setTransform(self._layer.transform.inverted()[0])
                paint_shape(painter, path, self.cache, self._pen, self._brush)
                painter.end()

    def _on_activate(self, restoring_after_delegation=False) -> None:
        if self._control_panel is not None:
            self._control_panel.setEnabled(self._layer is not None and not self._layer.locked
                                           and not self._layer.parent_locked)

    def _shape_mode_update_slot(self, shape_str: str) -> None:
        try:
            mode = ShapeMode.from_text(shape_str)
        except KeyError:
            return
        self._selection_handler.mode = mode

    def _shape_mode_vertex_count_update_slot(self, count: int) -> None:
        self._selection_handler.vertex_count = count

    def _shape_mode_inner_radius_fraction_update_slot(self, radius_fraction: float) -> None:
        self._selection_handler.inner_radius_fraction = radius_fraction

    def _line_color_update_slot(self, _=None) -> None:
        self._pen.setColor(color_controller.shape_line_color(self.cache))
        self._update_preview()

    def _foreground_update_slot(self, _=None) -> None:
        self._line_color_update_slot()
        self._fill_color_update_slot()

    def _background_update_slot(self, _=None) -> None:
        self._line_color_update_slot()
        self._fill_color_update_slot()

    def _gradient_update_slot(self, _=None) -> None:
        self._line_color_update_slot()
        self._fill_color_update_slot()

    def _line_style_update_slot(self, style_str: str) -> None:
        try:
            pen_style = PenStyleComboBox.get_pen_style(style_str)
        except KeyError:
            return
        if pen_style == self._pen.style():
            return
        self._pen.setStyle(pen_style)
        if self._pen.style() == Qt.PenStyle.CustomDashLine:
            dash_pattern = parse_dash_pattern(self.cache.get(Cache.SHAPE_TOOL_DASH_PATTERN))
            if len(dash_pattern) > 0 and (len(dash_pattern) % 2) == 0:
                self._pen.setDashPattern(dash_pattern)
        self._update_preview()

    def _line_join_style_update_slot(self, style_str: str) -> None:
        try:
            join_style = PenJoinStyleComboBox.get_join_style(style_str)
        except KeyError:
            return
        if join_style == self._pen.joinStyle():
            return
        self._pen.setJoinStyle(join_style)
        self._update_preview()

    def _dash_pattern_update_slot(self, pattern_str: str) -> None:
        if self._pen.style() != Qt.PenStyle.CustomDashLine:
            return
        dash_pattern = parse_dash_pattern(pattern_str)
        if len(dash_pattern) > 0 and (len(dash_pattern) % 2) == 0 and dash_pattern != self._pen.dashPattern():
            self._pen.setDashPattern(dash_pattern)
            self._update_preview()

    def _line_width_update_slot(self, width: int) -> None:
        if width == self._pen.width():
            return
        self._pen.setWidth(width)
        self._update_preview()

    def _fill_pattern_update_slot(self, pattern_str: str) -> None:
        try:
            fill_pattern = FillStyleComboBox.get_style(pattern_str)
        except KeyError:
            return
        if fill_pattern == self._brush.style():
            return
        self._brush.setStyle(fill_pattern)
        self._update_preview()

    def _fill_color_update_slot(self, _=None) -> None:
        self._brush.setColor(color_controller.shape_fill_color(self.cache))
        self._update_preview()

    def _active_layer_change_slot(self, active_layer: Optional[Layer]) -> None:
        if not isinstance(active_layer, ImageLayer):
            active_layer = None
        if self._layer == active_layer:
            return
        if self._layer != active_layer and self._layer is not None:
            self._layer.lock_changed.disconnect(self._layer_lock_slot)
        self._layer = active_layer
        if self.is_active and self._control_panel is not None:
            self._control_panel.setEnabled(active_layer is not None)
            self.set_disabled_cursor(active_layer is None)
        if active_layer is not None:
            active_layer.lock_changed.connect(self._layer_lock_slot)

    def _layer_lock_slot(self, layer: Layer, locked: bool) -> None:
        assert self._layer is not None
        assert layer == self._layer or (isinstance(layer, LayerGroup) and layer.contains_recursive(self._layer))
        self.set_disabled_cursor(locked or not isinstance(self._layer, ImageLayer))
        if self.is_active and self._control_panel is not None:
            self._control_panel.setEnabled(not locked and isinstance(self._layer, ImageLayer))
        if locked:
            self._cancel_drag()
