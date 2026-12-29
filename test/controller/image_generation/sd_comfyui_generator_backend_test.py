"""Tests SDComfyUIGenerator's paths outside of a successful `generate`: backend option lists, cached option data,
settings, cancelling and failed requests, served offline by `FakeSdBackend`."""
from typing import Any
from unittest import mock

from sd_backend_client import BackendTimeoutError, ComfyUiWebservice, GenerationHandle, PREPROCESSOR_NONE, ServerError
from sd_backend_client.api.comfyui_webservice import ComfyEndpoints, ComfyModelType

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation import model_presets
from intrapaint.controller.image_generation.sd_comfyui_generator import SDComfyUIGenerator
from intrapaint.ui.panel.controlnet_panel import ControlNetPanel
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING
from intrapaint.util.shared_constants import EDIT_MODE_TXT2IMG
from intrapaint.util.shared_text import ERROR_MESSAGE_TIMEOUT
from test.controller.image_generation.fake_sd_backend import FakeResponse
from test.controller.image_generation.sd_comfyui_generator_test import OBJECT_INFO, CANNY_PREPROCESSOR, \
    CANNY_MODEL, TILE_MODEL, UPSCALE_MODEL, ULTIMATE_UPSCALE_NODE
from test.controller.image_generation.sd_generator_test_case import SdGeneratorTestCase

CHECKPOINTS = ['dreamshaper_8.safetensors', 'anything_v5.safetensors']
LORA_FILES = ['detail_lora.safetensors', 'no_extension']
MODEL_CONFIGS = ['v2-inference.yaml', 'v1-inference.yaml']
HYPERNETWORKS = ['zeta.pt', 'alpha.pt']
SAMPLERS = ['euler', 'dpmpp_2m']
SCHEDULERS = ['normal', 'karras']
PRESET_CHECKPOINT = 'DreamShaper8_LCM.safetensors'
NEW_CHECKPOINT = 'juggernaut_xl.safetensors'
NEW_LORA_FILE = 'new_lora.safetensors'
NEW_MODEL_CONFIG = 'v1-inpainting-inference.yaml'
NEW_CONTROLNET = 'control_v11f1e_sd15_tile_new.safetensors'

KSAMPLER_INFO = {'KSampler': {
    'input': {'required': {'sampler_name': [SAMPLERS], 'scheduler': [SCHEDULERS]}},
    'input_order': {'required': ['sampler_name', 'scheduler']},
    'output': ['LATENT'],
    'output_is_list': [False],
    'output_name': ['LATENT'],
    'name': 'KSampler',
    'display_name': 'KSampler',
    'description': '',
    'python_module': 'nodes',
    'category': 'sampling',
    'output_node': False
}}


def _server_error(_arguments: dict[str, Any]) -> FakeResponse:
    return FakeResponse({'error': 'Internal Server Error'}, status_code=500)


def _models_endpoint(model_type: ComfyModelType) -> str:
    return f'{ComfyEndpoints.MODELS}/{model_type.value}'


