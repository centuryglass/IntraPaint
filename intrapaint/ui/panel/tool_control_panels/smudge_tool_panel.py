"""Control panel widget for the smudge tool."""
from typing import Optional

from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeBlock, StrokeKeys, StrokeToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_preview import SmudgeStrokePreview

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.smudge_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STRENGTH_LABEL = _tr('Strength')
STRENGTH_TOOLTIP = _tr('How far the smudge carries color')


# The fields the panel and the tool's quick stroke card share:
SMUDGE_STROKE_KEYS = StrokeKeys(size_key=Cache.SMUDGE_TOOL_BRUSH_SIZE,
                                pressure_size_key=Cache.SMUDGE_TOOL_PRESSURE_SIZE,
                                opacity_key=Cache.SMUDGE_TOOL_OPACITY,
                                opacity_label=STRENGTH_LABEL,
                                opacity_tooltip=STRENGTH_TOOLTIP,
                                pressure_opacity_key=Cache.SMUDGE_TOOL_PRESSURE_OPACITY,
                                hardness_key=Cache.SMUDGE_TOOL_HARDNESS,
                                pressure_hardness_key=Cache.SMUDGE_TOOL_PRESSURE_HARDNESS)


class SmudgeToolPanel(StrokeToolPanel):
    """Control panel widget for the smudge tool: the stroke block without a color row, with Opacity read as
    Strength, and a preview of smudging."""

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__(StrokeBlock(app_config, cache, key_config, **SMUDGE_STROKE_KEYS.block_kwargs(),
                                     antialias_key=Cache.SMUDGE_TOOL_ANTIALIAS,
                                     preview=SmudgeStrokePreview(app_config, cache, Cache.SMUDGE_TOOL_BRUSH_SIZE,
                                                                 Cache.SMUDGE_TOOL_OPACITY,
                                                                 Cache.SMUDGE_TOOL_HARDNESS,
                                                                 Cache.SMUDGE_TOOL_ANTIALIAS)), cache)
