"""Tests per-model generation presets: matching checkpoints, the starter models' presets, planning their changes, and
the offers `ModelPresetOffers` makes when a checkpoint is picked or becomes selected."""
from unittest import mock

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation import model_presets
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifestError, \
    load_install_manifest
from intrapaint.controller.image_generation.model_presets import ModelPreset, ModelPresetOffers, checkpoint_stem, \
    find_preset, planned_changes, starter_model_presets
from intrapaint.ui.modal.modal_utils import REMEMBER_OPTION_CANCEL, REMEMBER_OPTION_CONFIRM
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_INIT, APP_STATE_LOADING, \
    APP_STATE_NO_IMAGE, APP_STATE_SELECTION
from test.base_test_case import IntraPaintTestCase

LCM_FILE = 'DreamShaper8_LCM.safetensors'
TURBO_FILE = 'DreamShaperXL_Turbo_SFWdpmppSde_half_pruned.safetensors'
OTHER_FILE = 'dreamshaper_8.safetensors'


def _preset(**values) -> ModelPreset:
    return ModelPreset('Test model', 'test_model.safetensors', values)


class ModelPresetTest(IntraPaintTestCase):
    """Covers matching presets to checkpoints and the changes a preset plans."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.update_options(Cache.SAMPLING_METHOD, ['euler', 'dpmpp_sde', 'lcm'])
        self.cache.update_options(Cache.SCHEDULER, ['Automatic', 'normal', 'karras'])
        self.cache.set(Cache.SAMPLING_METHOD, 'euler')
        self.cache.set(Cache.SCHEDULER, 'Automatic')
        self.cache.set(Cache.SAMPLING_STEPS, 30)
        self.cache.set(Cache.GUIDANCE_SCALE, 9.0)
        self.app_config.set(AppConfig.GENERATION_RESOLUTION_MIN_SIDE, 512)

    def _changes(self, preset: ModelPreset) -> dict[str, tuple]:
        return {change.key: (change.old_value, change.new_value)
                for change in planned_changes(preset, self.cache, self.app_config)}

    def test_checkpoints_match_by_stem_in_any_folder_and_case(self) -> None:
        """ComfyUI's file names, WebUI's names without extension and names in subfolders all match. Dots that aren't a
        checkpoint extension stay part of the name."""
        preset = ModelPreset('LCM', LCM_FILE)
        for name in (LCM_FILE, 'DreamShaper8_LCM', 'sd15/dreamshaper8_lcm.safetensors', 'sd15\\DreamShaper8_LCM.ckpt'):
            self.assertTrue(preset.matches(name), name)
        for name in ('DreamShaper8_LCM_v2.safetensors', 'other/DreamShaper8.safetensors'):
            self.assertFalse(preset.matches(name), name)
        self.assertEqual(checkpoint_stem('v1.5-pruned.safetensors'), 'v1.5-pruned')
        self.assertEqual(checkpoint_stem('v1.5-pruned'), 'v1.5-pruned')

    def test_starter_models_have_presets_from_their_recommended_settings(self) -> None:
        """Each starter model's preset matches its file and holds its recommended settings, with the shorter side as
        the minimum upscaled resolution side and the steps as a range."""
        manifest = load_install_manifest()
        presets = starter_model_presets(manifest)
        self.assertEqual([preset.name for preset in presets], [model.name for model in manifest.models])
        turbo = find_preset(presets, TURBO_FILE)
        assert turbo is not None
        self.assertEqual(dict(turbo.values), {Cache.SAMPLING_METHOD: 'dpmpp_sde', Cache.SCHEDULER: 'karras',
                                              Cache.GUIDANCE_SCALE: 2.0,
                                              AppConfig.GENERATION_RESOLUTION_MIN_SIDE: 1024})
        self.assertEqual(dict(turbo.ranges), {Cache.SAMPLING_STEPS: (4, 8)})
        self.assertIsNone(find_preset(presets, OTHER_FILE))

    def test_lcm_starter_preset_changes_sampler_scheduler_steps_and_scale(self) -> None:
        """With the defaults, the LCM starter preset changes four settings. Its 512 minimum side is already set, so
        it isn't listed."""
        preset = find_preset(starter_model_presets(load_install_manifest()), LCM_FILE)
        assert preset is not None
        self.assertEqual(self._changes(preset), {Cache.SAMPLING_METHOD: ('euler', 'lcm'),
                                                 Cache.SCHEDULER: ('Automatic', 'normal'),
                                                 Cache.GUIDANCE_SCALE: (9.0, 2.0),
                                                 Cache.SAMPLING_STEPS: (30, 15)})

    def test_options_resolve_by_webui_name_or_case(self) -> None:
        """A preset's shared sampler name selects the WebUI's name for it, and any option equal ignoring case."""
        self.cache.update_options(Cache.SAMPLING_METHOD, ['Euler', 'DPM++ SDE', 'LCM'])
        self.cache.set(Cache.SAMPLING_METHOD, 'Euler')
        self.assertEqual(self._changes(_preset(**{Cache.SAMPLING_METHOD: 'dpmpp_sde'})),
                         {Cache.SAMPLING_METHOD: ('Euler', 'DPM++ SDE')})
        self.assertEqual(self._changes(_preset(**{Cache.SAMPLING_METHOD: 'lcm'})),
                         {Cache.SAMPLING_METHOD: ('Euler', 'LCM')})

    def test_unavailable_options_and_unchanged_values_are_left_out(self) -> None:
        """A sampler the backend doesn't offer and a value already set plan no change."""
        preset = _preset(**{Cache.SAMPLING_METHOD: 'uni_pc', Cache.GUIDANCE_SCALE: 9.0, Cache.SCHEDULER: 'karras'})
        self.assertEqual(self._changes(preset), {Cache.SCHEDULER: ('Automatic', 'karras')})

    def test_ranges_keep_values_inside_and_clamp_values_outside(self) -> None:
        """A step count inside the range stays, one above or below moves to the nearest bound."""
        preset = ModelPreset('Test model', 'test_model', ranges={Cache.SAMPLING_STEPS: (4, 8)})
        for steps, expected in ((6, {}), (4, {}), (30, {Cache.SAMPLING_STEPS: (30, 8)}),
                                (2, {Cache.SAMPLING_STEPS: (2, 4)})):
            self.cache.set(Cache.SAMPLING_STEPS, steps)
            self.assertEqual(self._changes(preset), expected, steps)

    def test_applying_changes_sets_each_value_in_its_config(self) -> None:
        """Each change sets its value in the config that defines its key."""
        preset = _preset(**{Cache.GUIDANCE_SCALE: 2.0, AppConfig.GENERATION_RESOLUTION_MIN_SIDE: 1024})
        for change in planned_changes(preset, self.cache, self.app_config):
            change.apply()
        self.assertEqual(self.cache.get(Cache.GUIDANCE_SCALE), 2.0)
        self.assertEqual(self.app_config.get(AppConfig.GENERATION_RESOLUTION_MIN_SIDE), 1024)


