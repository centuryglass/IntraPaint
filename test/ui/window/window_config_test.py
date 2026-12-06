"""Tests that the main window's dock rails show the stored config values they are built from."""
from typing import Optional
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLabel

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.tool_controller import ToolController
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker
from test.base_test_case import IntraPaintTestCase
from test.ui.window.procedural_layout import use_procedural_layout

LARGE_SCREEN = QSize(4000, 4000)
TAB_FONT_SIZE = 19


class WindowConfigTest(IntraPaintTestCase):
    """Builds a MainWindow and tool controller after setting non-default values, and checks the rails show them.

    These pin what the rails read while they are built, so a rail wired to the wrong config shows the wrong values.
    """

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: LARGE_SCREEN)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        self.window: Optional[MainWindow] = None

    def tearDown(self) -> None:
        if self.window is not None:
            self.window.hide()
        super().tearDown()

    def _build_window(self) -> tuple[MainWindow, ToolController]:
        size = QSize(64, 64)
        image_stack = ImageStack(size, size, size, size, UndoStack(), self.app_config, self.cache)
        window = MainWindow(image_stack, AppStateTracker(), HotkeyFilter(), self.app_config, self.cache,
                            self.key_config)
        window.dock(DockID.TOOLS).set_content(QLabel('tools'))
        tool_controller = ToolController(image_stack, window.image_panel.image_viewer, self.app_config, self.cache,
                                         self.key_config, use_hotkeys=False)
        window.set_tool_controller(tool_controller)
        window.resize(1280, 900)
        window.show()
        window.layout().activate()
        self.window = window
        return window, tool_controller

    def test_rail_button_font(self) -> None:
        """Rail buttons use the stored tab font size."""
        self.app_config.set(AppConfig.TAB_FONT_POINT_SIZE, TAB_FONT_SIZE)
        window, _ = self._build_window()
        buttons = window.rails.rail(Qt.DockWidgetArea.RightDockWidgetArea).buttons
        self.assertGreater(len(buttons), 0)
        for button in buttons:
            self.assertEqual(button.font().pointSize(), TAB_FONT_SIZE)

    def test_recent_tools(self) -> None:
        """The recent tool strip shows the active tool, then the stored recent tools, up to the stored count."""
        self.app_config.set(AppConfig.TOOLBAR_TOOL_BUTTON_COUNT, 2)
        self.cache.set(Cache.RECENT_TOOLS, [KeyConfig.ERASER_TOOL_KEY, KeyConfig.FILL_TOOL_KEY])
        window, tool_controller = self._build_window()
        strip = window.rails.recent_tools
        assert strip is not None
        active_tool = tool_controller.active_tool
        eraser = tool_controller.find_tool_by_key(KeyConfig.ERASER_TOOL_KEY)
        self.assertNotIn(active_tool, (None, eraser))
        self.assertCountEqual(strip.shown_tools, [active_tool, eraser])
