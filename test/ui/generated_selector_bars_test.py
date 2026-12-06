"""Tests that the generated image selector's bars show the stored config values and key bindings they read."""
from intrapaint.config.application_config import AppConfig
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.generated_selector_bars import (NEXT_BUTTON_TOOLTIP, PREVIOUS_BUTTON_TOOLTIP, VIEW_SINGLE,
                                                   SelectorButtonBar, SelectorTopBar, _control_hint)
from intrapaint.ui.input_fields.check_box import CheckBox
from intrapaint.ui.widget.shortcut_tooltip import shortcut_tooltip_text
from intrapaint.util.visual.key_hint_text import rich_text_key_hints
from test.base_test_case import IntraPaintTestCase

# pylint: disable=protected-access


class GeneratedSelectorBarsTest(IntraPaintTestCase):
    """Builds each bar after setting non-default values, and checks it shows them."""

    def test_top_bar_view_options_show_stored_values(self) -> None:
        """Both copies of each view option start with its stored value."""
        stored = {AppConfig.SHOW_SELECTIONS_IN_GENERATION_OPTIONS: False,
                  AppConfig.SELECTION_SCREEN_ZOOMS_TO_CHANGED: False,
                  AppConfig.SHOW_OPTIONS_FULL_RESOLUTION: True}
        app_config = self.app_config
        for key, value in stored.items():
            app_config.set(key, value)
        bar = SelectorTopBar(self.app_config, self.key_config)
        for container in (bar._view_options, bar._popover):
            boxes = container.findChildren(CheckBox)
            self.assertEqual([box.isChecked() for box in boxes], list(stored.values()))

    def test_top_bar_shows_the_zoom_toggle_binding(self) -> None:
        """The view mode keycap shows the zoom toggle binding."""
        self.key_config.set(KeyConfig.ZOOM_TOGGLE, ['Ctrl+J'])
        bar = SelectorTopBar(self.app_config, self.key_config)
        bar.set_view_mode(VIEW_SINGLE)
        self.assertEqual(bar._view_mode_keycap.text, ['Ctrl+J'])

    def test_button_bar_tooltips_show_the_browse_bindings(self) -> None:
        """The previous and next buttons' tooltips name their bindings."""
        key_config = self.key_config
        key_config.set(KeyConfig.MOVE_LEFT, ['Ctrl+H'])
        key_config.set(KeyConfig.MOVE_RIGHT, ['Ctrl+L'])
        bar = SelectorButtonBar(key_config)
        self.assertEqual(bar._prev_button.toolTip(), shortcut_tooltip_text(PREVIOUS_BUTTON_TOOLTIP, ['Ctrl+H']))
        self.assertEqual(bar._next_button.toolTip(), shortcut_tooltip_text(NEXT_BUTTON_TOOLTIP, ['Ctrl+L']))

    def test_control_hint_shows_the_pan_binding(self) -> None:
        """The control hint names the pan binding in both views."""
        self.key_config.set(KeyConfig.PAN_VIEW_KEY, ['Ctrl+P'])
        for single_view in (False, True):
            with self.subTest(single_view=single_view):
                self.assertIn(rich_text_key_hints(['Ctrl+P']), _control_hint(self.key_config, single_view, 4))
