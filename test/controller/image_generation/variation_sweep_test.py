"""Tests for the test variations sweep description: its values, seed and captions."""
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.variation_sweep import RANDOM_SEED_LIMIT, ControlNetTarget, \
    VariationSweep, resolve_seed, step_decimals, sweep_values
from intrapaint.controller.image_generation.sd_adapters.params_adapter import backend_sweep_keys
from intrapaint.util.shared_constants import EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT, EDIT_MODE_TXT2IMG
from test.base_test_case import IntraPaintTestCase


class VariationSweepTest(IntraPaintTestCase):
    """Tests value spacing, seed resolution and option captions."""

    def test_values_are_evenly_spaced_and_inclusive(self) -> None:
        """Values run from start to end in equal steps, rounded to the step's precision."""
        self.assertEqual(sweep_values(0.0, 20.0, 5, 0.1), (0.0, 5.0, 10.0, 15.0, 20.0))
        self.assertEqual(sweep_values(0.0, 1.0, 4, 0.01), (0.0, 0.33, 0.67, 1.0))
        self.assertEqual(sweep_values(1, 150, 3, 1), (1, 76, 150))
        self.assertTrue(all(isinstance(value, int) for value in sweep_values(1, 150, 3, 1)))

    def test_values_that_round_together_appear_once(self) -> None:
        """More values than the range has steps gives each step once."""
        self.assertEqual(sweep_values(20, 22, 5, 1), (20, 21, 22))

    def test_one_value_is_the_start(self) -> None:
        """A count of one tests the start value alone, and a count of zero tests nothing."""
        self.assertEqual(sweep_values(7.5, 9.0, 1, 0.1), (7.5,))
        self.assertEqual(sweep_values(7.5, 9.0, 0, 0.1), ())

    def test_step_decimals(self) -> None:
        """Int steps need no decimals, and float steps need as many as they have."""
        self.assertEqual(step_decimals(1), 0)
        self.assertEqual(step_decimals(0.1), 1)
        self.assertEqual(step_decimals(0.01), 2)
        self.assertEqual(step_decimals(1.0), 0)

    def test_resolve_seed_keeps_fixed_seeds(self) -> None:
        """A fixed seed, as an int or the string the seed field writes, is kept."""
        self.assertEqual(resolve_seed(1234), 1234)
        self.assertEqual(resolve_seed('1234'), 1234)

    def test_resolve_seed_picks_a_random_seed_for_minus_one(self) -> None:
        """-1 becomes a seed both backends accept."""
        for seed in (-1, '-1'):
            resolved = resolve_seed(seed)
            self.assertGreaterEqual(resolved, 0)
            self.assertLess(resolved, RANDOM_SEED_LIMIT)

    def test_results_map_to_values_by_images_per_value(self) -> None:
        """Results run through every image of one value before the next value."""
        sweep = VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (4.0, 7.5), 3, 99, 1)
        self.assertEqual(sweep.image_count, 6)
        self.assertEqual([sweep.value_for_result(i) for i in range(6)], [4.0, 4.0, 4.0, 7.5, 7.5, 7.5])

    def test_caption_formats_by_step(self) -> None:
        """Captions name the parameter and the value, with no trailing zeros."""
        cfg = VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (7.5, 7.0), 1, 99, 1)
        self.assertEqual(cfg.caption(7.5, self.cache), 'CFG scale 7.5')
        self.assertEqual(cfg.caption(7.0, self.cache), 'CFG scale 7')
        denoise = VariationSweep(Cache.DENOISING_STRENGTH, 'Denoising strength', (0.25,), 1, 99, 2)
        self.assertEqual(denoise.caption(0.25, self.cache), 'Denoising strength 0.25')
        steps = VariationSweep(Cache.SAMPLING_STEPS, 'Steps', (20,), 1, 99)
        self.assertEqual(steps.caption(20, self.cache), 'Steps 20')
        sampler = VariationSweep(Cache.SAMPLING_METHOD, 'Sampling method', ('DPM++ 2M',), 1, 99)
        self.assertEqual(sampler.caption('DPM++ 2M', self.cache), 'Sampling method DPM++ 2M')

    def test_controlnet_captions(self) -> None:
        """A ControlNet sweep captions numbers by its step and options by their own text, and targets its unit."""
        weight = ControlNetTarget(Cache.CONTROLNET_ARGS_0_COMFYUI, 'control_strength')
        sweep = VariationSweep(weight.cache_key, 'ControlNet 1 weight', (0.6, 1.25), 1, 0, 2, weight)
        self.assertEqual(sweep.target, weight)
        self.assertEqual(sweep.caption(0.6), 'ControlNet 1 weight 0.6')
        invert = ControlNetTarget(Cache.CONTROLNET_ARGS_1_COMFYUI, 'invert', True)
        sweep = VariationSweep(invert.cache_key, 'ControlNet 2 invert', (True, False), 1, 0, 0, invert,
                               ((True, 'On'), (False, 'Off')))
        self.assertEqual([sweep.caption(value, self.cache) for value in sweep.values],
                         ['ControlNet 2 invert On', 'ControlNet 2 invert Off'])
        with self.assertRaises(ValueError):
            VariationSweep(Cache.CONTROLNET_ARGS_0_COMFYUI, 'ControlNet 1 invert', (True,), 1, 0, 0, invert)

    def test_backend_sweep_keys(self) -> None:
        """Both backends sweep steps, CFG scale, denoising strength, the sampler and the scheduler, only ComfyUI sweeps
        CLIP skip and the model, only the WebUI sweeps masked content, and only while inpainting. Text to image has no
        denoising strength to sweep."""
        shared = {Cache.SAMPLING_STEPS, Cache.GUIDANCE_SCALE, Cache.DENOISING_STRENGTH, Cache.SAMPLING_METHOD,
                  Cache.SCHEDULER}
        self.assertEqual(backend_sweep_keys(EDIT_MODE_INPAINT, True), shared | {Cache.MASKED_CONTENT})
        self.assertEqual(backend_sweep_keys(EDIT_MODE_INPAINT, False), shared | {Cache.CLIP_SKIP, Cache.SD_MODEL})
        self.assertEqual(backend_sweep_keys(EDIT_MODE_IMG2IMG, True), shared)
        self.assertNotIn(Cache.DENOISING_STRENGTH, backend_sweep_keys(EDIT_MODE_TXT2IMG, False))
