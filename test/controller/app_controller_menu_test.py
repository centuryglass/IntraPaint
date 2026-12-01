"""Pins the main menu bar's structure and checks that each menu action's key config subcategory matches its menu."""
import sys
from typing import Any
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from src.config.key_config import KeyConfig
from src.config.cache import Cache
from src.controller.app_controller import AppController, MENU_FILE, MENU_EDIT, MENU_VIEW, MENU_IMAGE, MENU_LAYER, \
    MENU_SELECT, MENU_FILTERS, MENU_GENERATION, MENU_WINDOW, MENU_HELP, KEYBINDINGS_CATEGORY, ISSUES_LINK, \
    RELEASES_LINK, LICENSE_LINK, APP_VERSION
from src.controller.image_generation.image_generator import ImageGenerator
from src.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from src.controller.image_generation.sd_generator import LCM_SAMPLER, LCM_LORA_1_5, SDGenerator
from src.controller.image_generation.sd_webui_generator import SDWebUIGenerator
from src.ui.modal.settings_modal import SettingsModal
from src.util.application_state import AppStateTracker
from src.util.arg_parser import build_arg_parser
from src.util.menu_builder import MENU_DATA_ATTR, IS_MENU_ACTION_ATTR, MenuPath
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

SNAPSHOT_PATH = 'test/resources/menu_snapshots/mock_mode_menu_bar.json'
GENERATION_SNAPSHOT_PATH = 'test/resources/menu_snapshots/generation_menu_by_generator.json'
SEPARATOR = '----'
SUBCATEGORY_FOR_MENU = {
    MENU_FILE: 'File Menu',
    MENU_EDIT: 'Edit Menu',
    MENU_VIEW: 'View Menu',
    MENU_IMAGE: 'Image Menu',
    MENU_LAYER: 'Layer Menu',
    MENU_SELECT: 'Select Menu',
    MENU_FILTERS: 'Filters Menu',
    MENU_GENERATION: 'Generation Menu',
    MENU_WINDOW: 'Window Menu',
    MENU_HELP: 'Help Menu'
}


def _menu_tree(menu: QMenu) -> list[Any]:
    """Lists a menu's visible entries in order: labels, separators, and {submenu title: entries} for submenus."""
    entries: list[Any] = []
    for action in menu.actions():
        if not action.isVisible():
            continue
        if action.isSeparator():
            entries.append(SEPARATOR)
        elif action.menu() is not None:
            submenu = action.menu()
            assert submenu is not None
            entries.append({action.text(): _menu_tree(submenu)})
        else:
            entries.append(action.text() + (' [checkable]' if action.isCheckable() else ''))
    # Qt collapses separators that touch each other or the menu's ends, so the snapshot does too:
    shown: list[Any] = []
    for entry in entries:
        if entry == SEPARATOR and (len(shown) == 0 or shown[-1] == SEPARATOR):
            continue
        shown.append(entry)
    if len(shown) > 0 and shown[-1] == SEPARATOR:
        shown.pop()
    return shown


