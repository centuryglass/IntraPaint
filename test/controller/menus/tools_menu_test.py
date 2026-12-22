"""Tests the Tools menu's entries, their order and keys, and how they follow the active tool."""
from typing import Optional

from PySide6.QtWidgets import QMainWindow

from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.tools_menu import ToolsMenu, MENU_TOOLS, TOOL_GROUPS, key_text
from intrapaint.controller.tool_controller import ToolController
from intrapaint.help.help_definitions import help_entry
from intrapaint.help.help_id import get_help_id
from intrapaint.tools.base_tool import BaseTool
from intrapaint.tools.generation_area_tool import GenerationAreaTool
from intrapaint.ui.widget.tool_button import ToolButton
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_NO_IMAGE
from intrapaint.util.menu_builder import MenuBuilder
from test.tools.tool_test_case import ToolTestCase

SEPARATOR = '---'


class ToolsMenuTest(ToolTestCase):
    """Tests `ToolsMenu` with a `ToolController` that loads every tool."""

    def setUp(self) -> None:
        super().setUp()
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.controller = ToolController(self.image_stack, self.image_viewer, self.app_config, self.cache,
                                         self.key_config, use_hotkeys=False)
        self.window = QMainWindow()
        self.menu = ToolsMenu(self.app_state, self.controller, self.key_config)
        self.menus = MenuBuilder(self.window, self.key_config)
        self.menus.add_commands(self.menu)

    def _layout(self) -> list[str]:
        """Returns each entry's tool key, or `SEPARATOR`, in menu order."""
        by_action = {self.menu.tool_action(tool): tool for tool in self.controller.tools}
        return [SEPARATOR if action.isSeparator() else by_action[action].get_activation_config_key()
                for action in self.menus.menu_actions(MENU_TOOLS)]

    def _expected_layout(self) -> list[str]:
        """Returns the group layout for the controller's current tools."""
        keys = {tool.get_activation_config_key() for tool in self.controller.tools}
        layout: list[str] = []
        for group in TOOL_GROUPS:
            present = [key for key in group if key in keys]
            if present and layout:
                layout.append(SEPARATOR)
            layout.extend(present)
        return layout

    def _tool(self, config_key: str) -> BaseTool:
        tool = self.controller.find_tool_by_key(config_key)
        assert tool is not None
        return tool

    def _checked(self) -> list[Optional[BaseTool]]:
        """Returns the tools whose entries are checked."""
        return [tool for tool in self.controller.tools if self.menu.tool_action(tool).isChecked()]

    def test_lists_every_tool_in_group_order(self) -> None:
        """Every tool has one entry, in `TOOL_GROUPS` order, with separators only between non-empty groups."""
        layout = self._layout()
        self.assertEqual(layout, self._expected_layout())
        self.assertEqual(len([key for key in layout if key != SEPARATOR]), len(self.controller.tools))
        self.assertNotIn(KeyConfig.GENERATION_AREA_TOOL_KEY, layout)
        self.assertTrue(self.menus.get_menu(MENU_TOOLS).menuAction().isVisible())

    def test_tools_share_their_help_entries(self) -> None:
        """A tool's menu entry and button have its own help entry, titled with the tool's label."""
        for tool in self.controller.tools:
            with self.subTest(tool=tool.label):
                assert tool.HELP_ID is not None
                self.assertEqual(help_entry(tool.HELP_ID).title, tool.label)
                self.assertEqual(get_help_id(self.menu.tool_action(tool)), tool.HELP_ID)
                self.assertEqual(get_help_id(ToolButton(tool, self.app_config, self.key_config)), tool.HELP_ID)

    def test_entries_follow_the_active_tool(self) -> None:
        """Triggering an entry activates its tool, and the check mark follows the active tool however it changes."""
        self.assertEqual(self._checked(), [self.controller.active_tool])
        eraser = self._tool(KeyConfig.ERASER_TOOL_KEY)
        self.menu.tool_action(eraser).trigger()
        self.assertIs(self.controller.active_tool, eraser)
        self.assertEqual(self._checked(), [eraser])
        self.menu.tool_action(eraser).trigger()
        self.assertEqual(self._checked(), [eraser])
        text_tool = self._tool(KeyConfig.TEXT_TOOL_KEY)
        self.controller.active_tool = text_tool
        self.assertEqual(self._checked(), [text_tool])

    def test_added_and_removed_tools(self) -> None:
        """A removed tool's entry goes away, and an added generation area tool comes first, before a separator."""
        eraser = self._tool(KeyConfig.ERASER_TOOL_KEY)
        self.controller.remove_tool(eraser)
        self.assertIsNone(self.menu.tool_action(eraser))
        self.assertNotIn(KeyConfig.ERASER_TOOL_KEY, self._layout())
        self.assertEqual(self._layout(), self._expected_layout())
        gen_area_tool = GenerationAreaTool(self.image_stack, self.image_viewer, self.app_config, self.cache,
                                           self.key_config)
        self.controller.add_tool(gen_area_tool)
        self.assertEqual(self._layout()[:2], [KeyConfig.GENERATION_AREA_TOOL_KEY, SEPARATOR])
        self.assertEqual(self._layout(), self._expected_layout())
        self.controller.active_tool = gen_area_tool
        self.controller.remove_tool(gen_area_tool)
        self.assertEqual(self._layout(), self._expected_layout())
        self.assertEqual(self._checked(), [self.controller.active_tool])

    def test_entries_show_keys_without_binding_them(self) -> None:
        """An entry shows its tool's key after a tab and has no shortcut, and its text follows a rebinding."""
        draw_tool = self._tool(KeyConfig.DRAW_TOOL_KEY)
        action = self.menu.tool_action(draw_tool)
        assert action is not None
        bindings = self.key_config.get(KeyConfig.DRAW_TOOL_KEY)
        self.assertEqual(action.text(), f'{draw_tool.get_label_text()}\t{key_text(bindings)}')
        self.key_config.set(KeyConfig.DRAW_TOOL_KEY, ['Q', 'Ctrl+5'])
        self.assertEqual(action.text(), f'{draw_tool.get_label_text()}\tQ, Ctrl+5')
        self.key_config.set(KeyConfig.DRAW_TOOL_KEY, [])
        self.assertEqual(action.text(), f'{draw_tool.get_label_text()}\t')
        for tool in self.controller.tools:
            self.assertEqual(self.menu.tool_action(tool).shortcuts(), [])

    def test_entries_need_an_image(self) -> None:
        """Entries are enabled only while editing an image."""
        actions = [self.menu.tool_action(tool) for tool in self.controller.tools]
        self.assertTrue(all(action.isEnabled() for action in actions))
        self.app_state.set_app_state(APP_STATE_NO_IMAGE)
        self.assertFalse(any(action.isEnabled() for action in actions))
