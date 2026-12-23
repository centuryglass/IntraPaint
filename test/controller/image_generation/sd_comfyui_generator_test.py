"""Pins the requests SDComfyUIGenerator sends to ComfyUI, including workflow node graphs, using JSON snapshots.

See sd_generator_test_case.py for how the snapshots work.
"""
import copy
from types import SimpleNamespace
from typing import Any, Optional
from unittest import mock

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog
from sd_backend_client import ParameterDef, ControlNetPreprocessor, PreprocessorParams, ComfyUiWebservice, GenerationError, GenerationHandle, GenerationProgress, \
    GenerationResult, GenerationStatus
from sd_backend_client.api.comfyui_webservice import ComfyEndpoints, ComfyModelType

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import save_parameter_defs, save_value
from intrapaint.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import SavedControlNetUnit
from intrapaint.controller.image_generation.variation_sweep import SWEEP_BLOCKED_ONE_MODEL, ControlNetTarget, \
    SweepValue, VariationSweep
from intrapaint.util.application_state import APP_STATE_LOADING, APP_STATE_EDITING
from intrapaint.util.shared_constants import EDIT_MODE_TXT2IMG, EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT
from test.controller.image_generation.fake_sd_backend import FakeResponse, image_to_png_bytes
from test.controller.image_generation.sd_generator_test_case import SdGeneratorTestCase, TEST_SEED, UPSCALE_SIZE, \
    LORA_FILE, solid_image, CONTEXT_PIN, GENERATION_AREA, GENERATION_SIZE, SELECTION_BOUNDS

CANNY_PREPROCESSOR = 'CannyEdgePreprocessor'
# A preprocessor with a dropdown, a checkbox and an unbounded number, for ControlNet test variations:
LINEART_PREPROCESSOR = 'LineArtPreprocessor'
TILE_PREPROCESSOR = 'TilePreprocessor'
CANNY_MODEL = 'control_v11p_sd15_canny_fp16.safetensors'
TILE_MODEL = 'control_v11f1e_sd15_tile_fp16.safetensors'
UPSCALE_MODEL = '4x-UltraSharp.pth'
MODEL_CONFIG = 'v1-inference.yaml'
SAVE_IMAGE_NODE_ID = '9'
SD_GENERATOR_MODULE = 'intrapaint.controller.image_generation.sd_generator'
ULTIMATE_UPSCALE_NODE = 'UltimateSDUpscale'


def _int_input(default: int, minimum: int, maximum: int, step: int) -> list[Any]:
    return ['INT', {'default': default, 'min': minimum, 'max': maximum, 'step': step}]


def _preprocessor_node_info(name: str, inputs: dict[str, list[Any]]) -> dict[str, Any]:
    """Returns /object_info data for a ControlNet preprocessor node with an image input."""
    return {
        'input': {'required': {'image': ['IMAGE'], **inputs}},
        'input_order': {'required': ['image', *inputs]},
        'output': ['IMAGE'],
        'output_is_list': [False],
        'output_name': ['IMAGE'],
        'name': name,
        'display_name': name,
        'description': '',
        'python_module': 'custom_nodes.comfyui_controlnet_aux',
        'category': 'ControlNet Preprocessors/Line Extractors',
        'output_node': False
    }


OBJECT_INFO = {
    CANNY_PREPROCESSOR: _preprocessor_node_info(CANNY_PREPROCESSOR, {
        'low_threshold': _int_input(100, 0, 255, 1),
        'high_threshold': _int_input(200, 0, 255, 1),
        'resolution': _int_input(512, 64, 16384, 64)
    }),
    LINEART_PREPROCESSOR: _preprocessor_node_info(LINEART_PREPROCESSOR, {
        'coarse': [['disable', 'enable'], {'default': 'disable'}],
        'invert': ['BOOLEAN', {'default': False}],
        'gamma': ['FLOAT', {'default': 1.0}],
        'resolution': _int_input(512, 64, 16384, 64)
    }),
    TILE_PREPROCESSOR: _preprocessor_node_info(TILE_PREPROCESSOR, {
        'pyrUp_iters': _int_input(3, 1, 10, 1),
        'resolution': _int_input(512, 64, 16384, 64)
    })
}


# The largest seed ComfyUI's samplers accept:
MAX_COMFYUI_SEED = 2 ** 64 - 1


