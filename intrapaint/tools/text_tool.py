"""Add text to an image."""
from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QSizeF, QSize, QRect
from PySide6.QtGui import QIcon, QMouseEvent, Qt, QTransform, QCursor, QColor
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.image_stack_queries import top_layer_at_point
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.text_rect import TextRect
from intrapaint.tools.base_tool import BaseTool, ToolGroup
from intrapaint.ui.canvas_extras import CanvasExtraCategory
from intrapaint.ui.graphics_items.click_and_drag_selection import ClickAndDragSelection
from intrapaint.ui.graphics_items.layer_lock_alert_item import LayerLockAlertItem
from intrapaint.ui.graphics_items.placement_outline import PlacementOutline
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.panel.tool_control_panels.text_tool_panel import TextToolPanel, frozen_gradient
from intrapaint.undo_actions import UndoAction
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.geometry_utils import panel_position, transform_at_panel_position
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.text_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_TEXT_TOOL = f'{RESOURCES_DIR}/icons/tools/text_icon.svg'
MIN_DRAG_SIZE = 4

TEXT_LABEL = _tr('Text')
TEXT_TOOLTIP = _tr('Add text to a text layer')
TEXT_CONTROL_HINT = _tr('{left_mouse_icon}: select text layer<br/>{left_mouse_icon}, drag:'
                        ' create new layer or move active')


