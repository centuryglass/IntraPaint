"""Base template for tools that use a MyPaint surface within an image layer."""
import datetime
import logging
import math
from typing import Optional, Callable

from PySide6.QtCore import Qt, QPoint, QLineF, QPointF, QEvent, QRect
from PySide6.QtGui import QCursor, QTabletEvent, QMouseEvent, QColor, QIcon, QWheelEvent, QPointingDevice, QKeySequence
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig, BRUSH_OPACITY_PRESETS
from intrapaint.image.brush.layer_brush import LayerBrush
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import get_layer_selection_mask
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.brush_size_dragger import BrushSizeDragger
from intrapaint.ui.brush_crosshair import CROSSHAIR_GRID_SIZE, CrosshairVariant, crosshair_cursor
from intrapaint.ui.graphics_items.brush_outline import BrushOutline
from intrapaint.ui.graphics_items.temp_dashed_line_item import TempDashedLineItem
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.widget.quick_stroke_card import QuickStrokeCard
from intrapaint.ui.panel.tool_control_panels.stroke_block import StrokeKeys
from intrapaint.undo_actions import UndoAction
from intrapaint.util.visual.geometry_utils import closest_point_keeping_angle, closest_point_at_angle_option
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text, right_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.brush_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LINE_HINT = _tr('{modifier_or_modifiers}+{left_mouse_icon}: draw line')
FIXED_ANGLE_HINT = _tr('{modifier_or_modifiers}: fixed angle')
SIZE_DRAG_HINT = _tr('{modifier_or_modifiers}+{right_mouse_icon} drag: brush size')
QUICK_OPTIONS_HINT = _tr('{right_mouse_icon}: quick options')

# The brush outline hides at or below this on-screen diameter, where the crosshair alone marks the brush:
MIN_OUTLINE_DIAMETER = CROSSHAIR_GRID_SIZE
MIN_LINE_PRESSURE = 0.5
# A right press and release this many viewer pixels apart or less still count as a click that opens the quick stroke
# card, so an unsteady hand or pen button press doesn't miss it:
QUICK_CARD_CLICK_SLOP = 20

# Undo gesture that holds one stroke, from press to release. Every change a stroke makes, including the ones
# `BrushTool._before_stroke_start` and `BrushTool._after_stroke_end` make, joins it as one undo step:


