"""Selection panel for the FreeSelectionTool class."""
from typing import Optional

from PySide6.QtWidgets import QApplication, QLabel

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.context_pins import ContextPins
from intrapaint.image.layers.selection_layer import SelectionLayer
from intrapaint.tools.base_tool import BaseTool
from intrapaint.ui.panel.tool_control_panels.selection_panel import SelectionPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import tool_section

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.free_selection_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


FREE_SECTION_TITLE = _tr('Free selection')
FREE_SECTION_HINT = _tr('Click adds a point. Enter closes the shape and applies it.')


class FreeSelectionPanel(SelectionPanel):
    """Selection panel for the FreeSelectionTool class: Mode, one line of instructions, then Selection."""

    def __init__(self, selection_layer: SelectionLayer, context_pins: ContextPins, selection_tool: BaseTool,
                 hotkey_filter: HotkeyFilter, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(selection_layer, context_pins, selection_tool, hotkey_filter, app_config, cache,
                         key_config)
        hint = QLabel(FREE_SECTION_HINT)
        hint.setWordWrap(True)
        self.insert_into_layout(tool_section(FREE_SECTION_TITLE, hint))
