"""
Basic interface for tools that interact with image data.

Supports the following:
- Consumes key and mouse events with scene coordinates, use them to make arbitrary changes.
- Provide a tool panel widget with UI controls.
- Override the cursor when over the image viewer.
"""
import os
from enum import IntEnum
from typing import Optional

from PySide6.QtCore import QObject, Signal, QPoint, QEvent, Qt
from PySide6.QtGui import QCursor, QMouseEvent, QTabletEvent, QWheelEvent, QIcon
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.ui.canvas_extras import CanvasExtraCategory
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.util.shared_constants import DEBUG_CURSOR_ENV_VAR
from intrapaint.util.shared_text import (ERROR_MESSAGE_LAYER_NONE, ERROR_MESSAGE_LAYER_LOCKED,
                                  ERROR_MESSAGE_LAYER_GROUP_LOCKED, ERROR_MESSAGE_LAYER_HIDDEN,
                                  ERROR_MESSAGE_LAYER_GROUP_HIDDEN, ERROR_MESSAGE_EMPTY_MASK, ERROR_TITLE_EDIT_FAILED,
                                  LOCK_ERROR_MESSAGES)
from intrapaint.util.visual.key_hint_text import rich_text_key_hints
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text, middle_button_hint_text, \
    vertical_scroll_hint_text
from intrapaint.util.rich_text import rich_text_format

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.base_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


PAN_HINT = _tr('{pan_key}+{left_mouse_icon} or {middle_mouse_icon}, drag: pan view')
MIDDLE_PAN_HINT = _tr('{middle_mouse_icon}, drag: pan view')
ZOOM_HINT = _tr('{v_scroll_icon}: zoom')
FIXED_ASPECT_HINT = _tr('{modifier_or_modifiers}: Fixed aspect ratio')
DEBUG_CURSOR_FILE_PREFIX = 'debug_'


class ToolGroup(IntEnum):
    """The tool panel's button groups, in the order the panel shows them."""
    PAINT = 0
    EDIT = 1
    SELECTION = 2
    GENERATION = 3


