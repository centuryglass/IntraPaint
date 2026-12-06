"""Tests that each tool panel shows the stored config values it is built from."""
import json
import os
from unittest.mock import MagicMock

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QCheckBox, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.mypaint.mypaint_brush import MyPaintBrush
from intrapaint.tools.filter_tool import FilterTool
from intrapaint.ui.input_fields.number_field import NumberField
from intrapaint.ui.panel.mypaint_brush_panel import BRUSH_DIR
from intrapaint.ui.panel.tool_control_panels.brush_selection_panel import BrushSelectionPanel
from intrapaint.ui.panel.tool_control_panels.clone_stamp_tool_panel import CloneStampToolPanel
from intrapaint.ui.panel.tool_control_panels.draw_tool_panel import DrawToolPanel
from intrapaint.ui.panel.tool_control_panels.eraser_tool_panel import EraserToolPanel
from intrapaint.ui.panel.tool_control_panels.fill_tool_panel import FillToolPanel
from intrapaint.ui.panel.tool_control_panels.filter_tool_panel import FilterToolPanel
from intrapaint.ui.panel.tool_control_panels.free_selection_panel import FreeSelectionPanel
from intrapaint.ui.panel.tool_control_panels.generation_area_tool_panel import GenerationAreaToolPanel
from intrapaint.ui.panel.tool_control_panels.magic_wand_panel import MagicWandPanel
from intrapaint.ui.panel.tool_control_panels.mypaint_brush_tool_panel import MyPaintBrushToolPanel
from intrapaint.ui.panel.tool_control_panels.shape_selection_panel import ShapeSelectionPanel
from intrapaint.ui.panel.tool_control_panels.smudge_tool_panel import SmudgeToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import ONLY_INSIDE_SELECTION_LABEL, StrokeToolPanel
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from intrapaint.util.visual.key_hint_text import key_hint_text
from intrapaint.util.visual.magic_wand_area import FillArea
from intrapaint.util.visual.selection_mode import SelectionMode
from test.tools.tool_test_case import ToolTestCase


MYPAINT_CHARCOAL_PATH = os.path.join(BRUSH_DIR, 'classic', 'charcoal.myb')


def _checkbox(panel: QWidget, text: str) -> QCheckBox:
    """Returns the panel's only checkbox labeled `text`."""
    matches = [checkbox for checkbox in panel.findChildren(QCheckBox) if checkbox.text() == text]
    assert len(matches) == 1, f'{len(matches)} checkboxes labeled {text!r}'
    return matches[0]


