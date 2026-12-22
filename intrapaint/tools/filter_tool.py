"""Use brush strokes to apply image filters."""
import json
from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.brush.filter_brush import FilterBrush
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.image.filter.blur import BlurFilter
from intrapaint.image.filter.brightness_contrast import BrightnessContrastFilter
from intrapaint.image.filter.filter import ImageFilter
from intrapaint.image.filter.invert import InvertFilter
from intrapaint.image.filter.posterize import PosterizeFilter
from intrapaint.image.filter.rgb_color_balance import RGBColorBalanceFilter
from intrapaint.image.filter.saturation import SaturationFilter
from intrapaint.image.filter.sharpen import SharpenFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.brush_tool import BrushTool
from intrapaint.tools.qt_paint_brush_tool import QtPaintBrushTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.filter_tool_panel import FilterToolPanel
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.filter_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_FILTER_TOOL = f'{RESOURCES_DIR}/icons/tools/filter_icon.svg'
FILTER_LABEL = _tr('Filter brush')
FILTER_TOOLTIP = _tr('Draw to apply an image filter')
FILTER_CONTROL_HINT = _tr('{left_mouse_icon}: filter')


class FilterTool(QtPaintBrushTool):
    """Use brush strokes to apply image filters."""

    HELP_ID = HelpIds.TOOL_FILTER

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        self._control_panel: Optional[FilterToolPanel] = None
        self._filters: list[ImageFilter] = [
            BlurFilter(image_stack),
            BrightnessContrastFilter(image_stack),
            PosterizeFilter(image_stack),
            RGBColorBalanceFilter(image_stack),
            SharpenFilter(image_stack),
            SaturationFilter(image_stack),
            InvertFilter(image_stack)
        ]
        try:
            self._filter_params = json.loads(cache.get(Cache.FILTER_TOOL_CACHED_PARAMETERS))
        except json.JSONDecodeError:
            self._filter_params = {}
        added_defaults = False
        for img_filter in self._filters:
            filter_key = img_filter.get_name()
            if filter_key in self._filter_params:
                continue
            self._filter_params[filter_key] = [param.default_value for param in img_filter.get_parameters()]
            added_defaults = True
        if added_defaults:
            cache.set(Cache.FILTER_TOOL_CACHED_PARAMETERS, json.dumps(self._filter_params))
        try:
            initial_filter = self._filter_from_name(cache.get(Cache.FILTER_TOOL_SELECTED_FILTER))
        except ValueError:
            initial_filter = self._filters[0]
            cache.set(Cache.FILTER_TOOL_SELECTED_FILTER, initial_filter.get_name())
        self._active_filter = initial_filter
        brush = FilterBrush(initial_filter)
        brush.parameter_values = self._filter_params[self._active_filter.get_name()]
        super().__init__(KeyConfig.FILTER_TOOL_KEY, FILTER_LABEL, FILTER_TOOLTIP, QIcon(ICON_PATH_FILTER_TOOL),
                         image_stack, image_viewer, app_config, cache, key_config,
                         size_key=Cache.FILTER_TOOL_BRUSH_SIZE,
                         pressure_size_key=Cache.FILTER_TOOL_PRESSURE_SIZE, opacity_key=Cache.FILTER_TOOL_OPACITY,
                         pressure_opacity_key=Cache.FILTER_TOOL_PRESSURE_OPACITY,
                         hardness_key=Cache.FILTER_TOOL_HARDNESS,
                         pressure_hardness_key=Cache.FILTER_TOOL_PRESSURE_HARDNESS,
                         antialias_key=Cache.FILTER_TOOL_ANTIALIAS, brush=brush)
        cache.connect(self, Cache.FILTER_TOOL_SELECTED_FILTER, self._filter_update_slot)
        cache.connect(self, Cache.FILTER_TOOL_CACHED_PARAMETERS, self._filter_param_update_slot)
        self._merged_source = MergedSampleSource(image_stack)
        cache.connect(self, Cache.FILTER_TOOL_SAMPLE_MERGED, self._update_sample_merged)
        self._update_sample_merged(cache.get(Cache.FILTER_TOOL_SAMPLE_MERGED))
        self.crosshair_variant = CrosshairVariant.FILTER

        def _toggle_sample_merged() -> bool:
            control_panel = self.get_control_panel()
            if not self.is_active or control_panel is None or not control_panel.isEnabled():
                return False
            self.cache.set(Cache.FILTER_TOOL_SAMPLE_MERGED, not self.cache.get(Cache.FILTER_TOOL_SAMPLE_MERGED))
            return True
        image_viewer.hotkey_filter.register_config_keybinding(f'FilterTool_{id(self)}_toggle_sample_merged',
                                                              _toggle_sample_merged,
                                                              KeyConfig.TOGGLE_SAMPLE_MERGED_HOTKEY)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        brush_hint = FILTER_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
        return BrushTool.join_hints(brush_hint, BrushTool.brush_control_hints(self.key_config),
                                    BrushTool.get_input_hint(self), separator='<br/>')

    # noinspection PyMethodMayBeStatic
    def get_control_panel(self) -> Optional[QWidget]:
        """Returns the filter tool control panel."""
        if self._control_panel is None:
            self._control_panel = FilterToolPanel(self._filters, self.app_config, self.cache, self.key_config)
        return self._control_panel

    def get_reset_config_keys(self) -> list[str]:
        """Returns no keys: resetting the brush alone would leave the filter and its parameters as they are."""
        return []

    def _update_sample_merged(self, sample_merged: bool) -> None:
        """Has the brush filter every visible layer combined, or its own layer."""
        self.brush.sample_source = self._merged_source if sample_merged else None

    def _filter_update_slot(self, filter_name: str) -> None:
        new_filter = self._filter_from_name(filter_name)
        if new_filter == self._active_filter:
            return
        brush = self.brush
        assert isinstance(brush, FilterBrush)
        brush.image_filter = new_filter
        brush.parameter_values = self._filter_params[new_filter.get_name()]
        self._active_filter = new_filter

    def _filter_param_update_slot(self, filter_params: str) -> None:
        self._filter_params = json.loads(filter_params)
        brush = self.brush
        assert isinstance(brush, FilterBrush)
        brush.parameter_values = self._filter_params[self._active_filter.get_name()]

    def _filter_from_name(self, filter_name: str) -> ImageFilter:
        matching = [img_filter for img_filter in self._filters if img_filter.get_name() == filter_name]
        if len(matching) == 0:
            raise ValueError(f'invalid filter name {filter_name}')
        return matching[0]