class TextTool(BaseTool):
    """Lets the user create and edit text layers."""

    TOOL_GROUP = ToolGroup.EDIT
    HELP_ID = HelpIds.TOOL_TEXT

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.TEXT_TOOL_KEY, TEXT_LABEL, TEXT_TOOLTIP, QIcon(ICON_PATH_TEXT_TOOL), cache,
                         key_config)
        self.cursor = QCursor(Qt.CursorShape.CrossCursor)
        scene = image_viewer.scene()
        assert scene is not None
        self._scene = scene
        self._control_panel = TextToolPanel(image_stack.undo_stack, image_viewer.hotkey_filter, app_config, cache,
                                            key_config)
        self._image_stack = image_stack
        self._image_viewer = image_viewer
        self._placement_outline = PlacementOutline(QPointF(), QSizeF(), image_stack.undo_stack)
        image_viewer.canvas_extras.register(self._placement_outline, CanvasExtraCategory.TOOL)
        self._placement_outline.setVisible(False)
        self._text_layer: Optional[TextLayer] = None
        self._selection_handler = ClickAndDragSelection(scene, key_config)
        self._dragging = False
        self._image_stack.active_layer_changed.connect(self._active_layer_change_slot)
        self._control_panel.set_image_size(image_stack.size)
        self._image_stack.size_changed.connect(self._control_panel.set_image_size)
        self._last_brush_color = cache.get_color(Cache.LAST_BRUSH_COLOR, QColor(Qt.GlobalColor.black))
        # The shared gradients when the tool was last deactivated, to tell which another tool changed:
        self._last_gradients = self._shared_gradients()

        def _use_fixed_aspect_ratio(modifiers: Qt.KeyboardModifier) -> None:
            self._placement_outline.preserve_aspect_ratio = self.key_config.modifier_held(
                KeyConfig.FIXED_ASPECT_MODIFIER, held_modifiers=modifiers)
        image_viewer.hotkey_filter.modifiers_changed.connect(_use_fixed_aspect_ratio)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        text_hint = TEXT_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
        return (f'{text_hint}<br/>{BaseTool.fixed_aspect_hint(self.key_config)}'
                f'<br/>{super().get_input_hint()}')

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        return self._control_panel

    def _active_layer_mouse_bounds(self) -> QRect:
        if self._text_layer is None:
            return QRect()
        return self._text_layer.transformed_bounds.adjusted(-10, -10, 10, 10)

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Updates text placement or selects a text layer on click."""
        assert event is not None
        if self._text_layer is not None:
            active_bounds = self._active_layer_mouse_bounds()
            if active_bounds.contains(image_coordinates):
                return False
        if event.buttons() == Qt.MouseButton.LeftButton:
            clicked_layer = top_layer_at_point(self._image_stack, image_coordinates)
            if isinstance(clicked_layer, TextLayer):
                self._connect_text_layer(clicked_layer)
                if clicked_layer.locked or clicked_layer.parent_locked:
                    LayerLockAlertItem(clicked_layer, self._image_viewer)
                return True
            self._dragging = True
            self._selection_handler.start_selection(image_coordinates)
        return False

    def mouse_move(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Updates text placement while dragging when a text layer is active."""
        assert event is not None
        if self._text_layer is not None:
            active_bounds = self._active_layer_mouse_bounds()
            if active_bounds.contains(image_coordinates) and not self._dragging:
                return False
        if event.buttons() == Qt.MouseButton.LeftButton and self._dragging:
            self._selection_handler.drag_to(image_coordinates)
            return True
        if self._dragging:
            self._selection_handler.end_selection(image_coordinates)
            self._dragging = False
            return True
        return False

    def mouse_release(self, _event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """If dragging, finish and create a new text layer."""
        if self._dragging:
            new_bounds = self._selection_handler.end_selection(image_coordinates).boundingRect().toAlignedRect()
            self._dragging = False
            if new_bounds.width() > MIN_DRAG_SIZE and new_bounds.height() > MIN_DRAG_SIZE:
                if self._text_layer is not None:
                    self._disconnect_text_layer()
                self._control_panel.offset = new_bounds.topLeft()
                text_rect = self._control_panel.text_rect
                text_rect.size = new_bounds.size()
                self._control_panel.text_rect = text_rect
                self._create_and_activate_text_layer(text_rect, new_bounds.topLeft())
            return True
        return False

    def _on_activate(self, restoring_after_delegation=False) -> None:
        """Called when the tool becomes active, implement to handle any setup that needs to be done."""
        active_layer = self._image_stack.active_layer
        brush_color = self.cache.get_color(Cache.LAST_BRUSH_COLOR, Qt.GlobalColor.black)
        # Read before connecting the layer, which writes the layer's gradients to the shared keys:
        text_gradient, background_gradient = self._shared_gradients()
        if isinstance(active_layer, TextLayer):
            self._connect_text_layer(active_layer)
            if restoring_after_delegation:
                text_rect = active_layer.text_rect
                if brush_color != self._last_brush_color:
                    text_rect.text_color = brush_color
                text_rect.background_color = self.cache.get_color(Cache.TEXT_BACKGROUND_COLOR, Qt.GlobalColor.white)
                if text_rect.text_gradient is not None and text_gradient != self._last_gradients[0]:
                    text_rect.text_gradient = frozen_gradient(self.cache, text_gradient)
                if text_rect.background_gradient is not None and background_gradient != self._last_gradients[1]:
                    text_rect.background_gradient = frozen_gradient(self.cache, background_gradient)
                self._control_panel.text_rect = text_rect
                active_layer.text_rect = text_rect
        self._last_brush_color = brush_color

    def _shared_gradients(self) -> tuple[str, str]:
        """Returns the serialized shared text and background gradients."""
        return self.cache.get(Cache.GRADIENT), self.cache.get(Cache.GRADIENT_SECONDARY)

    def _on_deactivate(self) -> None:
        """Called when the tool stops being active, implement to handle any cleanup that needs to be done."""
        self._last_gradients = self._shared_gradients()
        if self._text_layer is not None:
            self._disconnect_text_layer()
        if self._dragging:
            self._selection_handler.end_selection(QPoint())
            self._dragging = False

    def _connect_text_layer(self, layer: TextLayer) -> None:
        self._image_stack.undo_stack.end_gesture()
        if self._text_layer is not None:
            self._disconnect_text_layer()
        self._text_layer = layer
        if self._image_stack.active_layer != layer:
            self._image_stack.active_layer = layer
        text_rect = layer.text_rect
        self._control_panel.text_rect = text_rect
        self._control_panel.offset = self._layer_panel_position(layer)
        self._placement_outline.offset = layer.offset
        self._placement_outline.outline_size = QSizeF(text_rect.size)
        self._placement_outline.setTransform(layer.transform)
        self._placement_outline.setZValue(self._image_stack.selection_layer.z_value + 1)
        self._placement_outline.setVisible(True)
        self._connect_signals()
        self._control_panel.focus_text_input()
        self._layer_lock_change_slot(layer, layer.locked)

    def _disconnect_text_layer(self) -> None:
        self._image_stack.undo_stack.end_gesture()
        if self._text_layer is not None:
            self._disconnect_signals()
            self._text_layer = None
            text_rect = self._control_panel.text_rect
            text_rect.text = ''
            self._control_panel.text_rect = text_rect
            self._placement_outline.setVisible(False)

    def _disconnect_signals(self) -> None:
        if self._text_layer is not None:
            self._text_layer.lock_changed.disconnect(self._layer_lock_change_slot)
            self._text_layer.transform_changed.disconnect(self._layer_transform_change_slot)
            self._text_layer.size_changed.disconnect(self._layer_size_change_slot)
            self._text_layer.text_data_changed.disconnect(self._layer_text_data_change_slot)
        self._control_panel.text_rect_changed.disconnect(self._control_text_data_changed_slot)
        self._control_panel.offset_changed.disconnect(self._control_offset_changed_slot)
        self._placement_outline.placement_changed.disconnect(self._placement_outline_changed_slot)

    def _connect_signals(self):
        if self._text_layer is not None:
            self._text_layer.lock_changed.connect(self._layer_lock_change_slot)
            self._text_layer.transform_changed.connect(self._layer_transform_change_slot)
            self._text_layer.size_changed.connect(self._layer_size_change_slot)
            self._text_layer.text_data_changed.connect(self._layer_text_data_change_slot)
        self._control_panel.text_rect_changed.connect(self._control_text_data_changed_slot)
        self._control_panel.offset_changed.connect(self._control_offset_changed_slot)
        self._placement_outline.placement_changed.connect(self._placement_outline_changed_slot)

    def _create_and_activate_text_layer(self, layer_data: Optional[TextRect], offset: QPoint) -> None:
        with self._image_stack.undo_stack.combining_actions(UndoAction.TEXT_TOOL_CREATE_LAYER):
            text_layer = self._image_stack.create_text_layer(layer_data)
            text_layer.transform = QTransform.fromTranslate(offset.x(), offset.y())
            self._image_stack.activate_layer_as_undo_step(text_layer)
            self._connect_text_layer(text_layer)

    def _control_text_data_changed_slot(self, text_data: TextRect) -> None:
        if not self.is_active:
            return
        if self._text_layer is not None:
            self._image_stack.undo_stack.begin_gesture(UndoAction.TEXT_TOOL_EDIT)
            self._disconnect_signals()
            self._text_layer.text_rect = text_data
            self._placement_outline.outline_size = text_data.size
            self._control_panel.offset = self._layer_panel_position(self._text_layer)
            self._connect_signals()

    @staticmethod
    def _layer_panel_position(layer: TextLayer) -> QPoint:
        """Returns the layer position the panel's X/Y fields show, the layer's top-left corner in the scene."""
        return panel_position(layer.bounds, layer.transform).toPoint()

    def _control_offset_changed_slot(self, offset: QPoint) -> None:
        """Moves the layer's top-left corner to the panel's X/Y, changing only the axes that differ from the
           rounded values the panel shows."""
        if self._text_layer is not None and self.is_active:
            self._disconnect_signals()
            layer = self._text_layer
            position = panel_position(layer.bounds, layer.transform)
            shown_position = position.toPoint()
            if offset.x() != shown_position.x():
                position.setX(offset.x())
            if offset.y() != shown_position.y():
                position.setY(offset.y())
            new_transform = transform_at_panel_position(layer.bounds, layer.transform, position)
            if new_transform != layer.transform:
                layer.transform = new_transform
            self._placement_outline.setTransform(layer.transform)
            self._connect_signals()

    def _placement_outline_changed_slot(self, offset: QPointF, size: QSizeF) -> None:
        if not self.is_active:
            return
        assert self._text_layer is not None
        self._disconnect_signals()
        if offset != self._text_layer.offset:
            self._text_layer.offset = offset
        text_rect = self._control_panel.text_rect
        if text_rect.size != size.toSize():
            text_rect.scale_bounds_to_text = False
            text_rect.size = size.toSize()
            self._control_panel.text_rect = text_rect
            self._text_layer.text_rect = text_rect

            assert self._control_panel.text_rect.size == size.toSize()
            assert self._text_layer.text_rect.size == size.toSize()
        self._control_panel.offset = self._layer_panel_position(self._text_layer)
        self._connect_signals()

    def _layer_size_change_slot(self, layer: Layer, size: QSize) -> None:
        if layer != self._text_layer:
            layer.size_changed.disconnect(self._layer_size_change_slot)
            return
        if not self.is_active:
            return
        assert isinstance(layer, TextLayer)
        self._disconnect_signals()
        text_rect = self._control_panel.text_rect
        text_rect.size = size
        self._control_panel.text_rect = text_rect
        self._control_panel.offset = self._layer_panel_position(layer)
        self._placement_outline.outline_size = QSizeF(size)
        self._connect_signals()

    def _layer_text_data_change_slot(self, text_data: TextRect) -> None:
        """Loads text changes made outside the panel, such as undo and redo, into the panel and outline."""
        if not self.is_active:
            return
        self._disconnect_signals()
        self._control_panel.text_rect = text_data
        if self._text_layer is not None:
            self._control_panel.offset = self._layer_panel_position(self._text_layer)
        self._placement_outline.outline_size = QSizeF(text_data.size)
        self._connect_signals()

    def _layer_transform_change_slot(self, layer: TransformLayer, transform: QTransform) -> None:
        if layer != self._text_layer:
            layer.transform_changed.disconnect(self._layer_transform_change_slot)
            return
        if not self.is_active:
            return
        assert isinstance(layer, TextLayer)
        self._disconnect_signals()
        self._control_panel.offset = self._layer_panel_position(layer)
        self._placement_outline.setTransform(transform)
        self._connect_signals()

    def _layer_lock_change_slot(self, _layer: Layer, _locked: bool) -> None:
        if not self.is_active:
            return
        should_enable = self._text_layer is None or (not self._text_layer.locked and not self._text_layer.parent_locked)
        self._control_panel.setEnabled(should_enable)
        self._placement_outline.setEnabled(should_enable)
        self.set_disabled_cursor(not should_enable)

    def _active_layer_change_slot(self, active_layer: Layer) -> None:
        if active_layer == self._text_layer or not self.is_active:
            return
        if isinstance(active_layer, TextLayer):
            assert self.is_active
            self._connect_text_layer(active_layer)
        else:
            self._disconnect_text_layer()