class ModelPresetOfferTest(IntraPaintTestCase):
    """Covers the offers made when the user picks a checkpoint with a preset, or when one is selected without a pick."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.update_options(Cache.SAMPLING_METHOD, ['euler', 'lcm'])
        self.cache.update_options(Cache.SCHEDULER, ['Automatic', 'normal'])
        self.cache.set(Cache.SAMPLING_METHOD, 'euler')
        self.cache.set(Cache.SCHEDULER, 'Automatic')
        self.cache.set(Cache.SAMPLING_STEPS, 30)
        self.cache.set(Cache.GUIDANCE_SCALE, 9.0)
        self.cache.update_options(Cache.SD_MODEL, [LCM_FILE, TURBO_FILE, OTHER_FILE])
        self.cache.set(Cache.SD_MODEL, LCM_FILE)
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.offers = self._new_offers()

    def _new_offers(self) -> ModelPresetOffers:
        """Returns a new `ModelPresetOffers` after startup, as a later launch creates."""
        offers = ModelPresetOffers(None, self.app_state, self.cache, self.app_config)
        offers.start()
        return offers

    def _offer_queued(self, offers: ModelPresetOffers) -> int:
        """Queues the selected checkpoint's offer and makes it, declining. Returns how many questions it asked."""
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False) as confirm:
            offers.queue()
            offers.offer_queued()
        return confirm.call_count

    def _lcm_values(self) -> tuple:
        cache = self.cache
        return (cache.get(Cache.SAMPLING_METHOD), cache.get(Cache.SCHEDULER), cache.get(Cache.SAMPLING_STEPS),
                cache.get(Cache.GUIDANCE_SCALE))

    def test_confirming_lists_and_applies_the_changes(self) -> None:
        """The question names the model and each change with its label and values, and confirming applies them."""
        with mock.patch.object(model_presets, 'request_confirmation', return_value=True) as confirm:
            self.offers.offer(LCM_FILE)
        confirm.assert_called_once()
        message = confirm.call_args.args[2]
        self.assertIn('DreamShaper 8 LCM', message)
        for label in (Cache.SAMPLING_METHOD, Cache.SCHEDULER, Cache.SAMPLING_STEPS, Cache.GUIDANCE_SCALE):
            self.assertIn(self.cache.get_label(label), message)
        self.assertIn('30 \u2192 15', message)
        self.assertEqual(confirm.call_args.args[3], AppConfig.APPLY_MODEL_PRESETS)
        self.assertEqual(self._lcm_values(), ('lcm', 'normal', 15, 2.0))

    def test_declining_changes_nothing(self) -> None:
        """Declining leaves every setting as it was."""
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False):
            self.offers.offer(LCM_FILE)
        self.assertEqual(self._lcm_values(), ('euler', 'Automatic', 30, 9.0))

    def test_no_question_without_a_preset_or_changes(self) -> None:
        """A checkpoint without a preset, or whose preset is already applied, asks nothing."""
        self.cache.set(Cache.SAMPLING_METHOD, 'lcm')
        self.cache.set(Cache.SCHEDULER, 'normal')
        self.cache.set(Cache.SAMPLING_STEPS, 10)
        self.cache.set(Cache.GUIDANCE_SCALE, 2.0)
        with mock.patch.object(model_presets, 'request_confirmation') as confirm:
            self.offers.offer(OTHER_FILE)
            self.offers.offer(LCM_FILE)
        confirm.assert_not_called()

    def test_a_remembered_choice_skips_the_question(self) -> None:
        """A remembered confirmation applies the preset without asking, and a remembered refusal skips it."""
        self.app_config.set(AppConfig.APPLY_MODEL_PRESETS, REMEMBER_OPTION_CANCEL)
        self.offers.offer(LCM_FILE)
        self.assertEqual(self._lcm_values(), ('euler', 'Automatic', 30, 9.0))
        self.app_config.set(AppConfig.APPLY_MODEL_PRESETS, REMEMBER_OPTION_CONFIRM)
        self.offers.offer(LCM_FILE)
        self.assertEqual(self._lcm_values(), ('lcm', 'normal', 15, 2.0))

    def test_a_manifest_that_fails_to_load_gives_no_presets(self) -> None:
        """A broken manifest is logged, and no checkpoint has a preset."""
        with mock.patch.object(model_presets, 'load_install_manifest', side_effect=InstallManifestError('bad')), \
                self.assertLogs(model_presets.logger, 'ERROR'):
            self.assertEqual(model_presets.load_model_presets(), [])

    def test_a_selected_checkpoint_is_offered_once(self) -> None:
        """A checkpoint selected without a pick is offered once, including on later launches, whatever the answer. Each
        other checkpoint with a preset still gets its own offer, and one without a preset gets none."""
        self.assertEqual(self._offer_queued(self.offers), 1)
        self.assertEqual(self.cache.get(Cache.OFFERED_MODEL_PRESETS), [checkpoint_stem(LCM_FILE)])
        self.assertEqual(self._offer_queued(self.offers), 0)
        self.assertEqual(self._offer_queued(self._new_offers()), 0)
        self.cache.set(Cache.SD_MODEL, OTHER_FILE)
        self.assertEqual(self._offer_queued(self.offers), 0)
        self.cache.set(Cache.SD_MODEL, TURBO_FILE)
        self.assertEqual(self._offer_queued(self.offers), 1)

    def test_a_pick_counts_as_the_offer_and_always_asks(self) -> None:
        """A picked checkpoint isn't offered again when it is selected without a pick, but picking it asks again."""
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False) as confirm:
            self.offers.offer(LCM_FILE)
            self.offers.offer(LCM_FILE)
        self.assertEqual(confirm.call_count, 2)
        self.assertEqual(self.cache.get(Cache.OFFERED_MODEL_PRESETS), [checkpoint_stem(LCM_FILE)])
        self.assertEqual(self._offer_queued(self.offers), 0)

    def test_a_remembered_choice_applies_to_a_queued_offer_once(self) -> None:
        """A remembered confirmation applies a queued preset without asking, and later launches keep the user's own
        changes to those settings."""
        self.app_config.set(AppConfig.APPLY_MODEL_PRESETS, REMEMBER_OPTION_CONFIRM)
        self.offers.queue()
        self.offers.offer_queued()
        self.assertEqual(self._lcm_values(), ('lcm', 'normal', 15, 2.0))
        self.cache.set(Cache.SAMPLING_STEPS, 30)
        later_offers = self._new_offers()
        later_offers.queue()
        later_offers.offer_queued()
        self.assertEqual(self.cache.get(Cache.SAMPLING_STEPS), 30)

    def test_a_queued_offer_waits_for_an_idle_app(self) -> None:
        """A queued offer stays queued during startup, generation and choosing between results, and reaching an idle
        state schedules it."""
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False) as confirm, \
                mock.patch.object(model_presets, 'QTimer') as timer:
            for busy_state in (APP_STATE_INIT, APP_STATE_LOADING, APP_STATE_SELECTION):
                self.app_state.set_app_state(busy_state)
                self.offers.queue()
                self.offers.offer_queued()
            confirm.assert_not_called()
            timer.reset_mock()
            self.app_state.set_app_state(APP_STATE_NO_IMAGE)
            timer.singleShot.assert_called_once_with(0, self.offers, self.offers.offer_queued)
            self.offers.offer_queued()
            confirm.assert_called_once()
            timer.reset_mock()
            self.app_state.set_app_state(APP_STATE_EDITING)
            timer.singleShot.assert_not_called()

    def test_a_queued_offer_waits_for_startup_to_finish(self) -> None:
        """An offer queued during startup stays queued in the editing state, until `start` schedules it."""
        offers = ModelPresetOffers(None, self.app_state, self.cache, self.app_config)
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False) as confirm, \
                mock.patch.object(model_presets, 'QTimer') as timer:
            offers.queue()
            offers.offer_queued()
            confirm.assert_not_called()
            timer.singleShot.assert_not_called()
            offers.start()
            timer.singleShot.assert_called_once_with(0, offers, offers.offer_queued)
            offers.offer_queued()
            confirm.assert_called_once()
            timer.reset_mock()  # Its recorded call holds the offers.

    def test_a_queued_offer_is_dropped_when_it_no_longer_applies(self) -> None:
        """A queued offer is dropped when another checkpoint is selected first, the queue is cleared, or the backend
        doesn't list the selected checkpoint."""
        with mock.patch.object(model_presets, 'request_confirmation') as confirm:
            self.offers.queue()
            self.cache.set(Cache.SD_MODEL, TURBO_FILE)
            self.offers.offer_queued()
            self.offers.queue()
            self.offers.clear_queue()
            self.offers.offer_queued()
            self.cache.update_options(Cache.SD_MODEL, [])
            self.assertEqual(self.cache.get(Cache.SD_MODEL), TURBO_FILE)
            self.offers.queue()
            self.offers.offer_queued()
        confirm.assert_not_called()
        self.assertEqual(self.cache.get(Cache.OFFERED_MODEL_PRESETS), [])
