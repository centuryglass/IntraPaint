"""Control panel for the basic eraser tool."""
from typing import Optional

from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeBlock, StrokeKeys, StrokeToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_preview import EraseStrokePreview

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.eraser_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


# Matches the Size field in every other stroke block, so it stays put when switching tools:
_SIZE_LABEL = _tr('Size')


# The fields the panel and the tool's quick stroke card share:
ERASER_STROKE_KEYS = StrokeKeys(size_key=Cache.ERASER_TOOL_SIZE,
                                size_label=_SIZE_LABEL,
                                pressure_size_key=Cache.ERASER_TOOL_PRESSURE_SIZE,
                                opacity_key=Cache.ERASER_TOOL_OPACITY,
                                pressure_opacity_key=Cache.ERASER_TOOL_PRESSURE_OPACITY,
                                hardness_key=Cache.ERASER_TOOL_HARDNESS,
                                pressure_hardness_key=Cache.ERASER_TOOL_PRESSURE_HARDNESS)


class EraserToolPanel(StrokeToolPanel):
    """Control panel for the eraser tool: the stroke block without a color row, and a preview of erasing."""

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__(StrokeBlock(app_config, cache, key_config, **ERASER_STROKE_KEYS.block_kwargs(),
                                     antialias_key=Cache.ERASER_TOOL_ANTIALIAS,
                                     preview=EraseStrokePreview(app_config, cache, Cache.ERASER_TOOL_SIZE,
                                                                Cache.ERASER_TOOL_OPACITY, Cache.ERASER_TOOL_HARDNESS,
                                                                Cache.ERASER_TOOL_ANTIALIAS)), cache)