def brush_size_step(size: int) -> int:
    """Returns how much one size step changes a brush of `size` pixels: 1 for small brushes, a tenth of the size for
       larger ones."""
    return max(1, size // 10)

logger = logging.getLogger(__name__)


def _all_modifier_combinations() -> list[Qt.KeyboardModifier]:
    """Returns every combination of the Shift, Ctrl, Alt and Meta modifiers, including none."""
    flags = (Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier,
             Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.MetaModifier)
    combinations = []
    for mask in range(1 << len(flags)):
        combination = Qt.KeyboardModifier.NoModifier
        for i, flag in enumerate(flags):
            if mask & (1 << i):
                combination |= flag
        combinations.append(combination)
    return combinations


class BrushTool(BaseTool):
    """Base template for tools that use a LayerBrush to edit an image layer using drawing commands.

    BrushTool handles the connection between a layer and a LayerBrush, and the process of passing inputs to
    that brush. Implementations are responsible for providing their own control panel and configuring brush properties.
    """

    def __init__(self, activation_config_key: str,  label_text: str, tooltip_text: str, icon: QIcon,
                 image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig, brush: LayerBrush, enable_selection_restrictions=True,
                 follow_active_layer=True) -> None:
        super().__init__(activation_config_key, label_text, tooltip_text, icon, cache, key_config,
                         enable_selection_restrictions)
        self._app_config = ConfigRef(app_config)
        self._layer: Optional[ImageLayer] = None
        self._drawing = False
        self._tablet_pressure: Optional[float] = None
        self._last_pressure: Optional[float] = None
        self._tablet_x_tilt: Optional[float] = None
        self._tablet_y_tilt: Optional[float] = None
        self._tablet_input: Optional[QPointingDevice.PointerType] = None
        self._tablet_event_timestamp = 0.0
        self._pressure_curve: list[float] = app_config.get(AppConfig.TABLET_PRESSURE_CURVE)

        def _update_pressure_curve(new_curve: list[float]) -> None:
            self._pressure_curve = new_curve
        app_config.connect(self, AppConfig.TABLET_PRESSURE_CURVE, _update_pressure_curve)

        self._last_pos: Optional[QPoint] = None
        self._fixed_angle: Optional[int] = None
        # Set while a fixed angle modifier held at the stroke's press has another meaning there:
        self._fixed_angle_suppressed = False
        scene = image_viewer.scene()
        assert scene is not None
        self._preview_line = TempDashedLineItem(scene, app_config)

        self._crosshair_variant = CrosshairVariant.PLAIN
        self._outline = BrushOutline(scene)
        self._size_dragger = BrushSizeDragger(image_viewer, key_config)
        self._quick_card: Optional[QuickStrokeCard] = None
        # Set between a right press and its release, to the press position in viewer coordinates:
        self._right_press_pos: Optional[QPoint] = None

        def _update_crosshair_variants(_: bool) -> None:
            self._apply_crosshair()
        app_config.connect(self, AppConfig.BRUSH_CROSSHAIR_VARIANTS, _update_crosshair_variants)

        self._image_stack = image_stack
        self._image_viewer = image_viewer
        image_viewer.view_changed.connect(self.update_brush_cursor)
        image_viewer.cursor_moved.connect(self._cursor_moved_slot)
        self._brush = brush

        for key, sign in ((KeyConfig.BRUSH_SIZE_DECREASE, -1), (KeyConfig.BRUSH_SIZE_INCREASE, 1)):
            def _size_change(steps=sign) -> bool:
                if not self.is_active:
                    return False
                self.adjust_brush_size(steps)
                return True

            binding_id = f'BrushTool_{id(self)}_{key}'
            image_viewer.hotkey_filter.register_config_keybinding(binding_id, _size_change, key)

        def _cancel_size_drag() -> bool:
            return self.is_active and self.cancel_size_drag()
        # Bindings match exact modifiers, and the size drag modifier may still be held when Escape is pressed:
        for modifiers in _all_modifier_combinations():
            image_viewer.hotkey_filter.register_keybinding(f'BrushTool_{id(self)}_cancel_size_drag', _cancel_size_drag,
                                                           QKeySequence(Qt.Key.Key_Escape), modifiers)

        if enable_selection_restrictions:
            # Handle restricting changes to selection:
            def _set_restricted_to_selection(selected_only: bool) -> None:
                if not self.is_active or self._layer is None or self._layer == image_stack.selection_layer:
                    return
                if selected_only:
                    mask = get_layer_selection_mask(image_stack, self._layer)
                    self._brush.set_input_mask(mask)
                else:
                    self._brush.set_input_mask(None)

            cache.connect(self, Cache.PAINT_SELECTION_ONLY, _set_restricted_to_selection)

        if follow_active_layer:
            # Qt holds a closure connected here where the garbage collector can't see it, so one that captures `self`
            # would keep the tool and its image stack alive. Qt holds the bound method weakly.
            image_stack.selection_layer.content_changed.connect(self._selection_layer_update_slot)

            image_stack.active_layer_changed.connect(self._active_layer_change_slot)
            self.layer = image_stack.active_layer
        image_viewer.hotkey_filter.modifiers_changed.connect(self._modifier_change_slot)

    @staticmethod
    def quick_options_hint() -> str:
        """Returns the hint for the right-click that opens the quick stroke card."""
        return QUICK_OPTIONS_HINT.format(right_mouse_icon=right_button_hint_text())

    @staticmethod
    def brush_control_hints(key_config: KeyConfig) -> str:
        """Get control hints for line mode, fixed angle mode and size drags, if their modifiers are bound."""
        line_hint = LINE_HINT.format(left_mouse_icon=left_button_hint_text(),
                                     modifier_or_modifiers='{modifier_or_modifiers}')
        size_drag_hint = SIZE_DRAG_HINT.format(right_mouse_icon=right_button_hint_text(),
                                               modifier_or_modifiers='{modifier_or_modifiers}')
        return BaseTool.join_hints(BaseTool.modifier_hint(key_config, KeyConfig.LINE_MODIFIER, line_hint),
                                   BaseTool.modifier_hint(key_config, KeyConfig.FIXED_ANGLE_MODIFIER, FIXED_ANGLE_HINT),
                                   BaseTool.modifier_hint(key_config, KeyConfig.BRUSH_SIZE_DRAG_MODIFIER,
                                                          size_drag_hint))

    def _size_drag_event(self, event: Optional[QMouseEvent]) -> bool:
        """Passes a mouse press, move or release to the size dragger, returning whether it belongs to a size drag.

        Subclasses that handle mouse events before calling the BrushTool handlers call this first.
        """
        if event is None:
            return False
        match event.type():
            case QEvent.Type.MouseButtonPress:
                handled = self._size_dragger.press(event, self.brush_size)
            case QEvent.Type.MouseMove:
                handled = self._size_dragger.move(event)
            case QEvent.Type.MouseButtonRelease:
                handled = self._size_dragger.release(event)
            case _:
                return False
        if handled:
            drag_size = self._size_dragger.size
            if drag_size is not None and drag_size != self.brush_size:
                self.set_brush_size(drag_size)
            self.update_brush_cursor()
        return handled

    def quick_stroke_keys(self) -> Optional[StrokeKeys]:
        """Returns the settings the tool's quick stroke card shows, or None if a right-click does nothing here.

        Subclasses that offer the card return the same `StrokeKeys` their control panel is built from.
        """
        return None

    def _create_quick_card(self, keys: StrokeKeys) -> QuickStrokeCard:
        """Returns the quick stroke card for `keys`. Subclasses that add rows to the card override this."""
        return QuickStrokeCard(self._image_viewer, keys, self.get_icon(), self.label, self.app_config, self.cache,
                               self.key_config)

    @property
    def quick_card(self) -> Optional[QuickStrokeCard]:
        """Returns the quick stroke card if it has been opened before, shown or not."""
        return self._quick_card

    def close_quick_card(self) -> None:
        """Hides the quick stroke card and forgets any right press in progress."""
        self._right_press_pos = None
        if self._quick_card is not None:
            self._quick_card.close_card()

    def _quick_card_right_press(self, event: QMouseEvent) -> bool:
        """Records a right press that may become a click opening the card. Returns whether the press is claimed."""
        if event.button() != Qt.MouseButton.RightButton or event.buttons() != Qt.MouseButton.RightButton \
                or event.modifiers() != Qt.KeyboardModifier.NoModifier or self.quick_stroke_keys() is None \
                or self.cursor_disabled or not self._image_stack.has_image:
            return False
        self._right_press_pos = event.position().toPoint()
        return True

    def _quick_card_right_release(self, event: QMouseEvent) -> bool:
        """Opens the card for a right release near its press. Returns whether the release belongs to the card."""
        press_pos = self._right_press_pos
        self._right_press_pos = None
        keys = self.quick_stroke_keys()  # pylint: disable=assignment-from-none  # Subclasses override it.
        if press_pos is None or keys is None:
            return False
        release_pos = event.position().toPoint()
        if (release_pos - press_pos).manhattanLength() > QUICK_CARD_CLICK_SLOP \
                or event.modifiers() != Qt.KeyboardModifier.NoModifier or self.cursor_disabled \
                or not self._image_stack.has_image:
            return True
        if self._quick_card is None:
            self._quick_card = self._create_quick_card(keys)
            self._image_viewer.view_changed.connect(self._quick_card.close_card)
            self._image_stack.size_changed.connect(self._quick_card.close_card)
        viewport = self._image_viewer.viewport()
        assert viewport is not None
        self._quick_card.open_at(viewport.mapToParent(release_pos))
        return True

    def cancel_size_drag(self) -> bool:
        """Ends a size drag and restores the size from before it. Returns whether a size drag was in progress."""
        initial_size = self._size_dragger.cancel()
        if initial_size is None:
            return False
        self.set_brush_size(initial_size)
        self.update_brush_cursor()
        return True

    @property
    def crosshair_variant(self) -> CrosshairVariant:
        """Returns the crosshair design the tool's cursor uses."""
        return self._crosshair_variant

    @crosshair_variant.setter
    def crosshair_variant(self, variant: CrosshairVariant) -> None:
        self._crosshair_variant = variant
        if self.is_active:
            self._apply_crosshair()

    @property
    def app_config(self) -> AppConfig:
        """Returns the application settings this tool reads."""
        return self._app_config()

    @property
    def brush_outline(self) -> BrushOutline:
        """Returns the scene item that shows the brush's footprint under the cursor."""
        return self._outline

    def _apply_crosshair(self) -> None:
        variant = self._crosshair_variant if self.app_config.get(AppConfig.BRUSH_CROSSHAIR_VARIANTS) \
            else CrosshairVariant.PLAIN
        cursor = crosshair_cursor(variant, self._image_viewer.devicePixelRatioF())
        if cursor is not self.cursor:
            self.cursor = cursor

    def set_disabled_cursor(self, use_disabled_cursor: bool) -> None:
        """Sets or removes the disabled cursor, hiding the brush outline while it shows."""
        super().set_disabled_cursor(use_disabled_cursor)
        self.update_brush_cursor()

    @property
    def layer(self) -> Optional[ImageLayer]:
        """Returns the active image layer."""
        return self._layer

    @layer.setter
    def layer(self, layer: Optional[ImageLayer]) -> None:
        """Sets or clears the connected image layer."""
        if self._layer is not None:
            self._layer.lock_changed.disconnect(self._layer_lock_slot)
            self._layer.visibility_changed.disconnect(self._layer_visibility_slot)
        if not isinstance(layer, ImageLayer):
            layer = None
        self._layer = layer
        if layer is not None:
            layer.lock_changed.connect(self._layer_lock_slot)
            layer.visibility_changed.connect(self._layer_visibility_slot)
            self._layer_lock_slot(layer, layer.locked or layer.parent_locked)
            if layer != self._image_stack.selection_layer and self.cache.get(Cache.PAINT_SELECTION_ONLY):
                mask = get_layer_selection_mask(self._image_stack, layer)
                self._brush.set_input_mask(mask)
            else:
                self._brush.set_input_mask(None)
        if not self._active:
            return
        if layer is None or not isinstance(layer, ImageLayer):
            self._brush.connect_to_layer(None)
        else:
            self._brush.connect_to_layer(layer)
        self._update_input_enabled()

    @property
    def brush(self) -> LayerBrush:
        """Access the tool's edited brush."""
        return self._brush

    def _layer_lock_slot(self, layer: ImageLayer, _locked: bool) -> None:
        assert self._layer is not None
        assert layer == self._layer or (isinstance(layer, LayerGroup) and layer.contains_recursive(self._layer))
        self._update_input_enabled()

    def _layer_visibility_slot(self, layer: ImageLayer, _visible: bool) -> None:
        assert self._layer is not None
        assert layer == self._layer or (isinstance(layer, LayerGroup) and layer.contains_recursive(self._layer))
        self._update_input_enabled()

    def _update_input_enabled(self) -> None:
        """Enables the control panel and the normal cursor only while the active layer is unlocked and shown. A
           locked or hidden layer, or a locked or hidden group around it, disables both."""
        if not self.is_active:
            return
        layer = self._layer
        should_enable = (layer is not None and not layer.locked and not layer.parent_locked and layer.shown)
        control_panel = self.get_control_panel()
        if control_panel is not None:
            control_panel.setEnabled(should_enable)
        self.set_disabled_cursor(not should_enable)

    @property
    def brush_size(self) -> int:
        """Gets the active brush size."""
        return self._brush.brush_size

    @brush_size.setter
    def brush_size(self, new_size: int):
        """Updates the active brush size."""
        self.set_brush_size(new_size)
        self.update_brush_cursor()

    def adjust_brush_size(self, steps: int) -> None:
        """Changes the brush size by some number of size steps, each of `brush_size_step` pixels."""
        size = self._brush.brush_size
        self.set_brush_size(max(size + steps * brush_size_step(size), 1))

    def _bind_opacity_preset_keys(self, set_opacity: Callable[[float], None]) -> None:
        """Binds the keys that set the opacity directly, active while this tool's controls are enabled and the canvas
           is showing."""
        def _preset(opacity: float) -> bool:
            control_panel = self.get_control_panel()  # pylint: disable=assignment-from-none  # Subclasses override it.
            if not self.is_active or control_panel is None or not control_panel.isEnabled() \
                    or not self._image_viewer.isVisible():
                return False
            set_opacity(opacity)
            return True
        for config_key, preset_opacity in BRUSH_OPACITY_PRESETS.items():
            self._image_viewer.hotkey_filter.register_config_keybinding(
                f'BrushTool_{id(self)}_{config_key}', lambda value=preset_opacity: _preset(value), config_key)

    def set_brush_size(self, new_size: int) -> None:
        """Update the brush size."""
        self._brush.brush_size = max(new_size, 1)
        self.update_brush_cursor()

    @property
    def brush_color(self) -> QColor:
        """Gets the active brush color."""
        return self._brush.brush_color

    @brush_color.setter
    def brush_color(self, new_color: QColor | Qt.GlobalColor) -> None:
        """Updates the active brush color."""
        self._brush.brush_color = QColor(new_color)

    def _on_activate(self, restoring_after_delegation=False) -> None:
        """Connect the brush to the active layer."""
        if self._layer is not None:
            self.layer = self._layer  # Re-apply the connection
        else:
            self.layer = self._image_stack.active_layer
        self._apply_crosshair()
        self.update_brush_cursor()

    def _on_deactivate(self) -> None:
        """Disconnect from the image when the tool is inactive, ending a size drag without keeping its size."""
        self.cancel_size_drag()
        self.close_quick_card()
        if self._drawing:
            self._drawing = False
            self._brush.end_stroke()
            self._after_stroke_end()
            self._image_stack.undo_stack.end_gesture()
            self._tablet_input = None
            self._tablet_pressure = None
            self._tablet_x_tilt = None
            self._tablet_y_tilt = None
        self._preview_line.setVisible(False)
        self._outline.setVisible(False)
        self._brush.connect_to_layer(None)

    # Event handlers:
    def _stroke_to(self, image_coordinates: QPoint) -> None:
        """Draws coordinates with the brush, including tablet data if available."""
        if datetime.datetime.now().timestamp() > self._tablet_event_timestamp + 0.5:  # discard outdated tablet events
            self._tablet_input = None
            self._tablet_pressure = None
            self._tablet_x_tilt = None
            self._tablet_y_tilt = None
        if self._layer is not None:
            layer_coordinates = self._layer.map_from_image(image_coordinates)
        else:
            return
        if not self._image_stack.has_image:
            return
        if self._tablet_input == QPointingDevice.PointerType.Eraser:
            self._brush.eraser = True

        if self._fixed_angle_active() and self._last_pos is not None and self._last_pos != image_coordinates:
            last_pos = QPointF(self._last_pos)
            current_pos = QPointF(image_coordinates)
            if self._fixed_angle is None:
                closest_point_f, fixed_angle = closest_point_at_angle_option(last_pos, current_pos,
                                                                             list(range(0, 360, 45)))
                self._fixed_angle = round(fixed_angle)
                closest_point = closest_point_f.toPoint()
            else:
                closest_point = closest_point_keeping_angle(last_pos, current_pos, self._fixed_angle).toPoint()
            image_coordinates = closest_point
            layer_coordinates = self._layer.map_from_image(image_coordinates)
        if self.key_config.modifier_held(KeyConfig.LINE_MODIFIER) and self._last_pos is not None:
            last_layer_coordinates = self._layer.map_from_image(self._last_pos)
            pressure = self._last_pressure if self._tablet_pressure is None else self._tablet_pressure
            if pressure is not None:
                pressure = max(pressure, MIN_LINE_PRESSURE)
            self._brush.stroke_to(last_layer_coordinates.x(), last_layer_coordinates.y(), pressure,
                                  self._tablet_x_tilt, self._tablet_y_tilt)
            self._brush.stroke_to(layer_coordinates.x(), layer_coordinates.y(), pressure,
                                  self._tablet_x_tilt, self._tablet_y_tilt)
            self._preview_line.setVisible(False)  # Hide it until it can update with new last_pos value
        else:
            self._brush.stroke_to(layer_coordinates.x(), layer_coordinates.y(), self._tablet_pressure,
                                  self._tablet_x_tilt, self._tablet_y_tilt)

        if self._tablet_input == QPointingDevice.PointerType.Eraser:
            self._brush.eraser = False
        self._last_pos = image_coordinates

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Starts drawing when the mouse is clicked in the scene."""
        if self._size_drag_event(event):
            return True
        if event is not None and self._quick_card_right_press(event):
            return True
        if event is None or event.buttons() != Qt.MouseButton.LeftButton or not self._image_stack.has_image \
                or not self.validate_layer(self._layer, image_stack=self._image_stack):
            return False
        if self._drawing:
            self._brush.end_stroke()
            self._image_stack.undo_stack.end_gesture()
        self._drawing = True
        self._fixed_angle = None
        self._last_pressure = None
        self._fixed_angle_suppressed = self._press_claims_fixed_angle_modifier()
        if self._fixed_angle_active() and not self.key_config.modifier_held(KeyConfig.LINE_MODIFIER):
            self._last_pos = image_coordinates  # Update so previous clicks don't constrain the angle
        self._image_stack.undo_stack.begin_gesture(UndoAction.BRUSH_STROKE, label=self.get_label_text())
        self._before_stroke_start()
        self._brush.start_stroke()
        self._stroke_to(image_coordinates)
        return True

    def mouse_move(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Receives a mouse move event, returning whether the tool consumed the event."""
        if self._size_drag_event(event):
            return True
        if self._right_press_pos is not None and event is not None:
            drag = event.position().toPoint() - self._right_press_pos
            if drag.manhattanLength() > QUICK_CARD_CLICK_SLOP:
                self._right_press_pos = None
        if self._layer is None or event is None or not self._image_stack.has_image:
            self._preview_line.setVisible(False)
            return False

        self._update_line_preview(image_coordinates, self.key_config.modifier_held(KeyConfig.LINE_MODIFIER))
        if event.buttons() == Qt.MouseButton.LeftButton:
            self._stroke_to(image_coordinates)
            return True
        return False

    def _update_line_preview(self, image_coordinates: Optional[QPoint], line_mode: bool) -> None:
        """Shows the line preview from the last stroke point to a pixel, or hides it.

        The preview hides when `line_mode` is False, no pixel is given, or there is no stroke point or layer to draw a
        line on. Every path that can show the preview passes through here, so each change to the modifiers, cursor or
        stroke that ends line mode must call this or hide the preview itself."""
        if not line_mode or image_coordinates is None or self._last_pos is None or self._layer is None \
                or not self._image_stack.has_image:
            self._preview_line.setVisible(False)
            return
        line_end = QPointF(image_coordinates)
        if self.key_config.modifier_held(KeyConfig.FIXED_ANGLE_MODIFIER):
            line_end, _ = closest_point_at_angle_option(QPointF(self._last_pos), line_end, list(range(0, 360, 45)))
        half_px_offset = QPointF(0.5, 0.5)  # Draw from the center of the pixel, not the corner.
        self._preview_line.set_line(QLineF(QPointF(self._last_pos) + half_px_offset, line_end + half_px_offset))
        self._preview_line.setVisible(True)

    def mouse_release(self, event: Optional[QMouseEvent], _image_coordinates: QPoint) -> bool:
        """Receives a mouse release event, returning whether the tool consumed the event."""
        if self._size_drag_event(event):
            return True
        if event is not None and event.button() == Qt.MouseButton.RightButton:
            # A right release never ends a stroke, which only the left button draws:
            return self._quick_card_right_release(event)
        if self._layer is None or event is None or not self._image_stack.has_image:
            return False
        if self._drawing:
            self._drawing = False
            self._brush.end_stroke()
            self._after_stroke_end()
            self._image_stack.undo_stack.end_gesture()
            self._tablet_input = None
            self._tablet_pressure = None
            self._last_pressure = None
            self._tablet_x_tilt = None
            self._tablet_y_tilt = None
            return True
        return False

    def _fixed_angle_active(self) -> bool:
        """Returns whether the fixed angle modifier constrains the stroke: it is held, and if it was held at the press
           with another meaning, it has been released and pressed again since."""
        if not self.key_config.modifier_held(KeyConfig.FIXED_ANGLE_MODIFIER):
            self._fixed_angle_suppressed = False
            return False
        return not self._fixed_angle_suppressed

    def _press_claims_fixed_angle_modifier(self) -> bool:
        """Returns whether the modifiers held at a stroke's press give the fixed angle modifier another meaning, so it
           constrains the stroke only once released and pressed again. Subclasses override this."""
        return False

    def _before_stroke_start(self) -> None:
        """Called once the stroke is allowed to start, before the brush begins it. Subclasses can prepare the layer.

        Runs inside the stroke's undo gesture, so its changes undo with the stroke."""

    def _after_stroke_end(self) -> None:
        """Called after the brush has drawn the last of a stroke. Subclasses can finish what
           `_before_stroke_start` set up, inside the stroke's undo gesture."""

    def mouse_enter(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Show the line preview on enter if in line mode."""
        if self.key_config.modifier_held(KeyConfig.LINE_MODIFIER):
            self._preview_line.setVisible(True)
            return True
        return False

    def mouse_exit(self, _event: Optional[QEvent], _image_coordinates: QPoint) -> bool:
        """Hide the line preview on exit."""
        self._preview_line.set_line(QLineF())
        self._preview_line.setVisible(False)
        return True

    def tablet_event(self, event: Optional[QTabletEvent], _image_coordinates: QPoint) -> bool:
        """Cache tablet data when received."""
        assert event is not None
        if not self.cache.get(Cache.EXPECT_TABLET_INPUT):
            self.cache.set(Cache.EXPECT_TABLET_INPUT, True)
        if event.pointerType() is not None:
            self._tablet_input = event.pointerType()
        if event.pressure() > 0.00001:
            if len(self._pressure_curve) < 2:
                logger.warning('Ignoring invalid pressure curve')
                pressure = event.pressure()
            else:
                float_index = (len(self._pressure_curve) - 1) * event.pressure()
                low_idx = math.floor(float_index)

                if low_idx == len(self._pressure_curve) - 1:
                    pressure = self._pressure_curve[-1]
                else:
                    low_value = self._pressure_curve[low_idx]
                    high_value = self._pressure_curve[low_idx + 1]
                    fraction = float_index - low_idx
                    pressure = low_value + fraction * (high_value - low_value)
            self._tablet_pressure = pressure
            self._last_pressure = pressure
        else:
            self._tablet_pressure = None
        self._tablet_x_tilt = event.xTilt()
        self._tablet_y_tilt = event.yTilt()
        self._tablet_event_timestamp = datetime.datetime.now().timestamp()
        return True

    def update_brush_cursor(self) -> None:
        """Sizes the brush outline to the brush at the current zoom, and moves it under the cursor.

        The outline shows only while the tool is active, the cursor is over the image viewer, input is enabled, and
        the brush is wider on screen than MIN_OUTLINE_DIAMETER. During a size drag it shows at the drag's press point
        at any size.
        """
        viewer = self._image_viewer
        cursor_pos = viewer.cursor_pos
        view_scale = viewer.scene_scale
        size_drag_anchor = self._size_dragger.anchor
        if size_drag_anchor is not None and self.is_active:
            self._outline.set_size(self.brush_size, view_scale)
            self._outline.setPos(size_drag_anchor)
            self._outline.setVisible(True)
            return
        if (not self.is_active or cursor_pos is None or self.cursor_disabled
                or self.brush_size * view_scale <= MIN_OUTLINE_DIAMETER):
            self._outline.setVisible(False)
            return
        self._outline.set_size(self.brush_size, view_scale)
        self._outline.setPos(viewer.widget_point_to_scene(cursor_pos))
        self._outline.setVisible(True)

    def _cursor_moved_slot(self, widget_pos: Optional[QPoint]) -> None:
        if widget_pos is None:
            # The viewer sends no mouse_exit when the cursor leaves it without crossing the image's edge first:
            self._preview_line.setVisible(False)
        if self.is_active:
            self.update_brush_cursor()

    def wheel_event(self, event: Optional[QWheelEvent]) -> bool:
        """Adjust brush size if scrolling horizontal."""
        assert event is not None
        if not hasattr(self, 'adjust_brush_size'):
            return False
        offset = 0
        if event.angleDelta().x() < 0:
            offset -= 1
        elif event.angleDelta().x() > 0:
            offset += 1
        if offset != 0:
            self.adjust_brush_size(offset)
            return True
        return False

    def _selection_layer_update_slot(self, *_args) -> None:
        """Refreshes the brush's input mask when the selection changes while painting is restricted to it."""
        if not self.cache.get(Cache.PAINT_SELECTION_ONLY) or not self.is_active or self._layer is None \
                or self._layer == self._image_stack.selection_layer:
            return
        mask = get_layer_selection_mask(self._image_stack, self._layer)
        self._brush.set_input_mask(mask)

    def _active_layer_change_slot(self, active_layer: Layer) -> None:
        if isinstance(active_layer, ImageLayer):
            self.layer = active_layer
        else:
            self.layer = None

    def _modifier_change_slot(self, modifiers: Qt.KeyboardModifier) -> None:
        if not self.is_active:
            return
        line_mode = self.key_config.modifier_held(KeyConfig.LINE_MODIFIER, exclusive=True, held_modifiers=modifiers)
        widget_pos = self._image_viewer.mapFromGlobal(QCursor.pos())
        image_point = self._image_viewer.widget_point_to_image_pixel(widget_pos) \
            if QRect(QPoint(), self._image_viewer.size()).contains(widget_pos) else None
        self._update_line_preview(image_point, line_mode)
