"""Implements brush controls using a MyPaint surface."""
import logging
import os
from typing import Optional

from PySide6.QtGui import QColor, QIcon, Qt
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config_entry import RangeKey
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.brush.mypaint_layer_brush import MyPaintLayerBrush
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.mypaint.mypaint_brush import MyPaintBrush
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.brush_tool import BrushTool
from intrapaint.ui.brush_crosshair import CrosshairVariant
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.mypaint_brush_tool_panel import MYPAINT_STROKE_KEYS, MyPaintBrushToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeKeys
from intrapaint.ui.widget.quick_stroke_card import QuickStrokeCard
from intrapaint.util.shared_constants import RESOURCE_ROOT, RESOURCES_DIR
from intrapaint.util.shared_text import COLOR_PICK_HINT
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.mypaint_brush_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_MYPAINT_BRUSH_TOOL = f'{RESOURCES_DIR}/icons/tools/brush_icon.svg'
BRUSH_LABEL = _tr('Brush')
BRUSH_TOOLTIP = _tr('Paint into the image')
BRUSH_CONTROL_HINT = _tr('{left_mouse_icon}: draw')


class MyPaintBrushTool(BrushTool):
    """Implements brush controls using a MyPaint surface."""

    HELP_ID = HelpIds.TOOL_BRUSH

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig, size_key: Optional[str] = None) -> None:
        super().__init__(KeyConfig.BRUSH_TOOL_KEY, BRUSH_LABEL, BRUSH_TOOLTIP, QIcon(ICON_PATH_MYPAINT_BRUSH_TOOL),
                         image_stack, image_viewer, app_config, cache, key_config, MyPaintLayerBrush())
        self._size_key = Cache.PAINT_TOOL_BRUSH_SIZE if size_key is None else size_key
        self._control_panel: Optional[MyPaintBrushToolPanel] = None
        self._active = False
        self._drawing = False
        self.crosshair_variant = CrosshairVariant.BRUSH

        # Load brush and size from cache
        self.brush_path = cache.get(Cache.MYPAINT_BRUSH)
        self.brush_size = cache.get(self._size_key)
        self.brush_color = cache.get_color(Cache.LAST_BRUSH_COLOR, Qt.GlobalColor.black)

        def apply_brush_size(size: int) -> None:
            """Sync brush and cursor size with cached values."""
            self._brush.brush_size = size
            self.update_brush_cursor()
        cache.connect(self, self._size_key, apply_brush_size)

        def set_brush_color(color_str: str) -> None:
            """Sync brush color with the cached value."""
            color = QColor(color_str)
            self.brush_color = color
        cache.connect(self, Cache.LAST_BRUSH_COLOR, set_brush_color)

        def set_active_brush(new_brush_path: str) -> None:
            """Update the active MyPaint brush when it changes in cache."""
            self.brush_path = new_brush_path
            if self._control_panel is not None:
                self._control_panel.refresh_dynamics()
        cache.connect(self, Cache.MYPAINT_BRUSH, set_active_brush)
        self.update_brush_cursor()

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        brush_hint = BRUSH_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
        eyedropper_hint = BaseTool.modifier_hint(self.key_config, KeyConfig.EYEDROPPER_OVERRIDE_MODIFIER,
                                                 COLOR_PICK_HINT)
        return BaseTool.join_hints(BaseTool.join_hints(brush_hint, eyedropper_hint), BrushTool.quick_options_hint(),
                                   BrushTool.brush_control_hints(self.key_config), super().get_input_hint(),
                                   separator='<br/>')

    def quick_stroke_keys(self) -> Optional[StrokeKeys]:
        """Returns the fields the right-click card shows."""
        return MYPAINT_STROKE_KEYS

    def _create_quick_card(self, keys: StrokeKeys) -> QuickStrokeCard:
        """Adds the favorite brushes, read through the control panel's brush library so the brush folders are scanned
           once."""
        panel = self.get_control_panel()
        assert isinstance(panel, MyPaintBrushToolPanel)
        return QuickStrokeCard(self._image_viewer, keys, self.get_icon(), self.label, self.app_config, self.cache,
                               self.key_config, panel.brush_panel.library)

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns the brush control panel."""
        if self._control_panel is None:
            self._control_panel = MyPaintBrushToolPanel(self.mypaint_brush, self.app_config, self.cache,
                                                        self.key_config)
        return self._control_panel

    @property
    def mypaint_brush(self) -> MyPaintBrush:
        """Returns the MyPaint brush whose settings the control panel edits."""
        brush = self.brush
        assert isinstance(brush, MyPaintLayerBrush)
        return brush.brush

    @property
    def brush_path(self) -> Optional[str]:
        """Gets the active brush file path, if any."""
        brush = self.brush
        assert isinstance(brush, MyPaintLayerBrush)
        return brush.brush_path

    @brush_path.setter
    def brush_path(self, new_path: str) -> None:
        """Updates the active brush size."""
        brush = self.brush
        assert isinstance(brush, MyPaintLayerBrush)
        if not new_path:
            return  # No brush selected yet (the default), so there's nothing to load.
        try:
            if not os.path.isfile(new_path):
                resource_path = f'{RESOURCE_ROOT}/{new_path}'
                if os.path.isfile(resource_path):
                    new_path = resource_path
                else:
                    logger.warning(f'Brush file {new_path} does not exist, not even at {resource_path}')
                    return
            brush.brush_path = new_path
        except (OSError, RuntimeError) as err:
            logger.error(f'loading brush {new_path} failed', err)

    def set_brush_size(self, new_size: int) -> None:
        """Update the brush size."""
        new_size = min(new_size, self.cache.get(Cache.PAINT_TOOL_BRUSH_SIZE, RangeKey.MAX))
        super().set_brush_size(new_size)
        self.cache.set(Cache.PAINT_TOOL_BRUSH_SIZE, max(1, new_size))
