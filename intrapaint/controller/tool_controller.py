"""Manages available tools and handles tool input events."""
import logging
import math
from typing import Optional, cast

from PySide6.QtCore import Qt, QObject, QEvent, QRect, QPoint, Signal
from PySide6.QtGui import QMouseEvent, QTabletEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.config_entry import RangeKey
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.clone_stamp_tool import CloneStampTool
from intrapaint.tools.draw_tool import DrawTool
from intrapaint.tools.eraser_tool import EraserTool
from intrapaint.tools.eyedropper_tool import EyedropperTool
from intrapaint.tools.filter_tool import FilterTool
from intrapaint.tools.free_selection_tool import FreeSelectionTool
from intrapaint.tools.layer_transform_tool import LayerTransformTool
from intrapaint.tools.selection_brush_tool import SelectionBrushTool
from intrapaint.tools.shape_selection_tool import ShapeSelectionTool
from intrapaint.tools.shape_tool import ShapeTool
from intrapaint.tools.smudge_tool import SmudgeTool
from intrapaint.tools.text_tool import TextTool
from intrapaint.ui.image_viewer import ImageViewer, MIN_OUTLINE_PIXEL_SIZE
from intrapaint.ui.modal.modal_utils import show_warning_dialog
from intrapaint.util.math_utils import clamp
from intrapaint.util.optional_import import optional_import

# PyInstaller can't see optional imports: each module below must be listed in the `hiddenimports` of IntraPaint.spec,
# or bundles ship without it.
MyPaintBrushTool = optional_import('intrapaint.tools.mypaint_brush_tool', attr_name='MyPaintBrushTool')
# Both fill tools import the compiled `intrapaint.util.visual.image_fill` module, which is missing when the Cython build
# failed. They are None in that case, and every use in ToolController must handle that.
FillTool = optional_import('intrapaint.tools.fill_tool', attr_name='FillTool')
MagicWandTool = optional_import('intrapaint.tools.magic_wand_tool', attr_name='MagicWandTool')

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.tool_controller'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


BRUSH_LOAD_ERROR_TITLE = _tr('Failed to load libmypaint brush library files')
BRUSH_LOAD_ERROR_MESSAGE = _tr('The brush tool will not be available unless this is fixed.')
# QWheelEvent.angleDelta() units in one notch of a standard mouse wheel:
WHEEL_NOTCH_DELTA = 120

FILL_TOOLS_UNAVAILABLE_LOG = (
    'The fill and magic wand tools are unavailable because the compiled image_fill module could not be loaded. '
    'Install a C compiler, then run `python setup.py build_ext --inplace` from the IntraPaint directory and restart '
    'IntraPaint.')


