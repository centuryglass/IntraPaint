"""Tests the Stable Diffusion generation panel: its sections, the action block, edit mode handling, bindings to config
values, prompt tools, More menu, Advanced section and where each control sits in both orientations."""
from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt, QTranslator
from PySide6.QtGui import QKeyEvent, QPalette, QWheelEvent
from PySide6.QtWidgets import QApplication, QBoxLayout, QComboBox, QPushButton, QScrollArea, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from sd_backend_client import ParameterDef

from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import save_parameter_defs
from intrapaint.ui.ink_style import PRIMARY_BUTTON_PROPERTY, caution_color
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.panel_fit import Orientation
from intrapaint.ui.panel.generators.comfyui_advanced_controls import ComfyUIAdvancedControls
from intrapaint.ui.panel.generators.prompt_boxes import (NEGATIVE_PROMPT_MAX_LINES, NEGATIVE_PROMPT_MIN_LINES,
                                                  PROMPT_MAX_LINES, PROMPT_MIN_LINES)
from intrapaint.ui.panel.generators.stable_diffusion_panel import (NOTE_IMG2IMG, NOTE_TXT2IMG, CONTEXT_OFF,
                                                            PLACEHOLDER_NO_MODELS, SECTION_TITLE_ADVANCED,
                                                            SECTION_TITLE_MASK,
                                                            SECTION_TITLE_PROMPT, SECTION_TITLE_SAMPLING,
                                                            SECTION_TITLE_SIZE, StableDiffusionPanel)
from intrapaint.ui.panel.generators.field_pair import FieldPair
from intrapaint.ui.panel.generators.variation_hook import MENU_TEXT_TEST_VARIATIONS, MENU_TEXT_TEST_VARIATIONS_BLOCKED
from intrapaint.ui.panel.generators.webui_advanced_controls import (SUMMARY_RESTORE_FACES, SUMMARY_TILING,
                                                                    VARIATION_OFF, WebUIAdvancedControls)
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.application_state import APP_STATE_EDITING
from intrapaint.util.generation_area_utils import RESOLUTION_RULE_MANUAL, RESOLUTION_RULE_MATCH_AREA
from intrapaint.util.shared_constants import EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT, EDIT_MODE_TXT2IMG
from intrapaint.util.translation import TRANSLATION_DIR
from test.base_test_case import IntraPaintTestCase
from test.ui.panel.tool_panel_test import settle_layouts
from test.ui.panel_capture import PanelHost, tell_orientation

SIDE = Orientation.SIDE
STRIP = Orientation.STRIP


def _host(panel: StableDiffusionPanel, orientation: Orientation, size: QSize) -> None:
    panel.resize(size)
    tell_orientation(panel, orientation, size)
    settle_layouts(panel)


def _rect_in(widget: QWidget, panel: QWidget):
    return widget.rect().translated(widget.mapTo(panel, QPoint(0, 0)))


