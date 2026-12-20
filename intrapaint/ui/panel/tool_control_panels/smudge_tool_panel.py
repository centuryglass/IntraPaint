"""Control panel widget for the smudge tool."""
from typing import Optional

from PySide6.QtWidgets import QApplication, QCheckBox

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.input_fields.field_factory import create_control_widget
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeBlock, StrokeKeys, StrokeToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_preview import SmudgeStrokePreview

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.smudge_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STRENGTH_LABEL = _tr('Strength')
STRENGTH_TOOLTIP = _tr('How far the smudge carries color')
SAMPLE_MERGED_TOOLTIP = _tr('Smudge all visible layers combined. Paint on an empty layer to smudge without changing '
                            'the original. On a layer with content, the stroke copies other layers\' content into it. '
                            'The result matches the image only on a full-opacity layer with normal blending.')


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
    Strength, Sample merged beside the shared checkboxes, and a preview of smudging."""

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        sample_merged_checkbox = create_control_widget(cache, Cache.SMUDGE_TOOL_SAMPLE_MERGED)
        assert isinstance(sample_merged_checkbox, QCheckBox)
        sample_merged_checkbox.setToolTip(SAMPLE_MERGED_TOOLTIP)
        super().__init__(StrokeBlock(app_config, cache, key_config, **SMUDGE_STROKE_KEYS.block_kwargs(),
                                     antialias_key=Cache.SMUDGE_TOOL_ANTIALIAS,
                                     extra_checks=(sample_merged_checkbox,),
                                     preview=SmudgeStrokePreview(app_config, cache, Cache.SMUDGE_TOOL_BRUSH_SIZE,
                                                                 Cache.SMUDGE_TOOL_OPACITY,
                                                                 Cache.SMUDGE_TOOL_HARDNESS,
                                                                 Cache.SMUDGE_TOOL_ANTIALIAS)), cache)
