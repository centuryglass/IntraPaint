"""Selection panel for the SelectionBrushTool class."""
from typing import Optional

from PySide6.QtWidgets import QApplication

from src.config.cache import Cache
from src.config.key_config import KeyConfig
from src.hotkey_filter import HotkeyFilter
from src.image.context_pins import ContextPins
from src.image.layers.selection_layer import SelectionLayer
from src.tools.base_tool import BaseTool
from src.ui.input_fields.selection_mode_bar import modifier_keys_text
from src.ui.input_fields.slider_field import SliderField
from src.ui.layout.label_column_layout import normalize_row_label
from src.ui.panel.tool_control_panels.selection_panel import SelectionPanel
from src.ui.panel.tool_control_panels.stroke_block import PIXEL_SUFFIX, tool_section
from src.util.shared_text import keys_tooltip
from src.util.visual.selection_mode import SelectionModifiers

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.brush_selection_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


# Also used by the draw tool's mode toggle:
TOOL_MODE_SELECT = _tr('Select')
TOOL_MODE_DESELECT = _tr('Deselect')
BRUSH_SECTION_TITLE = _tr('Brush')
# The mode hint is these sentences joined by spaces, leaving out the ones whose modifier is unbound:
HINT_SUBTRACT = _tr('Hold {keys} to subtract.')
HINT_LINE = _tr('{keys} draws a straight line.')
HINT_PINS = _tr('Right-click adds a context pin.')


class BrushSelectionPanel(SelectionPanel):
    """Selection panel for the SelectionBrushTool class: Mode, a Brush section with the Size field, then
    Selection."""

    def __init__(self, selection_layer: SelectionLayer, context_pins: ContextPins, selection_tool: BaseTool,
                 hotkey_filter: HotkeyFilter) -> None:
        super().__init__(selection_layer, context_pins, selection_tool, hotkey_filter,
                         modifiers=SelectionModifiers.BRUSH)
        cache = Cache()
        key_config = KeyConfig()
        minimum, maximum, step = cache.get_range(Cache.SELECTION_BRUSH_SIZE)
        assert minimum is not None and maximum is not None and step is not None
        size_field = SliderField(normalize_row_label(cache.get_label(Cache.SELECTION_BRUSH_SIZE)),
                                 cache.get(Cache.SELECTION_BRUSH_SIZE), minimum, maximum, step=step,
                                 suffix=PIXEL_SUFFIX, parent=self)
        size_field.setToolTip(keys_tooltip(cache.get_tooltip(Cache.SELECTION_BRUSH_SIZE),
                                         key_config.get(KeyConfig.BRUSH_SIZE_DECREASE),
                                         key_config.get(KeyConfig.BRUSH_SIZE_INCREASE)))

        def _field_changed(value: int | float) -> None:
            if cache.get(Cache.SELECTION_BRUSH_SIZE) != value:
                cache.set(Cache.SELECTION_BRUSH_SIZE, int(value))

        size_field.valueChanged.connect(_field_changed)
        cache.connect(size_field, Cache.SELECTION_BRUSH_SIZE, size_field.set_value)
        self._size_field = size_field
        self.insert_into_layout(tool_section(BRUSH_SECTION_TITLE, size_field))

        def _update_hint(_=None) -> None:
            subtract_keys = modifier_keys_text((KeyConfig.SELECTION_SUBTRACT_MODIFIER,))
            line_keys = modifier_keys_text((KeyConfig.LINE_MODIFIER,))
            sentences = [HINT_SUBTRACT.format(keys=subtract_keys) if subtract_keys != '' else '',
                         HINT_LINE.format(keys=line_keys) if line_keys != '' else '',
                         HINT_PINS if cache.get(Cache.IMAGE_GENERATION_AVAILABLE) else '']
            self.set_mode_hint(' '.join(sentence for sentence in sentences if sentence != ''))
        cache.connect(size_field, Cache.IMAGE_GENERATION_AVAILABLE, _update_hint)
        for config_key in (KeyConfig.SELECTION_SUBTRACT_MODIFIER, KeyConfig.LINE_MODIFIER):
            key_config.connect(size_field, config_key, _update_hint)
        _update_hint()

    @property
    def size_field(self) -> SliderField:
        """The brush Size field."""
        return self._size_field
