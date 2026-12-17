"""Use the Config module's data sharing capabilities to cache temporary values."""
from argparse import Namespace
from typing import Any, Callable, Optional

from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.config import Config
from intrapaint.config.generated_keys import CacheKeys, KeyConfigKeys
from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI, migrate_server_urls, remove_install_key
from intrapaint.util.shared_constants import RESOURCES_DIR

CONFIG_DEFINITIONS = f'{RESOURCES_DIR}/config/cache_value_definitions.json'
GEOMETRY_CHECK_INTERVAL = 100

# The QCoreApplication.translate context for strings in this file
TR_ID = 'config.cache'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


# English tool labels saved by earlier versions in `Cache.LAST_ACTIVE_TOOL` and `Cache.RECENT_TOOLS`, mapped to the
# activation key those values hold now.
_LEGACY_TOOL_LABELS = {
    'Brush': KeyConfigKeys.BRUSH_TOOL_KEY,
    'Clone stamp': KeyConfigKeys.CLONE_STAMP_TOOL_KEY,
    'Draw': KeyConfigKeys.DRAW_TOOL_KEY,
    'Erase': KeyConfigKeys.ERASER_TOOL_KEY,
    'Color picker': KeyConfigKeys.EYEDROPPER_TOOL_KEY,
    'Color fill': KeyConfigKeys.FILL_TOOL_KEY,
    'Filter brush': KeyConfigKeys.FILTER_TOOL_KEY,
    'Free selection': KeyConfigKeys.FREE_SELECTION_TOOL_KEY,
    'Generation area': KeyConfigKeys.GENERATION_AREA_TOOL_KEY,
    'Transform layers': KeyConfigKeys.TRANSFORM_TOOL_KEY,
    'Magic wand': KeyConfigKeys.SELECTION_FILL_TOOL_KEY,
    'Selection brush': KeyConfigKeys.SELECTION_BRUSH_TOOL_KEY,
    'Rectangle/Ellipse selection': KeyConfigKeys.SHAPE_SELECTION_TOOL_KEY,
    'Draw shapes': KeyConfigKeys.SHAPE_TOOL_KEY,
    'Smudge': KeyConfigKeys.SMUDGE_TOOL_KEY,
    'Text': KeyConfigKeys.TEXT_TOOL_KEY,
}

# English option labels saved by earlier versions, mapped to the identifiers those keys store now:
_LEGACY_OPTION_LABELS = {
    'generation_resolution_rule': {
        'Match area': 'match_area',
        'Match area, upscale small areas': 'match_area_upscale_small',
        'Manual': 'manual',
    },
    'selection_fill_area': {
        'Connected': 'connected',
        'By color': 'by_color',
        'Holes': 'holes',
    },
    'selection_mode': {
        'Add': 'add',
        'Subtract': 'subtract',
        'Replace': 'replace',
        'Intersect': 'intersect',
    },
    'clone_stamp_tool_source_mode': {
        'Fixed offset': 'fixed_offset',
        'Dynamic offset': 'dynamic_offset',
        'Fixed position': 'fixed_position',
    },
    'shape_tool_line_source': {
        'From foreground': 'from_foreground',
        'Custom color': 'custom_color',
        'From gradient': 'from_gradient',
    },
    'shape_tool_fill_source': {
        'From background': 'from_background',
        'From foreground': 'from_foreground',
        'Custom color': 'custom_color',
        'From gradient': 'from_gradient',
    },
    'layer_thumbnail_size': {
        'Auto': 'auto',
        'Small': 'small',
        'Medium': 'medium',
        'Large': 'large',
    },
    'edit_mode': {
        'Inpaint': 'inpaint',
        'Image to Image': 'image_to_image',
        'Text to Image': 'text_to_image',
    },
    'canvas_resize_layer_mode': {
        'Expand all unlocked layers': 'expand_all',
        'Only expand full-image layers': 'expand_full_image',
        'Do not expand layers': 'expand_none',
    },
    'image_layer_scaling_behavior': {
        'Independent layer scaling': 'independent',
        'Scale merged, keep source layers': 'scale_merged_keep',
        'Scale merged, discard source layers': 'scale_merged_discard',
    },
}