class ToolController(QObject):
    """Manages available tools and handles tool input events."""

    tool_added = Signal(QObject)
    tool_removed = Signal(QObject)
    active_tool_changed = Signal(QObject)

    def __init__(self, image_stack: ImageStack, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig, load_all_tools: bool = True, use_hotkeys: bool = True):
        """Installs itself as an event handler within an image viewer, and registers keys with the viewer's
        `hotkey_filter`. The tools it loads read `app_config`, `cache` and `key_config`."""
        super().__init__()
        self._cache = ConfigRef(cache)
        self._key_config = key_config
        self._use_hotkeys = use_hotkeys
        self._image_viewer = image_viewer
        self._hotkey_filter = image_viewer.hotkey_filter
        self._active_tool: Optional[BaseTool] = None
        self._active_delegate: Optional[BaseTool] = None
        self._tool_modifier_delegates: dict[BaseTool, dict[Qt.KeyboardModifier, BaseTool]] = {}
        self._mouse_in_bounds = False
        self._all_tools: list[BaseTool] = []
        # Wheel delta short of a full notch, carried between context scroll events:
        self._context_scroll_remainder = 0
        image_viewer.setMouseTracking(True)
        image_viewer.installEventFilter(self)
        self._hotkey_filter.modifiers_changed.connect(self._handle_modifier_delegation)
        self.active_tool_changed.connect(self._update_canvas_extras)
        cache.connect(self, Cache.PAINT_SELECTION_ONLY, self._update_canvas_extras)

        if not load_all_tools:
            return

        # Set up tools, passing the configs they read:
        if MyPaintBrushTool is not None:
            brush_tool = MyPaintBrushTool(image_stack, image_viewer, app_config, cache, key_config)
            self.add_tool(brush_tool)
        else:
            show_warning_dialog(None, BRUSH_LOAD_ERROR_TITLE, BRUSH_LOAD_ERROR_MESSAGE,
                                AppConfig.WARN_ON_LIBMYPAINT_ERROR, app_config)
            brush_tool = None
        draw_tool = DrawTool(image_stack, image_viewer, app_config, cache, key_config)
        self.add_tool(draw_tool)
        self.add_tool(EraserTool(image_stack, image_viewer, app_config, cache, key_config))
        fill_tool = FillTool(image_stack, app_config, cache, key_config) if FillTool is not None else None
        if fill_tool is not None:
            self.add_tool(fill_tool)
        self.add_tool(FilterTool(image_stack, image_viewer, app_config, cache, key_config))
        self.add_tool(SmudgeTool(image_stack, image_viewer, app_config, cache, key_config))
        self.add_tool(CloneStampTool(image_stack, image_viewer, app_config, cache, key_config))
        eyedropper_tool = EyedropperTool(image_stack, app_config, cache, key_config)
        self.add_tool(eyedropper_tool)
        text_tool = TextTool(image_stack, image_viewer, app_config, cache, key_config)
        self.add_tool(text_tool)
        shape_tool = ShapeTool(image_stack, image_viewer, app_config, cache, key_config)
        self.add_tool(shape_tool)
        self.add_tool(LayerTransformTool(image_stack, image_viewer, cache, key_config))
        self.add_tool(FreeSelectionTool(image_stack, image_viewer, app_config, cache, key_config))
        self.add_tool(SelectionBrushTool(image_stack, image_viewer, app_config, cache, key_config))
        self.add_tool(ShapeSelectionTool(image_stack, image_viewer, app_config, cache, key_config))
        if MagicWandTool is not None:
            self.add_tool(MagicWandTool(image_stack, image_viewer, app_config, cache, key_config))
        if FillTool is None or MagicWandTool is None:
            logger.warning(FILL_TOOLS_UNAVAILABLE_LOG)

        eyedropper_modifier = key_config.get_modifier(KeyConfig.EYEDROPPER_OVERRIDE_MODIFIER)
        if eyedropper_modifier != Qt.KeyboardModifier.NoModifier:
            for tool in (brush_tool, fill_tool, draw_tool, shape_tool, text_tool):
                if tool is not None:
                    if isinstance(eyedropper_modifier, list):
                        for mod in eyedropper_modifier:
                            self.register_tool_delegate(tool, eyedropper_tool, mod)
                    else:
                        assert isinstance(eyedropper_modifier, Qt.KeyboardModifier)
                        self.register_tool_delegate(tool, eyedropper_tool, eyedropper_modifier)
        self.active_tool = draw_tool

    @property
    def tools(self) -> list[BaseTool]:
        """Return a list of available tools."""
        return [*self._all_tools]

    def find_tool_by_class(self, tool_class: type[BaseTool]) -> Optional[BaseTool]:
        """Finds a tool using its tool class."""
        for tool in self._all_tools:
            if isinstance(tool, tool_class):

                return tool
        return None

    def find_tool_by_key(self, activation_config_key: str) -> Optional[BaseTool]:
        """Finds a tool using its activation config key, which is the same in every interface language."""
        for tool in self._all_tools:
            if tool.get_activation_config_key() == activation_config_key:
                return tool
        return None

    def register_hotkeys(self, tool: BaseTool) -> None:
        """Register key(s) that should load a specific tool."""
        if not self._use_hotkeys:
            return
        config_key = tool.get_activation_config_key()

        def set_active():
            """On hotkey press, set the active tool and consume the event if another tool was previously active."""
            if self._active_tool == tool or not self._image_viewer.isVisible():
                return False
            self.active_tool = tool
            self._image_viewer.focusWidget()
            return True
        binding_id = f'{tool.label}_{id(self)}'
        self._hotkey_filter.register_config_keybinding(binding_id, set_active, config_key)

    def unregister_hotkeys(self, tool: BaseTool) -> None:
        """Disconnects tool hotkey bindings."""
        binding_id = f'{tool.label}_{id(self)}'
        self._hotkey_filter.remove_keybinding(binding_id)

    def register_tool_delegate(self, source_tool: BaseTool, delegate_tool: BaseTool,
                               modifiers: Qt.KeyboardModifier) -> None:
        """Registers a delegate relationship between tools. Delegates take over when certain hotkeys are held, and the
           original tool reactivates when the set of held keys changes.

        Parameters
        ----------
            source_tool: BaseTool
                The active tool that will register the selected modifiers.
            delegate_tool: BaseTool
                The tool that will become active when the modifier is held.
            modifiers: Qt.KeyModifier
                The modifier or set of modifiers that will trigger the delegation.
        """
        if source_tool not in self._tool_modifier_delegates:
            self._tool_modifier_delegates[source_tool] = {}
        self._tool_modifier_delegates[source_tool][modifiers] = delegate_tool

    def _update_canvas_extras(self, _unused: object = None) -> None:
        """Tells the viewer's canvas extras which categories the active tool needs."""
        tool = self.active_tool
        self._image_viewer.canvas_extras.tool_categories = frozenset() if tool is None else tool.canvas_extras()

    def _handle_modifier_delegation(self, modifiers: Qt.KeyboardModifier) -> None:
        """Check for changes in held key modifiers, and handle tool delegation."""
        if self._active_tool is None:
            return
        delegates = self._tool_modifier_delegates[self._active_tool]
        if self._active_delegate is not None and delegates.get(modifiers) is not self._active_delegate:
            self._active_delegate.is_active = False
            self._active_delegate = None
            self._active_tool.reactivate_after_delegation()
            self.active_tool_changed.emit(self._active_tool)
        if self._active_delegate is None and modifiers in delegates:
            # Special case: if a text input widget is active, modifiers should be used for text input, not delegation.
            focused_widget = QApplication.focusWidget()
            if (isinstance(focused_widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox))
                    and focused_widget.isVisible()):
                return
            self._active_tool.is_active = False
            self._active_delegate = self._tool_modifier_delegates[self._active_tool][modifiers]
            self._active_delegate.is_active = True
            self.active_tool_changed.emit(self._active_delegate)

    @property
    def active_tool(self) -> Optional[BaseTool]:
        """Returns the active tool, if any."""
        if self._active_delegate is not None:
            return self._active_delegate
        return self._active_tool

    @active_tool.setter
    def active_tool(self, new_tool: BaseTool) -> None:
        """Sets a new active tool."""
        logger.info(f'active tool set: {new_tool}')
        if new_tool not in self._all_tools:
            self.add_tool(new_tool)
        if self._active_delegate is not None:
            self._active_delegate.is_active = False
            self._active_delegate = None
        elif self._active_tool is not None:
            self._active_tool.is_active = False
        self._active_tool = new_tool
        if new_tool not in self._tool_modifier_delegates:
            self._tool_modifier_delegates[new_tool] = {}
        if new_tool is not None:
            new_tool.is_active = True
        self._mouse_in_bounds = False
        if new_tool is not None:
            self.active_tool_changed.emit(new_tool)

    def set_active_tool(self, new_tool: BaseTool) -> None:
        """Sets a new active tool."""
        self.active_tool = new_tool

    def eventFilter(self, source: Optional[QObject], event: Optional[QEvent]):
        """Allow the active tool to intercept and handle events."""
        assert event is not None
        # ImageGraphicsView.wheelEvent passes wheel events here before its zoom handling sees them.
        if event.type() == QEvent.Type.Wheel and self._scroll_context(cast(QWheelEvent, event)):
            return True
        if self._active_tool is None:
            return super().eventFilter(source, event)
        active_tool = self._active_delegate if self._active_delegate is not None else self._active_tool

        def find_image_coordinates(typed_event: QMouseEvent | QTabletEvent) -> QPoint:
            """Find event image coordinates and detect mouse enter/exit."""
            pos = typed_event.position().toPoint()
            self._image_viewer.set_cursor_pos(pos)
            image_size = self._image_viewer.content_size
            assert image_size is not None
            image_coordinates_f = self._image_viewer.widget_point_to_scene(pos)
            if self._image_viewer.scene_scale >= MIN_OUTLINE_PIXEL_SIZE:
                image_coordinates = QPoint(math.floor(image_coordinates_f.x()), math.floor(image_coordinates_f.y()))
            else:
                image_coordinates = image_coordinates_f.toPoint()
            point_in_image = QRect(QPoint(0, 0), image_size).contains(image_coordinates)
            if point_in_image and not self._mouse_in_bounds:
                self._mouse_in_bounds = True
                active_tool.mouse_enter(typed_event, image_coordinates)
            elif not point_in_image and self._mouse_in_bounds:
                self._mouse_in_bounds = False
                active_tool.mouse_exit(typed_event, image_coordinates)
            return image_coordinates

        # Handle expected event types:
        event_handled = False
        match event.type():
            case QEvent.Type.MouseButtonDblClick:
                event = cast(QMouseEvent, event)
                event_handled = active_tool.mouse_double_click(event, find_image_coordinates(event))
            case QEvent.Type.MouseButtonPress:
                event = cast(QMouseEvent, event)
                event_handled = active_tool.mouse_click(event, find_image_coordinates(event))
            case QEvent.Type.MouseMove:
                event = cast(QMouseEvent, event)
                event_handled = active_tool.mouse_move(event, find_image_coordinates(event))
            case QEvent.Type.MouseButtonRelease:
                event = cast(QMouseEvent, event)
                event_handled = active_tool.mouse_release(event, find_image_coordinates(event))
            case QEvent.Type.TabletMove | QEvent.Type.TabletEnterProximity | QEvent.Type.TabletLeaveProximity | \
                    QEvent.Type.TabletPress | QEvent.Type.TabletRelease:
                event = cast(QTabletEvent, event)
                event_handled = active_tool.tablet_event(event, find_image_coordinates(event))
            case QEvent.Type.Wheel:
                event_handled = active_tool.wheel_event(cast(QWheelEvent, event))
        return True if event_handled else super().eventFilter(source, event)

    def _scroll_context(self, event: QWheelEvent) -> bool:
        """Changes inpaint context while the context scroll modifier is held, returning whether the event was
           consumed.

        Each notch moves context as far as scrolling the context slider does. Either wheel axis counts, because some
        platforms turn modifier + vertical scroll into horizontal scroll.
        Raising context above zero turns on the limit to the selection.
        """
        if not self._key_config.modifier_held(KeyConfig.PADDING_SCROLL_MODIFIER, held_modifiers=event.modifiers()):
            self._context_scroll_remainder = 0
            return False
        delta = event.angleDelta().y() if event.angleDelta().y() != 0 else event.angleDelta().x()
        if (delta < 0) != (self._context_scroll_remainder < 0):
            self._context_scroll_remainder = 0
        self._context_scroll_remainder += delta
        notches = int(self._context_scroll_remainder / WHEEL_NOTCH_DELTA)
        if notches == 0:
            return True
        self._context_scroll_remainder -= notches * WHEEL_NOTCH_DELTA
        cache = self._cache()
        step = cache.get(Cache.INPAINT_FULL_RES_PADDING, RangeKey.STEP) * QApplication.wheelScrollLines()
        context = clamp(cache.get(Cache.INPAINT_FULL_RES_PADDING) + notches * step,
                        cache.get(Cache.INPAINT_FULL_RES_PADDING, RangeKey.MIN),
                        cache.get(Cache.INPAINT_FULL_RES_PADDING, RangeKey.MAX))
        cache.set(Cache.INPAINT_FULL_RES_PADDING, int(context))
        if context > 0:
            cache.set(Cache.INPAINT_FULL_RES, True)
        return True

    def add_tool(self, new_tool: BaseTool) -> None:
        """Adds a new tool to the list of available tools."""
        self._all_tools.append(new_tool)
        self.register_hotkeys(new_tool)
        self.tool_added.emit(new_tool)

    def remove_tool(self, removed_tool: BaseTool) -> None:
        """Removes a tool from the list."""
        if removed_tool not in self._all_tools:
            logger.warning(f'Tried to remove tool {removed_tool.label} that is not actually present.')

        # If the tool is active or active as a delegate, stop delegation and change active tool if necessary:
        if self._active_delegate is not None and removed_tool in (self._active_delegate, self._active_tool):
            self._handle_modifier_delegation(Qt.KeyboardModifier.NoModifier)
            assert self._active_delegate is None
        if removed_tool == self.active_tool:  # If the tool is active, switch to another first:
            for alternate_tool in self._all_tools:
                if alternate_tool != removed_tool:
                    self.active_tool = alternate_tool
                    break
            if removed_tool == self.active_tool:
                raise RuntimeError(f'Tried to remove active tool {removed_tool.label}, but no other tool exists to'
                                   'replace it.')
        # Clear keybindings, remove from tool list and delegates:
        self.unregister_hotkeys(removed_tool)
        for delegate_dict in self._tool_modifier_delegates.values():
            to_remove = []
            for modifier, delegate_tool in delegate_dict.items():
                if delegate_tool == removed_tool:
                    to_remove.append(modifier)
            for modifier in to_remove:
                del delegate_dict[modifier]
        if removed_tool in self._tool_modifier_delegates:
            del self._tool_modifier_delegates[removed_tool]
        self._all_tools.remove(removed_tool)
        self.tool_removed.emit(removed_tool)