def _sampler_seed(arguments: dict[str, Any]) -> int:
    """Returns the seed of the one node in a queued workflow that has one."""
    seeds = [node['inputs']['seed'] for node in arguments['body']['prompt'].values() if 'seed' in node['inputs']]
    assert len(seeds) == 1, seeds
    return seeds[0]


def _workflow_batch_size(arguments: dict[str, Any]) -> int:
    """Returns the number of images a queued workflow makes: one unless a node sets a batch size."""
    for node in arguments['body']['prompt'].values():
        inputs = node['inputs']
        if node['class_type'] == 'RepeatLatentBatch':
            return inputs['amount']
        if 'batch_size' in inputs and not isinstance(inputs['batch_size'], list):
            return inputs['batch_size']
    return 1


class _CancelledWhileWaitingHandle(GenerationHandle):
    """A job that the generator cancels while waiting on it, reporting it as cancelled once it is."""

    def __init__(self, generator: SDComfyUIGenerator) -> None:
        super().__init__('cancelled-job')
        self._generator = generator
        self.cancelled = False

    def poll(self) -> GenerationProgress:
        return GenerationProgress(GenerationStatus.CANCELLED if self.cancelled else GenerationStatus.ACTIVE)

    def _build_result(self) -> GenerationResult:
        raise AssertionError('a cancelled job has no result')

    def cancel(self) -> bool:
        self.cancelled = True
        return True

    def wait(self, timeout: Optional[float] = None, poll_interval: float = 0.5,
             on_progress: Optional[Any] = None) -> GenerationResult:
        self._generator.cancel_generation()
        raise GenerationError(self.poll().status)


