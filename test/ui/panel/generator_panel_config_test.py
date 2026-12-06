"""Tests that each generator panel shows the stored config values it is built from."""
from PySide6.QtCore import QSize
from PySide6.QtGui import QPalette
from sd_backend_client import ParameterDef

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import save_parameter_defs
from intrapaint.ui.ink_style import caution_color
from intrapaint.ui.panel.generators.comfyui_advanced_controls import ComfyUIAdvancedControls
from intrapaint.ui.panel.generators.soft_inpainting_controls import SoftInpaintingControls
from intrapaint.ui.panel.generators.stable_diffusion_panel import NOTE_IMG2IMG, StableDiffusionPanel
from intrapaint.ui.panel.generators.testing_panel import TestControlPanel
from intrapaint.ui.panel.generators.webui_advanced_controls import WebUIAdvancedControls
from intrapaint.util.application_state import APP_STATE_EDITING, AppStateTracker
from intrapaint.util.generation_area_utils import RESOLUTION_RULE_MANUAL
from intrapaint.util.shared_constants import EDIT_MODE_IMG2IMG, EDIT_MODE_TXT2IMG
from test.base_test_case import IntraPaintTestCase

# pylint: disable=protected-access


def _set_options(cache: Cache, key: str, options: list[str], value: str) -> None:
    """Gives a config value its options, and selects `value` from them."""
    cache.update_options(key, options)
    cache.set(key, value)


