"""Select or deselect polygonal areas."""
from typing import Optional

from PySide6.QtCore import Qt, QPoint, QPointF, QLineF, QEvent
from PySide6.QtGui import QKeySequence, QIcon, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.base_tool import BaseTool, ToolGroup
from intrapaint.tools.context_pin_dragger import ContextPinDragger, context_pin_control_hint
from intrapaint.ui.canvas_extras import CanvasExtraCategory
from intrapaint.ui.graphics_items.path_creation_item import PathCreationItem
from intrapaint.ui.graphics_items.temp_dashed_line_item import TempDashedLineItem
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.free_selection_panel import FreeSelectionPanel
from intrapaint.undo_actions import UndoAction
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.selection_mode import selection_mode_for_gesture, stored_selection_mode
from intrapaint.util.visual.key_hint_text import rich_text_key_hints
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.free_selection_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_FREE_SELECT_TOOL = f'{RESOURCES_DIR}/icons/tools/free_selection_icon.svg'

FREE_SELECTION_LABEL = _tr('Free selection')
FREE_SELECTION_TOOLTIP = _tr('Select or deselect polygonal areas')
FREE_SELECTION_CONTROL_HINT = _tr('{left_mouse_icon}: add or move point<br/>{enter_key}'
                                  ' or {left_mouse_icon}+first point: finish selection<br/>'
                                  '{escape_key}: cancel selection')


class FreeSelectionTool(BaseTool):
    """Select or deselect polygonal areas."""

    TOOL_GROUP = ToolGroup.SELECTION
    HELP_ID = HelpIds.TOOL_FREE_SELECTION
    # Selection tools also drag context pins, which are generation area markers:
    CANVAS_EXTRAS = frozenset({CanvasExtraCategory.SELECTION, CanvasExtraCategory.GENERATION_AREA})

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.FREE_SELECTION_TOOL_KEY, FREE_SELECTION_LABEL, FREE_SELECTION_TOOLTIP,
                         QIcon(ICON_PATH_FREE_SELECT_TOOL), cache, key_config)
        scene = image_viewer.scene()
        assert scene is not None
        self._scene = scene
        self._image_stack = image_stack
        hotkey_filter = image_viewer.hotkey_filter
        self._control_panel = FreeSelectionPanel(image_stack.selection_layer, image_stack.context_pins, self,
                                                 hotkey_filter, app_config, cache, key_config)
        self._pin_dragger = ContextPinDragger(image_stack, image_viewer, cache)
        self._path_item = PathCreationItem(self._scene, image_stack.undo_stack, app_config)
        self._preview_line = TempDashedLineItem(scene, app_config)
        image_viewer.canvas_extras.register(self._path_item, CanvasExtraCategory.TOOL)
        image_viewer.canvas_extras.register(self._preview_line, CanvasExtraCategory.TOOL)

        def _close_on_enter() -> bool:
            if not self.is_active or self._path_item.count < 3:
                return False
            self._close_and_select()
            return True
        hotkey_filter.register_keybinding('FreeSelectionTool._close_on_enter', _close_on_enter,
                                          QKeySequence(Qt.Key.Key_Enter, Qt.Key.Key_Return))

        def _cancel_on_escape() -> bool:
            if not self.is_active or self._path_item.count == 0:
                return False
            self._preview_line.set_line(QLineF())
            self._preview_line.setVisible(False)
            self._path_item.clear_points()
            return True
        hotkey_filter.register_keybinding(f'FreeSelectionTool_{id(self)}_cancel_on_escape', _cancel_on_escape,
                                          QKeySequence(Qt.Key.Key_Escape))

        self._path_item.first_handle_clicked.connect(self._first_handle_click_slot)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        selection_hint = (FREE_SELECTION_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text(),
                                                             escape_key=rich_text_key_hints('Esc'),
                                                             enter_key=rich_text_key_hints('Enter'))
                          + context_pin_control_hint(self.cache, '<br/>'))
        return f'{selection_hint}<br/>{super().get_input_hint()}'

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        return self._control_panel

    def _close_and_select(self) -> None:
        """Clears the polygon and combines its area with the selection using the selection mode, as one undo step that
           restores the open polygon.

        The add and subtract modifiers held when the polygon closes override the stored mode.
        """
        polygon = self._path_item.get_path()
        if polygon is None:
            return
        self._preview_line.set_line(QLineF())
        self._preview_line.setVisible(False)
        mode = selection_mode_for_gesture(self.key_config, stored_selection_mode(self.cache))
        layer = self._image_stack.selection_layer
        layer_pos = layer.transformed_bounds.topLeft()
        bounds = polygon.boundingRect().toAlignedRect()
        bounds.translate(-layer_pos.x(), -layer_pos.y())
        bounds = bounds.intersected(layer.bounds)
        with self._image_stack.undo_stack.combining_actions(UndoAction.FREE_SELECTION):
            self._path_item.clear_points()
            if bounds.isEmpty() and mode.keeps_unrelated_content:
                return
            path = QPainterPath()
            path.addPolygon(polygon)
            layer.compose_path(path.translated(-layer_pos.x(), -layer_pos.y()), mode)

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Add a polygon point on left-click, or start a context pin drag on right-click."""
        assert event is not None
        if event.buttons() == Qt.MouseButton.RightButton:
            return self._pin_dragger.press(event, image_coordinates)
        point_idx = self._path_item.get_point_index(QPointF(image_coordinates))
        if event.buttons() == Qt.MouseButton.LeftButton and point_idx == 0 and self._path_item.count > 2:
            self._close_and_select()
            return True
        if event.buttons() == Qt.MouseButton.LeftButton and point_idx is None:
            self._path_item.add_point(QPointF(image_coordinates))
            self._preview_line.setVisible(True)
            self._preview_line.set_line(QLineF(QPointF(image_coordinates), QPointF(image_coordinates)))
            return True
        return False

    def mouse_move(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Continue a context pin drag, or move the line preview if at least one point has been added."""
        if self._pin_dragger.move(event, image_coordinates):
            return True
        if self._path_item.count > 0:
            line = QLineF(self._path_item.last_point(), QPointF(image_coordinates))
            self._preview_line.set_line(line)
            return True
        return False

    def mouse_release(self, _event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Finish a context pin drag."""
        return self._pin_dragger.release(image_coordinates)

    def mouse_enter(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Show the line preview on enter if selecting."""
        if self._path_item.count > 0:
            self._preview_line.setVisible(True)
            return True
        return False

    def mouse_exit(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Hide the line preview on exit."""
        self._preview_line.set_line(QLineF())
        self._preview_line.setVisible(False)
        return True

    def _on_activate(self, restoring_after_delegation=False) -> None:
        self._path_item.setVisible(True)

    def _on_deactivate(self) -> None:
        self._pin_dragger.finish()
        self._path_item.setVisible(False)
        self._preview_line.setVisible(False)

    def _first_handle_click_slot(self) -> None:
        if self._path_item.count > 2:
            self._close_and_select()
