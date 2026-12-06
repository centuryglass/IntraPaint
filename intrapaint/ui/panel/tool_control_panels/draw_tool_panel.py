"""Control panel for the basic drawing tool."""
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeBlock, StrokeKeys, StrokeToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_preview import DrawStrokePreview


# The fields the panel and the tool's quick stroke card share:
DRAW_STROKE_KEYS = StrokeKeys(size_key=Cache.DRAW_TOOL_BRUSH_SIZE,
                              pressure_size_key=Cache.DRAW_TOOL_PRESSURE_SIZE,
                              opacity_key=Cache.DRAW_TOOL_OPACITY,
                              pressure_opacity_key=Cache.DRAW_TOOL_PRESSURE_OPACITY,
                              hardness_key=Cache.DRAW_TOOL_HARDNESS,
                              pressure_hardness_key=Cache.DRAW_TOOL_PRESSURE_HARDNESS,
                              color_key=Cache.LAST_BRUSH_COLOR)


class DrawToolPanel(StrokeToolPanel):
    """Control panel for the basic drawing tool: the stroke block with the color pair and Pattern."""

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__(StrokeBlock(app_config, cache, key_config, **DRAW_STROKE_KEYS.block_kwargs(),
                                     pattern_key=Cache.DRAW_TOOL_BRUSH_PATTERN,
                                     antialias_key=Cache.DRAW_TOOL_ANTIALIAS,
                                     preview=DrawStrokePreview(app_config, cache, Cache.DRAW_TOOL_BRUSH_SIZE,
                                                               Cache.DRAW_TOOL_OPACITY, Cache.DRAW_TOOL_HARDNESS,
                                                               Cache.LAST_BRUSH_COLOR, Cache.DRAW_TOOL_BRUSH_PATTERN,
                                                               Cache.DRAW_TOOL_ANTIALIAS)), cache)
