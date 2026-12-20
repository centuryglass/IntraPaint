"""Tests the smudge tool through synthetic mouse input."""
from PySide6.QtCore import QPoint, Qt

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.tools.smudge_tool import SmudgeTool
from intrapaint.util.visual.image_utils import image_is_fully_transparent
from test.base_test_case import press_key
from test.image.brush.brush_test_case import brush_test_pattern
from test.tools.tool_test_case import ToolTestCase

SMUDGE_TOOL_IMAGE_PATH = 'test/resources/test_images/smudge/smudge_tool_drag.png'


class SmudgeToolTest(ToolTestCase):
    """Smudge tool testing"""

    def setUp(self) -> None:
        super().setUp()
        self.smudge_tool = SmudgeTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        self.tool_controller.add_tool(self.smudge_tool)
        self.layer = self.image_stack.create_layer(image_data=brush_test_pattern(self.IMAGE_SIZE))
        self.image_stack.active_layer = self.layer
        self.activate_tool(self.smudge_tool)

    def test_cache_settings_reach_brush(self) -> None:
        """Smudge settings in the cache are applied to the brush."""
        cache = self.cache
        cache.set(Cache.SMUDGE_TOOL_BRUSH_SIZE, 33)
        cache.set(Cache.SMUDGE_TOOL_OPACITY, 0.35)
        cache.set(Cache.SMUDGE_TOOL_HARDNESS, 0.4)
        cache.set(Cache.SMUDGE_TOOL_ANTIALIAS, False)
        brush = self.smudge_tool.brush
        self.assertEqual(brush.brush_size, 33)
        self.assertAlmostEqual(brush.opacity, 0.35)
        self.assertAlmostEqual(brush.hardness, 0.4)
        self.assertFalse(brush.antialiasing)

    def test_drag_smudges_layer_as_one_undo_step(self) -> None:
        """A mouse drag smudges the active layer, and undoing it restores the layer."""
        self.cache.set(Cache.SMUDGE_TOOL_BRUSH_SIZE, 40)
        initial_image = self.layer.image
        self.undo_stack.clear()
        self.mouse_drag([QPoint(60 + i * 12, 100 + i * 9) for i in range(30)])
        self.assertNotEqual(self.layer.image, initial_image)
        self.assert_image_matches_golden(self.layer.image, SMUDGE_TOOL_IMAGE_PATH)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.undo_stack.undo()
        self.assert_images_equal(self.layer.image, initial_image)

    def test_sample_merged_key_sets_brush_sample_source(self) -> None:
        """The Sample merged option gives the brush a merged sample source, and clearing it restores the layer."""
        self.assertIsNone(self.smudge_tool.brush.sample_source)
        self.cache.set(Cache.SMUDGE_TOOL_SAMPLE_MERGED, True)
        self.assertIsInstance(self.smudge_tool.brush.sample_source, MergedSampleSource)
        self.cache.set(Cache.SMUDGE_TOOL_SAMPLE_MERGED, False)
        self.assertIsNone(self.smudge_tool.brush.sample_source)

    def test_sample_merged_survives_active_layer_change(self) -> None:
        """Switching the active layer keeps merged sampling."""
        self.cache.set(Cache.SMUDGE_TOOL_SAMPLE_MERGED, True)
        self.image_stack.active_layer = self.image_stack.create_layer()
        self.assertIsInstance(self.smudge_tool.brush.sample_source, MergedSampleSource)

    def test_sample_merged_drag_smudges_into_empty_layer(self) -> None:
        """With Sample merged on, dragging on an empty layer above content writes smudged content into it."""
        empty_layer = self.image_stack.create_layer()
        self.image_stack.active_layer = empty_layer
        self.cache.set(Cache.SMUDGE_TOOL_SAMPLE_MERGED, True)
        self.mouse_drag([QPoint(40 + i * 8, 60) for i in range(12)])
        self.assertFalse(image_is_fully_transparent(empty_layer.image))

    def test_toggle_sample_merged_hotkey(self) -> None:
        """The Toggle sample merged hotkey flips the option while the tool is active. F6 has no default binding."""
        self.key_config.set(KeyConfig.TOGGLE_SAMPLE_MERGED_HOTKEY, ['F6'])
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertTrue(self.cache.get(Cache.SMUDGE_TOOL_SAMPLE_MERGED))
        press_key(self.hotkey_filter, self.image_viewer, Qt.Key.Key_F6)
        self.assertFalse(self.cache.get(Cache.SMUDGE_TOOL_SAMPLE_MERGED))
