"""The recent tools strip in a dock rail: buttons for the most recently used tools, as many as fit."""
from typing import Optional

from PySide6.QtCore import QPoint, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.tool_controller import ToolController
from intrapaint.tools.base_tool import BaseTool
from intrapaint.ui.widget.tool_button import ToolButton
from intrapaint.ui.window.rail_style import RAIL_SPACING, SIDE_RAIL_WIDTH

# Smallest tool button the recent tools strip draws in a side rail:
RECENT_TOOL_SIZE = SIDE_RAIL_WIDTH


class RecentToolStrip(QWidget):
    """Shows as many of the most recently used tools as fit along its length, up to the configured maximum.

    The strip's minimum size is zero, so it never raises the minimum size of the rail or window. The tools' buttons
    are the strip's own.
    """

    def __init__(self, tool_controller: ToolController, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__()
        self._tool_controller = tool_controller
        self._app_config = ConfigRef(app_config)
        self._cache = cache
        self._key_config = key_config
        self._side = True
        self._buttons: dict[BaseTool, ToolButton] = {}
        self._recent: list[BaseTool] = []
        self._max_count = app_config.get(AppConfig.TOOLBAR_TOOL_BUTTON_COUNT)
        for tool_key in cache.get(Cache.RECENT_TOOLS):
            tool = tool_controller.find_tool_by_key(tool_key)
            if tool is not None and tool not in self._recent:
                self._recent.append(tool)
        for tool in tool_controller.tools:
            self._add_tool(tool)
        active = tool_controller.active_tool
        if active is not None:
            self._mark_active(active)
        tool_controller.tool_added.connect(self._add_tool)
        tool_controller.tool_removed.connect(self._remove_tool)
        tool_controller.active_tool_changed.connect(self._mark_active)
        app_config.connect(self, AppConfig.TOOLBAR_TOOL_BUTTON_COUNT, self._set_max_count)
        self._apply_side(True)

    @property
    def shown_tools(self) -> list[BaseTool]:
        """Returns the tools whose buttons are currently shown, most recent first."""
        return [tool for tool, button in self._buttons.items() if not button.isHidden()]

    def _button_extent(self) -> int:
        return RECENT_TOOL_SIZE if self._side else RECENT_TOOL_SIZE + 2

    def _apply_side(self, side: bool) -> None:
        self._side = side
        if side:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for button in self._buttons.values():
            button.set_edge_length(self._button_extent())
        self._layout_buttons()

    def set_side(self, side: bool) -> None:
        """Sets whether the strip runs top to bottom, in a side rail, or left to right, in a strip rail."""
        if side != self._side:
            self._apply_side(side)

    def sizeHint(self) -> QSize:
        """Returns room for the maximum number of buttons."""
        extent = self._button_extent()
        length = extent * self._max_count
        return QSize(extent, length) if self._side else QSize(length, extent)

    def minimumSizeHint(self) -> QSize:
        """Returns an empty size, so the strip takes only the space the rest of the rail leaves."""
        return QSize(0, 0)

    def _add_tool(self, tool: BaseTool) -> None:
        if tool in self._buttons:
            return
        button = ToolButton(tool, self._app_config(), self._key_config)
        button.setParent(self)
        button.set_edge_length(self._button_extent())
        button.tool_selected.connect(self._tool_controller.set_active_tool)
        button.hide()
        self._buttons[tool] = button
        if len(self._recent) < self._max_count and tool not in self._recent:
            self._recent.append(tool)
        self._layout_buttons()

    def _remove_tool(self, tool: BaseTool) -> None:
        button = self._buttons.pop(tool, None)
        if button is not None:
            button.setParent(None)
            button.deleteLater()
        if tool in self._recent:
            self._recent.remove(tool)
        self._layout_buttons()

    def _mark_active(self, active_tool: BaseTool) -> None:
        for tool, button in self._buttons.items():
            button.is_active = tool is active_tool
        if active_tool in self._recent:
            self._recent.remove(active_tool)
        self._recent.insert(0, active_tool)
        self._recent = self._recent[:max(self._max_count, 0)]
        self._cache.set(Cache.RECENT_TOOLS, [tool.get_activation_config_key() for tool in self._recent])
        self._layout_buttons()

    def _set_max_count(self, count: int) -> None:
        self._max_count = count
        self._recent = self._recent[:max(count, 0)]
        for tool in self._tool_controller.tools:
            if len(self._recent) >= count:
                break
            if tool not in self._recent:
                self._recent.append(tool)
        self._layout_buttons()
        self.updateGeometry()

    def _layout_buttons(self) -> None:
        """Places the first recent tools that fit, hiding the others."""
        extent = self._button_extent()
        length = self.height() if self._side else self.width()
        fit = max(0, (length + RAIL_SPACING) // (extent + RAIL_SPACING))
        shown = [tool for tool in self._recent if tool in self._buttons][:fit]
        for tool, button in self._buttons.items():
            if tool not in shown:
                button.hide()
        for idx, tool in enumerate(shown):
            offset = idx * (extent + RAIL_SPACING)
            button = self._buttons[tool]
            button.move(QPoint(0 if self._side else offset, offset if self._side else 0))
            button.show()

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Shows as many buttons as the new size fits."""
        super().resizeEvent(event)
        self._layout_buttons()
