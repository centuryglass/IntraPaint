"""Tests removing docks from the main window and adding them back: `PanelDock.set_removed`, opening a removed dock,
the removed state in saved layouts, and the dock menu and Window > Panels entries."""
import dataclasses
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QMenu

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.menus.window_menu import MENU_WINDOW_PANELS, WindowMenu
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.modal_utils import REMEMBER_OPTION_CONFIRM
from intrapaint.ui.dock import saved_layouts
from intrapaint.ui.dock.dock_groups import tab_groups
from intrapaint.ui.dock.dock_menu import (MENU_ADD_PANEL_BACK, MENU_HIDE_PANEL, MENU_REMOVE_PANEL)
from intrapaint.ui.dock.dock_registry import DOCK_SPECS, DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.ui.dock.panel_dock import PanelDock
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase
from test.ui.dock.procedural_layout import use_procedural_layout

CONFIRM_PATH = 'intrapaint.ui.window.main_window.request_confirmation'


class DockRemovalTest(IntraPaintTestCase):
    """Builds MainWindows without AppController, with content in every dock but ControlNet, in the procedural
    layout: Tools, Image Generation and ControlNet over Layers, Color and Navigation, with Tools and Layers open."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: QSize(4000, 3000))
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        test_size = QSize(64, 64)
        self.image_stack = ImageStack(test_size, test_size, test_size, test_size, self.undo_stack, self.app_config,
                                      self.cache)
        self.windows: list[MainWindow] = []
        self.window = self._new_window()

    def tearDown(self) -> None:
        for window in self.windows:
            for dock in window.docks:
                dock.setFloating(False)
            window.hide()
        super().tearDown()

    def _new_window(self) -> MainWindow:
        window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                            self.key_config)
        self.windows.append(window)
        for dock in window.docks:
            if dock is not window.dock(DockID.CONTROLNET):
                dock.set_content(QLabel(dock.windowTitle()))
        window.resize(1600, 1000)
        window.show()
        window.layout().activate()
        return window

    def _dock(self, dock_id: DockID) -> PanelDock:
        return self.window.dock(dock_id)

    @staticmethod
    def _group_names(dock: PanelDock) -> set[str]:
        return {member.objectName() for member in dock.group()}

    @staticmethod
    def _menu_entries(menu: QMenu) -> dict[str, QAction]:
        return {action.text(): action for action in menu.actions() if not action.isSeparator()}

    def _rail_button_shown(self, dock: PanelDock) -> bool:
        return any(not button.isHidden() for button in self.window.rails.rail_for(dock).buttons
                   if button.dock is dock)

    def test_removing_the_open_dock_opens_the_next_dock_of_its_group(self) -> None:
        """A removed dock closes, loses its rail button, toggle action and place in the tab groups, and the next dock of
        its group opens in its place."""
        layers = self._dock(DockID.LAYERS)
        self.window.set_dock_removed(DockID.LAYERS, True)
        self.assertTrue(layers.is_removed)
        self.assertFalse(layers.is_available)
        self.assertTrue(layers.isHidden())
        self.assertFalse(layers.toggleViewAction().isVisible())
        self.assertFalse(self._rail_button_shown(layers))
        self.assertFalse(any(layers in group for group in tab_groups(self.window, self.window.docks)))
        self.assertFalse(self._dock(DockID.COLOR).isHidden())

    def test_adding_back_returns_the_dock_closed_to_its_group(self) -> None:
        """A dock added back is closed, behind its group's open dock, with its rail button back."""
        layers = self._dock(DockID.LAYERS)
        group = self._group_names(layers)
        self.window.set_dock_removed(DockID.LAYERS, True)
        self.window.set_dock_removed(DockID.LAYERS, False)
        self.assertFalse(layers.is_removed)
        self.assertTrue(layers.isHidden())
        self.assertFalse(self._dock(DockID.COLOR).isHidden())
        self.assertEqual(self._group_names(layers), group)
        self.assertTrue(self._rail_button_shown(layers))
        self.assertTrue(layers.toggleViewAction().isVisible())

    def test_removing_a_floating_dock_docks_it_back_first(self) -> None:
        """A floating dock that is removed returns to the group it floated out of, closed."""
        color = self._dock(DockID.COLOR)
        group = self._group_names(self._dock(DockID.LAYERS))
        color.setFloating(True)
        color.show()
        self.window.set_dock_removed(DockID.COLOR, True)
        self.assertFalse(color.isFloating())
        self.assertTrue(color.isHidden())
        self.assertEqual(self._group_names(self._dock(DockID.LAYERS)), group)

    def test_tools_cannot_be_removed(self) -> None:
        """The Tools dock's spec isn't removable, so removing it raises."""
        self.assertFalse(MainWindow.is_removable(DockID.TOOLS))
        with self.assertRaises(ValueError):
            self.window.set_dock_removed(DockID.TOOLS, True)
        self.assertFalse(self._dock(DockID.TOOLS).is_removed)

    def test_opening_a_removed_dock_floats_it_until_it_closes(self) -> None:
        """Code that opens a removed dock floats it. Closing it docks it back to its group, still removed."""
        layers = self._dock(DockID.LAYERS)
        group = self._group_names(self._dock(DockID.COLOR))
        self.window.set_dock_removed(DockID.LAYERS, True)
        layers.set_open(True)
        self.assertTrue(layers.isFloating())
        self.assertFalse(layers.isHidden())
        self.assertTrue(layers.is_removed)
        self.assertFalse(self._dock(DockID.COLOR).isHidden())
        layers.hide()
        self.assertFalse(layers.isFloating())
        self.assertTrue(layers.isHidden())
        self.assertTrue(layers.is_removed)
        self.assertEqual(self._group_names(self._dock(DockID.COLOR)), group)

    def test_key_opens_and_closes_a_removed_dock(self) -> None:
        """A removed dock's key floats it open, and closes it again."""
        layers = self._dock(DockID.LAYERS)
        self.window.set_dock_removed(DockID.LAYERS, True)
        self.assertTrue(layers.toggle_from_key())
        self.assertTrue(layers.isFloating())
        self.assertFalse(layers.isHidden())
        self.assertTrue(layers.toggle_from_key())
        self.assertTrue(layers.isHidden())
        self.assertFalse(layers.isFloating())
        self.assertTrue(layers.is_removed)

    def test_docking_an_open_removed_dock_by_hand_adds_it_back(self) -> None:
        """Docking a removed dock that floats open, as the floating title bar's dock button does, adds it back."""
        layers = self._dock(DockID.LAYERS)
        self.window.set_dock_removed(DockID.LAYERS, True)
        layers.set_open(True)
        layers.setFloating(False)
        self.assertFalse(layers.is_removed)
        self.assertFalse(layers.isHidden())

    def test_removed_state_survives_a_restart(self) -> None:
        """A restored window removes the docks the saved state removed, and a removed dock that floated open at save
        time comes back closed and docked."""
        self.window.set_dock_removed(DockID.COLOR, True)
        self.window.set_dock_removed(DockID.NAVIGATION, True)
        self._dock(DockID.NAVIGATION).set_open(True)
        saved = self.window.save_dock_state()
        removed = self.window.removed_dock_state()
        restored = self._new_window()
        self.assertTrue(restored.restore_dock_state(saved, removed))
        self.assertEqual({dock.objectName() for dock in restored.docks if dock.is_removed},
                         {DockID.COLOR, DockID.NAVIGATION, DockID.HISTORY})
        navigation = restored.dock(DockID.NAVIGATION)
        self.assertTrue(navigation.isHidden())
        self.assertFalse(navigation.isFloating())
        self.assertIn(DockID.NAVIGATION.value, {dock.objectName() for dock in restored.dock(DockID.LAYERS).group()})

    def test_removed_state_applies_without_a_saved_layout(self) -> None:
        """With no saved layout text, the first-run layout gets the removed state."""
        restored = self._new_window()
        self.assertFalse(restored.restore_dock_state('', {DockID.COLOR: True}))
        self.assertTrue(restored.dock(DockID.COLOR).is_removed)

    def test_close_saves_the_removed_state(self) -> None:
        """Closing the window stores which docks are removed."""
        self.window.set_dock_removed(DockID.COLOR, True)
        with patch('intrapaint.ui.window.main_window.QApplication.exit'):
            self.window.close_without_confirmation()
        self.assertTrue(self.cache.get(Cache.REMOVED_PANELS)[DockID.COLOR])
        self.assertFalse(self.cache.get(Cache.REMOVED_PANELS)[DockID.LAYERS])

    def test_applying_a_layout_applies_its_removed_state(self) -> None:
        """A layout applies its removed state, opening a dock it adds back where the layout has it open. A layout
        with no removed state adds back every dock that isn't removed by default."""
        saved = self.window.save_dock_state()
        self.window.set_dock_removed(DockID.LAYERS, True)
        self.assertTrue(self.window.apply_dock_state(saved, {DockID.COLOR: True}))
        self.assertFalse(self._dock(DockID.LAYERS).is_removed)
        self.assertFalse(self._dock(DockID.LAYERS).isHidden())
        self.assertTrue(self._dock(DockID.COLOR).is_removed)
        self.assertTrue(self.window.apply_dock_state(saved, None))
        self.assertEqual([dock.objectName() for dock in self.window.docks if dock.is_removed], [DockID.HISTORY])

    def test_a_rejected_layout_keeps_the_removed_state(self) -> None:
        """A layout that can't be restored leaves the removed docks as they were."""
        self.window.set_dock_removed(DockID.COLOR, True)
        self.assertFalse(self.window.apply_dock_state('not a layout', {DockID.LAYERS: True}))
        self.assertTrue(self._dock(DockID.COLOR).is_removed)
        self.assertFalse(self._dock(DockID.LAYERS).is_removed)

    def test_reset_adds_removed_docks_back(self) -> None:
        """Resetting the layout adds back every dock not removed by default."""
        self.window.set_dock_removed(DockID.COLOR, True)
        self.window.reset_dock_layout()
        self.assertFalse(self._dock(DockID.COLOR).is_removed)

    def test_docks_missing_from_the_state_take_their_default(self) -> None:
        """A dock whose spec is `removed_by_default` starts removed, and a removed state that doesn't name a dock gives
        it its default."""
        specs = tuple(dataclasses.replace(spec, removed_by_default=spec.dock_id == DockID.COLOR) for spec in DOCK_SPECS)
        with patch('intrapaint.ui.window.main_window.DOCK_SPECS', specs):
            window = self._new_window()
            self.assertTrue(window.dock(DockID.COLOR).is_removed)
            self.assertTrue(window.apply_dock_state(window.save_dock_state(), {DockID.LAYERS: True}))
            self.assertTrue(window.dock(DockID.COLOR).is_removed)
            self.assertTrue(window.dock(DockID.LAYERS).is_removed)
            self.assertTrue(window.apply_dock_state(window.save_dock_state(), {DockID.COLOR: False}))
            self.assertFalse(window.dock(DockID.COLOR).is_removed)

    def test_removal_asks_first(self) -> None:
        """Removing through `remove_dock_after_confirmation` does nothing if the user declines."""
        with patch(CONFIRM_PATH, return_value=False) as confirm:
            self.assertFalse(self.window.remove_dock_after_confirmation(DockID.COLOR))
        self.assertIn(self._dock(DockID.COLOR).windowTitle(), confirm.call_args.args[2])
        self.assertFalse(self._dock(DockID.COLOR).is_removed)
        with patch(CONFIRM_PATH, return_value=True):
            self.assertTrue(self.window.remove_dock_after_confirmation(DockID.COLOR))
        self.assertTrue(self._dock(DockID.COLOR).is_removed)

    def test_remembered_confirmation_skips_the_question(self) -> None:
        """Once the user chose not to be asked again, removal doesn't ask."""
        self.app_config.set(AppConfig.CONFIRM_PANEL_REMOVAL, REMEMBER_OPTION_CONFIRM)
        self.assertTrue(self.window.remove_dock_after_confirmation(DockID.COLOR))
        self.assertTrue(self._dock(DockID.COLOR).is_removed)

    def test_dock_menu_remove_and_add_back(self) -> None:
        """A removable dock's menu ends its own entries with "Remove panel...", and Tools' menu has none. A removed
        dock floating open has only "Add panel back" and "Hide panel"."""
        self.assertNotIn(MENU_REMOVE_PANEL, self._menu_entries(self.window.dock_menu(self._dock(DockID.TOOLS))))
        with patch(CONFIRM_PATH, return_value=True):
            self._menu_entries(self.window.dock_menu(self._dock(DockID.COLOR)))[MENU_REMOVE_PANEL].trigger()
        color = self._dock(DockID.COLOR)
        self.assertTrue(color.is_removed)
        color.set_open(True)
        entries = self._menu_entries(self.window.dock_menu(color))
        self.assertEqual(list(entries), [MENU_ADD_PANEL_BACK, MENU_HIDE_PANEL])
        entries[MENU_ADD_PANEL_BACK].trigger()
        self.assertFalse(color.is_removed)

    def test_window_menu_panels_entries(self) -> None:
        """Window > Panels has one entry per dock, checked while it isn't removed, with Tools disabled. Unchecking
        removes after confirmation, checking adds back, and the entries follow removals made elsewhere."""
        menu = WindowMenu(self.app_state, self.window, self.cache, self.key_config)
        menus = MenuBuilder(self.window, self.key_config)
        menus.add_commands(menu)
        actions = {action.text(): action for action in menus.menu_actions(MENU_WINDOW_PANELS)}
        self.assertEqual(list(actions), [spec.title for spec in DOCK_SPECS])
        self.assertEqual([title for title, action in actions.items() if not action.isChecked()],
                         [spec.title for spec in DOCK_SPECS if spec.removed_by_default])
        tools = actions[self._dock(DockID.TOOLS).windowTitle()]
        self.assertFalse(tools.isEnabled())
        color = actions[self._dock(DockID.COLOR).windowTitle()]
        with patch(CONFIRM_PATH, return_value=False):
            color.trigger()
        self.assertTrue(color.isChecked())
        self.assertFalse(self._dock(DockID.COLOR).is_removed)
        with patch(CONFIRM_PATH, return_value=True):
            color.trigger()
        self.assertFalse(color.isChecked())
        self.assertTrue(self._dock(DockID.COLOR).is_removed)
        color.trigger()
        self.assertFalse(self._dock(DockID.COLOR).is_removed)
        self.window.set_dock_removed(DockID.LAYERS, True)
        self.assertFalse(actions[self._dock(DockID.LAYERS).windowTitle()].isChecked())

    def test_saved_layouts_store_the_removed_state(self) -> None:
        """A named layout keeps the removed state it was saved with, and one saved without it has none."""
        saved_layouts.save_layout(self.cache, 'with', 'state', {DockID.COLOR: True})
        saved_layouts.save_layout(self.cache, 'without', 'state')
        self.assertEqual(saved_layouts.get_layout_removed_state(self.cache, 'with'), {DockID.COLOR.value: True})
        self.assertIsNone(saved_layouts.get_layout_removed_state(self.cache, 'without'))