class TestAppControllerMenus(IntraPaintTestCase):
    """Tests the menu bar built by `AppController`."""

    def setUp(self):
        super().setUp()
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.args = args
        self.controller = AppController(args)

    def test_menu_bar_structure(self):
        """The menu bar's menus, order, separators, submenus and checkable entries match the snapshot."""
        menu_bar = self.controller._window.menuBar()
        tree = {}
        order = []
        for menu_action in menu_bar.actions():
            menu = menu_action.menu()
            if menu is None or not menu_action.isVisible():
                continue
            order.append(menu_action.text())
            tree[menu_action.text()] = _menu_tree(menu)
        self.assert_json_matches_snapshot({'menu_order': order, 'menus': tree}, SNAPSHOT_PATH)

    def _offline_generator(self, generator_class: type[ImageGenerator]) -> ImageGenerator:
        """Returns a generator whose connection, settings and panels are stubbed out, so loading it only builds its
        menu actions."""
        controller = self.controller
        generator = generator_class(controller._window, controller._image_stack, AppStateTracker(), self.args)
        for name, value in (('configure_or_connect', True), ('init_settings', None), ('unload_settings', None),
                            ('get_control_panel', None), ('get_controlnet_panel', None),
                            ('disconnect_or_disable', None)):
            setattr(generator, name, lambda *_args, _value=value: _value)
        return generator

    def test_generation_menu_by_generator(self):
        """The Generation menu matches the snapshot for each generator, and switching generators leaves no stray
        separators."""
        controller = self.controller
        cache = Cache()
        # Every generator action's condition check passes:
        cache.set(Cache.LORA_MODELS, [{'name': LCM_LORA_1_5, 'alias': LCM_LORA_1_5, 'path': 'lcm.safetensors'}])
        cache.set(Cache.STYLES, [{'name': 'style', 'prompt': '', 'negative_prompt': ''}])
        cache.update_options(Cache.SAMPLING_METHOD, [LCM_SAMPLER])
        mock_generator = controller._generator
        menu = controller.get_menu(MENU_GENERATION)

        def _raw_layout() -> list[str]:
            return [SEPARATOR if action.isSeparator() else action.text() for action in menu.actions()
                    if action.isVisible()]

        initial_layout = _raw_layout()
        snapshot = {'mock': _menu_tree(menu)}
        for name, generator_class in (('webui', SDWebUIGenerator), ('comfyui', SDComfyUIGenerator)):
            controller.load_image_generator(self._offline_generator(generator_class))
            snapshot[name] = _menu_tree(menu)
        controller.load_image_generator(mock_generator)
        self.assertEqual(_raw_layout(), initial_layout)
        self.assert_json_matches_snapshot(snapshot, GENERATION_SNAPSHOT_PATH)

    def test_generator_actions_call_the_loaded_generator(self):
        """After a generator switch, a Generation action shared with the previous generator calls the new one."""
        controller = self.controller
        Cache().set(Cache.LORA_MODELS, [{'name': 'lora', 'alias': 'lora', 'path': 'lora.safetensors'}])
        webui = self._offline_generator(SDWebUIGenerator)
        comfy = self._offline_generator(SDComfyUIGenerator)
        assert isinstance(webui, SDGenerator) and isinstance(comfy, SDGenerator)
        controller.load_image_generator(webui)
        controller.load_image_generator(comfy)
        for generator in (webui, comfy):
            # With LoRA images already loaded, the menu action opens the window directly:
            generator._lora_images = {}
        with patch.object(SDGenerator, '_open_lora_window', autospec=True) as open_lora_window:
            comfy.get_action_for_method(comfy.show_lora_window).trigger()
        self.assertEqual([call.args[0] for call in open_lora_window.call_args_list], [comfy])

    def test_menu_action_subcategories_match_menus(self):
        """Each @menu_action's key config subcategory names the menu that holds it."""
        key_config = KeyConfig()
        checked = 0
        for attr_name in dir(self.controller):
            method = getattr(self.controller, attr_name, None)
            if not callable(method) or not getattr(method, IS_MENU_ACTION_ATTR, False):
                continue
            data = getattr(method, MENU_DATA_ATTR)
            top_menu = MenuPath(data.menu_path.keys[0], data.menu_path.titles[0])
            self.assertEqual(key_config.get_subcategory(data.config_key), SUBCATEGORY_FOR_MENU[top_menu],
                             f'{data.config_key} is in the {top_menu.title} menu')
            checked += 1
        self.assertGreater(checked, 50)

    def test_menu_titles_have_unique_mnemonics(self):
        """Each top-level menu title has one accelerator, and no two menus share it."""
        letters = []
        for title in (menu.title for menu in SUBCATEGORY_FOR_MENU):
            self.assertEqual(title.count('&'), 1, title)
            letters.append(title[title.index('&') + 1].lower())
        self.assertEqual(len(set(letters)), len(letters))

    def test_keyboard_shortcuts_opens_keybinding_settings(self):
        """Edit > Keyboard shortcuts opens the settings window at the Keybindings category."""
        with patch.object(SettingsModal, 'show_modal') as show_modal:
            self.controller.show_keyboard_shortcuts()
        show_modal.assert_called_once_with(KEYBINDINGS_CATEGORY)
        modal = self.controller._settings_modal
        assert modal is not None
        self.assertIn(KEYBINDINGS_CATEGORY, modal.categories())

    def test_full_screen_entry_follows_window_state(self):
        """View > Full screen toggles the window's full screen flag, and its check state follows any change."""
        window = self.controller._window
        action = self.controller.get_action_for_method(self.controller.toggle_full_screen)
        self.assertTrue(action.isCheckable())
        self.assertFalse(action.isChecked())
        self.controller.toggle_full_screen()
        self.assertTrue(window.isFullScreen())
        self.assertTrue(action.isChecked())
        # A change made outside the menu, as a window manager would:
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowFullScreen)
        self.assertFalse(window.isFullScreen())
        self.assertFalse(action.isChecked())
        self.controller.toggle_full_screen()
        self.assertTrue(action.isChecked())
        self.controller.toggle_full_screen()
        self.assertFalse(window.isFullScreen())
        self.assertFalse(action.isChecked())

    def test_help_links_open_project_pages(self):
        """Help > Report a bug and Release notes open the issue tracker and the releases page."""
        with patch('src.controller.app_controller.webbrowser.open') as open_url:
            self.controller.open_issue_tracker()
            self.controller.open_release_notes()
        self.assertEqual([call.args[0] for call in open_url.call_args_list], [ISSUES_LINK, RELEASES_LINK])

    def test_about_dialogs(self):
        """Help > About IntraPaint shows the app version and links, and About Qt shows Qt's dialog."""
        with patch.object(QMessageBox, 'about') as about, patch.object(QMessageBox, 'aboutQt') as about_qt:
            self.controller.show_about()
            self.controller.show_about_qt()
        about.assert_called_once()
        text = about.call_args.args[2]
        for expected in (APP_VERSION, LICENSE_LINK, ISSUES_LINK):
            self.assertIn(expected, text)
        about_qt.assert_called_once()
        # Their recorded calls hold the window (test/qt_cycles.py):
        about.reset_mock()
        about_qt.reset_mock()

    def test_flatten_follows_active_layer_opacity(self):
        """Layer > Flatten is enabled while the active image layer's opacity is below 100%, and disabled at 100%."""
        image_stack = self.controller._image_stack
        layer = image_stack.active_layer
        action = self.controller.get_action_for_method(self.controller.flatten_layer)
        assert action is not None
        self.assertFalse(action.isEnabled())
        layer.opacity = 0.5
        self.assertTrue(action.isEnabled())
        layer.opacity = 1.0
        self.assertFalse(action.isEnabled())

    def test_fill_and_stroke_need_selection_and_paintable_layer(self):
        """Edit > Fill and Stroke selection are enabled only with a selection on an unlocked, non-group layer."""
        image_stack = self.controller._image_stack
        layer = image_stack.active_layer
        actions = [self.controller.get_action_for_method(method) for method in
                   (self.controller.fill_with_foreground, self.controller.fill_with_background,
                    self.controller.stroke_selection)]
        self.assertEqual([False] * 3, [action.isEnabled() for action in actions], 'no selection')
        image_stack.selection_layer.select_all()
        self.assertEqual([True] * 3, [action.isEnabled() for action in actions], 'selection')
        layer.locked = True
        self.assertEqual([False] * 3, [action.isEnabled() for action in actions], 'locked layer')
        layer.locked = False
        image_stack.active_layer = image_stack.create_layer_group()
        self.assertEqual([False] * 3, [action.isEnabled() for action in actions], 'group')