class SDComfyUIGeneratorBackendTest(SdGeneratorTestCase):
    """Covers how the ComfyUI generator reads backend data and handles failed or cancelled jobs."""

    def setUp(self) -> None:
        super().setUp()
        backend = self.backend
        backend.route('GET', _models_endpoint(ComfyModelType.CHECKPOINT), CHECKPOINTS)
        backend.route('GET', _models_endpoint(ComfyModelType.LORA), LORA_FILES)
        backend.route('GET', _models_endpoint(ComfyModelType.CONFIG), MODEL_CONFIGS)
        backend.route('GET', _models_endpoint(ComfyModelType.HYPERNETWORKS), HYPERNETWORKS)
        backend.route('GET', _models_endpoint(ComfyModelType.UPSCALING), [UPSCALE_MODEL])
        backend.route('GET', _models_endpoint(ComfyModelType.CONTROLNET), [CANNY_MODEL, TILE_MODEL])
        backend.route('GET', ComfyEndpoints.OBJECT_INFO, OBJECT_INFO)
        # Nodes without their own route are missing:
        backend.route('GET', f'{ComfyEndpoints.OBJECT_INFO}/', {})
        backend.route('GET', f'{ComfyEndpoints.OBJECT_INFO}/KSampler', KSAMPLER_INFO)
        backend.route('GET', f'{ComfyEndpoints.OBJECT_INFO}/{ULTIMATE_UPSCALE_NODE}', {ULTIMATE_UPSCALE_NODE: {}})
        backend.route('POST', ComfyEndpoints.PROMPT, {'prompt_id': 'prompt-0', 'number': 1, 'node_errors': {}})
        backend.route('POST', ComfyEndpoints.FREE, {})

        generator = SDComfyUIGenerator(None, self.image_stack, self.app_state,  # type: ignore
                                       self.cache, self.app_config, self.key_config, self.server_args())
        self.capture_generated_images(generator)
        self.generator = generator
        webservice = generator.get_webservice()
        assert isinstance(webservice, ComfyUiWebservice)
        self.webservice = webservice
        # Live progress reads the websocket on a background thread:
        webservice.progress_listener = None

    def _comfyui_generator(self) -> SDComfyUIGenerator:
        assert isinstance(self.generator, SDComfyUIGenerator)
        return self.generator

    def test_backend_lists(self) -> None:
        """Each option getter returns the names ComfyUI lists, with LoRA names taken from their file names."""
        generator = self._comfyui_generator()
        self.assertEqual(generator.get_diffusion_model_names(), CHECKPOINTS)
        self.assertEqual(generator.get_diffusion_sampler_names(), SAMPLERS)
        self.assertEqual(generator.get_upscale_method_names(), [UPSCALE_MODEL])
        self.assertEqual(generator.get_lora_model_info(), [
            {'name': 'detail_lora', 'alias': 'detail_lora', 'path': 'detail_lora.safetensors'},
            {'name': 'no_extension', 'alias': 'no_extension', 'path': 'no_extension'}])
        self.assertEqual(generator.get_controlnet_models(), [CANNY_MODEL, TILE_MODEL])
        self.assertTrue(generator.ultimate_upscale_script_available())
        self.assertIsNone(generator.load_lora_thumbnail(generator.get_lora_model_info()[0]))

    def test_controlnet_preprocessors_include_none(self) -> None:
        """The preprocessor list always offers the no-op preprocessor, after the preprocessors ComfyUI has."""
        names = [preprocessor.name for preprocessor in self._comfyui_generator().get_controlnet_preprocessors()]
        self.assertIn(CANNY_PREPROCESSOR, names)
        self.assertEqual(names[-1], PREPROCESSOR_NONE)
        self.assertEqual(names.count(PREPROCESSOR_NONE), 1)
        self.assertGreater(len(self._comfyui_generator().get_controlnet_types()), 0)

    def test_backend_list_failures_return_empty(self) -> None:
        """A failed query leaves its option list empty instead of raising."""
        generator = self._comfyui_generator()
        for endpoint in (_models_endpoint(ComfyModelType.CHECKPOINT), _models_endpoint(ComfyModelType.LORA),
                         _models_endpoint(ComfyModelType.UPSCALING), _models_endpoint(ComfyModelType.CONTROLNET),
                         ComfyEndpoints.OBJECT_INFO, f'{ComfyEndpoints.OBJECT_INFO}/KSampler',
                         f'{ComfyEndpoints.OBJECT_INFO}/{ULTIMATE_UPSCALE_NODE}', f'{ComfyEndpoints.OBJECT_INFO}/'):
            self.backend.route('GET', endpoint, _server_error)
        self.assert_backend_lists_empty(generator)

    def test_cache_generator_specific_data(self) -> None:
        """Model configs join the default options, hypernetworks are cached sorted, and schedulers replace the
        defaults."""
        self._comfyui_generator().cache_generator_specific_data()
        cache = self.cache
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG), ['auto', *sorted(MODEL_CONFIGS)])
        self.assertEqual(cache.get(Cache.HYPERNETWORK_MODELS), sorted(HYPERNETWORKS))
        self.assertEqual(cache.get_options(Cache.SCHEDULER), SCHEDULERS)

    def test_cache_generator_specific_data_failures_restore_defaults(self) -> None:
        """Failed queries leave each option list at its defaults and the current value, and clearing restores the config
        options."""
        generator = self._comfyui_generator()
        generator.cache_generator_specific_data()
        for endpoint in (_models_endpoint(ComfyModelType.CONFIG), _models_endpoint(ComfyModelType.HYPERNETWORKS),
                         f'{ComfyEndpoints.OBJECT_INFO}/KSampler'):
            self.backend.route('GET', endpoint, _server_error)
        # The webservice caches KSampler data after the first read:
        self.webservice._ksampler_info = None  # pylint: disable=protected-access
        generator.cache_generator_specific_data()
        cache = self.cache
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG), ['auto'])
        self.assertEqual(cache.get(Cache.HYPERNETWORK_MODELS), [])
        self.assertEqual(cache.get_options(Cache.SCHEDULER), ['Automatic', SCHEDULERS[0]])

        self.backend.route('GET', _models_endpoint(ComfyModelType.CONFIG), MODEL_CONFIGS)
        generator.cache_generator_specific_data()
        generator.clear_cached_generator_data()
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG), ['auto'])

    def test_update_settings_applies_stable_diffusion_app_settings(self) -> None:
        """Stable Diffusion app settings are set, and other changes are left to the caller."""
        self._comfyui_generator().update_settings({AppConfig.MASK_BLUR: 9, AppConfig.MAX_UNDO: 3})
        self.assertEqual(self.app_config.get(AppConfig.MASK_BLUR), 9)
        self.assertNotEqual(self.app_config.get(AppConfig.MAX_UNDO), 3)
        self.assertEqual(self.backend.requests, [])

    def test_describe_is_unsupported(self) -> None:
        """ComfyUI has no image description, so describe raises."""
        with self.assertRaises(RuntimeError):
            self._comfyui_generator().describe()

    def test_clear_memory(self) -> None:
        """Clearing memory asks ComfyUI to unload models and free memory."""
        self._comfyui_generator().clear_comfyui_memory()
        self.assertEqual(self.backend.posts()[-1].arguments['body'], {'unload_models': True, 'free_memory': True})

    def test_generate_server_error_raises(self) -> None:
        """A rejected job raises a RuntimeError naming the failed request, and no image is cached."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.backend.route('POST', ComfyEndpoints.PROMPT, _server_error)
        with self.assertRaisesRegex(RuntimeError, 'request failed') as context:
            self.run_generate()
        self.assertIsInstance(context.exception.__cause__, ServerError)
        self.assertEqual(self.generated_images, {})

    def test_generate_failed_job_raises(self) -> None:
        """A job ComfyUI reports as failed raises a RuntimeError, and no seed is reported."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.backend.route('GET', f'{ComfyEndpoints.HISTORY}/', {'prompt-0': {
            'prompt': [1, 'prompt-0', {}, {}, []],
            'status': {'status_str': 'error', 'completed': False, 'messages': []},
            'outputs': {}}})
        with self.assertRaisesRegex(RuntimeError, 'request failed'):
            self.run_generate()
        self.assertEqual(self.generated_images, {})
        self.assertFalse(any('seed' in update for update in self.status.emitted))

    def test_generate_timeout_raises_timeout_message(self) -> None:
        """A request that times out raises a RuntimeError with the timeout message."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)

        def _timeout(_arguments: dict[str, Any]) -> None:
            raise BackendTimeoutError('POST /prompt timed out')
        self.backend.route('POST', ComfyEndpoints.PROMPT, _timeout)
        with self.assertRaisesRegex(RuntimeError, ERROR_MESSAGE_TIMEOUT):
            self.run_generate()

    def test_cancel_outside_generation_does_nothing(self) -> None:
        """Cancelling cancels only a job being waited on while the app is loading."""
        generator = self._comfyui_generator()
        handle = mock.MagicMock(spec=GenerationHandle)
        generator.cancel_generation()
        generator._active_handle = handle  # pylint: disable=protected-access
        self.app_state.set_app_state(APP_STATE_EDITING)
        generator.cancel_generation()
        handle.cancel.assert_not_called()

    def test_failed_cancel_is_logged(self) -> None:
        """A cancel request the backend rejects is logged instead of raised."""
        generator = self._comfyui_generator()
        handle = mock.MagicMock(spec=GenerationHandle)
        handle.task_id = 'job'
        handle.cancel.side_effect = ServerError(500, 'no', ComfyEndpoints.INTERRUPT, 'POST')
        generator._active_handle = handle  # pylint: disable=protected-access
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.addCleanup(self.app_state.set_app_state, APP_STATE_EDITING)
        with self.assertLogs('intrapaint.controller.image_generation.sd_generator', 'ERROR'):
            generator.cancel_generation()
        handle.cancel.assert_called_once()

    # Model list refresh:

    def _connect(self) -> SDComfyUIGenerator:
        """Connects the generator to the fake backend, with its requests and refreshes run in place."""
        generator = self._comfyui_generator()
        generator._window = mock.MagicMock()  # pylint: disable=protected-access
        generator._task_runner = lambda work, on_done: on_done(work())  # pylint: disable=protected-access
        with mock.patch.object(generator, 'is_available', return_value=True):
            self.assertTrue(generator.configure_or_connect())
        return generator

    @staticmethod
    def _defer_refreshes(generator: SDComfyUIGenerator) -> list[tuple[Any, Any]]:
        """Makes the generator queue each refresh's work and callback in the returned list instead of running them."""
        pending: list[tuple[Any, Any]] = []

        def _queue(work: Any, on_done: Any) -> None:
            pending.append((work, on_done))
        generator._task_runner = _queue  # pylint: disable=protected-access
        return pending

    def _add_models(self) -> None:
        """Lists a new checkpoint, LoRA, model config and ControlNet model."""
        backend = self.backend
        backend.route('GET', _models_endpoint(ComfyModelType.CHECKPOINT), [*CHECKPOINTS, NEW_CHECKPOINT])
        backend.route('GET', _models_endpoint(ComfyModelType.LORA), [*LORA_FILES, NEW_LORA_FILE])
        backend.route('GET', _models_endpoint(ComfyModelType.CONFIG), [*MODEL_CONFIGS, NEW_MODEL_CONFIG])
        backend.route('GET', _models_endpoint(ComfyModelType.CONTROLNET), [CANNY_MODEL, TILE_MODEL, NEW_CONTROLNET])

    def test_refresh_model_lists_adds_new_models(self) -> None:
        """A refresh lists models added since connecting, and keeps the selected checkpoint and model config."""
        generator = self._connect()
        cache = self.cache
        cache.set(Cache.SD_MODEL, CHECKPOINTS[1])
        cache.set(Cache.COMFYUI_MODEL_CONFIG, MODEL_CONFIGS[0])
        self._add_models()
        generator.refresh_model_lists()
        self.assertIn(NEW_CHECKPOINT, cache.get_options(Cache.SD_MODEL))
        self.assertEqual(cache.get(Cache.SD_MODEL), CHECKPOINTS[1])
        self.assertIn(NEW_MODEL_CONFIG, cache.get_options(Cache.COMFYUI_MODEL_CONFIG))
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG)[0], 'auto')
        self.assertEqual(cache.get(Cache.COMFYUI_MODEL_CONFIG), MODEL_CONFIGS[0])
        self.assertIn('new_lora', [lora['name'] for lora in cache.get(Cache.LORA_MODELS)])
        panel = generator.get_controlnet_panel()
        assert isinstance(panel, ControlNetPanel)
        controlnet_types = panel._control_types  # pylint: disable=protected-access
        self.assertIn(NEW_CONTROLNET, controlnet_types['All']['model_list'])
        self.assertIn(NEW_CONTROLNET, cache.get(Cache.SD_UPSCALING_CONTROLNET_TILE_MODELS))

    def test_reconnecting_keeps_model_config_and_scheduler(self) -> None:
        """The selected model config and scheduler survive disconnecting, connecting again and a failed query."""
        generator = self._connect()
        cache = self.cache
        cache.set(Cache.COMFYUI_MODEL_CONFIG, MODEL_CONFIGS[0])
        cache.set(Cache.SCHEDULER, SCHEDULERS[1])
        generator.disconnect_or_disable()
        self.assertEqual(cache.get(Cache.COMFYUI_MODEL_CONFIG), MODEL_CONFIGS[0])
        self.assertEqual(cache.get(Cache.SCHEDULER), SCHEDULERS[1])
        generator._webservice = self.webservice  # pylint: disable=protected-access
        self._connect()
        self.assertEqual(cache.get(Cache.COMFYUI_MODEL_CONFIG), MODEL_CONFIGS[0])
        self.assertEqual(cache.get(Cache.SCHEDULER), SCHEDULERS[1])
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG), ['auto', *sorted(MODEL_CONFIGS)])

        self.backend.route('GET', _models_endpoint(ComfyModelType.CONFIG), _server_error)
        generator.cache_generator_specific_data()
        self.assertEqual(cache.get(Cache.COMFYUI_MODEL_CONFIG), MODEL_CONFIGS[0])

    def test_connecting_drops_a_model_config_the_server_lacks(self) -> None:
        """A model config kept from another server resets to auto when the connected server doesn't list it."""
        cache = self.cache
        cache.set(Cache.COMFYUI_MODEL_CONFIG, NEW_MODEL_CONFIG, add_missing_options=True)
        self._comfyui_generator().cache_generator_specific_data()
        self.assertEqual(cache.get(Cache.COMFYUI_MODEL_CONFIG), 'auto')
        self.assertEqual(cache.get_options(Cache.COMFYUI_MODEL_CONFIG), ['auto', *sorted(MODEL_CONFIGS)])

    def test_refresh_model_lists_drops_removed_selection(self) -> None:
        """A refresh that no longer lists the selected checkpoint selects one it lists."""
        generator = self._connect()
        cache = self.cache
        cache.set(Cache.SD_MODEL, CHECKPOINTS[1])
        self.backend.route('GET', _models_endpoint(ComfyModelType.CHECKPOINT), [CHECKPOINTS[0]])
        generator.refresh_model_lists()
        self.assertEqual(cache.get_options(Cache.SD_MODEL), [CHECKPOINTS[0]])
        self.assertEqual(cache.get(Cache.SD_MODEL), CHECKPOINTS[0])

    def _queued_offer_count(self, generator: SDComfyUIGenerator) -> int:
        """Makes the generator's queued model preset offer, declining. Returns how many questions it asked."""
        self.app_state.set_app_state(APP_STATE_EDITING)
        with mock.patch.object(model_presets, 'request_confirmation', return_value=False) as confirm:
            generator.preset_offers.start()
            generator.preset_offers.offer_queued()
        return confirm.call_count

    def _list_checkpoints(self, checkpoints: list[str]) -> None:
        self.backend.route('GET', _models_endpoint(ComfyModelType.CHECKPOINT), checkpoints)

    def test_connecting_offers_the_selected_models_preset_once(self) -> None:
        """Connecting with a preset's checkpoint selected offers the preset, and connecting again doesn't."""
        self._list_checkpoints([PRESET_CHECKPOINT])
        generator = self._connect()
        self.assertEqual(self.cache.get(Cache.SD_MODEL), PRESET_CHECKPOINT)
        self.assertEqual(self._queued_offer_count(generator), 1)
        generator.disconnect_or_disable()
        generator.create_or_get_webservice(generator.server_url)
        self.assertEqual(self._queued_offer_count(self._connect()), 0)

    def test_disconnecting_drops_a_queued_preset_offer(self) -> None:
        """A generator that disconnects before its queued offer is made asks nothing."""
        self._list_checkpoints([PRESET_CHECKPOINT])
        generator = self._connect()
        generator.disconnect_or_disable()
        self.assertEqual(self._queued_offer_count(generator), 0)

    def test_refresh_offers_the_preset_of_a_newly_selected_model(self) -> None:
        """The first model downloaded into a backend with none becomes the selection when the lists refresh, which
        offers its preset."""
        self._list_checkpoints([])
        generator = self._connect()
        self.assertEqual(self._queued_offer_count(generator), 0)
        self._list_checkpoints([PRESET_CHECKPOINT])
        generator.refresh_model_lists()
        self.assertEqual(self.cache.get(Cache.SD_MODEL), PRESET_CHECKPOINT)
        self.assertEqual(self._queued_offer_count(generator), 1)

    def test_refresh_that_keeps_the_selection_offers_nothing(self) -> None:
        """A refresh offers no preset for a listed but unselected checkpoint, or for a selection it didn't change, such
        as one applied from an image's metadata."""
        generator = self._connect()
        self._list_checkpoints([*CHECKPOINTS, PRESET_CHECKPOINT])
        generator.refresh_model_lists()
        self.assertEqual(self._queued_offer_count(generator), 0)
        self.cache.set(Cache.SD_MODEL, PRESET_CHECKPOINT)
        generator.refresh_model_lists()
        self.assertEqual(self._queued_offer_count(generator), 0)

    def test_failed_refresh_keeps_lists(self) -> None:
        """A refresh whose request fails logs the error and leaves every list as it was."""
        generator = self._connect()
        cache = self.cache
        before = self.cache_values()
        options_before = cache.get_options(Cache.SD_MODEL)
        self._add_models()
        self.backend.route('GET', _models_endpoint(ComfyModelType.LORA), _server_error)
        with self.assertLogs('intrapaint.controller.image_generation.sd_generator', 'ERROR'):
            generator.refresh_model_lists()
        self.assertEqual(self.cache_values(), before)
        self.assertEqual(cache.get_options(Cache.SD_MODEL), options_before)

    def test_refresh_after_disconnect_is_dropped(self) -> None:
        """A refresh that finishes after the generator disconnected changes nothing."""
        generator = self._connect()
        pending = self._defer_refreshes(generator)
        self._add_models()
        generator.refresh_model_lists()
        self.assertEqual(len(pending), 1)
        work, on_done = pending[0]
        result = work()
        generator.disconnect_or_disable()
        before = self.cache_values()
        on_done(result)
        self.assertEqual(self.cache_values(), before)
        self.assertNotIn(NEW_CHECKPOINT, self.cache.get_options(Cache.SD_MODEL))

    def test_refresh_requested_during_refresh_runs_after_it(self) -> None:
        """Refreshing while a refresh runs starts one more refresh once it finishes, not one per request."""
        generator = self._connect()
        pending = self._defer_refreshes(generator)
        generator.refresh_model_lists()
        generator.refresh_model_lists()
        generator.refresh_model_lists()
        self.assertEqual(len(pending), 1)
        self._add_models()
        work, on_done = pending.pop()
        on_done(work())
        self.assertEqual(len(pending), 1)
        work, on_done = pending.pop()
        on_done(work())
        self.assertEqual(pending, [])
        self.assertIn(NEW_CHECKPOINT, self.cache.get_options(Cache.SD_MODEL))

    def test_refresh_while_disconnected_does_nothing(self) -> None:
        """Refreshing a generator that isn't connected sends no request."""
        generator = self._comfyui_generator()
        generator._task_runner = mock.MagicMock()  # pylint: disable=protected-access
        generator.refresh_model_lists()
        generator._task_runner.assert_not_called()  # type: ignore # pylint: disable=protected-access