class SDComfyUIGeneratorTest(SdGeneratorTestCase):
    """Snapshots ComfyUI uploads and queued workflows for generation, inpainting, ControlNet and upscaling."""

    snapshot_subdir = 'comfyui'

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.SAMPLING_METHOD, 'euler_ancestral', add_missing_options=True)
        cache.set(Cache.SCHEDULER, 'karras', add_missing_options=True)
        cache.set(Cache.GENERATOR_SCALING_MODES, [UPSCALE_MODEL])
        cache.set(Cache.SCALING_MODE, UPSCALE_MODEL)
        self._queued_prompts: list[str] = []
        self._queued_batch_sizes: list[int] = []
        self._image_size = cache.get(Cache.GENERATION_SIZE)

        backend = self.backend
        backend.route('POST', ComfyEndpoints.IMG_UPLOAD, self._upload_response)
        backend.route('POST', ComfyEndpoints.MASK_UPLOAD, self._upload_response)
        backend.route('POST', ComfyEndpoints.PROMPT, self._queue_response)
        backend.route('GET', f'{ComfyEndpoints.HISTORY}/', self._history_response)
        backend.route('GET', ComfyEndpoints.VIEW_IMAGE,
                      lambda _args: FakeResponse(content=image_to_png_bytes(solid_image(self._image_size,
                                                                                        Qt.GlobalColor.blue))))
        backend.route('GET', f'{ComfyEndpoints.MODELS}/{ComfyModelType.CONFIG.value}', [MODEL_CONFIG])
        backend.route('GET', f'{ComfyEndpoints.MODELS}/{ComfyModelType.CONTROLNET.value}', [CANNY_MODEL, TILE_MODEL])
        backend.route('GET', f'{ComfyEndpoints.MODELS}/{ComfyModelType.LORA.value}', [LORA_FILE])
        backend.route('GET', f'{ComfyEndpoints.MODELS}/{ComfyModelType.UPSCALING.value}', [UPSCALE_MODEL])
        backend.route('GET', ComfyEndpoints.OBJECT_INFO, OBJECT_INFO)
        backend.route('GET', f'{ComfyEndpoints.OBJECT_INFO}/{ULTIMATE_UPSCALE_NODE}', {ULTIMATE_UPSCALE_NODE: {}})

        generator = SDComfyUIGenerator(None, self.image_stack, self.app_state,  # type: ignore
                                       self.cache, self.app_config, self.key_config, self.server_args())
        self.capture_generated_images(generator)
        self.generator = generator
        webservice = generator.get_webservice()
        assert isinstance(webservice, ComfyUiWebservice)
        # Live progress reads the websocket on a background thread:
        webservice.progress_listener = None
        self._replacements = {webservice._client_id: '<client id>'}  # pylint: disable=protected-access

    @staticmethod
    def _upload_response(arguments: dict[str, Any]) -> dict[str, Any]:
        file_name = next(iter(arguments['files'].values()))[0]
        return {'name': file_name, 'subfolder': arguments['body']['subfolder'], 'type': 'input'}

    def _queue_response(self, arguments: dict[str, Any]) -> dict[str, Any]:
        prompt_id = f'prompt-{len(self._queued_prompts)}'
        self._queued_prompts.append(prompt_id)
        self._queued_batch_sizes.append(_workflow_batch_size(arguments))
        return {'prompt_id': prompt_id, 'number': len(self._queued_prompts), 'node_errors': {}}

    def _history_response(self, _arguments: dict[str, Any]) -> dict[str, Any]:
        prompt_id = self._queued_prompts[-1]
        batch_size = self._queued_batch_sizes[-1]
        images = [{'filename': f'{prompt_id}_{i}.png', 'subfolder': '', 'type': 'output'} for i in range(batch_size)]
        return {prompt_id: {'prompt': [len(self._queued_prompts), prompt_id, {}, {}, [SAVE_IMAGE_NODE_ID]],
                            'status': {'status_str': 'success', 'completed': True, 'messages': []},
                            'outputs': {SAVE_IMAGE_NODE_ID: {'images': images}}}}

    def _preprocessor(self, name: str) -> ControlNetPreprocessor:
        """Returns a preprocessor as the ControlNet panel receives it."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        return next(preprocessor for preprocessor in self.generator.get_controlnet_preprocessors()
                    if preprocessor.name == name)

    def _set_canny_controlnet_unit(self) -> None:
        self.cache.set(Cache.CONTROLNET_ARGS_0_COMFYUI,
                    self.controlnet_unit(CANNY_MODEL, self._preprocessor(CANNY_PREPROCESSOR)))

    def _generate_and_check(self, snapshot_name: str) -> None:
        self.run_generate()
        self.assert_requests_match_snapshot(snapshot_name, replacements=self._replacements)
        self.assertEqual(len(self.generated_images), 4)
        self.assertEqual(self.status.emitted[-1], {'seed': str(TEST_SEED)})

    def _run_upscale(self) -> None:
        assert isinstance(self.generator, SDComfyUIGenerator)
        self._image_size = UPSCALE_SIZE
        self.cache.set(Cache.BATCH_SIZE, 1)
        self.generator.upscale_image(self.image_stack.qimage(), UPSCALE_SIZE, self.status, self.status)
        self.assertEqual(self.status.emitted[-1].size(), UPSCALE_SIZE)

    def test_batch_seeds_wrap_at_comfyui_seed_limit(self) -> None:
        """Batches after one using the largest seed ComfyUI accepts continue from 0, and the first seed is reported."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.cache.set(Cache.SEED, str(MAX_COMFYUI_SEED))
        self.cache.set(Cache.BATCH_COUNT, 3)
        self.run_generate()
        queued_seeds = [_sampler_seed(request.arguments) for request in self.backend.posts()
                        if request.endpoint == ComfyEndpoints.PROMPT]
        self.assertEqual(queued_seeds, [MAX_COMFYUI_SEED, 0, 1])
        self.assertEqual(self.status.emitted[-1], {'seed': str(MAX_COMFYUI_SEED)})

    def test_txt2img(self) -> None:
        """Text to image queues one workflow per batch, with consecutive seeds and no uploads."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._generate_and_check('txt2img')

    def test_txt2img_controlnet_reusing_generation_area(self) -> None:
        """A ControlNet unit reusing the generation area uploads it once, and every batch reuses the upload."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._set_canny_controlnet_unit()
        self._generate_and_check('txt2img_controlnet')


    def test_img2img_flattens_transparent_source(self) -> None:
        """Transparent source pixels are sent composited over the generation backdrop color."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self.clear_source_corner()
        self._generate_and_check('img2img_transparent_source')

    def test_img2img(self) -> None:
        """Image to image uploads the generation area once and loads it in every batch's workflow."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self._generate_and_check('img2img')

    def _assert_results_carry_layers(self) -> None:
        """Checks that each result has the unblended output and a mask covering only the selected area, at the size of
        the generation inputs."""
        self.assertEqual(len(self.generated_layers), len(self.generated_images))
        center = SELECTION_BOUNDS.center() - GENERATION_AREA.topLeft()
        selected = QPoint(center.x() * GENERATION_SIZE.width() // GENERATION_AREA.width(),
                          center.y() * GENERATION_SIZE.height() // GENERATION_AREA.height())
        unselected = QPoint(10, 10)
        for layers in self.generated_layers.values():
            assert layers is not None
            self.assertEqual(layers.uncomposited.size(), GENERATION_SIZE)
            self.assertEqual(layers.compositing_mask.size(), GENERATION_SIZE)
            self.assertEqual(layers.compositing_mask.pixelColor(selected).alpha(), 255)
            self.assertEqual(layers.compositing_mask.pixelColor(unselected).alpha(), 0)
            self.assertEqual(layers.uncomposited.pixelColor(selected), QColor(Qt.GlobalColor.blue))

    def test_inpaint(self) -> None:
        """Inpainting uploads the image and a blurred, inverted mask once, then reuses both."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self._generate_and_check('inpaint')
        self._assert_results_carry_layers()

    def test_non_inpainting_results_have_no_layers(self) -> None:
        """Results generated without a mask have nothing to build exact patches from."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self.run_generate()
        self.assertEqual(list(self.generated_layers.values()), [None] * 4)

    def test_inpaint_soft_inpainting(self) -> None:
        """Soft inpainting samples through the DifferentialDiffusion node, with the saved strength."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, True)
        cache.set(Cache.SOFT_INPAINTING, True)
        save_parameter_defs(self.cache, [ParameterDef(key='strength', display_name='Strength', default_value=1.0,
                                                   min_val=0.05, max_val=1.0, step_val=0.05)])
        save_value(self.cache, 'strength', 0.75)
        self.backend.route('GET', '/object_info/DifferentialDiffusion', {'DifferentialDiffusion': {
            'input': {'optional': {'strength': ['FLOAT', {'default': 1.0, 'min': 0.0, 'max': 1.0, 'step': 0.01}]}}}})
        self._generate_and_check('inpaint_soft_inpainting')

    def test_inpaint_full_res(self) -> None:
        """Limited context uploads the selection bounds cropped and scaled to the generation resolution, and reports
        each result's crop at that resolution."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.cache.set(Cache.INPAINT_FULL_RES, True)
        self._generate_and_check('inpaint_full_res')
        self._assert_results_carry_layers()
        self.assert_full_crops_reported()

    def test_inpaint_full_res_crop_at_area_size_is_restored(self) -> None:
        """A crop whose generation-resolution size happens to equal the generation area's size is still scaled back
        and drawn into the source."""
        self.select_crop_at_area_size()
        self._image_size = self.cache.get(Cache.GENERATION_SIZE)
        self.cache.set(Cache.BATCH_COUNT, 1)
        self.run_generate()
        self.assert_results_keep_source_outside_crop(QColor(Qt.GlobalColor.blue))

    def test_inpaint_full_res_context_pin(self) -> None:
        """A context pin stretches the uploaded context crop past the selection bounds."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.cache.set(Cache.INPAINT_FULL_RES, True)
        self.image_stack.context_pins.add(CONTEXT_PIN)
        self._generate_and_check('inpaint_full_res_context_pin')

    def test_inpaint_controlnet_reusing_generation_area(self) -> None:
        """A ControlNet unit reusing the generation area uses the uploaded inpainting image."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self._set_canny_controlnet_unit()
        self._generate_and_check('inpaint_controlnet')

    def test_upscale_basic(self) -> None:
        """Upscaling without Stable Diffusion queues an upscaling model workflow."""
        self._run_upscale()
        self.assert_requests_match_snapshot('upscale_basic', replacements=self._replacements)

    def test_upscale_applies_result(self) -> None:
        """Upscaling loads the upscaled image into the image stack as one undo step."""
        self._image_size = UPSCALE_SIZE
        self.cache.set(Cache.BATCH_SIZE, 1)
        self.assert_upscale_applied_as_one_undo_step()

    def test_upscale_stable_diffusion(self) -> None:
        """Stable Diffusion upscaling queues a tiled Ultimate SD Upscale workflow with a tile ControlNet unit."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        cache.set(Cache.SD_UPSCALING_AVAILABLE, True)
        cache.set(Cache.USE_STABLE_DIFFUSION_UPSCALING, True)
        cache.set(Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE, True)
        cache.set(Cache.USE_ULTIMATE_UPSCALE_SCRIPT, True)
        cache.set(Cache.SD_UPSCALING_DENOISING_STRENGTH, 0.25)
        cache.set(Cache.SD_UPSCALING_STEP_COUNT, 15)
        cache.set(Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS,
                  self.controlnet_unit(TILE_MODEL, self._preprocessor(TILE_PREPROCESSOR)))
        self._run_upscale()
        self.assert_requests_match_snapshot('upscale_stable_diffusion', replacements=self._replacements)

    def test_preprocessor_preview(self) -> None:
        """A preview queues the preprocessor alone, with the panel's parameter values, and returns its one image."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        self.cache.set(Cache.BATCH_SIZE, 1)
        preprocessor = PreprocessorParams(typedef=self._preprocessor(CANNY_PREPROCESSOR),
                                          parameter_values={'low_threshold': 80})
        image, mask = self.generator.get_generation_inputs()
        self.generator.load_preprocessor_preview(preprocessor, self.generator.get_gen_area_image(image),
                                                 self.generator.get_gen_area_mask(mask), self.status, self.status)
        self.assert_requests_match_snapshot('preprocessor_preview', replacements=self._replacements)
        self.assertEqual(self.status.emitted[-1].size(), self._image_size)

    def test_cancel_stops_generation(self) -> None:
        """Cancelling while a batch runs cancels its job, and generation ends without images or an error."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        webservice = self.generator.get_webservice()
        assert webservice is not None
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        handle = _CancelledWhileWaitingHandle(self.generator)
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.addCleanup(self.app_state.set_app_state, APP_STATE_EDITING)
        with mock.patch.object(webservice, 'submit_txt2img', return_value=handle) as submit:
            self.run_generate()
        submit.assert_called_once()
        self.assertTrue(handle.cancelled)
        self.assertEqual(self.generated_images, {})
        self.assertNotIn({'seed': str(TEST_SEED)}, self.status.emitted)

    def _queued_workflows(self) -> list[dict[str, Any]]:
        return [request.arguments['body']['prompt'] for request in self.backend.posts()
                if request.endpoint == ComfyEndpoints.PROMPT]

    def test_variations_change_only_the_swept_field(self) -> None:
        """Each value's workflow matches a normal one-image workflow except for the swept field, and `Cache` is
        unchanged."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        self.run_generate()
        normal_workflow = self._queued_workflows()[0]
        self.generated_images.clear()
        cache_before = self.cache_values()

        self.run_generate(VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (4.0, 7.5, 11.0), 1, TEST_SEED, 1))
        sweep_workflows = self._queued_workflows()[1:]
        self.assertEqual(len(sweep_workflows), 3)
        for value, workflow in zip((4.0, 7.5, 11.0), sweep_workflows):
            expected = copy.deepcopy(normal_workflow)
            for node in expected.values():
                if node['class_type'] == 'KSampler':
                    node['inputs']['cfg'] = value
            self.assertEqual(workflow, expected)
        self.assertEqual(sorted(self.generated_images), [0, 1, 2])
        self.assertEqual(self.cache_values(), cache_before)

    def test_variations_sweep_the_sampler(self) -> None:
        """A sampler sweep changes only the workflow's sampler, and ComfyUI never offers masked content."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        self.assertIn(Cache.SAMPLING_METHOD, self.generator.sweep_keys())
        self.assertNotIn(Cache.MASKED_CONTENT, self.generator.sweep_keys())
        cache.update_options(Cache.SAMPLING_METHOD, ['euler_ancestral', 'dpmpp_2m', 'ddim'])
        self.run_generate()
        normal_workflow = self._queued_workflows()[0]
        cache_before = self.cache_values()

        self.run_generate(VariationSweep(Cache.SAMPLING_METHOD, 'Sampling method', ('dpmpp_2m', 'ddim'), 1,
                                         TEST_SEED))
        sweep_workflows = self._queued_workflows()[1:]
        self.assertEqual(len(sweep_workflows), 2)
        for sampler, workflow in zip(('dpmpp_2m', 'ddim'), sweep_workflows):
            expected = copy.deepcopy(normal_workflow)
            for node in expected.values():
                if node['class_type'] == 'KSampler':
                    node['inputs']['sampler_name'] = sampler
            self.assertEqual(workflow, expected)
        self.assertEqual(self.cache_values(), cache_before)

    def test_variations_sweep_the_model(self) -> None:
        """A model sweep changes only the workflow's checkpoint and leaves the selected model alone."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        self.run_generate()
        normal_workflow = self._queued_workflows()[0]
        selected = cache.get(Cache.SD_MODEL)
        cache_before = self.cache_values()

        models = ('first.safetensors', 'second.safetensors')
        self.run_generate(VariationSweep(Cache.SD_MODEL, 'Model', models, 1, TEST_SEED))
        sweep_workflows = self._queued_workflows()[1:]
        self.assertEqual(len(sweep_workflows), 2)
        for model, workflow in zip(models, sweep_workflows):
            expected = copy.deepcopy(normal_workflow)
            loaders = [node for node in expected.values() if 'ckpt_name' in node['inputs']]
            self.assertEqual([node['inputs']['ckpt_name'] for node in loaders], [selected])
            loaders[0]['inputs']['ckpt_name'] = model
            self.assertEqual(workflow, expected)
        self.assertEqual(self.cache_values(), cache_before)

    def test_model_sweep_needs_more_than_one_model(self) -> None:
        """The model is swept only with two or more to pick from, and the reason is given otherwise."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        with mock.patch.object(SDComfyUIGenerator, '_session', new=SimpleNamespace(generating=False)):
            for models in ([], ['only.safetensors']):
                self.cache.update_options(Cache.SD_MODEL, models)
                self.assertFalse(self.generator.can_sweep(Cache.SD_MODEL))
                self.assertEqual(self.generator.sweep_blocked_reason(Cache.SD_MODEL), SWEEP_BLOCKED_ONE_MODEL)
            self.cache.update_options(Cache.SD_MODEL, ['first.safetensors', 'second.safetensors'])
            self.assertTrue(self.generator.can_sweep(Cache.SD_MODEL))
            self.assertIsNone(self.generator.sweep_blocked_reason(Cache.SD_MODEL))
            self.assertIsNone(self.generator.sweep_blocked_reason(Cache.BATCH_SIZE))

    def test_variations_give_every_value_the_same_seeds(self) -> None:
        """With several images per value, every value queues one image per seed, from the sweep's seed up."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.run_generate(VariationSweep(Cache.SAMPLING_STEPS, 'Steps', (10, 20), 2, MAX_COMFYUI_SEED))
        workflows = self._queued_workflows()
        samplers = [next(node['inputs'] for node in workflow.values() if node['class_type'] == 'KSampler')
                    for workflow in workflows]
        self.assertEqual([sampler['seed'] for sampler in samplers], [MAX_COMFYUI_SEED, 0, MAX_COMFYUI_SEED, 0])
        self.assertEqual([sampler['steps'] for sampler in samplers], [10, 10, 20, 20])
        self.assertEqual([_workflow_batch_size({'body': {'prompt': workflow}}) for workflow in workflows], [1] * 4)
        self.assertEqual(sorted(self.generated_images), [0, 1, 2, 3])
        self.assertEqual(self.status.emitted[-1], {'seed': str(MAX_COMFYUI_SEED)})

    def test_variations_sweep_clip_skip(self) -> None:
        """ComfyUI sweeps CLIP skip, which it sets per request."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        self.assertIn(Cache.CLIP_SKIP, self.generator.sweep_keys())
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.assertNotIn(Cache.DENOISING_STRENGTH, self.generator.sweep_keys())
        self.run_generate(VariationSweep(Cache.CLIP_SKIP, 'CLIP skip', (2, 3), 1, TEST_SEED))
        skips = [node['inputs']['stop_at_clip_layer'] for workflow in self._queued_workflows()
                 for node in workflow.values() if node['class_type'] == 'CLIPSetLastLayer']
        self.assertEqual(skips, [-2, -3])

    def _set_controlnet_sweep_units(self) -> ControlNetTarget:
        """Saves an off unit, a unit skipped outside Inpaint mode and then an enabled line art unit, and returns the
        line art unit's weight as a sweep target."""
        off_unit = SavedControlNetUnit.from_json(self.controlnet_unit(CANNY_MODEL,
                                                                      self._preprocessor(CANNY_PREPROCESSOR)))
        off_unit.enabled = False
        self.cache.set(Cache.CONTROLNET_ARGS_0_COMFYUI, off_unit.to_json())
        self.cache.set(Cache.CONTROLNET_ARGS_1_COMFYUI,
                       self.controlnet_unit(CANNY_MODEL, ControlNetPreprocessor(name='InpaintPreprocessor')))
        self.cache.set(Cache.CONTROLNET_ARGS_2_COMFYUI,
                       self.controlnet_unit(CANNY_MODEL, self._preprocessor(LINEART_PREPROCESSOR)))
        return ControlNetTarget(Cache.CONTROLNET_ARGS_2_COMFYUI, 'control_strength')

    def test_controlnet_variations_change_only_the_unit_value(self) -> None:
        """Each value's workflow differs from a normal one only in the swept ControlNet value, on the unit swept even
        when earlier units are skipped, and `Cache` is unchanged."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        unit_key = self._set_controlnet_sweep_units().cache_key
        self.run_generate()
        normal_workflow = self._queued_workflows()[0]
        self.assertEqual(sum(node['class_type'] == 'ControlNetApplyAdvanced' for node in normal_workflow.values()), 1)
        cache_before = self.cache_values()

        sweeps: list[tuple[str, bool, str, str, tuple[SweepValue, ...]]] = [
            ('control_strength', False, 'ControlNetApplyAdvanced', 'strength', (0.5, 1.5)),
            ('control_start', False, 'ControlNetApplyAdvanced', 'start_percent', (0.0, 0.5)),
            ('control_end', False, 'ControlNetApplyAdvanced', 'end_percent', (0.5, 1.0)),
            ('resolution', True, LINEART_PREPROCESSOR, 'resolution', (256, 1024)),
            ('coarse', True, LINEART_PREPROCESSOR, 'coarse', ('enable', 'disable')),
            ('invert', True, LINEART_PREPROCESSOR, 'invert', (True, False))]
        for field, parameter, node_class, node_input, values in sweeps:
            with self.subTest(field=field):
                target = ControlNetTarget(unit_key, field, parameter)
                queued_before = len(self._queued_workflows())
                self.run_generate(VariationSweep(unit_key, field, values, 1, TEST_SEED, 2, target))
                sweep_workflows = self._queued_workflows()[queued_before:]
                self.assertEqual(len(sweep_workflows), len(values))
                for value, workflow in zip(values, sweep_workflows):
                    expected = copy.deepcopy(normal_workflow)
                    for node in expected.values():
                        if node['class_type'] == node_class:
                            node['inputs'][node_input] = value
                    self.assertEqual(workflow, expected)
        self.assertEqual(self.cache_values(), cache_before)

    def test_controlnet_variations_give_every_value_the_same_seeds(self) -> None:
        """A ControlNet sweep with several images per value queues one image per seed, from the sweep's seed up."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        target = self._set_controlnet_sweep_units()
        self.run_generate(VariationSweep(target.cache_key, 'ControlNet 3 weight', (0.5, 1.5), 2, TEST_SEED, 2,
                                         target))
        settings = [(next(node['inputs']['seed'] for node in workflow.values() if node['class_type'] == 'KSampler'),
                     next(node['inputs']['strength'] for node in workflow.values()
                          if node['class_type'] == 'ControlNetApplyAdvanced'))
                    for workflow in self._queued_workflows()]
        self.assertEqual(settings, [(TEST_SEED, 0.5), (TEST_SEED + 1, 0.5), (TEST_SEED, 1.5), (TEST_SEED + 1, 1.5)])
        self.assertEqual(sorted(self.generated_images), [0, 1, 2, 3])

    def test_controlnet_sweeps_need_a_unit_requests_send(self) -> None:
        """A ControlNet value can be swept only on an enabled unit requests send in the current edit mode, and only
        for a weight, start, end or bounded, dropdown or checkbox parameter. A missing image file doesn't stop it."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        target = self._set_controlnet_sweep_units()
        session = SimpleNamespace(generating=True)
        patch = mock.patch.object(SDComfyUIGenerator, '_session', new=session)
        patch.start()
        self.addCleanup(patch.stop)
        self.assertFalse(self.generator.can_sweep(target))
        session.generating = False
        for field in ('control_strength', 'control_start', 'control_end'):
            self.assertTrue(self.generator.can_sweep(ControlNetTarget(target.cache_key, field)))
        for parameter, sweepable in (('resolution', True), ('coarse', True), ('invert', True), ('gamma', False),
                                     ('missing', False)):
            self.assertEqual(self.generator.can_sweep(ControlNetTarget(target.cache_key, parameter, True)), sweepable,
                             parameter)
        self.assertFalse(self.generator.can_sweep(ControlNetTarget(target.cache_key, 'low_vram')))
        self.assertFalse(self.generator.can_sweep(ControlNetTarget(Cache.CONTROLNET_ARGS_0_COMFYUI,
                                                                   'control_strength')))
        skipped = ControlNetTarget(Cache.CONTROLNET_ARGS_1_COMFYUI, 'control_strength')
        self.assertFalse(self.generator.can_sweep(skipped))
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.assertTrue(self.generator.can_sweep(skipped))
        self.assertFalse(self.generator.can_sweep(ControlNetTarget(Cache.CONTROLNET_ARGS_0_WEBUI, 'control_strength')))

        no_model = SavedControlNetUnit.from_json(cache.get(target.cache_key))
        no_model.unit.model = None
        cache.set(target.cache_key, no_model.to_json())
        self.assertFalse(self.generator.can_sweep(target))
        missing_file = SavedControlNetUnit.from_json(self.controlnet_unit(
            CANNY_MODEL, self._preprocessor(LINEART_PREPROCESSOR), '/no/such/control_image.png'))
        cache.set(target.cache_key, missing_file.to_json())
        self.assertTrue(self.generator.can_sweep(target))

    def test_controlnet_popup_starts_the_confirmed_sweep(self) -> None:
        """The popup for a unit's start is limited by its end, and its confirmed sweep runs."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        target = ControlNetTarget(self._set_controlnet_sweep_units().cache_key, 'control_start')
        sweep = VariationSweep(target.cache_key, 'ControlNet 3 start', (0.0, 0.5), 1, TEST_SEED, 2, target)
        with mock.patch.object(SDComfyUIGenerator, '_session', new=SimpleNamespace(generating=False)), \
                mock.patch(f'{SD_GENERATOR_MODULE}.parameter_popup') as popup, \
                mock.patch.object(self.generator, 'start_variation_sweep') as start:
            popup.return_value.exec.return_value = QDialog.DialogCode.Accepted
            popup.return_value.sweep.return_value = sweep
            self.generator.show_variation_popup(target, 'ControlNet 3 start')
            start.assert_called_once_with(sweep)
            popup_target, parameter, value, label = popup.call_args.args[:4]
            self.assertEqual((popup_target, value, label), (target, 0.1, 'ControlNet 3 start'))
            self.assertEqual((parameter.min_val, parameter.max_val), (0.0, 0.9))
            popup.reset_mock()

    def test_variation_popup_starts_the_confirmed_sweep(self) -> None:
        """The popup opens only for a key that can be swept while nothing generates, and its confirmed sweep runs."""
        assert isinstance(self.generator, SDComfyUIGenerator)
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        sweep = VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (4.0, 7.5), 1, TEST_SEED, 1)
        session = SimpleNamespace(generating=False)
        with mock.patch.object(SDComfyUIGenerator, '_session', new=session), \
                mock.patch(f'{SD_GENERATOR_MODULE}.variation_popup') as modal_class, \
                mock.patch.object(self.generator, 'start_variation_sweep') as start:
            modal_class.return_value.exec.return_value = QDialog.DialogCode.Accepted
            modal_class.return_value.sweep.return_value = sweep
            self.generator.show_variation_popup(Cache.BATCH_SIZE, 'Batch size')
            modal_class.assert_not_called()
            session.generating = True
            self.generator.show_variation_popup(Cache.GUIDANCE_SCALE, 'CFG scale')
            modal_class.assert_not_called()
            session.generating = False
            modal_class.return_value.exec.return_value = QDialog.DialogCode.Rejected
            self.generator.show_variation_popup(Cache.GUIDANCE_SCALE, 'CFG scale')
            start.assert_not_called()
            modal_class.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.generator.show_variation_popup(Cache.GUIDANCE_SCALE, 'CFG scale')
            start.assert_called_once_with(sweep)
            self.assertEqual(modal_class.call_args.args[:4], (self.cache, Cache.GUIDANCE_SCALE, 'CFG scale',
                                                             self.cache.get(Cache.SEED)))
            # The mock's recorded calls hold `Cache`, whose wrappers would otherwise wait in a reference cycle:
            modal_class.reset_mock()
