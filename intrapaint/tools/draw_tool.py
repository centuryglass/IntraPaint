"""Implements drawing controls using a minimal QPainter-based brush."""
from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.brush_tool import BrushTool
from intrapaint.tools.qt_paint_brush_tool import QtPaintBrushTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.draw_tool_panel import DRAW_STROKE_KEYS, DrawToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeKeys
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.shared_text import COLOR_PICK_HINT
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.draw_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_DRAW_TOOL = f'{RESOURCES_DIR}/icons/tools/pen_icon.svg'
LABEL_TEXT_DRAW_TOOL = _tr('Draw')
TOOLTIP_DRAW_TOOL = _tr('Draw into the image')
CONTROL_HINT_DRAW_TOOL = _tr('{left_mouse_icon}: draw')


class DrawTool(QtPaintBrushTool):
    """Implements brush controls using a minimal QPainter-based brush engine."""

    HELP_ID = HelpIds.TOOL_DRAW

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        self._control_panel: Optional[DrawToolPanel] = None
        super().__init__(KeyConfig.DRAW_TOOL_KEY, LABEL_TEXT_DRAW_TOOL, TOOLTIP_DRAW_TOOL, QIcon(ICON_PATH_DRAW_TOOL),
                         image_stack, image_viewer, app_config, cache, key_config,
                         size_key=Cache.DRAW_TOOL_BRUSH_SIZE,
                         pressure_size_key=Cache.DRAW_TOOL_PRESSURE_SIZE, opacity_key=Cache.DRAW_TOOL_OPACITY,
                         pressure_opacity_key=Cache.DRAW_TOOL_PRESSURE_OPACITY,
                         hardness_key=Cache.DRAW_TOOL_HARDNESS, pressure_hardness_key=Cache.DRAW_TOOL_PRESSURE_HARDNESS,
                         color_key=Cache.LAST_BRUSH_COLOR, pattern_key=Cache.DRAW_TOOL_BRUSH_PATTERN,
                         antialias_key=Cache.DRAW_TOOL_ANTIALIAS)
        self.crosshair_variant = CrosshairVariant.DRAW

    def quick_stroke_keys(self) -> Optional[StrokeKeys]:
        """Returns the fields the right-click card shows."""
        return DRAW_STROKE_KEYS

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        control_hint_draw_tool = CONTROL_HINT_DRAW_TOOL.format(left_mouse_icon=left_button_hint_text(),
                                                               modifier_or_modifiers='{modifier_or_modifiers}')
        eyedropper_hint = BaseTool.modifier_hint(self.key_config, KeyConfig.EYEDROPPER_OVERRIDE_MODIFIER,
                                                 COLOR_PICK_HINT)
        return BaseTool.join_hints(BaseTool.join_hints(control_hint_draw_tool, eyedropper_hint),
                                   BrushTool.quick_options_hint(), BrushTool.brush_control_hints(self.key_config),
                                   super().get_input_hint(), separator='<br/>')

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns the brush control panel."""
        if self._control_panel is None:
            self._control_panel = DrawToolPanel(self.app_config, self.cache, self.key_config)
            self._control_panel.hide()
        return self._control_panel
