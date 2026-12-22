"""Draw tool variant meant for erasing only."""
from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.brush_tool import BrushTool
from intrapaint.tools.qt_paint_brush_tool import QtPaintBrushTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.eraser_tool_panel import ERASER_STROKE_KEYS, EraserToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeKeys
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.eraser_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_ERASER_TOOL = f'{RESOURCES_DIR}/icons/tools/eraser_icon.svg'
LABEL_TEXT_ERASER_TOOL = _tr('Erase')
TOOLTIP_ERASER_TOOL = _tr('Erase image layer content')
CONTROL_HINT_DRAW_TOOL = _tr('{left_mouse_icon}: erase')


class EraserTool(QtPaintBrushTool):
    """Draw tool variant meant for erasing only."""

    HELP_ID = HelpIds.TOOL_ERASER

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        self._control_panel: Optional[EraserToolPanel] = None
        super().__init__(KeyConfig.ERASER_TOOL_KEY, LABEL_TEXT_ERASER_TOOL, TOOLTIP_ERASER_TOOL,
                         QIcon(ICON_PATH_ERASER_TOOL), image_stack, image_viewer, app_config, cache, key_config,
                         size_key=Cache.ERASER_TOOL_SIZE,
                         pressure_size_key=Cache.ERASER_TOOL_PRESSURE_SIZE, opacity_key=Cache.ERASER_TOOL_OPACITY,
                         pressure_opacity_key=Cache.ERASER_TOOL_PRESSURE_OPACITY,
                         hardness_key=Cache.ERASER_TOOL_HARDNESS, antialias_key=Cache.ERASER_TOOL_ANTIALIAS,
                         pressure_hardness_key=Cache.ERASER_TOOL_PRESSURE_HARDNESS)
        self.brush.eraser = True
        self.crosshair_variant = CrosshairVariant.ERASER

        cache.disconnect(self, Cache.LAST_BRUSH_COLOR)

    def quick_stroke_keys(self) -> Optional[StrokeKeys]:
        """Returns the fields the right-click card shows."""
        return ERASER_STROKE_KEYS

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns the brush control panel."""
        if self._control_panel is None:
            self._control_panel = EraserToolPanel(self.app_config, self.cache, self.key_config)
        return self._control_panel

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        control_hint_draw_tool = CONTROL_HINT_DRAW_TOOL.format(left_mouse_icon=left_button_hint_text(),
                                                               modifier_or_modifiers='{modifier_or_modifiers}')
        return BrushTool.join_hints(control_hint_draw_tool, BrushTool.quick_options_hint(),
                                    BrushTool.brush_control_hints(self.key_config),
                                   BrushTool.get_input_hint(self), separator='<br/>')