# noinspection PyMethodMayBeStatic
class BaseTool(QObject):
    """
    Basic interface for tools that interact with image data.

    To extend:
    ----------
    1. Implement get_icon, get_label_text, and get_tooltip_text to provide descriptive information.

    2. If needed, implement on_activate to handle setup tasks and on_deactivate to handle cleanup tasks.

    3.  Implement all needed event handling functions, probably by acting on the ImageStack. All event handling
       functions receive the associated QEvent and the associated set of image coordinates if relevant. Event handlers
       should return True if the event was consumed, False if any default event handling should still take effect.
       Event handlers may be called without a QEvent to trigger their behavior manually.

    4.  If needed, override get_control_panel to return a QWidget with a UI for adjusting tool properties or reporting
       tool information.

    5.  If the tool should change the cursor, use `tool.cursor = cursor` to change the cursor when the tool is active
       and the pointer is over the image.  Use `tool.cursor = None` to go back to using the default cursor with the
       tool.

    To integrate:
    -------------
    1. Prepare an image display component with mouse tracking, make sure it provides a way to convert widget
       coordinates to image coordinates.

    2. Use get_icon, get_label_text, and get_tooltip text to represent the tool in the UI.

    3. When a tool enters active use, do the following:
       - Set tool.is_active = True
       - Display the widget returned by get_control_panel (if not None) somewhere in the UI.
       - Set the image widget cursor to tool cursor, if not None.
       - Connect to the cursor_change signal to handle cursor updates.

    4. When applying cursors, use the default cursor if the cursor is None.

    5. When the image display component receives QEvents, calculate the associated image coordinates if relevant and
       call the associated BaseTool event function. To support, MouseEnter and MouseExit, use the mouse events to flag
       whether the cursor is over the image and keep track of when that flag changes. If the event function returns
       True, the image widget shouldn't do anything else with that event.

    6. When a tool exits active use, set tool.is_active=False and disconnect from the cursor_changed signal.
    """

    cursor_change = Signal()

    # The tool panel groups buttons by this, keeping the order tools were added within a group:
    TOOL_GROUP = ToolGroup.PAINT
    # The help ID of the tool's reference entry, which every button or menu entry that selects the tool shares:
    HELP_ID: Optional[str] = None
    # Canvas extras categories that stay shown in hide mode while this tool is active, besides those every tool gets
    # from `canvas_extras`:
    CANVAS_EXTRAS: frozenset[CanvasExtraCategory] = frozenset()

    def __init__(self, activation_config_key: str, label_text: str, tooltip_text: str, icon: QIcon, cache: Cache,
                 key_config: KeyConfig, enable_selection_restrictions: bool = True) -> None:
        super().__init__()
        self._cache = ConfigRef(cache)
        self._key_config = ConfigRef(key_config)
        self._activation_config_key = activation_config_key
        self._cursor: Optional[QCursor] = None
        self._saved_cursor: Optional[QCursor] = None
        self._disabled_cursor = QCursor(Qt.CursorShape.ForbiddenCursor)
        self._active = False
        self._label_text = label_text
        self._tooltip_text = tooltip_text
        self._icon = icon
        self._enable_selection_restrictions = enable_selection_restrictions

    @property
    def cache(self) -> Cache:
        """Returns the saved editor state this tool reads and writes."""
        return self._cache()

    @property
    def key_config(self) -> KeyConfig:
        """Returns the keybindings this tool reads."""
        return self._key_config()

    @staticmethod
    def modifier_hint(key_config: KeyConfig, modifier_key: str, modifier_hint_str: str) -> str:
        """Returns a hint string with a config-defined modifier inserted, or the empty string if the modifier is not
           defined."""
        assert '{modifier_or_modifiers}' in modifier_hint_str
        if key_config.get_modifier(modifier_key) == Qt.KeyboardModifier.NoModifier:
            return ''
        modifier = key_config.get(modifier_key)
        modifier = rich_text_key_hints(modifier)
        return modifier_hint_str.format(modifier_or_modifiers=modifier)

    @staticmethod
    def join_hints(*hints: str, separator: str = ' - ') -> str:
        """Joins the non-empty hints with a separator, so an unbound modifier's empty hint leaves no stray separator.
        Pass `separator='<br/>'` to stack hints on separate lines."""
        return separator.join(hint for hint in hints if hint != '')

    @staticmethod
    def fixed_aspect_hint(key_config: KeyConfig) -> str:
        """Returns the hint for the fixed aspect ratio key, if set"""
        return BaseTool.modifier_hint(key_config, KeyConfig.FIXED_ASPECT_MODIFIER, FIXED_ASPECT_HINT)

    @staticmethod
    def load_cursor_icon(cursor_path: str) -> QIcon:
        """Loads a cursor image file as a QIcon, using the debug path if the appropriate env var is set."""
        if DEBUG_CURSOR_ENV_VAR in os.environ and os.environ[DEBUG_CURSOR_ENV_VAR]:
            cursor_dir = os.path.dirname(cursor_path)
            cursor_file = os.path.basename(cursor_path)
            cursor_path = os.path.join(cursor_dir, DEBUG_CURSOR_FILE_PREFIX + cursor_file)
        return QIcon(cursor_path)

    @property
    def cursor(self) -> Optional[QCursor]:
        """Returns the active tool cursor."""
        return self._cursor

    @cursor.setter
    def cursor(self, new_cursor: Optional[QCursor]) -> None:
        """Sets the active tool cursor."""
        if self._cursor != self._disabled_cursor:
            self._cursor = new_cursor
            if self.is_active:
                self.cursor_change.emit()
        else:
            self._saved_cursor = new_cursor

    @property
    def cursor_disabled(self) -> bool:
        """Returns whether the tool is showing the cursor that indicates input is disabled."""
        return self._cursor == self._disabled_cursor

    def set_disabled_cursor(self, use_disabled_cursor: bool) -> None:
        """Sets or removes a cursor indicating that input is disabled."""
        if use_disabled_cursor == (self._cursor == self._disabled_cursor):
            return
        if use_disabled_cursor:
            self._saved_cursor = self._cursor
            self._cursor = self._disabled_cursor
        else:
            self._cursor = self._saved_cursor
            self._saved_cursor = None
        if self.is_active:
            self.cursor_change.emit()

    def canvas_extras(self) -> frozenset[CanvasExtraCategory]:
        """Returns the canvas extras categories this tool needs shown in hide mode: `CANVAS_EXTRAS`, `TOOL`, and
        `SELECTION` while `Cache.PAINT_SELECTION_ONLY` limits this tool to the selection."""
        categories = {*self.CANVAS_EXTRAS, CanvasExtraCategory.TOOL}
        if self._enable_selection_restrictions and self.cache.get(Cache.PAINT_SELECTION_ONLY):
            categories.add(CanvasExtraCategory.SELECTION)
        return frozenset(categories)

    @property
    def is_active(self) -> bool:
        """Returns whether this tool is currently marked as active."""
        return self._active

    @is_active.setter
    def is_active(self, active: bool) -> None:
        if active == self._active:
            return
        self._active = active
        if active:
            self._on_activate()
        else:
            self._on_deactivate()

    def reactivate_after_delegation(self) -> None:
        """Sets the tool as active again after temporarily disabling it to delegate inputs to another tool."""
        assert not self._active
        self._active = True
        self._on_activate(True)

    def get_activation_config_key(self) -> str:
        """Returns the KeyConfig value key for the hotkey that activates this tool."""
        return self._activation_config_key

    def get_icon(self) -> QIcon:
        """Returns an icon used to represent this tool."""
        return self._icon

    def get_label_text(self) -> str:
        """Returns label text used to represent this tool."""
        return self._label_text

    def get_tooltip_text(self) -> str:
        """Returns tooltip text used to describe this tool."""
        return self._tooltip_text

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        pan_key = rich_text_key_hints(self.key_config.get(KeyConfig.PAN_VIEW_KEY))
        if pan_key == '':
            pan_hint = MIDDLE_PAN_HINT.format(middle_mouse_icon=middle_button_hint_text())
        else:
            pan_hint = PAN_HINT.format(pan_key=pan_key, left_mouse_icon=left_button_hint_text(),
                                       middle_mouse_icon=middle_button_hint_text())
        zoom_hint = ZOOM_HINT.format(v_scroll_icon=vertical_scroll_hint_text())
        return f'{pan_hint} - {zoom_hint}'

    @property
    def label(self) -> str:
        """Also expose the tool label as the 'label' property."""
        return self.get_label_text()

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        return None

    def get_reset_config_keys(self) -> list[str]:
        """Returns the `Cache` keys the tool panel's reset button restores to their defaults. With none, the button
        is hidden."""
        return []

    def validate_layer(self, layer: Optional[Layer], require_image_layer=True, show_error_messages=True,
                       image_stack: Optional[ImageStack] = None) -> bool:
        """Check if a layer can accept changes."""
        error_message: Optional[str] = None
        if layer is None or (require_image_layer and not isinstance(layer, ImageLayer)):
            error_message = ERROR_MESSAGE_LAYER_NONE
        elif layer.locked:
            error_message = ERROR_MESSAGE_LAYER_LOCKED
        elif layer.parent_locked:
            error_message = ERROR_MESSAGE_LAYER_GROUP_LOCKED
        elif not layer.visible:
            error_message = ERROR_MESSAGE_LAYER_HIDDEN
        elif (hidden_parent := layer.hidden_parent) is not None:
            error_message = rich_text_format(ERROR_MESSAGE_LAYER_GROUP_HIDDEN, group_name=hidden_parent.name)
        elif (image_stack is not None and self.cache.get(Cache.PAINT_SELECTION_ONLY)
              and self._enable_selection_restrictions):
            if image_stack.selection_layer.is_empty():
                error_message = ERROR_MESSAGE_EMPTY_MASK
        if show_error_messages and error_message is not None:
            show_error_dialog(None, ERROR_TITLE_EDIT_FAILED, error_message,
                              signal=error_message in LOCK_ERROR_MESSAGES)
        return error_message is None

    def _on_activate(self, restoring_after_delegation=False) -> None:
        """Called when the tool becomes active, implement to handle any setup that needs to be done."""

    def _on_deactivate(self) -> None:
        """Called when the tool stops being active, implement to handle any cleanup that needs to be done."""

    # Event handlers:

    def mouse_click(self, _event: Optional[QMouseEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse click event, returning whether the tool consumed the event."""
        return False

    def mouse_double_click(self, _event: Optional[QMouseEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse double click event, returning whether the tool consumed the event."""
        return False

    def mouse_move(self, _event: Optional[QMouseEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse move event, returning whether the tool consumed the event."""
        return False

    def mouse_release(self, _event: Optional[QMouseEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse release event, returning whether the tool consumed the event."""
        return False

    def mouse_enter(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse enter event, returning whether the tool consumed the event.

        Mouse enter events are non-standard, the widget managing this tool needs to identify these itself by tracking
        mouse event coordinates and detecting when the cursor moves inside the image bounds.
        """
        return False

    def mouse_exit(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse exit event, returning whether the tool consumed the event.

        Mouse exit events are non-standard, the widget managing this tool needs to identify these itself by tracking
        mouse event coordinates and detecting when the cursor moves outside the image bounds.
        """
        return False

    def tablet_event(self, _event: Optional[QTabletEvent], _image_coordinates: QPoint) -> bool:
        """Receives a graphics tablet input event, returning whether the tool consumed the event."""
        return False

    def wheel_event(self, _event: Optional[QWheelEvent]) -> bool:
        """Receives a mouse wheel scroll event, returning whether the tool consumed the event."""
        return False