class Cache(CacheKeys, Config):
    """Use the Config module's data sharing capabilities to cache temporary values."""

    # Defaults from released versions, so installs that never changed them follow the current default:
    PREVIOUS_DEFAULTS = {
        'scheduler': ['default'],
        'fill_tool_brush_pattern': [''],
        'draw_tool_brush_pattern': [''],
        'shape_tool_fill_pattern': ['']
    }

    def __init__(self, json_path: str) -> None:
        """Initialize the cache, registering expected value types."""
        super().__init__(CONFIG_DEFINITIONS, json_path)
        self._geometry_timer = QTimer()
        self._geometry_timer.setInterval(GEOMETRY_CHECK_INTERVAL)
        self._geometry_timer.timeout.connect(self._check_bounds)
        self._final_bounds: dict[QWidget, QRect] = {}
        self._last_bounds: dict[QWidget, QRect] = {}

    def _migrations(self) -> list[Callable[[dict[str, Any]], None]]:
        return super()._migrations() + [self._migrate_tool_labels, self._migrate_server_urls,
                                         self._migrate_option_labels, self._migrate_stop_on_exit]

    @staticmethod
    def _migrate_tool_labels(json_data: dict[str, Any]) -> None:
        """Migration from version 1 to 2: replaces saved tool labels with tool activation keys.

        Labels are translated, so a saved label only matched while the interface language stayed the same. Unknown
        values are dropped.
        """
        last_tool = json_data.get(CacheKeys.LAST_ACTIVE_TOOL)
        if last_tool is not None:
            if last_tool in _LEGACY_TOOL_LABELS:
                json_data[CacheKeys.LAST_ACTIVE_TOOL] = _LEGACY_TOOL_LABELS[last_tool]
            else:
                del json_data[CacheKeys.LAST_ACTIVE_TOOL]
        recent_tools = json_data.get(CacheKeys.RECENT_TOOLS)
        if isinstance(recent_tools, list):
            json_data[CacheKeys.RECENT_TOOLS] = [_LEGACY_TOOL_LABELS[label] for label in recent_tools
                                                 if label in _LEGACY_TOOL_LABELS]

    @staticmethod
    def _migrate_server_urls(json_data: dict[str, Any]) -> None:
        """Migration from version 2 to 3: moves the per-generator server URLs into `Cache.BACKENDS`.

        `migrate_server_urls` describes which URLs become entries. It makes no network calls.
        """
        migrate_server_urls(json_data, {'sd_comfyui_server_url': KIND_COMFYUI, 'sd_webui_server_url': KIND_WEBUI})

    def _migrate_option_labels(self, json_data: dict[str, Any]) -> None:
        """Migration from version 3 to 4: replaces saved English option labels with option identifiers."""
        self._rename_options(json_data, _LEGACY_OPTION_LABELS)

    @staticmethod
    def _migrate_stop_on_exit(json_data: dict[str, Any]) -> None:
        """Migration from version 4 to 5: deletes the removed "Stop on exit" switch from saved ComfyUI installs.

        IntraPaint always stops the processes it started when it quits.
        """
        remove_install_key(json_data, 'stop_on_exit')

    def close(self) -> None:
        """Discards pending saves and connections, as `Config.close` does, and stops restoring window bounds."""
        super().close()
        self._geometry_timer.stop()
        self._final_bounds.clear()
        self._last_bounds.clear()

    def apply_args(self, args: Namespace) -> None:
        """Loads expected parameters from command line arguments"""
        expected = {
            args.text: Cache.PROMPT,
            args.negative: Cache.NEGATIVE_PROMPT,
            args.num_batches: Cache.BATCH_COUNT,
            args.batch_size: Cache.BATCH_SIZE,
            args.cutn: Cache.CUTN
        }
        for arg_value, key in expected.items():
            if arg_value:
                self.set(key, arg_value)

    def tiling_in_effect(self) -> bool:
        """Returns whether generated images tile: the WebUI generator is connected and its tiling option is on."""
        return bool(self.get(Cache.WEBUI_TILING_AVAILABLE) and self.get(Cache.WEBUI_TILING))

    def limited_context_in_effect(self) -> bool:
        """Returns whether inpainting limits context to the selection. Read this, not
        `Cache.INPAINT_FULL_RES` alone, wherever the crop is drawn or applied.

        Tiling turns the crop off and leaves `Cache.INPAINT_FULL_RES` as the user set it. A crop's edges wrap only to
        each other, so a tiling crop never tiles with the image around it.
        """
        return bool(self.get(Cache.INPAINT_FULL_RES)) and not self.tiling_in_effect()

    def _check_bounds(self) -> None:
        to_clear = []
        to_update = []
        for widget, bounds in self._last_bounds.items():
            if widget.geometry() == bounds:
                to_clear.append(widget)
            else:
                to_update.append(widget)
        for widget in to_clear:
            widget.setGeometry(self._final_bounds[widget])
            del self._final_bounds[widget]
            del self._last_bounds[widget]
        for widget in to_update:
            self._last_bounds[widget] = QRect(widget.geometry())
        if len(self._last_bounds) == 0:
            self._geometry_timer.stop()
