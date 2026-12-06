"""ShapeTool testing."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QLinearGradient

from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller
from intrapaint.tools.shape_tool import ShapeTool
from intrapaint.ui.input_fields.fill_style_combo_box import BRUSH_PATTERN_HORIZONTAL
from intrapaint.util.visual.gradient import Gradient, GradientKind
from intrapaint.util.visual.shape_mode import ShapeMode
from test.tools.tool_test_case import ToolTestCase

FOREGROUND = '#ff112233'
BACKGROUND = '#ff445566'
CUSTOM_LINE = '#ff778899'
CUSTOM_FILL = '#ffaabbcc'
LINE_GRADIENT = Gradient(GradientKind.LINEAR, ((0.0, QColor('#ffff0000')), (1.0, QColor('#ff0000ff'))), False)
FILL_GRADIENT = Gradient(GradientKind.LINEAR, ((0.0, QColor('#ff00ff00')), (1.0, QColor('#ffffff00'))), False)
GOLDEN_DIR = 'test/resources/test_images/shape_tool'
GRADIENT_ELLIPSE_IMAGE_PATH = f'{GOLDEN_DIR}/gradient_fill_ellipse.png'
PATTERNED_GRADIENT_RECTANGLE_IMAGE_PATH = f'{GOLDEN_DIR}/patterned_gradient_fill_rectangle.png'
GRADIENT_OUTLINE_IMAGE_PATH = f'{GOLDEN_DIR}/gradient_outline_solid_fill.png'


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

    def _use_gradients(self, line: bool, fill: bool) -> None:
        """Gives the outline a red-to-blue secondary gradient and the fill a green-to-yellow main gradient, and sets
        the sources that are named to Gradient."""
        self.cache.set(Cache.GRADIENT_SECONDARY, LINE_GRADIENT.serialize())
        self.cache.set(Cache.GRADIENT, FILL_GRADIENT.serialize())
        if line:
            self.cache.set(Cache.SHAPE_TOOL_LINE_SOURCE, color_controller.SOURCE_GRADIENT)
        if fill:
            self.cache.set(Cache.SHAPE_TOOL_FILL_SOURCE, color_controller.SOURCE_GRADIENT)

    def _draw_on_new_layer(self, points: list[QPoint]) -> QImage:
        layer = self.image_stack.create_layer()
        self.image_stack.active_layer = layer
        self.activate_tool(self.shape_tool)
        self.mouse_drag(points)
        return layer.image

    def test_gradient_fill_ellipse(self) -> None:
        """A gradient fill runs across the ellipse's bounds, under a solid outline."""
        self.cache.set(Cache.SHAPE_TOOL_MODE, ShapeMode.ELLIPSE.name)
        self._use_gradients(line=False, fill=True)
        image = self._draw_on_new_layer([QPoint(100, 100), QPoint(300, 260)])
        left = image.pixelColor(110, 180)
        right = image.pixelColor(290, 180)
        self.assertGreater(left.green(), 200)
        self.assertLess(left.red(), 60)
        self.assertGreater(right.red(), 200)
        self.assertEqual(image.pixelColor(200, 100), QColor(FOREGROUND))
        self.assert_image_matches_golden(image, GRADIENT_ELLIPSE_IMAGE_PATH)

    def test_patterned_gradient_fill_rectangle(self) -> None:
        """A non-solid pattern masks a gradient fill: the pattern's gaps stay transparent."""
        self.cache.set(Cache.SHAPE_TOOL_FILL_PATTERN, BRUSH_PATTERN_HORIZONTAL)
        self._use_gradients(line=False, fill=True)
        image = self._draw_on_new_layer([QPoint(100, 100), QPoint(300, 300)])
        column = [image.pixelColor(200, y) for y in range(120, 140)]
        self.assertTrue(any(color.alpha() == 0 for color in column))
        self.assertTrue(any(color.alpha() == 255 and color.green() > 100 for color in column))
        self.assert_image_matches_golden(image, PATTERNED_GRADIENT_RECTANGLE_IMAGE_PATH)

    def test_gradient_outline_over_solid_fill(self) -> None:
        """A gradient outline runs across the shape's bounds over a solid fill, and the fill gradient is unused."""
        self._use_gradients(line=True, fill=False)
        image = self._draw_on_new_layer([QPoint(100, 100), QPoint(300, 300)])
        left = image.pixelColor(100, 200)
        right = image.pixelColor(300, 200)
        self.assertGreater(left.red(), 200)
        self.assertLess(left.blue(), 60)
        self.assertGreater(right.blue(), 200)
        self.assertLess(right.red(), 60)
        self.assertEqual(image.pixelColor(200, 200), QColor(BACKGROUND))
        self.assert_image_matches_golden(image, GRADIENT_OUTLINE_IMAGE_PATH)

    def test_drag_preview_refits_gradients(self) -> None:
        """The drag preview's fill and outline gradients follow the dragged shape's bounds."""
        # pylint: disable=protected-access
        self._use_gradients(line=True, fill=True)
        self.image_stack.active_layer = self.image_stack.create_layer()
        self.activate_tool(self.shape_tool)
        self.mouse_press(QPoint(100, 100))
        handler = self.shape_tool._selection_handler
        for end in (QPoint(200, 150), QPoint(400, 300)):
            self.mouse_move(end)
            bounds = handler.shape_bounds()
            fill_gradient = handler._brush.gradient()
            line_gradient = handler._pen.brush().gradient()
            assert isinstance(fill_gradient, QLinearGradient) and isinstance(line_gradient, QLinearGradient)
            self.assertAlmostEqual(fill_gradient.start().x(), bounds.left())
            self.assertAlmostEqual(fill_gradient.finalStop().x(), bounds.right())
            margin = self.cache.get(Cache.SHAPE_TOOL_LINE_WIDTH) / 2
            self.assertAlmostEqual(line_gradient.start().x(), bounds.left() - margin)
            self.assertAlmostEqual(line_gradient.finalStop().x(), bounds.right() + margin)
        self.mouse_release(QPoint(400, 300))