class TestAppControllerLayerSelectionMenus(IntraPaintTestCase):
    """Tests the Layer menu actions that act on every selected layer."""

    def setUp(self):
        super().setUp()
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.controller = AppController(args)
        self.image_stack = self.controller._image_stack
        root = self.image_stack.layer_stack
        self.lower = self.image_stack.create_layer('lower', layer_parent=root, layer_index=0)
        self.upper = self.image_stack.create_layer('upper', layer_parent=root, layer_index=0)

    def test_merge_action_follows_a_multi_selection(self):
        """Selecting several layers makes merge down "Merge 2 layers", enabled only while none is locked, and
        triggering it merges them. One selected layer brings back merge down."""
        merge_action = self.controller.get_action_for_method(self.controller.merge_layer_down)
        single_merge_text = merge_action.text()
        self.image_stack.select_layers([self.upper, self.lower], self.upper)
        self.assertEqual(merge_action.text(), 'Merge 2 layers')
        self.assertTrue(merge_action.isEnabled())
        self.lower.locked = True
        self.image_stack.select_layers([self.upper, self.lower], self.lower)
        self.assertFalse(merge_action.isEnabled())
        self.lower.locked = False
        self.image_stack.select_layers([self.upper, self.lower], self.upper)
        self.assertTrue(merge_action.isEnabled())
        merge_action.trigger()
        self.assertEqual(['upper', 'layer 1'], [layer.name for layer in self.image_stack.layer_stack.child_layers])
        self.assertEqual(merge_action.text(), single_merge_text)

    def test_actions_follow_a_multi_selection(self):
        """Selecting several layers gives duplicate and delete plural labels, and the menu actions stay usable through
        later updates, a duplicate, an undo and a return to one selected layer."""
        copy_action = self.controller.get_action_for_method(self.controller.copy_layer)
        delete_action = self.controller.get_action_for_method(self.controller.delete_layer)
        single_copy_text = copy_action.text()
        self.image_stack.select_layers([self.upper, self.lower], self.upper)
        self.assertEqual(copy_action.text(), 'Duplicate 2 layers')
        self.assertEqual(delete_action.text(), 'Delete 2 layers')
        self.assertIs(self.controller.get_action_for_method(self.controller.copy_layer), copy_action)
        copy_action.trigger()
        self.assertEqual(['upper copy', 'upper', 'lower copy', 'lower', 'layer 1'],
                         [layer.name for layer in self.image_stack.layer_stack.child_layers])
        self.controller.undo()
        self.image_stack.active_layer = self.lower
        self.assertEqual(copy_action.text(), single_copy_text)
        self.assertIs(self.controller.get_action_for_method(self.controller.delete_layer), delete_action)
