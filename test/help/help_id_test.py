"""Tests that `set_help_id` tags widgets and actions with What's This text, and that config-backed fields, settings
controls and menu actions carry their keys' help IDs."""
import os
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menus.help_menu import HelpMenu
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_definitions import HelpDefinitions, help_id_for_config_key
from intrapaint.help.help_id import get_help_id, help_covers_children, set_help_id, whats_this_text
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.input_fields.field_factory import create_control_widget
from intrapaint.ui.modal.settings_controls import create_setting_control
from intrapaint.ui.panel.layer_ui.layer_flags import ALPHA_LOCK_FLAG, LOCK_FLAG, LayerFlagButton, LayerStateIcon
from intrapaint.ui.widget.color_button import ColorButton
from intrapaint.util.rich_text import escape_rich_text
from intrapaint.util.menu_builder import MenuBuilder
from test.base_test_case import IntraPaintTestCase, TEST_RESOURCE_DIR

FIXTURE_PATH = os.path.join(TEST_RESOURCE_DIR, 'help_definitions_test.json')


class HelpIdTest(IntraPaintTestCase):
    """What's This text from help IDs, using the help definitions fixture."""

    def setUp(self) -> None:
        super().setUp()
        definitions = HelpDefinitions.load(FIXTURE_PATH)
        definitions_patch = patch('intrapaint.help.help_definitions.default_definitions', return_value=definitions)
        definitions_patch.start()
        self.addCleanup(definitions_patch.stop)

    def test_sets_whats_this_from_entry(self) -> None:
        """The text holds the title, the summary and each body paragraph, escaped, and the ID is recorded."""
        widget = QWidget()
        set_help_id(widget, 'panel.generation')
        self.assertEqual(get_help_id(widget), 'panel.generation')
        self.assertEqual(widget.whatsThis(), '<p><b>Generation panel</b></p>'
                                             '<p>Settings for the next image generation.</p>'
                                             '<p>Each field applies to the next generation.</p>'
                                             '<p>Changes are saved as you make them.</p>')

    def test_stub_sets_no_text(self) -> None:
        """A stub entry records its ID but gives no What's This text."""
        widget = QWidget()
        widget.setWhatsThis('stale')
        set_help_id(widget, 'tool.brush')
        self.assertEqual(get_help_id(widget), 'tool.brush')
        self.assertEqual(widget.whatsThis(), '')

    def test_unknown_id_raises(self) -> None:
        """An ID with no entry raises `KeyError`, leaving the widget untagged."""
        widget = QWidget()
        with self.assertRaises(KeyError):
            set_help_id(widget, 'panel.missing')
        self.assertIsNone(get_help_id(widget))

    def test_text_is_translated_in_its_contexts(self) -> None:
        """Config text is translated in its definition file's context, and an entry's body in the help context."""
        entry = HelpDefinitions.load(FIXTURE_PATH).entry('panel.generation.denoising_strength')
        with patch.object(QApplication, 'translate', side_effect=lambda context, text: f'[{context}] {text}'):
            text = whats_this_text(entry)
        self.assertIn(f'<b>[config.cache] {entry.title.rstrip(":")}</b>', text)
        self.assertIn(f'[config.cache] {entry.summary}', text)
        self.assertIn('[help.help_definitions] Values above 0.8 &lt;mostly&gt; ignore', text)

    def test_control_widget_implicit_id(self) -> None:
        """A config field whose key no entry references carries the key's implicit ID and its label and description."""
        widget = create_control_widget(self.app_config, AppConfig.MAX_UNDO)
        self.assertEqual(get_help_id(widget), 'config.max_undo')
        self.assertIn(escape_rich_text(self.app_config.get_tooltip(AppConfig.MAX_UNDO)), widget.whatsThis())
        self.assertIn(f'<b>{self.app_config.get_label(AppConfig.MAX_UNDO).rstrip(":")}</b>', widget.whatsThis())

    def test_control_widget_explicit_id(self) -> None:
        """A config field whose key an entry references carries that entry's ID and text."""
        widget = create_control_widget(self.cache, Cache.DENOISING_STRENGTH)
        self.assertEqual(get_help_id(widget), 'panel.generation.denoising_strength')
        self.assertIn(escape_rich_text(self.cache.get_tooltip(Cache.DENOISING_STRENGTH)), widget.whatsThis())
        self.assertIn('ignore the original image', widget.whatsThis())

    def test_settings_controls(self) -> None:
        """A settings window control carries its key's help ID, which covers its inner widgets."""
        control = create_setting_control(self.app_config, AppConfig.MAX_UNDO, self.app_config, self.cache)
        self.assertEqual(get_help_id(control), 'config.max_undo')
        self.assertIn(escape_rich_text(self.app_config.get_tooltip(AppConfig.MAX_UNDO)), control.whatsThis())
        self.assertTrue(help_covers_children(control))

    def test_menu_action_has_key_text(self) -> None:
        """A menu action carries its `KeyConfig` key's help ID and What's This text."""
        window = QMainWindow()
        menu = HelpMenu(self.app_state, window, self.key_config, 'v0.0.0-test')
        menus = MenuBuilder(window, self.key_config)
        menus.add_commands(menu)
        action = menus.get_action_for_method(menu.show_about)
        self.assertIsInstance(action, QAction)
        self.assertEqual(get_help_id(action), 'config.about_shortcut')
        self.assertIn(escape_rich_text(self.key_config.get_tooltip(KeyConfig.ABOUT_SHORTCUT)), action.whatsThis())


class SharedHelpIdTest(IntraPaintTestCase):
    """Help IDs that several controls share, using the application's help definitions."""

    def test_key_binding_controls_share_an_id(self) -> None:
        """Every key binding control has one help ID, and every modifier control another."""
        cases = (((KeyConfig.ABOUT_SHORTCUT, KeyConfig.UNDO_SHORTCUT), HelpIds.WINDOW_SETTINGS_KEY_BINDING),
                 ((KeyConfig.LINE_MODIFIER, KeyConfig.FIXED_ASPECT_MODIFIER), HelpIds.WINDOW_SETTINGS_MODIFIER))
        for keys, help_id in cases:
            for key in keys:
                with self.subTest(key=key):
                    control = create_setting_control(self.key_config, key, self.app_config, self.cache)
                    self.assertEqual(get_help_id(control), help_id)
                    self.assertTrue(help_covers_children(control))

    def test_layer_flag_controls_share_an_id(self) -> None:
        """A flag's button in the layer properties and its icon in a layer row have the flag's help ID."""
        size = QSize(8, 8)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        layer = image_stack.create_layer()
        for flag, help_id in ((LOCK_FLAG, HelpIds.PANEL_LAYERS_LOCK),
                              (ALPHA_LOCK_FLAG, HelpIds.PANEL_LAYERS_ALPHA_LOCK)):
            with self.subTest(flag=flag.label):
                self.assertEqual(get_help_id(LayerFlagButton(flag)), help_id)
                self.assertEqual(get_help_id(LayerStateIcon(flag, layer)), help_id)

    def test_color_button_has_its_keys_id(self) -> None:
        """A color button has the help ID of the config key it edits, and none without a key."""
        button = ColorButton(self.app_config, self.cache, Cache.SHAPE_TOOL_LINE_COLOR)
        self.assertEqual(get_help_id(button), help_id_for_config_key(Cache.SHAPE_TOOL_LINE_COLOR))
        self.assertIsNone(get_help_id(ColorButton(self.app_config, self.cache, None)))
