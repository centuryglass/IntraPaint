"""Samples colors within the image, setting brush color."""
from typing import Optional

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QIcon, QCursor, QMouseEvent
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.controller import color_controller
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.image_stack_queries import image_stack_color_at_point
from intrapaint.tools.base_tool import BaseTool
from intrapaint.ui.panel.color_panel import ColorControlPanel
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text, right_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.eyedropper_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_EYEDROPPER_TOOL = f'{RESOURCES_DIR}/icons/tools/eyedropper_icon.svg'
CURSOR_PATH_EYEDROPPER_TOOL = f'{RESOURCES_DIR}/cursors/eyedropper_cursor.svg'
CURSOR_SIZE = 50

EYEDROPPER_LABEL = _tr('Color picker')
EYEDROPPER_TOOLTIP = _tr('Select a brush or background color')
EYEDROPPER_CONTROL_HINT = _tr('{left_mouse_icon}: pick color - {right_mouse_icon}: pick background color - ')


class EyedropperTool(BaseTool):
    """Lets the user select colors from the scene or pick a color."""

    HELP_ID = HelpIds.TOOL_EYEDROPPER

    def __init__(self, image_stack: ImageStack, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.EYEDROPPER_TOOL_KEY, EYEDROPPER_LABEL, EYEDROPPER_TOOLTIP,
                         QIcon(ICON_PATH_EYEDROPPER_TOOL), cache, key_config)
        self._image_stack = image_stack
        self._app_config = ConfigRef(app_config)
        self._control_panel: Optional[ColorControlPanel] = None
        cursor_icon = self.load_cursor_icon(CURSOR_PATH_EYEDROPPER_TOOL)
        cursor_pixmap = cursor_icon.pixmap(CURSOR_SIZE, CURSOR_SIZE)
        self.cursor = QCursor(cursor_pixmap, 0, round(cursor_pixmap.height() / cursor_pixmap.devicePixelRatio()))

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        eyedropper_hint = EYEDROPPER_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text(),
                                                       right_mouse_icon=right_button_hint_text())
        return f'{eyedropper_hint}</br>{super().get_input_hint()}'

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        if self._control_panel is not None:
            return self._control_panel
        self._control_panel = ColorControlPanel(self._app_config(), self.cache, self.key_config)
        return self._control_panel

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Copy the color under the mouse to the foreground on left-click, or the background on right-click."""
        assert event is not None
        if event.buttons() == Qt.MouseButton.LeftButton:
            color_controller.set_foreground(self.cache,
                                            image_stack_color_at_point(self._image_stack, image_coordinates))
            return True
        if event.buttons() == Qt.MouseButton.RightButton:
            color_controller.set_background(self.cache,
                                            image_stack_color_at_point(self._image_stack, image_coordinates))
            return True
        return False
