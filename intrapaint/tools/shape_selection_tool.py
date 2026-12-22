"""Select or deselect rectangular or ellipsoid areas."""
from typing import Optional

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QIcon, QColor, QBrush, QPainterPath, QPolygonF, QMouseEvent
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.base_tool import BaseTool, ToolGroup
from intrapaint.tools.context_pin_dragger import ContextPinDragger, context_pin_control_hint
from intrapaint.tools.shape_drag_tool import ShapeDragTool
from intrapaint.ui.canvas_extras import CanvasExtraCategory
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.shape_selection_panel import ShapeSelectionPanel
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.selection_mode import SelectionMode, selection_mode_for_gesture, stored_selection_mode
from intrapaint.util.visual.shape_mode import ShapeMode
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.shape_selection_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_SHAPE_SELECT_TOOL = f'{RESOURCES_DIR}/icons/tools/shape_selection_icon.svg'

SHAPE_SELECTION_LABEL = _tr('Rectangle/Ellipse selection')
SHAPE_SELECTION_TOOLTIP = _tr('Select or deselect rectangles or ellipses')
SHAPE_SELECTION_CONTROL_HINT = _tr('{left_mouse_icon}, drag: select')

ERASING_COLOR = Qt.GlobalColor.white


class ShapeSelectionTool(ShapeDragTool):
    """Select or deselect rectangular or ellipsoid areas."""

    TOOL_GROUP = ToolGroup.SELECTION
    HELP_ID = HelpIds.TOOL_SHAPE_SELECTION
    # Selection tools also drag context pins, which are generation area markers:
    CANVAS_EXTRAS = frozenset({CanvasExtraCategory.SELECTION, CanvasExtraCategory.GENERATION_AREA})

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.SHAPE_SELECTION_TOOL_KEY, SHAPE_SELECTION_LABEL, SHAPE_SELECTION_TOOLTIP,
                         QIcon(ICON_PATH_SHAPE_SELECT_TOOL), image_viewer, cache, key_config)
        self._image_stack = image_stack
        self._control_panel = ShapeSelectionPanel(image_stack.selection_layer, image_stack.context_pins, self,
                                                  image_viewer.hotkey_filter, app_config, cache, key_config)
        self._pin_dragger = ContextPinDragger(image_stack, image_viewer, cache)
        # The fixed aspect and selection add modifiers share Shift by default, and the press reads it as add:
        self._selection_handler.aspect_modifier_needs_fresh_press = True
        self._gesture_mode = SelectionMode.ADD
        self._icon = QIcon(ICON_PATH_SHAPE_SELECT_TOOL)
        self._color = QColor()
        self._selection_brush = QBrush(QColor(), Qt.BrushStyle.Dense5Pattern)
        self._erasing_brush = QBrush(ERASING_COLOR, Qt.BrushStyle.DiagCrossPattern)

        def _update_mode(mode_str: str) -> None:
            try:
                mode = ShapeMode.from_text(mode_str)
                self._selection_handler.mode = mode
            except KeyError:
                pass
        self._control_panel.tool_mode_changed.connect(_update_mode)

        def _update_color(color_str: str) -> None:
            self._color = QColor(color_str)
            self._color.setAlpha(255)
            self._selection_brush.setColor(self._color)
        _update_color(app_config.get(AppConfig.SELECTION_COLOR))
        app_config.connect(self, AppConfig.SELECTION_COLOR, _update_color)

        def _update_fixed_aspect(fixed_aspect: bool) -> None:
            self._selection_handler.set_aspect_ratio(1.0 if fixed_aspect else None)
        _update_fixed_aspect(cache.get(Cache.SHAPE_SELECTION_FIXED_ASPECT))
        cache.connect(self, Cache.SHAPE_SELECTION_FIXED_ASPECT, _update_fixed_aspect)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        shape_selection_hint = (SHAPE_SELECTION_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
                                + context_pin_control_hint(self.cache, ' - '))
        fixed_aspect_hint = BaseTool.fixed_aspect_hint(self.key_config)
        if fixed_aspect_hint:
            shape_selection_hint = f'{shape_selection_hint}, {fixed_aspect_hint}'
        return f'{shape_selection_hint}<br/>{super().get_input_hint()}'

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        return self._control_panel

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Starts a selection drag on left-click, or a context pin drag on right-click."""
        if event is not None and event.buttons() == Qt.MouseButton.RightButton:
            return self._pin_dragger.press(event, image_coordinates)
        return super().mouse_click(event, image_coordinates)

    def mouse_move(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Continues a context pin drag or selection drag."""
        if self._pin_dragger.move(event, image_coordinates):
            return True
        return super().mouse_move(event, image_coordinates)

    def mouse_release(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Finishes a context pin drag or selection drag."""
        if self._pin_dragger.release(image_coordinates):
            return True
        return super().mouse_release(event, image_coordinates)

    def _on_deactivate(self) -> None:
        self._pin_dragger.finish()
        super()._on_deactivate()

    def _prepare_drag(self) -> None:
        """Reads the selection mode for the drag, with the modifiers held at the press."""
        self._gesture_mode = selection_mode_for_gesture(self.key_config, stored_selection_mode(self.cache))
        subtracting = self._gesture_mode == SelectionMode.SUBTRACT
        self._selection_handler.set_brush(self._erasing_brush if subtracting else self._selection_brush)

    def _finish_drag(self, shape: QPolygonF) -> None:
        """Combines the dragged shape with the selection, using the mode read at the press."""
        mode = self._gesture_mode
        if mode.keeps_unrelated_content and not self._image_stack.merged_layer_bounds.intersects(
                shape.boundingRect().toAlignedRect()):
            return
        selection_layer = self._image_stack.selection_layer
        shape.translate(-selection_layer.position)
        path = QPainterPath()
        path.addPolygon(shape)
        selection_layer.compose_path(path, mode)