class ToolPanelConfigTest(ToolTestCase):
    """Builds each tool panel after setting non-default values, and checks its controls show them.

    These pin what a panel reads while it is built, so a panel wired to the wrong config shows the wrong values.
    """

    def _assert_stroke_block_reads(self, build_panel, size_key: str, opacity_key: str, hardness_key: str,
                                   pressure_keys: tuple[str, str, str], antialias_key: str) -> StrokeToolPanel:
        """Sets the stroke values to non-defaults, builds the panel, and checks its stroke block shows them."""
        cache = self.cache
        cache.set(size_key, 23)
        cache.set(opacity_key, 0.35)
        cache.set(hardness_key, 0.6)
        pressure_size, pressure_opacity, pressure_hardness = pressure_keys
        cache.set(pressure_size, False)
        cache.set(pressure_opacity, True)
        cache.set(pressure_hardness, True)
        cache.set(antialias_key, False)
        cache.set(Cache.PAINT_SELECTION_ONLY, True)
        cache.set(Cache.EXPECT_TABLET_INPUT, True)
        panel = build_panel(self.app_config, cache, self.key_config)
        block = panel.stroke_block
        for key, value, pressure_key, linked in ((size_key, 23, pressure_size, False),
                                                 (opacity_key, 0.35, pressure_opacity, True),
                                                 (hardness_key, 0.6, pressure_hardness, True)):
            with self.subTest(key=key):
                field = block.field(key)
                self.assertAlmostEqual(field.value(), value)
                self.assertTrue(field.pressure_link_available())
                self.assertEqual(field.pressure_link_enabled(), linked, pressure_key)
        self.assertFalse(_checkbox(panel, cache.get_label(antialias_key)).isChecked())
        self.assertTrue(_checkbox(panel, ONLY_INSIDE_SELECTION_LABEL).isChecked())
        return panel

    def test_draw_panel(self) -> None:
        """The Draw panel's fields, links and checkboxes show the stored values."""
        self._assert_stroke_block_reads(DrawToolPanel, Cache.DRAW_TOOL_BRUSH_SIZE, Cache.DRAW_TOOL_OPACITY,
                                        Cache.DRAW_TOOL_HARDNESS,
                                        (Cache.DRAW_TOOL_PRESSURE_SIZE, Cache.DRAW_TOOL_PRESSURE_OPACITY,
                                         Cache.DRAW_TOOL_PRESSURE_HARDNESS), Cache.DRAW_TOOL_ANTIALIAS)

    def test_eraser_panel(self) -> None:
        """The Eraser panel's fields, links and checkboxes show the stored values."""
        self._assert_stroke_block_reads(EraserToolPanel, Cache.ERASER_TOOL_SIZE, Cache.ERASER_TOOL_OPACITY,
                                        Cache.ERASER_TOOL_HARDNESS,
                                        (Cache.ERASER_TOOL_PRESSURE_SIZE, Cache.ERASER_TOOL_PRESSURE_OPACITY,
                                         Cache.ERASER_TOOL_PRESSURE_HARDNESS), Cache.ERASER_TOOL_ANTIALIAS)

    def test_smudge_panel(self) -> None:
        """The Smudge panel's fields, links and checkboxes show the stored values."""
        self._assert_stroke_block_reads(SmudgeToolPanel, Cache.SMUDGE_TOOL_BRUSH_SIZE, Cache.SMUDGE_TOOL_OPACITY,
                                        Cache.SMUDGE_TOOL_HARDNESS,
                                        (Cache.SMUDGE_TOOL_PRESSURE_SIZE, Cache.SMUDGE_TOOL_PRESSURE_OPACITY,
                                         Cache.SMUDGE_TOOL_PRESSURE_HARDNESS), Cache.SMUDGE_TOOL_ANTIALIAS)

    def test_clone_stamp_panel(self) -> None:
        """The Clone stamp panel shows the stored stroke values and source mode."""
        cache = self.cache
        cache.update_options(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, ['Fixed offset', 'Dynamic offset', 'Fixed position'])
        cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, 'Fixed position')
        panel = self._assert_stroke_block_reads(CloneStampToolPanel, Cache.CLONE_STAMP_TOOL_BRUSH_SIZE,
                                                Cache.CLONE_STAMP_TOOL_OPACITY, Cache.CLONE_STAMP_TOOL_HARDNESS,
                                                (Cache.CLONE_STAMP_TOOL_PRESSURE_SIZE,
                                                 Cache.CLONE_STAMP_TOOL_PRESSURE_OPACITY,
                                                 Cache.CLONE_STAMP_TOOL_PRESSURE_HARDNESS),
                                                Cache.CLONE_STAMP_TOOL_ANTIALIAS)
        assert isinstance(panel, CloneStampToolPanel)
        # pylint: disable=protected-access
        self.assertEqual(panel._source_mode_control.value(), 'Fixed position')
        self.assertEqual(panel._x_field.label(), 'Source X')

    def test_filter_panel(self) -> None:
        """The Filter panel shows the stored stroke values and the selected filter's stored parameters."""
        cache = self.cache
        params = json.loads(cache.get(Cache.FILTER_TOOL_CACHED_PARAMETERS))
        params['RGBA color balance'] = [2.0, 3.0, 0.5, 1.5]
        cache.set(Cache.FILTER_TOOL_CACHED_PARAMETERS, json.dumps(params))
        cache.set(Cache.FILTER_TOOL_SELECTED_FILTER, 'RGBA color balance')

        def _build(app_config: AppConfig, tool_cache: Cache, key_config: KeyConfig) -> FilterToolPanel:
            panel = FilterTool(self.image_stack, self.image_viewer, app_config, tool_cache,
                               key_config).get_control_panel()
            assert isinstance(panel, FilterToolPanel)
            return panel
        panel = self._assert_stroke_block_reads(_build, Cache.FILTER_TOOL_BRUSH_SIZE, Cache.FILTER_TOOL_OPACITY,
                                                Cache.FILTER_TOOL_HARDNESS,
                                                (Cache.FILTER_TOOL_PRESSURE_SIZE, Cache.FILTER_TOOL_PRESSURE_OPACITY,
                                                 Cache.FILTER_TOOL_PRESSURE_HARDNESS), Cache.FILTER_TOOL_ANTIALIAS)
        values = {field.label(): field.value() for field in panel.findChildren(NumberField)}
        for label, value in (('Red', 2.0), ('Green', 3.0), ('Blue', 0.5), ('Alpha', 1.5)):
            self.assertAlmostEqual(values[label], value, msg=label)

    def test_mypaint_panel(self) -> None:
        """The MyPaint panel shows the stored size and names the stored brush."""
        cache = self.cache
        cache.set(Cache.PAINT_TOOL_BRUSH_SIZE, 23)
        cache.set(Cache.MYPAINT_BRUSH, MYPAINT_CHARCOAL_PATH)
        panel = MyPaintBrushToolPanel(MyPaintBrush(), self.app_config, self.cache, self.key_config)
        self.assertEqual(panel.stroke_block.field(Cache.PAINT_TOOL_BRUSH_SIZE).value(), 23)
        self.assertIn('charcoal', panel.brush_section.summary().lower())

    def test_fill_panel(self) -> None:
        """The Fill panel shows the stored threshold, gradient choice and checkboxes."""
        cache = self.cache
        cache.set(Cache.FILL_THRESHOLD, 12.5)
        cache.set(Cache.SAMPLE_MERGED, True)
        cache.set(Cache.FILL_TOOL_USE_GRADIENT, True)
        cache.set(Cache.PAINT_SELECTION_ONLY, True)
        panel = FillToolPanel(self.app_config, self.cache, self.key_config)
        self.assertAlmostEqual(panel.threshold_field.value(), 12.5)
        self.assertTrue(panel.gradient_checkbox.isChecked())
        self.assertFalse(panel.gradient_section.isHidden())
        self.assertTrue(_checkbox(panel, cache.get_label(Cache.SAMPLE_MERGED)).isChecked())
        self.assertTrue(_checkbox(panel, ONLY_INSIDE_SELECTION_LABEL).isChecked())

    def _selection_panel(self, panel_class: type, tool: MagicMock):
        return panel_class(self.image_stack.selection_layer, self.image_stack.context_pins, tool, HotkeyFilter(),
                           self.app_config, self.cache, self.key_config)

    def test_selection_panels(self) -> None:
        """Each selection panel shows the stored mode, the pin button's state and the configured mode keys."""
        cache = self.cache
        cache.set(Cache.SELECTION_MODE, SelectionMode.INTERSECT.value)
        cache.set(Cache.IMAGE_GENERATION_AVAILABLE, True)
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.key_config.set(KeyConfig.SELECTION_SUBTRACT_MODIFIER, 'Ctrl')
        subtract_key = key_hint_text('Ctrl')
        shape_tool = MagicMock(is_active=False)
        shape_tool.get_activation_config_key.return_value = KeyConfig.SHAPE_SELECTION_TOOL_KEY
        for panel_class, tool in ((BrushSelectionPanel, MagicMock(is_active=False)),
                                  (MagicWandPanel, MagicMock(is_active=False)),
                                  (FreeSelectionPanel, MagicMock(is_active=False)),
                                  (ShapeSelectionPanel, shape_tool)):
            with self.subTest(panel=panel_class.__name__):
                panel = self._selection_panel(panel_class, tool)
                self.assertEqual(panel.findChildren(PanelSection)[0].title, 'Mode: Intersect')
                # pylint: disable=protected-access
                self.assertFalse(panel._clear_pins_button.isHidden())
                self.assertIn(subtract_key, panel._hint_label.text())

    def test_brush_selection_panel(self) -> None:
        """The Selection brush panel shows the stored brush size."""
        self.cache.set(Cache.SELECTION_BRUSH_SIZE, 17)
        panel = self._selection_panel(BrushSelectionPanel, MagicMock(is_active=False))
        assert isinstance(panel, BrushSelectionPanel)
        self.assertEqual(panel.size_field.value(), 17)

    def test_magic_wand_panel(self) -> None:
        """The Magic wand panel shows the stored fill area, threshold and Sample merged."""
        cache = self.cache
        cache.set(Cache.SELECTION_FILL_AREA, FillArea.BY_COLOR.value)
        cache.set(Cache.FILL_THRESHOLD, 7.5)
        cache.set(Cache.SAMPLE_MERGED, True)
        panel = self._selection_panel(MagicWandPanel, MagicMock(is_active=False))
        assert isinstance(panel, MagicWandPanel)
        self.assertEqual(panel.area_control.value(), FillArea.BY_COLOR.value)
        self.assertAlmostEqual(panel.threshold_field.value(), 7.5)
        self.assertTrue(_checkbox(panel, cache.get_label(Cache.SAMPLE_MERGED)).isChecked())

    def test_shape_selection_panel(self) -> None:
        """The Shape selection panel shows the stored fixed aspect choice and names its configured modifier."""
        self.cache.set(Cache.SHAPE_SELECTION_FIXED_ASPECT, True)
        self.key_config.set(KeyConfig.FIXED_ASPECT_MODIFIER, 'Alt')
        tool = MagicMock(is_active=False)
        tool.get_activation_config_key.return_value = KeyConfig.SHAPE_SELECTION_TOOL_KEY
        panel = self._selection_panel(ShapeSelectionPanel, tool)
        fixed_ratio = panel._fixed_ratio  # pylint: disable=protected-access
        assert isinstance(fixed_ratio, QCheckBox)
        self.assertTrue(fixed_ratio.isChecked())
        self.assertIn('Alt', fixed_ratio.toolTip())

    def test_generation_area_panel(self) -> None:
        """The Generation area panel shows the stored recent sizes, resolution and Previous key."""
        cache = self.cache
        cache.set(Cache.RECENT_GENERATION_AREA_SIZES, ['300x200', '128x256'])
        cache.set(Cache.GENERATION_SIZE, QSize(640, 448))
        self.key_config.set(KeyConfig.PREVIOUS_GENERATION_FRAME_KEY, ['Ctrl+F9'])
        panel = GenerationAreaToolPanel(self.image_stack, self.app_config, self.cache, self.key_config)
        self.assertEqual([button.text() for button in panel.recent_buttons[:2]], ['300x200', '128x256'])
        self.assertEqual(panel.resolution_label.text(), 'Generates at 640 x 448')
        self.assertIn(key_hint_text(['Ctrl+F9']), panel.previous_button.toolTip())
