"""Tests for the filter tool's Sample merged option."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.brush.filter_brush import FilterBrush
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.image.filter.invert import InvertFilter
from intrapaint.tools.filter_tool import FilterTool
from test.base_test_case import press_key
from test.tools.tool_test_case import ToolTestCase


class FilterToolTest(ToolTestCase):
    """Checks that Sample merged switches the brush's sample source, and that the hotkey toggles it."""

    def setUp(self) -> None:
        super().setUp()
        self.tool = FilterTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        self.tool_controller.add_tool(self.tool)
        self.image_stack.active_layer = self.image_stack.create_layer()

    def test_sample_merged_key_sets_brush_sample_source(self) -> None:
        """The Sample merged option gives the brush a merged sample source, and clearing it restores the layer."""
        self.assertIsNone(self.tool.brush.sample_source)
        self.cache.set(Cache.FILTER_TOOL_SAMPLE_MERGED, True)
        self.assertIsInstance(self.tool.brush.sample_source, MergedSampleSource)
        self.cache.set(Cache.FILTER_TOOL_SAMPLE_MERGED, False)
        self.assertIsNone(self.tool.brush.sample_source)

    def test_sample_merged_survives_active_layer_change(self) -> None:
        """Switching the active layer keeps merged sampling."""
        self.activate_tool(self.tool)
        self.cache.set(Cache.FILTER_TOOL_SAMPLE_MERGED, True)
        self.image_stack.active_layer = self.image_stack.create_layer()
        self.assertIsInstance(self.tool.brush.sample_source, MergedSampleSource)

    def test_sample_merged_stroke_filters_lower_layer(self) -> None:
        """With Sample merged on, an invert stroke on an empty layer writes the lower layer's inverted content."""
        self.image_stack.remove_layer(self.image_stack.active_layer)
        content = QImage(self.image_stack.size, QImage.Format.Format_ARGB32_Premultiplied)
        content.fill(QColor(0, 128, 255))
        self.image_stack.create_layer('content', content)
        empty_layer = self.image_stack.create_layer()
        self.image_stack.active_layer = empty_layer
        brush = self.tool.brush
        assert isinstance(brush, FilterBrush)
        brush.image_filter = InvertFilter(self.image_stack)
        self.cache.set(Cache.FILTER_TOOL_OPACITY, 1.0)
        self.cache.set(Cache.FILTER_TOOL_SAMPLE_MERGED, True)
        self.activate_tool(self.tool)
        self.tool.brush_size = 10
        self.mouse_drag([QPoint(40, 40), QPoint(60, 40)])
        self.assertEqual(empty_layer.image.pixelColor(50, 40), QColor(255, 127, 0))

    def test_toggle_sample_merged_hotkey(self) -> None:
        """The Toggle sample merged hotkey flips the option while the tool is active. F6 has no default binding."""
        self.key_config.set(KeyConfig.TOGGLE_SAMPLE_MERGED_HOTKEY, ['F6'])
        self.activate_tool(self.tool)
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertTrue(self.cache.get(Cache.FILTER_TOOL_SAMPLE_MERGED))
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertFalse(self.cache.get(Cache.FILTER_TOOL_SAMPLE_MERGED))
