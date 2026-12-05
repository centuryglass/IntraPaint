"""Selection panel for the ShapeSelectionTool class."""
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QCheckBox

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.context_pins import ContextPins
from intrapaint.image.layers.selection_layer import SelectionLayer
from intrapaint.tools.base_tool import BaseTool
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.input_fields.selection_mode_bar import modifier_keys_text
from intrapaint.ui.panel.tool_control_panels.selection_panel import SelectionPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import tool_section
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.shape_mode import ShapeMode
from intrapaint.ui.input_fields.field_factory import create_control_widget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.shape_selection_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


SHAPE_SECTION_TITLE = _tr('Shape')
FIXED_RATIO_LABEL = _tr('Fixed 1:1 ratio')
FIXED_RATIO_TOOLTIP = _tr('{description} Hold {keys} to fix the ratio for a single drag.')
ICON_PATH_RECT = f'{RESOURCES_DIR}/icons/tool_modes/rect_select.svg'
ICON_PATH_ELLIPSE = f'{RESOURCES_DIR}/icons/tool_modes/ellipse_select.svg'
SHAPE_MODES = (ShapeMode.RECTANGLE, ShapeMode.ELLIPSE)


class ShapeSelectionPanel(SelectionPanel):
    """Selection panel for the ShapeSelectionTool class: Mode, a Shape section, then Selection.

    The shape toggles when `KeyConfig.TOGGLE_SELECTION_SHAPE_HOTKEY` is pressed, or when the tool's own activation key
    is pressed while the tool is already active.
    """

    tool_mode_changed = Signal(str)

    def __init__(self, selection_layer: SelectionLayer, context_pins: ContextPins, selection_tool: BaseTool,
                 hotkey_filter: HotkeyFilter, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(selection_layer, context_pins, selection_tool, hotkey_filter, app_config, cache,
                         key_config)
        # Segment values are the `ShapeMode` names, so they never change with translation:
        self._shape_control = SegmentedControl(
            [Segment(mode.name, mode.display_text(), ICON_PATH_RECT if mode == ShapeMode.RECTANGLE
                     else ICON_PATH_ELLIPSE) for mode in SHAPE_MODES], DisplayMode.ICON_AND_LABEL, parent=self)
        self._shape_control.set_value(ShapeMode.RECTANGLE.name)
        self._shape_control.valueChanged.connect(
            lambda value: self.tool_mode_changed.emit(ShapeMode[value].name))

        fixed_ratio = create_control_widget(cache, Cache.SHAPE_SELECTION_FIXED_ASPECT)
        if isinstance(fixed_ratio, QCheckBox):
            fixed_ratio.setText(FIXED_RATIO_LABEL)
        self._fixed_ratio = fixed_ratio

        def _update_ratio_tooltip(_=None) -> None:
            description = cache.get_tooltip(Cache.SHAPE_SELECTION_FIXED_ASPECT)
            keys = modifier_keys_text(self._key_config(), (KeyConfig.FIXED_ASPECT_MODIFIER,))
            fixed_ratio.setToolTip(FIXED_RATIO_TOOLTIP.format(description=description, keys=keys) if keys != ''
                                   else description)
        key_config.connect(fixed_ratio, KeyConfig.FIXED_ASPECT_MODIFIER, _update_ratio_tooltip)
        _update_ratio_tooltip()
        self.insert_into_layout(tool_section(SHAPE_SECTION_TITLE, self._shape_control, fixed_ratio))

        def _try_toggle() -> bool:
            if not self.selection_tool_is_active:
                return False
            self.toggle_shape()
            return True
        for config_key in (KeyConfig.TOGGLE_SELECTION_SHAPE_HOTKEY, selection_tool.get_activation_config_key()):
            self.register_hotkey(f'toggle_{config_key}', _try_toggle, config_key)

    @property
    def shape_control(self) -> SegmentedControl:
        """The Shape control."""
        return self._shape_control

    def toggle_shape(self) -> None:
        """Switches between rectangle and ellipse."""
        current = ShapeMode[self._shape_control.value()]
        self._shape_control.set_value(ShapeMode.ELLIPSE.name if current == ShapeMode.RECTANGLE
                                      else ShapeMode.RECTANGLE.name)
