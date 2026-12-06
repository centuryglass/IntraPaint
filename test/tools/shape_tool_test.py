"""ShapeTool testing."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor

from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller
from intrapaint.tools.shape_tool import ShapeTool
from intrapaint.util.visual.shape_mode import ShapeMode
from test.tools.tool_test_case import ToolTestCase

FOREGROUND = '#ff112233'
BACKGROUND = '#ff445566'
CUSTOM_LINE = '#ff778899'
CUSTOM_FILL = '#ffaabbcc'


class ShapeToolTest(ToolTestCase):
    """ShapeTool testing."""

    def setUp(self) -> None:
        super().setUp()
        self.shape_tool = ShapeTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        self.tool_controller.add_tool(self.shape_tool)
        self.cache.set(Cache.SHAPE_TOOL_MODE, ShapeMode.RECTANGLE.name)
        self.cache.set(Cache.SHAPE_TOOL_LINE_WIDTH, 4)
        self.cache.set(Cache.SHAPE_TOOL_ANTIALIAS, False)
        self.cache.set(Cache.LAST_BRUSH_COLOR, FOREGROUND)
        self.cache.set(Cache.BACKGROUND_COLOR, BACKGROUND)
        self.cache.set(Cache.SHAPE_TOOL_LINE_COLOR, CUSTOM_LINE)
        self.cache.set(Cache.SHAPE_TOOL_FILL_COLOR, CUSTOM_FILL)

    def _draw_shape(self) -> tuple[QColor, QColor]:
        """Draws a rectangle on a new layer, then returns the colors of an outline pixel and an interior pixel."""
        layer = self.image_stack.create_layer()
        self.image_stack.active_layer = layer
        self.activate_tool(self.shape_tool)
        self.mouse_drag([QPoint(100, 100), QPoint(300, 300)])
        image = layer.image
        return QColor(image.pixel(200, 100)), QColor(image.pixel(200, 200))

    def test_default_sources(self) -> None:
        """A fresh configuration outlines with the foreground color and fills with the background color."""
        self.assertEqual(self.cache.get(Cache.SHAPE_TOOL_LINE_SOURCE), color_controller.SOURCE_FOREGROUND)
        self.assertEqual(self.cache.get(Cache.SHAPE_TOOL_FILL_SOURCE), color_controller.SOURCE_BACKGROUND)
        line, fill = self._draw_shape()
        self.assertEqual(line, QColor(FOREGROUND))
        self.assertEqual(fill, QColor(BACKGROUND))

    def test_custom_sources(self) -> None:
        """The custom line and fill colors are used when their sources are custom."""
        self.cache.set(Cache.SHAPE_TOOL_LINE_SOURCE, color_controller.SOURCE_CUSTOM)
        self.cache.set(Cache.SHAPE_TOOL_FILL_SOURCE, color_controller.SOURCE_CUSTOM)
        line, fill = self._draw_shape()
        self.assertEqual(line, QColor(CUSTOM_LINE))
        self.assertEqual(fill, QColor(CUSTOM_FILL))

    def test_foreground_fill_source(self) -> None:
        """The fill follows the foreground color when its source is the foreground color."""
        self.cache.set(Cache.SHAPE_TOOL_FILL_SOURCE, color_controller.SOURCE_FOREGROUND)
        _, fill = self._draw_shape()
        self.assertEqual(fill, QColor(FOREGROUND))

    def test_color_changes_follow_sources(self) -> None:
        """Changing the foreground or background color updates the shape colors that use them."""
        self.activate_tool(self.shape_tool)
        color_controller.set_foreground(self.cache, QColor('#ff010203'), commit=False)
        color_controller.set_background(self.cache, QColor('#ff040506'), commit=False)
        line, fill = self._draw_shape()
        self.assertEqual(line, QColor('#ff010203'))
        self.assertEqual(fill, QColor('#ff040506'))

    def test_brush_color_leaves_shape_colors_alone(self) -> None:
        """Brush color changes never write the shape tool's custom colors, active or not."""
        for active in (False, True):
            if active:
                self.activate_tool(self.shape_tool)
            self.assertEqual(self.shape_tool.is_active, active)
            self.cache.set(Cache.LAST_BRUSH_COLOR, '#ff123456')
            self.assertEqual(self.cache.get(Cache.SHAPE_TOOL_FILL_COLOR), CUSTOM_FILL)
            self.assertEqual(self.cache.get(Cache.SHAPE_TOOL_LINE_COLOR), CUSTOM_LINE)