class GeneratorPanelConfigTest(IntraPaintTestCase):
    """Builds each generator panel after setting non-default values, and checks its controls show them.

    These pin what a panel reads while it is built, so a panel wired to the wrong config shows the wrong values.
    """

    def setUp(self) -> None:
        super().setUp()
        AppStateTracker().set_app_state(APP_STATE_EDITING)

    def _set_shared_panel_values(self) -> Cache:
        """Sets the non-default values both forms of `StableDiffusionPanel` read, and returns the cache."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        _set_options(cache, Cache.SD_MODEL, ['model-a', 'model-b'], 'model-b')
        cache.set(Cache.PROMPT, 'a lighthouse at dusk')
        cache.set(Cache.NEGATIVE_PROMPT, 'blurry')
        cache.set(Cache.SEED, 1234)
        cache.set(Cache.LAST_SEED, '5678')
        _set_options(cache, Cache.SAMPLING_METHOD, ['Euler a', 'DPM++ 2M'], 'DPM++ 2M')
        _set_options(cache, Cache.SCHEDULER, ['Automatic', 'Karras'], 'Karras')
        cache.set(Cache.LORA_MODELS, [{'name': 'a', 'alias': 'a', 'path': 'a'}])
        cache.set(Cache.GENERATION_SIZE, QSize(640, 768))
        cache.set(Cache.BATCH_COUNT, 3)
        cache.set(Cache.BATCH_SIZE, 2)
        cache.set(Cache.GENERATION_RESOLUTION_RULE, RESOLUTION_RULE_MANUAL)
        cache.set(Cache.CLIP_SKIP, 2)
        cache.set(Cache.DENOISING_STRENGTH, 0.4)
        cache.set(Cache.GUIDANCE_SCALE, 6.5)
        cache.set(Cache.SAMPLING_STEPS, 12)
        cache.set(Cache.INPAINT_FULL_RES_PADDING, 48)
        app_config = self.app_config
        app_config.set(AppConfig.MASK_BLUR, 9)
        app_config.set(AppConfig.MAX_IMAGE_SIZE, QSize(2000, 2000))
        return cache

    def _assert_shared_panel_values(self, panel: StableDiffusionPanel) -> None:
        """Checks that `panel` shows the values `_set_shared_panel_values` set."""
        self.assertEqual(panel.edit_mode_control.currentText(), EDIT_MODE_IMG2IMG)
        self.assertEqual(panel.mode_note.text(), NOTE_IMG2IMG)
        self.assertEqual(panel.model_combobox.currentText(), 'model-b')
        self.assertEqual(panel.prompt_textbox.toPlainText(), 'a lighthouse at dusk')
        self.assertEqual(panel.negative_prompt_textbox.toPlainText(), 'blurry')
        self.assertEqual(panel._seed_input.value(), 1234)
        self.assertIn('5678', panel._last_seed_label.text())
        self.assertEqual(panel._sampler_combobox.currentText(), 'DPM++ 2M')
        self.assertEqual(panel._scheduler_combobox.currentText(), 'Karras')
        self.assertFalse(panel.prompt_tool_buttons[0].isHidden())
        self.assertEqual(panel.resolution_input.value(), QSize(640, 768))
        self.assertEqual(panel.resolution_input.maximum, QSize(2000, 2000))
        self.assertEqual(panel._batch_count_field.value(), 3)
        self.assertEqual(panel._resolution_rule_combobox.currentText(), RESOLUTION_RULE_MANUAL)
        self.assertEqual(panel._clip_skip_field.value(), 2)
        self.assertEqual(panel._mask_blur_field.value(), 9)
        denoising, cfg_scale, steps, batch_size, context = panel.action_fields
        self.assertAlmostEqual(denoising.value(), 0.4)
        self.assertAlmostEqual(cfg_scale.value(), 6.5)
        self.assertEqual(steps.value(), 12)
        self.assertEqual(batch_size.value(), 2)
        self.assertEqual(context.value(), 48)
        self.assertIn('6', panel.generate_button.summary)
        self.assertIn('640', panel.generate_button.summary)
        color = caution_color()
        if color is not None:
            for control in (panel.edit_mode_control, panel._resolution_rule_combobox):
                self.assertEqual(control.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText),
                                 color)

    def test_webui_panel_shows_stored_values(self) -> None:
        """The WebUI panel shows the stored values, styles and masked content, and the tiling state."""
        cache = self._set_shared_panel_values()
        cache.set(Cache.STYLES, ['{"name": "a", "prompt": "", "negative_prompt": ""}'])
        cache.set(Cache.MASKED_CONTENT, 'fill')
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        cache.set(Cache.WEBUI_TILING, True)
        panel = StableDiffusionPanel(True, AppStateTracker(), self.cache, self.app_config)
        self._assert_shared_panel_values(panel)
        self.assertFalse(panel.prompt_tool_buttons[1].isHidden())
        self.assertEqual(panel._masked_content_combobox.currentText(), 'fill')
        self.assertFalse(panel.tiling_button.isHidden())
        self.assertTrue(panel.context_field.toggle_locked())

    def test_comfyui_panel_shows_stored_values(self) -> None:
        """The ComfyUI panel shows the stored values, and the context limit's stored state."""
        cache = self._set_shared_panel_values()
        cache.set(Cache.INPAINT_FULL_RES, False)
        panel = StableDiffusionPanel(False, AppStateTracker(), self.cache, self.app_config)
        self._assert_shared_panel_values(panel)
        self.assertTrue(panel.tiling_button.isHidden())
        self.assertTrue(panel.context_field.is_off())

    def test_webui_advanced_controls_show_stored_values(self) -> None:
        """The WebUI advanced controls show the stored variation, seed resize, tiling and face restoration values."""
        cache = self.cache
        cache.set(Cache.WEBUI_SUBSEED, 4321)
        cache.set(Cache.WEBUI_LAST_SUBSEED, '8765')
        cache.set(Cache.WEBUI_SUBSEED_STRENGTH, 0.3)
        cache.set(Cache.WEBUI_SEED_RESIZE_ENABLED, True)
        cache.set(Cache.WEBUI_SEED_RESIZE, QSize(320, 448))
        cache.set(Cache.WEBUI_TILING, True)
        cache.set(Cache.WEBUI_RESTORE_FACES, True)
        controls = WebUIAdvancedControls(cache)
        self.assertEqual(controls._subseed_input.value(), 4321)
        self.assertIn('8765', controls._last_subseed_label.text())
        self.assertAlmostEqual(controls._strength_field.value(), 0.3)
        self.assertTrue(controls._seed_resize_checkbox.isChecked())
        self.assertTrue(controls._seed_resize_input.isEnabled())
        self.assertEqual(controls._seed_resize_input.value(), QSize(320, 448))
        self.assertTrue(controls._tiling_checkbox.isChecked())
        self.assertTrue(controls._face_restore_checkbox.isChecked())

    def test_comfyui_advanced_controls_show_stored_values(self) -> None:
        """The ComfyUI advanced controls show the stored model config, inpainting model and tiled VAE values."""
        cache = self.cache
        _set_options(cache, Cache.COMFYUI_MODEL_CONFIG, ['auto', 'v1-inference.yaml'], 'v1-inference.yaml')
        cache.set(Cache.COMFYUI_INPAINTING_MODEL, True)
        cache.set(Cache.COMFYUI_TILED_VAE, True)
        cache.set(Cache.COMFYUI_TILED_VAE_TILE_SIZE, 768)
        controls = ComfyUIAdvancedControls(cache)
        self.assertEqual(controls._model_config_dropdown.currentText(), 'v1-inference.yaml')
        self.assertTrue(controls._inpainting_model_checkbox.isChecked())
        self.assertTrue(controls._tiled_vae_checkbox.isChecked())
        self.assertTrue(controls._tile_size_field.isEnabled())
        self.assertEqual(controls._tile_size_field.value(), 768)

    def test_soft_inpainting_controls_show_stored_values(self) -> None:
        """The soft inpainting controls show the stored state, the narrow blur hint and the backend's settings."""
        cache = self.cache
        save_parameter_defs(self.cache, [ParameterDef(key='strength', display_name='Strength', default_value=1.0,
                                                   min_val=0.05, max_val=1.0, step_val=0.05)])
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, True)
        cache.set(Cache.SOFT_INPAINTING, True)
        self.app_config.set(AppConfig.MASK_BLUR, 2)
        controls = SoftInpaintingControls(cache, self.app_config)
        self.assertFalse(controls.checkbox.isHidden())
        self.assertTrue(controls.checkbox.isChecked())
        self.assertFalse(controls.hint.isHidden())
        self.assertFalse(controls.fold.isHidden())

    def test_testing_panel_shows_stored_values(self) -> None:
        """The testing panel shows the stored edit mode and resolution, bounded by the maximum image size."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        cache.set(Cache.GENERATION_SIZE, QSize(640, 768))
        self.app_config.set(AppConfig.MAX_IMAGE_SIZE, QSize(2000, 2000))
        panel = TestControlPanel(cache, self.app_config)
        self.assertEqual(panel._edit_mode_control.value(), EDIT_MODE_TXT2IMG)
        self.assertEqual(panel._gen_resolution_input.value(), QSize(640, 768))
        self.assertEqual(panel._gen_resolution_input.maximum, QSize(2000, 2000))
