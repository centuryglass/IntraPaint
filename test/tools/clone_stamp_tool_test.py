"""Tests for the clone stamp tool's source marker and its Sample merged option."""
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.tools.brush_tool import MIN_OUTLINE_DIAMETER
from intrapaint.tools.clone_stamp_tool import SOURCE_MODE_FIXED_OFFSET, SOURCE_MODE_STATIC, CloneStampTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from test.base_test_case import press_key
from test.tools.tool_test_case import ToolTestCase


class CloneStampToolTest(ToolTestCase):
    """Checks that the source marker follows the source point, the brush size and the crosshair setting, and that
    Sample merged switches the brush's sample source."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, SOURCE_MODE_FIXED_OFFSET)
        self.tool = CloneStampTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        self.tool_controller.add_tool(self.tool)
        self.image_stack.active_layer = self.image_stack.create_layer()

    def _hover(self, point: QPoint, brush_size: int = 40) -> None:
        self.activate_tool(self.tool)
        self.tool.brush_size = brush_size
        self.mouse_move(point, Qt.MouseButton.NoButton)

    def test_marker_hidden_unless_tool_active(self) -> None:
        """The marker shows while the tool is active and the pointer is over the viewer, and hides on deactivation."""
        self.assertFalse(self.tool._source_crosshair.isVisible())
        self._hover(QPoint(100, 100))
        self.assertTrue(self.tool._source_crosshair.isVisible())
        self.assertTrue(self.tool._source_outline.isVisible())
        self.tool.is_active = False
        self.assertFalse(self.tool._source_crosshair.isVisible())
        self.assertFalse(self.tool._source_outline.isVisible())

    def test_marker_follows_pointer_plus_offset(self) -> None:
        """In an offset mode the marker sits at the pointer position plus the offset, at the brush's size."""
        self._hover(QPoint(100, 100))
        self.tool.update_source_xy(QPoint(30, -20))
        self.mouse_move(QPoint(200, 150), Qt.MouseButton.NoButton)
        pointer = self.image_viewer.widget_point_to_scene(self.image_viewer.cursor_pos)
        self.assertEqual(self.tool._source_outline.pos(), pointer + QPointF(30, -20))
        self.assertEqual(self.tool._source_crosshair.pos(), pointer + QPointF(30, -20))
        self.assertEqual(self.tool._source_outline.diameter, 40)

    def test_marker_stays_at_fixed_position(self) -> None:
        """In Fixed position mode the marker stays on the source pixel as the pointer moves."""
        self._hover(QPoint(100, 100))
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, SOURCE_MODE_STATIC)
        self.tool.get_control_panel()
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, SOURCE_MODE_FIXED_OFFSET)
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, SOURCE_MODE_STATIC)
        self.tool.update_source_xy(QPoint(50, 60))
        for point in (QPoint(100, 100), QPoint(300, 200)):
            self.mouse_move(point, Qt.MouseButton.NoButton)
            self.assertEqual(self.tool._source_crosshair.pos(), QPointF(50.5, 60.5))

    def test_outline_hides_when_no_wider_than_crosshair(self) -> None:
        """Small brushes show the crosshair alone."""
        self._hover(QPoint(100, 100), brush_size=MIN_OUTLINE_DIAMETER)
        self.assertFalse(self.tool._source_outline.isVisible())
        self.assertTrue(self.tool._source_crosshair.isVisible())
        self.tool.brush_size = MIN_OUTLINE_DIAMETER + 1
        self.assertTrue(self.tool._source_outline.isVisible())

    def test_crosshair_variants_setting(self) -> None:
        """The marker's crosshair becomes the plain design when per-tool variants are off."""
        self._hover(QPoint(100, 100))
        self.assertEqual(self.tool._source_crosshair.variant, CrosshairVariant.CLONE_SOURCE)
        self.app_config.set(AppConfig.BRUSH_CROSSHAIR_VARIANTS, False)
        self.assertEqual(self.tool._source_crosshair.variant, CrosshairVariant.PLAIN)
        self.app_config.set(AppConfig.BRUSH_CROSSHAIR_VARIANTS, True)
        self.assertEqual(self.tool._source_crosshair.variant, CrosshairVariant.CLONE_SOURCE)

    def test_sample_merged_key_sets_brush_sample_source(self) -> None:
        """The Sample merged option gives the brush a merged sample source, and clearing it restores the layer."""
        self.assertIsNone(self.tool.brush.sample_source)
        self.cache.set(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED, True)
        self.assertIsInstance(self.tool.brush.sample_source, MergedSampleSource)
        self.cache.set(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED, False)
        self.assertIsNone(self.tool.brush.sample_source)

    def test_sample_merged_survives_active_layer_change(self) -> None:
        """Switching the active layer keeps merged sampling."""
        self.activate_tool(self.tool)
        self.cache.set(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED, True)
        self.image_stack.active_layer = self.image_stack.create_layer()
        self.assertIsInstance(self.tool.brush.sample_source, MergedSampleSource)

    def test_sample_merged_stroke_clones_lower_layer(self) -> None:
        """With Sample merged on, a stroke on an empty layer copies a lower layer's content."""
        self.image_stack.remove_layer(self.image_stack.active_layer)
        content = QImage(self.image_stack.size, QImage.Format.Format_ARGB32_Premultiplied)
        content.fill(QColor(0, 128, 255))
        self.image_stack.create_layer('content', content)
        empty_layer = self.image_stack.create_layer()
        self.image_stack.active_layer = empty_layer
        self.cache.set(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED, True)
        self.activate_tool(self.tool)
        self.tool.brush_size = 10
        self.tool.update_source_xy(QPoint(20, 0))
        self.mouse_drag([QPoint(40, 40), QPoint(60, 40)])
        self.assertEqual(empty_layer.image.pixelColor(50, 40), QColor(0, 128, 255))

    def test_toggle_sample_merged_hotkey(self) -> None:
        """The Toggle sample merged hotkey flips the option while the tool is active. F6 has no default binding."""
        self.key_config.set(KeyConfig.TOGGLE_SAMPLE_MERGED_HOTKEY, ['F6'])
        self.activate_tool(self.tool)
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertTrue(self.cache.get(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED))
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertFalse(self.cache.get(Cache.CLONE_STAMP_TOOL_SAMPLE_MERGED))
