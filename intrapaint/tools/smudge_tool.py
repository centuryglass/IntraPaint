"""Implements image smudge operations."""
from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config_entry import RangeKey
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.image.brush.smudge_brush import SmudgeBrush
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.brush_tool import BrushTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.smudge_tool_panel import SMUDGE_STROKE_KEYS
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeKeys
from intrapaint.ui.panel.tool_control_panels.smudge_tool_panel import SmudgeToolPanel
from intrapaint.util.math_utils import clamp
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.smudge_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_SMUDGE_TOOL = f'{RESOURCES_DIR}/icons/tools/smudge_icon.svg'
SMUDGE_LABEL = _tr('Smudge')
SMUDGE_TOOLTIP = _tr('Smudge image content')
SMUDGE_CONTROL_HINT = _tr('{left_mouse_icon}: smudge')


class SmudgeTool(BrushTool):  # type: ignore
    """Implements image smudge operations."""

    HELP_ID = HelpIds.TOOL_SMUDGE

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        brush = SmudgeBrush()
        super().__init__(KeyConfig.SMUDGE_TOOL_KEY, SMUDGE_LABEL, SMUDGE_TOOLTIP, QIcon(ICON_PATH_SMUDGE_TOOL),
                         image_stack, image_viewer, app_config, cache, key_config, brush)
        self._control_panel = SmudgeToolPanel(app_config, cache, key_config)
        key_filter = image_viewer.hotkey_filter

        def _size_update(size: int) -> None:
            self.brush_size = size
        cache.connect(self, Cache.SMUDGE_TOOL_BRUSH_SIZE, _size_update)
        self.brush_size = cache.get(Cache.SMUDGE_TOOL_BRUSH_SIZE)
        self.crosshair_variant = CrosshairVariant.SMUDGE

        def _opacity_update(opacity: float) -> None:
            brush.opacity = opacity
        cache.connect(self, Cache.SMUDGE_TOOL_OPACITY, _opacity_update)
        brush.opacity = cache.get(Cache.SMUDGE_TOOL_OPACITY)

        def _update_opacity_offset(offset: float) -> bool:
            offset *= 0.02  # offsets are int-based, scale to float range
            tool_control_panel = self.get_control_panel()
            if not self.is_active or tool_control_panel is None or not tool_control_panel.isEnabled():
                return False
            self.opacity = float(clamp(self.opacity + offset, 0.0, 1.0))
            return True
        opacity_down_id = f'SmudgeTool_{id(self)}_opacity_down'
        opacity_up_id = f'SmudgeTool_{id(self)}_opacity_up'
        key_filter.register_config_keybinding(opacity_down_id, lambda: _update_opacity_offset(-1),
                                              KeyConfig.BRUSH_OPACITY_DECREASE)
        key_filter.register_config_keybinding(opacity_up_id, lambda: _update_opacity_offset(1),
                                              KeyConfig.BRUSH_OPACITY_INCREASE)

        def _set_opacity(opacity: float) -> None:
            self.opacity = opacity
        self._bind_opacity_preset_keys(_set_opacity)

        def _hardness_update(hardness: float) -> None:
            brush.hardness = hardness
        cache.connect(self, Cache.SMUDGE_TOOL_HARDNESS, _hardness_update)
        brush.hardness = cache.get(Cache.SMUDGE_TOOL_HARDNESS)

        def _update_hardness_offset(offset: float) -> bool:
            offset *= 0.02  # offsets are int-based, scale to float range
            tool_control_panel = self.get_control_panel()
            if not self.is_active or tool_control_panel is None or not tool_control_panel.isEnabled():
                return False
            self.hardness = float(clamp(self.hardness + offset, 0.0, 1.0))
            return True
        hardness_down_id = f'SmudgeTool_{id(self)}_hardness_down'
        hardness_up_id = f'SmudgeTool_{id(self)}_hardness_up'
        key_filter.register_config_keybinding(hardness_down_id, lambda: _update_hardness_offset(-1),
                                              KeyConfig.BRUSH_HARDNESS_DECREASE)
        key_filter.register_config_keybinding(hardness_up_id, lambda: _update_hardness_offset(1),
                                              KeyConfig.BRUSH_HARDNESS_INCREASE)

        def _pressure_size_update(use_pressure: bool) -> None:
            brush.pressure_size = use_pressure
        cache.connect(self, Cache.SMUDGE_TOOL_PRESSURE_SIZE, _pressure_size_update)
        brush.pressure_size = cache.get(Cache.SMUDGE_TOOL_PRESSURE_SIZE)

        def _pressure_opacity_update(use_pressure: bool) -> None:
            brush.pressure_opacity = use_pressure
        cache.connect(self, Cache.SMUDGE_TOOL_PRESSURE_OPACITY, _pressure_opacity_update)
        brush.pressure_opacity = cache.get(Cache.SMUDGE_TOOL_PRESSURE_OPACITY)

        def _pressure_hardness_update(use_pressure: bool) -> None:
            brush.pressure_hardness = use_pressure
        cache.connect(self, Cache.SMUDGE_TOOL_PRESSURE_HARDNESS, _pressure_hardness_update)
        brush.pressure_hardness = cache.get(Cache.SMUDGE_TOOL_PRESSURE_HARDNESS)

        def _antialias_update(antialias: bool) -> None:
            brush.antialiasing = antialias
        cache.connect(self, Cache.SMUDGE_TOOL_ANTIALIAS, _antialias_update)
        _antialias_update(cache.get(Cache.SMUDGE_TOOL_ANTIALIAS))

        self._merged_source = MergedSampleSource(image_stack)
        cache.connect(self, Cache.SMUDGE_TOOL_SAMPLE_MERGED, self._update_sample_merged)
        self._update_sample_merged(cache.get(Cache.SMUDGE_TOOL_SAMPLE_MERGED))

        def _toggle_sample_merged() -> bool:
            control_panel = self.get_control_panel()
            if not self.is_active or control_panel is None or not control_panel.isEnabled():
                return False
            self.cache.set(Cache.SMUDGE_TOOL_SAMPLE_MERGED, not self.cache.get(Cache.SMUDGE_TOOL_SAMPLE_MERGED))
            return True
        key_filter.register_config_keybinding(f'SmudgeTool_{id(self)}_toggle_sample_merged', _toggle_sample_merged,
                                              KeyConfig.TOGGLE_SAMPLE_MERGED_HOTKEY)

    def quick_stroke_keys(self) -> Optional[StrokeKeys]:
        """Returns the fields the right-click card shows."""
        return SMUDGE_STROKE_KEYS

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        brush_hint = SMUDGE_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
        return BrushTool.join_hints(brush_hint, BrushTool.quick_options_hint(),
                                    BrushTool.brush_control_hints(self.key_config), BrushTool.get_input_hint(self),
                                    separator='<br/>')

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns the smudge tool control panel."""
        return self._control_panel

    def _update_sample_merged(self, sample_merged: bool) -> None:
        """Has the brush smudge every visible layer combined, or its own layer."""
        self.brush.sample_source = self._merged_source if sample_merged else None

    @property
    def opacity(self) -> float:
        """Accesses brush opacity"""
        brush = self.brush
        assert isinstance(brush, SmudgeBrush)
        return brush.opacity

    @opacity.setter
    def opacity(self, opacity: float) -> None:
        opacity = float(clamp(opacity, 0.0, 1.0))
        self.cache.set(Cache.SMUDGE_TOOL_OPACITY, opacity)

    @property
    def hardness(self) -> float:
        """Accesses brush hardness"""
        brush = self.brush
        assert isinstance(brush, SmudgeBrush)
        return brush.hardness

    @hardness.setter
    def hardness(self, hardness: float) -> None:
        hardness = float(clamp(hardness, 0.0, 1.0))
        self.cache.set(Cache.SMUDGE_TOOL_HARDNESS, hardness)

    def set_brush_size(self, new_size: int) -> None:
        """Ensure brush size also propagates to the appropriate config key, clamped to that key's range."""
        cache = self.cache
        new_size = int(clamp(new_size, cache.get(Cache.SMUDGE_TOOL_BRUSH_SIZE, RangeKey.MIN),
                             cache.get(Cache.SMUDGE_TOOL_BRUSH_SIZE, RangeKey.MAX)))
        cache.set(Cache.SMUDGE_TOOL_BRUSH_SIZE, new_size)
        super().set_brush_size(new_size)