class StableDiffusionPanelTest(IntraPaintTestCase):
    """Tests the WebUI form of the panel, and the ComfyUI form where it differs."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.panel = StableDiffusionPanel(True, self.app_state, self.cache, self.app_config)
        self.panel.set_advanced_content(WebUIAdvancedControls(self.cache))

    def _visible(self, widget) -> bool:
        return not widget.isHidden()

    def _section(self, title: str) -> PanelSection:
        return next(section.widget for section in self.panel.sections if section.title == title)

    def test_sections_follow_how_often_they_are_used(self) -> None:
        """The sections run from Prompt to Advanced, the most used first."""
        self.assertEqual([section.title for section in self.panel.sections],
                         [SECTION_TITLE_PROMPT, SECTION_TITLE_MASK, SECTION_TITLE_SAMPLING, SECTION_TITLE_SIZE,
                          SECTION_TITLE_ADVANCED])

    def test_sweepable_fields_offer_test_variations(self) -> None:
        """The sweepable numeric fields' and dropdowns' context menu offers "Test variations...", which asks for the field's key and label.

        No field offers it until the generator says which keys it can sweep, and other fields never do.
        """
        hook = self.panel.variation_hook
        self.assertIsNone(hook.build_menu(Cache.GUIDANCE_SCALE, 'CFG scale'))
        hook.available_check = lambda key: key == Cache.GUIDANCE_SCALE
        self.assertIsNone(hook.build_menu(Cache.SAMPLING_STEPS, 'Steps'))
        menu = hook.build_menu(Cache.GUIDANCE_SCALE, 'CFG scale')
        assert menu is not None
        self.assertEqual([action.text() for action in menu.actions()], [MENU_TEXT_TEST_VARIATIONS])
        requests: list[tuple[str, str]] = []
        hook.requested.connect(lambda key, label: requests.append((key, label)))
        menu.actions()[0].trigger()
        menu.deleteLater()
        self.assertEqual(requests, [(Cache.GUIDANCE_SCALE, 'CFG scale')])

        # pylint: disable=protected-access
        for field in (self.panel._cfg_scale_field, self.panel._steps_field, self.panel._denoising_field,
                      self.panel._clip_skip_field, self.panel._sampler_combobox, self.panel._model_combobox,
                      self.panel._masked_content_combobox):
            self.assertEqual(field.contextMenuPolicy(), Qt.ContextMenuPolicy.CustomContextMenu)
        for field in (self.panel._batch_size_field, self.panel._resolution_rule_combobox):
            self.assertNotEqual(field.contextMenuPolicy(), Qt.ContextMenuPolicy.CustomContextMenu)

    def test_blocked_sweep_shows_a_disabled_entry(self) -> None:
        """A target with a blocked reason shows the entry disabled with the reason, and others still show no menu."""
        hook = self.panel.variation_hook
        hook.available_check = lambda _key: False
        hook.blocked_reason = lambda key: 'ComfyUI only' if key == Cache.SD_MODEL else None
        self.assertIsNone(hook.build_menu(Cache.GUIDANCE_SCALE, 'CFG scale'))
        menu = hook.build_menu(Cache.SD_MODEL, 'Model')
        assert menu is not None
        self.assertEqual([(action.text(), action.isEnabled()) for action in menu.actions()],
                         [(MENU_TEXT_TEST_VARIATIONS_BLOCKED.format(reason='ComfyUI only'), False)])
        menu.deleteLater()

    def test_rarely_used_sections_start_collapsed(self) -> None:
        """Prompt, Mask and Sampling start open, and Size and batch and Advanced start collapsed."""
        expanded = {section.title: section.widget.is_expanded() for section in self.panel.sections}
        self.assertEqual(expanded, {SECTION_TITLE_PROMPT: True, SECTION_TITLE_MASK: True, SECTION_TITLE_SAMPLING: True,
                                    SECTION_TITLE_SIZE: False, SECTION_TITLE_ADVANCED: False})

    def test_edit_mode_control_follows_cache_both_ways(self) -> None:
        """Picking a mode in the header sets the edit mode, and a Cache change moves the selection."""
        cache = self.cache
        control = self.panel.edit_mode_control
        self.assertTrue(self.panel.header.isAncestorOf(control))
        control.setCurrentIndex(control.findData(EDIT_MODE_TXT2IMG))
        self.assertEqual(cache.get(Cache.EDIT_MODE), EDIT_MODE_TXT2IMG)
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self.assertEqual(control.currentData(), EDIT_MODE_IMG2IMG)

    def test_action_block_and_mask_section_follow_the_edit_mode(self) -> None:
        """Denoising shows in Inpaint and Image to image, context and the Mask section in Inpaint only. CFG scale,
        steps and batch size show in every mode, and a note above Generate names any other mode."""
        cache = self.cache
        denoising, cfg_scale, steps, batch_size, context = self.panel.action_fields
        mask = self._section(SECTION_TITLE_MASK)
        expected = {
            EDIT_MODE_INPAINT: (True, True, None),
            EDIT_MODE_IMG2IMG: (True, False, NOTE_IMG2IMG),
            EDIT_MODE_TXT2IMG: (False, False, NOTE_TXT2IMG),
        }
        for mode, (denoise_shown, inpaint_only_shown, note) in expected.items():
            with self.subTest(mode=mode):
                cache.set(Cache.EDIT_MODE, mode)
                _host(self.panel, SIDE, QSize(340, 900))
                self.assertEqual(self._visible(denoising), denoise_shown)
                for field in (cfg_scale, steps, batch_size):
                    self.assertTrue(self._visible(field))
                self.assertEqual(self._visible(context), inpaint_only_shown)
                self.assertEqual(self._visible(mask), inpaint_only_shown)
                self.assertEqual(self._visible(self.panel.mode_note), note is not None)
                if note is not None:
                    self.assertEqual(self.panel.mode_note.text(), note)

    def test_generate_summary_follows_size_and_counts(self) -> None:
        """The Generate button's summary shows the image count and the generation size."""
        cache = self.cache
        cache.set(Cache.BATCH_COUNT, 5)
        cache.set(Cache.BATCH_SIZE, 1)
        cache.set(Cache.GENERATION_SIZE, QSize(512, 768))
        self.assertTrue(self.panel.generate_button.summary.startswith('5 x 512x768'))

    def test_denoising_field_fits_a_two_decimal_value_without_eliding(self) -> None:
        """The denoising field's minimum width holds its label and a value such as 0.45."""
        field = self.panel.action_fields[0]
        field.set_value(0.45)
        self.assertGreaterEqual(field.minimumWidth(), field.unelided_width((0.45,)))
        _host(self.panel, STRIP, QSize(1100, 400))
        self.assertGreaterEqual(field.width(), field.unelided_width((0.45,)))

    def test_stacked_action_fields_fill_the_column(self) -> None:
        """In a strip, batch size and context are as wide as the denoising field above them."""
        _host(self.panel, STRIP, QSize(1100, 400))
        denoising, _, _, batch_size, context = self.panel.action_fields
        self.assertEqual(batch_size.width(), denoising.width())
        self.assertEqual(context.width(), denoising.width())

    def test_generate_button_takes_only_its_summary_line_in_a_side_panel(self) -> None:
        """A side panel's Generate button grows to two lines and no further, and a strip's grows to three."""
        button = self.panel.generate_button
        _host(self.panel, SIDE, QSize(340, 1200))
        self.assertEqual(button.maximumHeight(), button.sizeHint().height())
        _host(self.panel, STRIP, QSize(1100, 400))
        self.assertGreater(button.maximumHeight(), button.sizeHint().height())

    def test_edit_mode_selector_takes_the_caution_color_outside_inpaint(self) -> None:
        """The header's mode selector draws its text in the caution color in any mode but Inpaint."""
        color = caution_color()
        if color is None:
            self.skipTest('The test theme has no caution color')
        cache = self.cache
        control = self.panel.edit_mode_control
        for mode, cautioned in ((EDIT_MODE_TXT2IMG, True), (EDIT_MODE_IMG2IMG, True), (EDIT_MODE_INPAINT, False)):
            with self.subTest(mode=mode):
                cache.set(Cache.EDIT_MODE, mode)
                text = control.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)
                self.assertEqual(text == color, cautioned)

    def test_resolution_rule_selector_takes_the_caution_color_when_manual(self) -> None:
        """The Advanced section's resolution rule selector draws its text in the caution color under the Manual rule."""
        color = caution_color()
        if color is None:
            self.skipTest('The test theme has no caution color')
        cache = self.cache
        control = self.panel._resolution_rule_combobox  # pylint: disable=protected-access
        for rule, cautioned in ((RESOLUTION_RULE_MANUAL, True), (RESOLUTION_RULE_MATCH_AREA, False)):
            with self.subTest(rule=rule):
                cache.set(Cache.GENERATION_RESOLUTION_RULE, rule)
                text = control.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)
                self.assertEqual(text == color, cautioned)

    def test_numeric_fields_follow_config(self) -> None:
        """Slider fields write their config values, and follow changes to them."""
        cache = self.cache
        cache.set(Cache.INPAINT_FULL_RES, True)
        denoising, cfg_scale, steps, batch_size, context = self.panel.action_fields
        fields = [(denoising, cache, Cache.DENOISING_STRENGTH, 0.4),
                  (cfg_scale, cache, Cache.GUIDANCE_SCALE, 6),
                  (steps, cache, Cache.SAMPLING_STEPS, 12),
                  (batch_size, cache, Cache.BATCH_SIZE, 2),
                  (context, cache, Cache.INPAINT_FULL_RES_PADDING, 48),
                  (self.panel._batch_count_field, cache, Cache.BATCH_COUNT, 3),
                  (self.panel._mask_blur_field, self.app_config, AppConfig.MASK_BLUR, 9)]
        for field, config, key, value in fields:
            with self.subTest(key=key):
                field.set_value(value)
                self.assertEqual(config.get(key), value)
                config.set(key, value + field.step())
                self.assertAlmostEqual(field.value(), value + field.step())

    def test_context_toggle_limits_context_on_and_off(self) -> None:
        """The toggle in the context field limits context. While it is off, the field reads whole area and ignores the
        wheel, so the wheel scrolls the panel."""
        cache = self.cache
        context = self.panel.context_field
        cache.set(Cache.INPAINT_FULL_RES, True)
        self.assertFalse(context.is_off())
        context.set_pressure_link_enabled(False)
        self.assertFalse(cache.get(Cache.INPAINT_FULL_RES))
        self.assertTrue(context.is_off())
        self.assertEqual(context.value_text(), CONTEXT_OFF)
        value = context.value()
        wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(context, wheel)
        self.assertFalse(wheel.isAccepted())
        self.assertEqual(context.value(), value)
        cache.set(Cache.INPAINT_FULL_RES, True)
        self.assertFalse(context.is_off())
        self.assertNotEqual(context.value_text(), CONTEXT_OFF)

    def test_tiling_locks_context_limit_off_and_keeps_the_setting(self) -> None:
        """While tiling is on, the context field reads whole area and its toggle ignores clicks and Space. The context limit
        stays set, so it comes back when tiling ends."""
        cache = self.cache
        context = self.panel.context_field
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        cache.set(Cache.WEBUI_TILING, True)
        self.assertTrue(context.is_off())
        self.assertTrue(context.toggle_locked())
        self.assertTrue(cache.get(Cache.INPAINT_FULL_RES))
        space = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, ' ')
        QApplication.sendEvent(context, space)
        self.assertTrue(context.is_off())
        self.assertTrue(cache.get(Cache.INPAINT_FULL_RES))
        cache.set(Cache.WEBUI_TILING, False)
        self.assertFalse(context.is_off())
        self.assertFalse(context.toggle_locked())

    def test_tiling_button_shows_while_tiling_and_turns_it_off(self) -> None:
        """The action block's tiling button shows in the caution color while tiling is on, and clicking it turns
        tiling off."""
        cache = self.cache
        button = self.panel.tiling_button
        self.assertTrue(self.panel.action_block.isAncestorOf(button))
        self.assertFalse(self._visible(button))
        cache.set(Cache.WEBUI_TILING, True)
        self.assertFalse(self._visible(button), 'Tiling only applies while the WebUI is connected')
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        self.assertTrue(self._visible(button))
        color = caution_color()
        if color is not None:
            self.assertEqual(button.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText), color)
        button.click()
        self.assertFalse(cache.get(Cache.WEBUI_TILING))
        self.assertFalse(self._visible(button))

    def test_comfyui_panel_never_shows_the_tiling_button(self) -> None:
        """ComfyUI has no tiling option, so its panel hides the button whatever the WebUI's setting is."""
        cache = self.cache
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        cache.set(Cache.WEBUI_TILING, True)
        panel = StableDiffusionPanel(False, self.app_state, self.cache, self.app_config)
        self.assertFalse(self._visible(panel.tiling_button))

    def test_moved_controls_are_reachable_in_their_new_places(self) -> None:
        """Model is in the Prompt section, Describe in the More menu, and the context limit in the context field."""
        self.assertTrue(self._section(SECTION_TITLE_PROMPT).isAncestorOf(self.panel.model_combobox))
        describe = self.panel.more_menu_buttons[0]
        self.assertTrue(self.panel.more_content().isAncestorOf(describe))
        self.assertTrue(self._visible(describe))
        self.assertTrue(self.panel.context_field.pressure_link_available())
        self.assertTrue(self.panel.action_block.isAncestorOf(self.panel.context_field))

    def test_reveal_resolution_expands_size_and_focuses_the_field(self) -> None:
        """Revealing the resolution in a tall side panel expands the collapsed Size and batch section and focuses the
        width box."""
        self.panel.show()
        _host(self.panel, SIDE, QSize(360, 1400))
        size_section = self._section(SECTION_TITLE_SIZE)
        self.assertTrue(size_section.is_collapsed())
        self.panel.reveal_resolution()
        field = self.panel.resolution_input
        self.assertFalse(size_section.is_collapsed())
        self.assertTrue(field.isVisible())
        self.assertIs(self.panel.focusWidget(), field.focusProxy())

    def test_reveal_resolution_in_a_short_side_panel_uses_the_popover(self) -> None:
        """A side panel with no room for the Size and batch section once it expands opens the section's body in its
        popover."""
        self.panel.show()
        _host(self.panel, SIDE, QSize(360, 400))
        self.panel.reveal_resolution()
        popover = self.panel._section_popover  # pylint: disable=protected-access
        self.assertTrue(popover.isVisible())
        self.assertIs(popover.focusWidget(), self.panel.resolution_input.focusProxy())
        popover.hide()

    def test_reveal_resolution_opens_a_section_without_room_in_its_popover(self) -> None:
        """In a strip with no room for the Size and batch section's body, revealing the resolution opens the body in
        the section's popover and focuses the field there."""
        self.panel.show()
        _host(self.panel, STRIP, QSize(700, 260))
        self.panel.reveal_resolution()
        size_section = self._section(SECTION_TITLE_SIZE)
        self.assertTrue(size_section.is_collapsed())
        popover = self.panel._section_popover  # pylint: disable=protected-access
        self.assertTrue(popover.isVisible())
        field = self.panel.resolution_input
        self.assertTrue(popover.isAncestorOf(field))
        self.assertIs(popover.focusWidget(), field.focusProxy())
        popover.hide()
        self.assertTrue(size_section.body.isAncestorOf(field))

    def test_mask_popover_stays_open_while_its_controls_change_the_layout(self) -> None:
        """Changing the mask blur or toggling soft inpainting re-plans the panel, which keeps the Mask section in its
        popover, and the popover grows to hold the controls that appear."""
        cache = self.cache
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, True)
        self.panel.show()
        _host(self.panel, SIDE, QSize(360, 400))
        mask_section = self._section(SECTION_TITLE_MASK)
        self.assertTrue(mask_section.is_collapsed())
        self.panel.reveal_control(self.panel._mask_section, self.panel._mask_blur_field)  # pylint: disable=protected-access
        popover = self.panel._section_popover  # pylint: disable=protected-access
        self.assertTrue(popover.isVisible())
        hint = self.panel._soft_inpainting_controls.hint  # pylint: disable=protected-access
        try:
            self.app_config.set(AppConfig.MASK_BLUR, 2)
            self.assertTrue(popover.isVisible())
            height = popover.height()
            cache.set(Cache.SOFT_INPAINTING, True)
            self.assertTrue(popover.isVisible())
            self.assertTrue(mask_section.is_collapsed())
            self.assertTrue(popover.isAncestorOf(hint))
            self.assertFalse(hint.isHidden())
            self.assertGreater(popover.height(), height)
            self.app_config.set(AppConfig.MASK_BLUR, 12)
            self.assertTrue(popover.isVisible())
        finally:
            popover.hide()
        self.assertTrue(mask_section.body.isAncestorOf(hint))

    def test_negative_prompt_folds_to_a_line_showing_its_text(self) -> None:
        """The negative prompt starts folded, with its text as the fold's summary on one line."""
        fold = self.panel._negative_fold
        self.assertFalse(fold.is_expanded())
        self.panel._negative_textbox.setPlainText('blurry,\n  lowres')
        self.assertEqual(fold.summary(), 'blurry, lowres')
        fold.header_button.click()
        self.assertTrue(fold.is_expanded())
        self.assertTrue(self._visible(self.panel._negative_textbox))

    def test_sampling_summary_shows_a_fixed_seed(self) -> None:
        """The collapsed Sampling section names the seed while one is fixed, and the sampler otherwise."""
        cache = self.cache
        sampling = self._section(SECTION_TITLE_SAMPLING)
        cache.set(Cache.SEED, 1234)
        self.assertTrue(sampling.summary().startswith('seed 1234'))
        cache.set(Cache.SEED, -1)
        self.assertTrue(sampling.summary().startswith(cache.get(Cache.SAMPLING_METHOD)))

    def test_prompt_tools_hide_when_they_have_nothing_to_show(self) -> None:
        """LoRA and Styles are hidden until their lists have entries."""
        cache = self.cache
        lora, styles = self.panel.prompt_tool_buttons
        cache.set(Cache.LORA_MODELS, [])
        cache.set(Cache.STYLES, [])
        self.assertFalse(self._visible(lora))
        self.assertFalse(self._visible(styles))
        cache.set(Cache.LORA_MODELS, [{'name': 'a', 'alias': 'a', 'path': 'a'}])
        cache.set(Cache.STYLES, ['{"name": "a", "prompt": "", "negative_prompt": ""}'])
        self.assertTrue(self._visible(lora))
        self.assertTrue(self._visible(styles))

    def test_comfyui_panel_has_only_the_lora_tool(self) -> None:
        """ComfyUI has no styles or describe, and offers Clear GPU memory in the More menu."""
        panel = StableDiffusionPanel(False, self.app_state, self.cache, self.app_config)
        self.assertEqual(len(panel.prompt_tool_buttons), 1)
        describe, _, _, _, clear = panel.more_menu_buttons
        self.assertTrue(describe.isHidden())
        self.assertFalse(clear.isHidden())
        self.assertTrue(self.panel.more_menu_buttons[4].isHidden())

    def test_commands_emit_their_signals(self) -> None:
        """Each prompt tool, More menu entry and Generate emits the signal the generator connects to."""
        panel = self.panel
        received: list[str] = []
        signals = {'lora': panel.lora_requested, 'styles': panel.styles_requested,
                   'describe': panel.describe_signal, 'setup': panel.setup_requested,
                   'settings': panel.settings_requested, 'lcm': panel.lcm_mode_requested,
                   'clear': panel.clear_memory_requested, 'generate': panel.generate_signal}
        for name, signal in signals.items():
            signal.connect(lambda name=name: received.append(name))
        lora, styles = panel.prompt_tool_buttons
        describe, setup, settings, lcm, clear = panel.more_menu_buttons
        for button in (lora, styles, describe, setup, settings, lcm, clear, panel.generate_button):
            button.click()
        self.assertEqual(received, ['lora', 'styles', 'describe', 'setup', 'settings', 'lcm', 'clear', 'generate'])

    def test_picking_a_model_emits_model_chosen_after_the_cache_changes(self) -> None:
        """Picking a model in the model combo box emits its name once `Cache.SD_MODEL` holds it, with two models or
        more. A cache change made elsewhere emits nothing."""
        for models in (['first.safetensors', 'second.safetensors', 'third.safetensors'],
                       ['first.safetensors', 'second.safetensors']):
            self.cache.update_options(Cache.SD_MODEL, models)
            self.cache.set(Cache.SD_MODEL, 'second.safetensors')
            panel = StableDiffusionPanel(True, self.app_state, self.cache, self.app_config)
            received: list[tuple[str, str]] = []
            panel.model_chosen.connect(lambda name, log=received: log.append((name, self.cache.get(Cache.SD_MODEL))))
            self.cache.set(Cache.SD_MODEL, 'first.safetensors')
            self.cache.set(Cache.SD_MODEL, 'second.safetensors')
            self.assertEqual(received, [])
            control = panel.model_combobox
            assert isinstance(control, QComboBox), models
            index = control.findData('first.safetensors')
            control.setCurrentIndex(index)
            control.activated.emit(index)
            self.assertEqual(received, [('first.safetensors', 'first.safetensors')], models)

    def test_model_list_built_before_models_load_lists_them_once_they_arrive(self) -> None:
        """A panel built while the backend has no models shows a disabled, empty model list, which lists the models
        and offers a pick once they load."""
        self.assertEqual(self.cache.get_options(Cache.SD_MODEL), [])
        panel = StableDiffusionPanel(True, self.app_state, self.cache, self.app_config)
        control = panel.model_combobox
        assert isinstance(control, QComboBox)
        self.assertEqual(control.count(), 0)
        self.assertFalse(control.isEnabled())
        self.assertEqual(control.placeholderText(), PLACEHOLDER_NO_MODELS)
        received: list[str] = []
        panel.model_chosen.connect(received.append)
        self.cache.update_options(Cache.SD_MODEL, ['DreamShaper8_LCM.safetensors', 'other.safetensors'])
        self.assertTrue(control.isEnabled())
        self.assertEqual(control.currentData(), 'DreamShaper8_LCM.safetensors')
        index = control.findData('other.safetensors')
        control.setCurrentIndex(index)
        control.activated.emit(index)
        self.assertEqual(received, ['other.safetensors'])

    def test_lcm_mode_shows_in_more_only_when_available(self) -> None:
        """The LCM entry follows the generator's availability check each time More opens."""
        available = [False]
        self.panel.lcm_available_check = lambda: available[0]
        self.panel.header.more_requested.emit()
        self.assertTrue(self.panel.more_menu_buttons[3].isHidden())
        available[0] = True
        self.panel.header.more_requested.emit()
        self.assertFalse(self.panel.more_menu_buttons[3].isHidden())

    def test_banner_shows_its_message_and_asks_for_setup(self) -> None:
        """The banner is hidden while connected, and its button asks for the generator setup window."""
        requests: list[bool] = []
        self.panel.setup_requested.connect(lambda: requests.append(True))
        self.assertTrue(self.panel.banner.isHidden())
        self.panel.set_disconnected('Not connected')
        self.assertFalse(self.panel.banner.isHidden())
        self.assertEqual(self.panel.banner.message(), 'Not connected')
        self.panel.banner.fix_button.click()
        self.assertEqual(requests, [True])
        self.panel.set_disconnected(None)
        self.assertTrue(self.panel.banner.isHidden())

    def test_advanced_section_summarizes_unusual_settings(self) -> None:
        """Advanced's summary names anything unusual that is on."""
        cache = self.cache
        section = self._section(SECTION_TITLE_ADVANCED)
        cache.set(Cache.WEBUI_TILING, False)
        cache.set(Cache.WEBUI_SUBSEED_STRENGTH, 0.0)
        cache.set(Cache.WEBUI_RESTORE_FACES, False)
        cache.set(Cache.WEBUI_SEED_RESIZE_ENABLED, False)
        defaults = section.summary()
        self.assertNotIn('tiling', defaults)
        cache.set(Cache.WEBUI_SUBSEED_STRENGTH, 0.25)
        cache.set(Cache.WEBUI_TILING, True)
        self.assertEqual(section.summary(), 'variation 0.25, tiling')

    def test_advanced_section_holds_the_rarely_changed_settings(self) -> None:
        """Masked content, the resolution rule and CLIP skip sit in Advanced, and masked content shows in Inpaint
        only."""
        advanced = self._section(SECTION_TITLE_ADVANCED)
        for widget in (self.panel._masked_content_combobox, self.panel._resolution_rule_combobox,
                       self.panel._clip_skip_field):
            self.assertTrue(advanced.isAncestorOf(widget))
        rows = self.panel._masked_content_rows
        assert rows is not None
        self.assertTrue(self._visible(rows))
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.assertFalse(self._visible(rows))

    def test_webui_advanced_summary_uses_the_catalog_list_separator(self) -> None:
        """Simplified Chinese uses an enumeration comma between options, while English keeps comma-space."""
        controls = self.panel.advanced_controls
        assert isinstance(controls, WebUIAdvancedControls)
        cache = self.cache
        cache.set(Cache.WEBUI_SUBSEED_STRENGTH, 0.0)
        cache.set(Cache.WEBUI_SEED_RESIZE_ENABLED, False)
        cache.set(Cache.WEBUI_TILING, True)
        cache.set(Cache.WEBUI_RESTORE_FACES, True)
        self.assertEqual(controls.summary(), f'{SUMMARY_TILING}, {SUMMARY_RESTORE_FACES}')

        app = QApplication.instance()
        assert isinstance(app, QApplication)
        translator = QTranslator()
        self.assertTrue(translator.load(f'{TRANSLATION_DIR}/zh_CN.qm'))
        self.assertTrue(app.installTranslator(translator))
        try:
            self.assertEqual(controls.summary(), f'{SUMMARY_TILING}、{SUMMARY_RESTORE_FACES}')
        finally:
            app.removeTranslator(translator)

    def test_variation_strength_reads_off_at_zero(self) -> None:
        """Zero variation strength shows "Off"."""
        controls = self.panel.advanced_controls
        assert isinstance(controls, WebUIAdvancedControls)
        controls._strength_field.set_value(0)
        self.assertEqual(controls._strength_field.value_text(), VARIATION_OFF)

    def test_seed_resize_input_is_dimmed_until_checked(self) -> None:
        """The seed resize size input is enabled only while its check box is on."""
        controls = self.panel.advanced_controls
        assert isinstance(controls, WebUIAdvancedControls)
        self.cache.set(Cache.WEBUI_SEED_RESIZE_ENABLED, False)
        self.assertFalse(controls._seed_resize_input.isEnabledTo(self.panel))
        self.cache.set(Cache.WEBUI_SEED_RESIZE_ENABLED, True)
        self.assertTrue(controls._seed_resize_input.isEnabledTo(self.panel))

    def test_comfyui_tile_size_is_dimmed_until_tiled_vae_is_on(self) -> None:
        """Tile size is enabled only while tiled VAE encoding is on, and the summary names it."""
        panel = StableDiffusionPanel(False, self.app_state, self.cache, self.app_config)
        panel.set_advanced_content(ComfyUIAdvancedControls(self.cache))
        controls = panel.advanced_controls
        assert isinstance(controls, ComfyUIAdvancedControls)
        cache = self.cache
        cache.set(Cache.COMFYUI_TILED_VAE, False)
        self.assertFalse(controls._tile_size_field.isEnabledTo(panel))
        cache.set(Cache.COMFYUI_TILED_VAE, True)
        cache.set(Cache.COMFYUI_TILED_VAE_TILE_SIZE, 512)
        self.assertTrue(controls._tile_size_field.isEnabledTo(panel))
        self.assertIn('tiled VAE 512', controls.summary())

    def test_advanced_content_can_be_set_once(self) -> None:
        """A second call to `set_advanced_content` is an error."""
        with self.assertRaises(RuntimeError):
            self.panel.set_advanced_content(WebUIAdvancedControls(self.cache))

    def test_generate_stays_in_the_bottom_right_corner(self) -> None:
        """Generate ends at the panel's bottom right, in both orientations, even when the sections need scrolling."""
        host = PanelHost(self.panel)
        try:
            for orientation, size in ((SIDE, QSize(300, 360)), (SIDE, QSize(340, 1400)), (STRIP, QSize(1000, 240)),
                                      (STRIP, QSize(1400, 400))):
                with self.subTest(orientation=orientation, size=size):
                    host.capture(size, orientation)
                    self._assert_generate_in_corner(orientation)
        finally:
            host.release()

    def _assert_generate_in_corner(self, orientation: Orientation) -> None:
        self.assertEqual(self.panel.orientation, orientation)
        button = self.panel.generate_button
        self.assertTrue(button.isVisible())
        rect = _rect_in(button, self.panel)
        self.assertLessEqual(rect.bottom(), self.panel.height())
        self.assertGreater(rect.bottom(), self.panel.height() - 2 * button.height())
        self.assertLessEqual(rect.right(), self.panel.width())
        self.assertGreater(rect.right(), self.panel.width() - 2 * self.panel.inset - button.height())

    def test_generate_is_no_wider_than_the_fields_above_it(self) -> None:
        """In a wide side panel, Generate stops growing where the action block's fields do, with their edges lined
        up."""
        self.panel.show()
        _host(self.panel, SIDE, QSize(700, 900))
        self.assertEqual(self.panel.orientation, SIDE)
        button = _rect_in(self.panel.generate_button, self.panel)
        denoising = _rect_in(self.panel.action_fields[0], self.panel)
        self.assertLess(denoising.width(), self.panel.width() // 2)
        self.assertEqual((button.left(), button.right()), (denoising.left(), denoising.right()))

    def test_collapsed_prompt_stays_at_the_top_of_a_strip(self) -> None:
        """A strip's prompt column keeps a collapsed Prompt section under the header, with the spare height below
        it, and gives the spare height back to the prompt box when the section opens."""
        self.panel.show()
        prompt = self._section(SECTION_TITLE_PROMPT)
        prompt.set_expanded(False)
        _host(self.panel, STRIP, QSize(900, 500))
        self.assertEqual(self.panel.orientation, STRIP)
        header = _rect_in(self.panel.header, self.panel)
        section = _rect_in(prompt, self.panel)
        self.assertLess(header.height(), self.panel.height() // 4)
        self.assertLess(section.top() - header.bottom(), header.height())
        self.assertLess(section.height(), self.panel.height() // 4)
        prompt.set_expanded(True)
        settle_layouts(self.panel)
        self.assertGreater(_rect_in(prompt, self.panel).bottom(), self.panel.height() * 3 // 4)

    def test_closing_prompt_in_a_side_panel_packs_the_sections_at_once(self) -> None:
        """Closing Prompt in a side panel gives the prompt boxes' spare height back to the space under the sections,
        without a resize, so the headers below don't spread apart."""
        self.panel.show()
        _host(self.panel, SIDE, QSize(360, 1000))
        prompt = self._section(SECTION_TITLE_PROMPT)
        prompt.header_button.click()
        settle_layouts(self.panel)
        self.assertTrue(prompt.is_collapsed())
        for section in self.panel.sections:
            if not section.widget.isHidden():
                with self.subTest(section=section.title):
                    self.assertEqual(section.widget.height(), section.widget.minimumSizeHint().height())

    def test_opening_prompt_in_a_side_panel_gives_it_room_at_once(self) -> None:
        """Opening Prompt in a side panel planned with it closed lifts the closed section's height cap, without a
        resize."""
        self.panel.show()
        prompt = self._section(SECTION_TITLE_PROMPT)
        prompt.set_expanded(False)
        _host(self.panel, SIDE, QSize(360, 1000))
        prompt.header_button.click()
        settle_layouts(self.panel)
        self.assertFalse(prompt.is_collapsed())
        self.assertGreaterEqual(prompt.height(), prompt.minimumSizeHint().height())
        self.assertGreaterEqual(self.panel.prompt_textbox.height(), self.panel.prompt_textbox.minimumSizeHint().height())

    def test_strip_pins_prompt_left_and_the_action_block_right(self) -> None:
        """A strip keeps Prompt in a column at the left and the action block in one at the right, neither of which
        scrolls sideways, and a side panel puts the action block back in the footer."""
        self.panel.show()
        prompt = self._section(SECTION_TITLE_PROMPT)
        mask = self._section(SECTION_TITLE_MASK)
        _host(self.panel, STRIP, QSize(1000, 300))
        self.assertEqual(self.panel.orientation, STRIP)
        scroll_area = next(area for area in self.panel.findChildren(QScrollArea) if area.isAncestorOf(mask))
        for widget in (prompt, self.panel.action_block):
            self.assertFalse(scroll_area.isAncestorOf(widget))
            self.assertTrue(widget.isVisible())
        self.assertLess(_rect_in(prompt, self.panel).right(), _rect_in(mask, self.panel).left())
        self.assertGreater(_rect_in(self.panel.action_block, self.panel).left(), _rect_in(mask, self.panel).right())
        _host(self.panel, SIDE, QSize(340, 1400))
        self.assertTrue(scroll_area.isAncestorOf(prompt))
        self.assertFalse(scroll_area.isAncestorOf(self.panel.action_block))
        self.assertGreater(_rect_in(self.panel.action_block, self.panel).top(), _rect_in(mask, self.panel).bottom())
        tops = [_rect_in(section.widget, self.panel).top() for section in self.panel.sections]
        self.assertEqual(tops, sorted(tops))

    def test_strip_packs_short_sections_into_one_column(self) -> None:
        """In a strip tall enough for both, Mask and Sampling share a column, and the collapsed sections stack in the
        columns' spare height."""
        self.panel.show()
        _host(self.panel, STRIP, QSize(1200, 400))
        left = {section.title: _rect_in(section.widget, self.panel).left() for section in self.panel.sections[1:]}
        self.assertEqual(left[SECTION_TITLE_MASK], left[SECTION_TITLE_SAMPLING])
        self.assertLessEqual(len(set(left.values())), 2)

    def test_strip_sections_stay_visible_as_the_columns_repack(self) -> None:
        """Every section stays visible when a resize moves sections between packed columns."""
        host = PanelHost(self.panel)
        try:
            for size in (QSize(1200, 160), QSize(1000, 260), QSize(1200, 400), QSize(1000, 260)):
                with self.subTest(size=size):
                    host.capture(size, STRIP)
                    hidden = [section.title for section in self.panel.sections
                              if not section.widget.isVisibleTo(self.panel)]
                    self.assertEqual(hidden, [])
        finally:
            host.release()

    def test_strip_columns_stay_top_aligned(self) -> None:
        """Spare height in a tall strip stays under each column's controls instead of spreading them apart."""
        self.panel.show()
        _host(self.panel, STRIP, QSize(1400, 800))
        mask = self._section(SECTION_TITLE_MASK)
        self.assertLess(mask.height(), self.panel.height() // 2)
        self.assertLess(_rect_in(mask, self.panel).top(), self.panel.height() // 4)

    def test_minimum_size_does_not_depend_on_the_last_layout(self) -> None:
        """A strip size gives the same minimum size hint whatever size the panel showed before."""
        self.panel.show()
        size = QSize(1200, 300)
        _host(self.panel, STRIP, size)
        first = self.panel.minimumSizeHint()
        for other in (QSize(1200, 800), QSize(160, 100)):
            _host(self.panel, STRIP, other)
        _host(self.panel, STRIP, size)
        self.assertEqual(self.panel.minimumSizeHint(), first)

    def test_field_pair_forms_follow_the_column_width(self) -> None:
        """A pair's forms are side by side and stacked, except that a strip column too narrow for both fields' text
        keeps it stacked."""
        pair = FieldPair(SliderField('A long first label', 1, 0, 10), SliderField('A long second label', 1, 0, 10))
        stacked, side_by_side = QBoxLayout.Direction.TopToBottom, QBoxLayout.Direction.LeftToRight
        for column_width, expected in ((None, (side_by_side, stacked)), (1000, (side_by_side, stacked)),
                                       (100, (stacked, stacked))):
            with self.subTest(column_width=column_width):
                for form, direction in zip(pair.forms(lambda width=column_width: width), expected):
                    form()
                    self.assertEqual(pair.layout().direction(), direction)

    def test_generate_is_the_only_primary_button(self) -> None:
        """Every other button in the panel is flat or standard."""
        primary = [button for button in self.panel.findChildren(QPushButton)
                   if button.property(PRIMARY_BUTTON_PROPERTY) is True]
        self.assertEqual(primary, [self.panel.generate_button])

    def _prompt_scrolls(self) -> bool:
        """Returns whether the scroll area holding the Prompt section scrolls vertically: a strip's prompt column, or
        a side panel's sections."""
        prompt = self._section(SECTION_TITLE_PROMPT)
        scroll_area = next(area for area in self.panel.findChildren(QScrollArea) if area.isAncestorOf(prompt))
        return scroll_area.verticalScrollBar().isVisibleTo(self.panel)

    def _box_lines(self) -> tuple[float, float]:
        boxes = self.panel.prompt_boxes
        return boxes.line_count(self.panel.prompt_textbox), boxes.line_count(self.panel.negative_prompt_textbox)

    def _sweep_prompt_boxes(self, orientation: Orientation, sizes: list[QSize]) -> list[tuple[bool, float, float]]:
        """Returns whether the Prompt section's scroll area scrolls and each box's line count, at each size."""
        host = PanelHost(self.panel)
        results = []
        try:
            for size in sizes:
                host.capture(size, orientation)
                self.assertEqual(self.panel.orientation, orientation)
                results.append((self._prompt_scrolls(), *self._box_lines()))
        finally:
            host.release()
        return results

    def test_prompt_boxes_share_spare_lines_two_to_one(self) -> None:
        """An open negative prompt box takes one spare line for every two the prompt box takes, both boxes show whole
        lines, and the fold sits under the prompt box with the section's spacing between them, in both orientations."""
        self.panel.negative_prompt_fold.set_expanded(True)
        for orientation, sizes in ((STRIP, [QSize(1400, height) for height in range(300, 700, 20)]),
                                   (SIDE, [QSize(340, height) for height in range(700, 1300, 40)])):
            for size, (_, prompt_lines, negative_lines) in zip(sizes, self._sweep_prompt_boxes(orientation, sizes)):
                with self.subTest(orientation=orientation, size=size):
                    self.assertEqual(prompt_lines, int(prompt_lines))
                    self.assertEqual(negative_lines, int(negative_lines))
                    if prompt_lines < PROMPT_MAX_LINES and negative_lines < NEGATIVE_PROMPT_MAX_LINES:
                        self.assertLessEqual(abs(prompt_lines - 2 * negative_lines), 2)
                    prompt = _rect_in(self.panel.prompt_textbox, self.panel)
                    fold = _rect_in(self.panel.negative_prompt_fold, self.panel)
                    spacing = self._section(SECTION_TITLE_PROMPT).body.layout().spacing()
                    self.assertEqual(fold.top() - prompt.bottom() - 1, spacing)

    def test_prompt_boxes_shrink_to_their_minimums_before_anything_scrolls(self) -> None:
        """As a strip shrinks, the boxes lose lines and never gain them, and the prompt column only scrolls once
        both boxes are at their minimums, where they stay."""
        self.panel.negative_prompt_fold.set_expanded(True)
        sizes = [QSize(1400, height) for height in range(700, 160, -10)]
        results = self._sweep_prompt_boxes(STRIP, sizes)
        self.assertTrue(results[-1][0], 'The smallest strip should scroll the prompt column')
        self.assertFalse(results[0][0])
        previous = (PROMPT_MAX_LINES, NEGATIVE_PROMPT_MAX_LINES)
        for size, (scrolls, prompt_lines, negative_lines) in zip(sizes, results):
            with self.subTest(size=size):
                self.assertLessEqual(prompt_lines, previous[0])
                self.assertLessEqual(negative_lines, previous[1])
                if scrolls:
                    self.assertEqual((prompt_lines, negative_lines), (PROMPT_MIN_LINES, NEGATIVE_PROMPT_MIN_LINES))
                previous = (prompt_lines, negative_lines)

    def test_soft_inpainting_controls_follow_backend_support(self) -> None:
        """The soft inpainting controls show only when the backend supports it, and the settings fold and the blur hint
        show only while it is on."""
        cache = self.cache
        controls = self.panel._soft_inpainting_controls  # pylint: disable=protected-access
        checkbox = controls.checkbox
        hint = controls.hint  # pylint: disable=protected-access
        fold = controls.fold  # pylint: disable=protected-access
        self.assertTrue(checkbox.isHidden())
        save_parameter_defs(self.cache, [ParameterDef(key='strength', display_name='Strength', default_value=1.0,
                                                   min_val=0.05, max_val=1.0, step_val=0.05)])
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, True)
        self.assertFalse(checkbox.isHidden())
        self.assertTrue(fold.isHidden())
        self.app_config.set(AppConfig.MASK_BLUR, 4)
        cache.set(Cache.SOFT_INPAINTING, True)
        self.assertFalse(fold.isHidden())
        self.assertFalse(hint.isHidden())
        self.app_config.set(AppConfig.MASK_BLUR, 24)
        self.assertTrue(hint.isHidden())
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, False)
        self.assertTrue(checkbox.isHidden())

    def test_prompt_boxes_stop_at_their_caps(self) -> None:
        """Past both boxes' caps, spare height stays below the Prompt section: under the fold in a strip, and under
        the other sections in a side panel."""
        self.panel.negative_prompt_fold.set_expanded(True)
        for orientation, size in ((STRIP, QSize(1400, 900)), (SIDE, QSize(340, 2400))):
            with self.subTest(orientation=orientation):
                self.assertEqual(self._sweep_prompt_boxes(orientation, [size])[0],
                                 (False, PROMPT_MAX_LINES, NEGATIVE_PROMPT_MAX_LINES))
                host = PanelHost(self.panel)
                try:
                    host.capture(size, orientation)
                    section = _rect_in(self._section(SECTION_TITLE_PROMPT), self.panel)
                    fold = _rect_in(self.panel.negative_prompt_fold, self.panel)
                    self.assertEqual(fold.bottom(), section.bottom())
                    if orientation == SIDE:
                        next_section = _rect_in(self._section(SECTION_TITLE_MASK), self.panel)
                        self.assertLess(next_section.top() - section.bottom(), self.panel.prompt_textbox.height() // 4)
                finally:
                    host.release()

    def test_prompt_box_heights_ignore_their_text(self) -> None:
        """A long prompt gets the same box heights as an empty one, whether or not the column scrolls."""
        self.panel.negative_prompt_fold.set_expanded(True)
        sizes = [QSize(1400, 500), QSize(1400, 200), QSize(340, 1000)]
        for orientation, size in ((STRIP, sizes[0]), (STRIP, sizes[1]), (SIDE, sizes[2])):
            with self.subTest(orientation=orientation, size=size):
                self.panel.prompt_textbox.setPlainText('')
                self.panel.negative_prompt_textbox.setPlainText('')
                empty = self._sweep_prompt_boxes(orientation, [size])
                self.panel.prompt_textbox.setPlainText('\n'.join(['a prompt line'] * 40))
                self.panel.negative_prompt_textbox.setPlainText('\n'.join(['a negative line'] * 40))
                self.assertEqual(self._sweep_prompt_boxes(orientation, [size]), empty)

    def test_prompt_box_heights_do_not_depend_on_the_last_size(self) -> None:
        """A size gives the same box heights whatever size the panel showed before."""
        self.panel.negative_prompt_fold.set_expanded(True)
        size = QSize(1400, 420)
        first = self._sweep_prompt_boxes(STRIP, [size])
        self._sweep_prompt_boxes(STRIP, [QSize(1400, 900), QSize(1400, 180)])
        self.assertEqual(self._sweep_prompt_boxes(STRIP, [size]), first)
        self._sweep_prompt_boxes(SIDE, [QSize(340, 1600)])
        self.assertEqual(self._sweep_prompt_boxes(STRIP, [size]), first)

    def test_closing_the_negative_prompt_gives_its_lines_to_the_prompt_box(self) -> None:
        """With the negative prompt folded, the prompt box takes every spare line up to its cap."""
        size = QSize(1400, 420)
        self.panel.negative_prompt_fold.set_expanded(True)
        opened = self._sweep_prompt_boxes(STRIP, [size])[0]
        self.panel.negative_prompt_fold.set_expanded(False)
        closed = self._sweep_prompt_boxes(STRIP, [size])[0]
        self.assertGreater(closed[1], opened[1])
