"""Pins the request payloads SDWebUIGenerator sends to the Stable Diffusion WebUI, using JSON snapshots.

See sd_generator_test_case.py for how the snapshots work.
"""
import json
import copy
from types import SimpleNamespace
from typing import Any
from unittest import mock
from unittest.mock import MagicMock

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from sd_backend_client import A1111Webservice, BackendConnectionError, ControlNetPreprocessor, ParameterDef
from sd_backend_client.api.a1111_webservice import ULTIMATE_UPSCALE_SCRIPT
from sd_backend_client.api.webui.controlnet_webui_utils import get_all_preprocessors

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import BackendTarget, KIND_WEBUI, SavedBackend, \
    load_backends
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import SavedControlNetUnit
from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import save_parameter_defs, save_value
from intrapaint.controller.image_generation.sd_webui_generator import SDWebUIGenerator, AUTH_ERROR_MESSAGE
from intrapaint.controller.image_generation.variation_sweep import SWEEP_BLOCKED_BACKEND, ControlNetTarget, \
    SweepValue, VariationSweep
from intrapaint.util.shared_constants import EDIT_MODE_TXT2IMG, EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT
from test.controller.image_generation.fake_sd_backend import FakeResponse, image_to_base64_png
from test.controller.image_generation.sd_generator_test_case import SdGeneratorTestCase, TEST_SEED, \
    UPSCALE_SIZE, solid_image, CONTEXT_PIN, GENERATION_SIZE, GENERATION_AREA, SELECTION_BOUNDS

Endpoints = A1111Webservice.Endpoints

CANNY_MODEL = 'control_v11p_sd15_canny [d14c016b]'
TILE_MODEL = 'control_v11f1e_sd15_tile [a371b31b]'
UPSCALER_NAMES = ['None', 'Lanczos', 'R-ESRGAN 4x+']


class SDWebUIGeneratorTest(SdGeneratorTestCase):
    """Snapshots WebUI txt2img, img2img, inpainting, ControlNet and upscaling requests."""

    snapshot_subdir = 'webui'

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.SAMPLING_METHOD, 'Euler a', add_missing_options=True)
        cache.set(Cache.MASKED_CONTENT, 'original')
        cache.set(Cache.GENERATOR_SCALING_MODES, UPSCALER_NAMES)  # Set from the server's upscaler list on connecting.

        # The library names each job with a random task id, which it sends as force_task_id:
        task_id_patch = mock.patch.object(A1111Webservice, '_new_task_id',
                                          staticmethod(lambda task_type: f'task({task_type}-TESTID1)'))
        task_id_patch.start()
        self.addCleanup(task_id_patch.stop)

        backend = self.backend
        backend.route('GET', Endpoints.PROGRESS, {
            'progress': 0.0, 'eta_relative': 0.0, 'current_image': None, 'textinfo': None,
            'state': {'skipped': False, 'interrupted': False, 'stopping_generation': False, 'job': '',
                      'job_count': 0, 'job_timestamp': '0', 'job_no': 0, 'sampling_step': 0, 'sampling_steps': 0}})
        backend.route('POST', Endpoints.TXT2IMG, self._image_response)
        backend.route('POST', Endpoints.IMG2IMG, self._image_response)
        backend.route('POST', Endpoints.UPSCALE,
                      lambda _args: {'image': image_to_base64_png(solid_image(UPSCALE_SIZE, Qt.GlobalColor.green))})
        backend.route('GET', Endpoints.CONTROLNET_MODELS, {'model_list': [CANNY_MODEL, TILE_MODEL]})
        backend.route('GET', Endpoints.CONTROLNET_MODULES, {'module_list': ['none', 'canny', 'tile_resample']})
        backend.route('GET', Endpoints.UPSCALERS, [{'name': name, 'model_name': None, 'model_path': None, 'model_url': None, 'scale': 4.0}
                                   for name in UPSCALER_NAMES])

        self.generator = SDWebUIGenerator(None, self.image_stack, self.app_state,  # type: ignore
                                          self.cache, self.app_config, self.key_config, self.a1111_config,
                                          self.server_args())
        self.capture_generated_images(self.generator)

    @staticmethod
    def _image_response(arguments: dict[str, Any]) -> dict[str, Any]:
        body = arguments['body']
        image_count = body['batch_size'] * body['n_iter']
        size = QSize(body['width'], body['height'])
        seeds = [body['seed'] + i for i in range(image_count)]
        info = {
            'prompt': body['prompt'], 'all_prompts': [body['prompt']] * image_count,
            'negative_prompt': body['negative_prompt'], 'all_negative_prompts': [body['negative_prompt']] * image_count,
            'seed': body['seed'], 'all_seeds': seeds, 'subseed': 5678, 'all_subseeds': [5678] * image_count,
            'subseed_strength': 0.0, 'width': body['width'], 'height': body['height'],
            'sampler_name': body['sampler_name'], 'cfg_scale': body['cfg_scale'], 'batch_size': body['batch_size'],
            'restore_faces': False, 'sd_model_name': 'dreamshaper_8', 'sd_model_hash': 'abcdef0123',
            'sd_vae_name': None, 'sd_vae_hash': None, 'seed_resize_from_w': -1, 'seed_resize_from_h': -1,
            'denoising_strength': None, 'extra_generation_params': {}, 'index_of_first_image': 0, 'infotexts': [],
            'styles': [], 'job_timestamp': '20240101000000', 'clip_skip': 1,
            'is_using_inpainting_conditioning': False, 'version': 'test'
        }
        return {
            'images': [image_to_base64_png(solid_image(size, Qt.GlobalColor.blue)) for _ in range(image_count)],
            'info': json.dumps(info)
        }

    def _set_canny_controlnet_unit(self) -> None:
        canny = get_all_preprocessors(['canny'])[0]
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, SdGeneratorTestCase.controlnet_unit(CANNY_MODEL, canny))

    def _generate_and_check(self, snapshot_name: str) -> None:
        self.run_generate()
        self.assert_requests_match_snapshot(snapshot_name)
        self.assertEqual(len(self.generated_images), 4)
        self.assertIn({'seed': str(TEST_SEED), 'subseed': '5678'}, self.status.emitted)

    def test_txt2img(self) -> None:
        """Text to image sends one txt2img request with the cached settings and no image data."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._generate_and_check('txt2img')

    def test_txt2img_controlnet_reusing_generation_area(self) -> None:
        """A ControlNet unit reusing the generation area gets its own copy of the image in text to image mode."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._set_canny_controlnet_unit()
        self._generate_and_check('txt2img_controlnet')

    def test_img2img(self) -> None:
        """Image to image sends the generation area content as the init image."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self._generate_and_check('img2img')


    def test_img2img_flattens_transparent_source(self) -> None:
        """Transparent source pixels are sent composited over the generation backdrop color."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self.clear_source_corner()
        self._generate_and_check('img2img_transparent_source')

    def test_inpaint(self) -> None:
        """Inpainting sends the init image and a grayscale mask, with the inpainting options."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self._generate_and_check('inpaint')
        # The WebUI blends on the server, so its results keep the estimating path:
        self.assertEqual(list(self.generated_layers.values()), [None] * len(self.generated_images))
        # Without limited context the results already cover the whole area:
        self.assertEqual(list(self.generated_full_crops.values()), [None] * len(self.generated_images))

    def test_inpaint_soft_inpainting(self) -> None:
        """Soft inpainting adds the WebUI script's arguments, with saved values replacing the script defaults."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, True)
        cache.set(Cache.SOFT_INPAINTING, True)
        parameters = [ParameterDef(key='schedule_bias', display_name='Schedule bias', default_value=1.0, min_val=0.0,
                                   max_val=8.0, step_val=0.1)]
        save_parameter_defs(self.cache, parameters)
        save_value(self.cache, 'schedule_bias', 2.5)
        self.backend.route('GET', '/sdapi/v1/scripts', {'txt2img': [], 'img2img': ['soft inpainting']})
        self.backend.route('GET', '/sdapi/v1/script-info', [])
        self._generate_and_check('inpaint_soft_inpainting')
        scripts = self.backend.posts()[0].arguments['body']['alwayson_scripts']
        self.assertEqual(scripts['soft inpainting']['args'][:2], [True, 2.5])

    def test_inpaint_full_res(self) -> None:
        """Limited context crops the image and mask locally, sends them with inpaint_full_res off, and reports each
        result's crop at the generation resolution."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.cache.set(Cache.INPAINT_FULL_RES, True)
        self._generate_and_check('inpaint_full_res')
        body = self.backend.posts()[0].arguments['body']
        self.assertFalse(body['inpaint_full_res'])
        self.assertNotIn('inpaint_full_res_padding', body)
        self.assert_full_crops_reported()

    def test_inpaint_full_res_crop_at_area_size_is_restored(self) -> None:
        """A crop whose generation-resolution size happens to equal the generation area's size is still scaled back
        and drawn into the source."""
        self.select_crop_at_area_size()
        self.cache.set(Cache.BATCH_COUNT, 1)
        self.run_generate()
        self.assert_results_keep_source_outside_crop(QColor(Qt.GlobalColor.blue))

    def test_inpaint_full_res_context_pin(self) -> None:
        """With a pin stretching the crop, the image and mask are cropped locally and sent with inpaint_full_res off."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.cache.set(Cache.INPAINT_FULL_RES, True)
        self.image_stack.context_pins.add(CONTEXT_PIN)
        self._generate_and_check('inpaint_full_res_context_pin')
        body = self.backend.posts()[0].arguments['body']
        self.assertFalse(body['inpaint_full_res'])
        self.assertNotIn('inpaint_full_res_padding', body)
        for image in self.generated_images.values():
            self.assertEqual(image.size(), GENERATION_SIZE)
        self.assert_full_crops_reported()

    def test_inpaint_full_res_tiling(self) -> None:
        """Tiling sends inpainting requests with inpaint_full_res off, and leaves the context limit on."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        cache.set(Cache.WEBUI_TILING, True)
        self._generate_and_check('inpaint_full_res_tiling')
        body = self.backend.posts()[0].arguments['body']
        self.assertTrue(body['tiling'])
        self.assertFalse(body['inpaint_full_res'])
        self.assertTrue(cache.get(Cache.INPAINT_FULL_RES))

    def test_inpaint_controlnet_reusing_generation_area(self) -> None:
        """A ControlNet unit reusing the generation area sends no image of its own when inpainting."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self._set_canny_controlnet_unit()
        self._generate_and_check('inpaint_controlnet')

    def test_paste_mask_is_the_selection_by_default(self) -> None:
        """Without the blend-past-selection option the paste mask is the selection, so nothing outside it changes."""
        mask = self.generator.get_paste_mask()
        selection = SELECTION_BOUNDS.translated(-GENERATION_AREA.topLeft())
        middle_y = selection.center().y()
        self.assertEqual(mask.pixelColor(selection.left(), middle_y).alpha(), 255)
        self.assertEqual(mask.pixelColor(selection.left() - 1, middle_y).alpha(), 0)

    def test_paste_mask_covers_blur_reach(self) -> None:
        """With the blend-past-selection option the paste mask is the selection grown by the blur band's reach at the
        generation area's scale, hard-edged."""
        self.app_config.set(AppConfig.INPAINT_BLEND_PAST_SELECTION, True)
        # Blur 4 reaches 10 generation px, ceil(10 * 300 / 512) = 6 image px:
        mask = self.generator.get_paste_mask()
        selection = SELECTION_BOUNDS.translated(-GENERATION_AREA.topLeft())
        middle_y = selection.center().y()
        self.assertEqual(mask.pixelColor(selection.left() - 6, middle_y).alpha(), 255)
        self.assertEqual(mask.pixelColor(selection.left() - 7, middle_y).alpha(), 0)
        self.assertEqual(mask.pixelColor(selection.center()).alpha(), 255)
        self.assertEqual({mask.pixelColor(x, middle_y).alpha() for x in range(mask.width())}, {0, 255})

    def test_connect_enables_inpaint_options(self) -> None:
        """Connecting enables the inpaint context controls, and disconnecting disables them again."""
        generator = self.generator
        assert isinstance(generator, SDWebUIGenerator)
        # Stub the backend queries, which have their own request snapshots, to test the shared connection logic:
        stubbed_results: dict[str, Any] = {'is_available': True, 'get_diffusion_sampler_names': [],
                                           'get_upscale_method_names': [], 'get_diffusion_model_names': [],
                                           'get_lora_model_info': [], 'cache_generator_specific_data': None,
                                           'get_controlnet_models': [], 'get_controlnet_preprocessors': [],
                                           'get_controlnet_types': {}, 'get_controlnet_unit_cache_keys': [],
                                           'ultimate_upscale_script_available': False,
                                           '_load_soft_inpainting': None}
        for name, result in stubbed_results.items():
            setattr(generator, name, lambda *_args, value=result: value)
        generator._window = MagicMock()  # pylint: disable=protected-access
        self.cache.set(Cache.INPAINT_OPTIONS_AVAILABLE, False)

        self.assertTrue(generator.configure_or_connect())
        self.assertTrue(self.cache.get(Cache.INPAINT_OPTIONS_AVAILABLE))
        generator.disconnect_or_disable()
        self.assertFalse(self.cache.get(Cache.INPAINT_OPTIONS_AVAILABLE))

    def test_unreachable_server_fails_with_reason(self) -> None:
        """Connecting to a server that doesn't answer opens no dialog, gives the reason, and saves nothing."""
        generator = self.generator
        assert isinstance(generator, SDWebUIGenerator)
        cache = self.cache
        cache.set(Cache.BACKENDS, [])
        generator.set_backend_target(BackendTarget(KIND_WEBUI, 'http://down:7861',
                                                   SavedBackend.create(KIND_WEBUI, 'http://down:7861')))

        def _refuse(_arguments) -> None:
            raise BackendConnectionError('connection refused')
        self.backend.route('GET', '/login_check', _refuse)
        self.assertFalse(generator.configure_or_connect())
        self.assertIn('http://down:7861', generator.connection_error)
        self.assertIn('connection refused', generator.connection_error)
        self.assertEqual(load_backends(cache), [])

    def _check_login_protected(self, body: Any) -> tuple[bool, list[str]]:
        """Runs `is_available` against a server that answers `/login_check` with a 401 carrying `body`, and returns
        the result with the statuses it emitted."""
        generator = self.generator
        assert isinstance(generator, SDWebUIGenerator)
        generator.set_backend_target(BackendTarget(KIND_WEBUI, 'http://locked:7861',
                                                   SavedBackend.create(KIND_WEBUI, 'http://locked:7861')))
        self.backend.route('GET', '/login_check', FakeResponse(body, status_code=401))
        statuses: list[str] = []
        generator.status_signal.connect(statuses.append)
        try:
            return generator.is_available(), statuses
        finally:
            generator.status_signal.disconnect(statuses.append)

    def test_availability_check_never_asks_for_login(self) -> None:
        """Checking a login-protected WebUI sends `/login_check` with `fail_on_auth_error`, so no login prompt
        opens, and counts the server as available."""
        available, _ = self._check_login_protected({'detail': AUTH_ERROR_MESSAGE})
        self.assertTrue(available)
        checks = [request for request in self.backend.requests if request.endpoint == '/login_check']
        self.assertEqual(len(checks), 1)
        self.assertIs(checks[0].arguments.get('fail_on_auth_error'), True)

    def test_availability_check_reports_login_required(self) -> None:
        """A login-protected WebUI reports that connecting will ask for a login."""
        _, statuses = self._check_login_protected({'detail': AUTH_ERROR_MESSAGE})
        self.assertEqual(len(statuses), 1)
        self.assertIn('http://locked:7861', statuses[0])
        self.assertIn('login', statuses[0])

    def test_next_login_applies_once(self) -> None:
        """A login set for the next connection is used in place of the environment's, for that connection only."""
        generator = self.generator
        assert isinstance(generator, SDWebUIGenerator)
        self.backend.route('GET', '/login_check', {})
        self.backend.route('POST', '/login', {})
        with mock.patch.dict('os.environ', {'SD_UNAME': 'env_user', 'SD_PASS': 'env_secret'}):
            generator.set_next_login('user', 'secret')
            for expected in (('user', 'secret'), ('env_user', 'env_secret')):
                self.assertTrue(generator.is_available())
                webservice = generator.get_webservice()
                assert webservice is not None
                self.assertEqual(webservice._session.auth, expected)  # pylint: disable=protected-access

    def test_unrecognized_401_is_unavailable(self) -> None:
        """A 401 without the WebUI's login-required detail means the server isn't a usable WebUI."""
        available, _ = self._check_login_protected({'detail': 'Something else'})
        self.assertFalse(available)

    def test_disconnect_ends_tiling(self) -> None:
        """Disconnecting the WebUI stops its tiling option from turning off the context limit."""
        cache = self.cache
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.WEBUI_TILING, True)
        cache.set(Cache.WEBUI_TILING_AVAILABLE, True)
        self.assertFalse(cache.limited_context_in_effect())
        self.generator.clear_cached_generator_data()
        self.assertTrue(cache.limited_context_in_effect())

    def test_upscale_basic(self) -> None:
        """Upscaling without Stable Diffusion sends the whole image to the extras endpoint."""
        self.cache.set(Cache.SCALING_MODE, 'R-ESRGAN 4x+')
        self.generator.upscale_image(self.image_stack.qimage(), UPSCALE_SIZE, self.status, self.status)
        self.assert_requests_match_snapshot('upscale_basic')
        self.assertEqual(self.status.emitted[-1].size(), UPSCALE_SIZE)

    def test_upscale_applies_result(self) -> None:
        """Upscaling loads the upscaled image into the image stack as one undo step."""
        self.cache.set(Cache.SCALING_MODE, 'R-ESRGAN 4x+')
        self.assert_upscale_applied_as_one_undo_step()

    def test_upscale_with_locked_layer_only_resizes_canvas(self) -> None:
        """With a locked layer, upscaling resizes the canvas and adds the result without scaling existing layers."""
        self.cache.set(Cache.SCALING_MODE, 'R-ESRGAN 4x+')
        source_layer = self.image_stack.active_layer
        source_layer.locked = True
        self.undo_stack.clear()
        initial_transform = source_layer.transform
        self.run_upscale(UPSCALE_SIZE)
        self.assertEqual(self.image_stack.size, UPSCALE_SIZE)
        self.assertEqual(source_layer.transform, initial_transform)
        self.assertEqual(self.image_stack.active_layer.size, UPSCALE_SIZE)
        self.assertEqual(self.undo_stack.undo_count(), 1)

    def test_upscale_stable_diffusion(self) -> None:
        """Stable Diffusion upscaling sends img2img with a tile ControlNet unit and the Ultimate SD Upscale script."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        cache.set(Cache.SCALING_MODE, 'R-ESRGAN 4x+')
        cache.set(Cache.SD_UPSCALING_AVAILABLE, True)
        cache.set(Cache.USE_STABLE_DIFFUSION_UPSCALING, True)
        cache.set(Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE, True)
        cache.set(Cache.USE_ULTIMATE_UPSCALE_SCRIPT, True)
        cache.set(Cache.SCRIPTS_IMG2IMG, [ULTIMATE_UPSCALE_SCRIPT])
        cache.set(Cache.SD_UPSCALING_DENOISING_STRENGTH, 0.25)
        cache.set(Cache.SD_UPSCALING_STEP_COUNT, 15)
        tile = get_all_preprocessors(['tile_resample'])[0]
        cache.set(Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS,
                  self.controlnet_unit(TILE_MODEL, tile))
        self.generator.upscale_image(self.image_stack.qimage(), UPSCALE_SIZE, self.status, self.status)
        self.assert_requests_match_snapshot('upscale_stable_diffusion')
        self.assertEqual(self.status.emitted[-1].size(), UPSCALE_SIZE)

    def _generation_bodies(self) -> list[dict[str, Any]]:
        return [request.arguments['body'] for request in self.backend.posts()
                if request.endpoint in (Endpoints.TXT2IMG, Endpoints.IMG2IMG)]

    def test_variations_change_only_the_swept_field(self) -> None:
        """Each value's request matches a normal one-image request except for the swept field, and `Cache` is
        unchanged."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        self.run_generate()
        normal_body = self._generation_bodies()[0]
        self.generated_images.clear()
        cache_before = self.cache_values()

        self.run_generate(VariationSweep(Cache.DENOISING_STRENGTH, 'Denoising strength', (0.25, 0.5), 1, TEST_SEED,
                                         2))
        sweep_bodies = self._generation_bodies()[1:]
        self.assertEqual(sweep_bodies, [{**normal_body, 'denoising_strength': value} for value in (0.25, 0.5)])
        self.assertEqual(sorted(self.generated_images), [0, 1])
        self.assertEqual(self.cache_values(), cache_before)

    def test_variations_sweep_dropdown_options(self) -> None:
        """A sampler or masked content sweep changes only its request field, and masked content is sent as the fill
        option's index."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        cache.update_options(Cache.SAMPLING_METHOD, ['Euler a', 'DPM++ 2M', 'DDIM'])
        self.run_generate()
        normal_body = self._generation_bodies()[0]
        cache_before = self.cache_values()

        self.run_generate(VariationSweep(Cache.SAMPLING_METHOD, 'Sampling method', ('DPM++ 2M', 'DDIM'), 1,
                                         TEST_SEED))
        self.assertEqual(self._generation_bodies()[1:],
                         [{**normal_body, 'sampler_name': sampler} for sampler in ('DPM++ 2M', 'DDIM')])
        self.run_generate(VariationSweep(Cache.MASKED_CONTENT, 'Masked content', ('fill', 'latent nothing'), 1,
                                         TEST_SEED))
        self.assertEqual(self._generation_bodies()[3:],
                         [{**normal_body, 'inpainting_fill': fill} for fill in (0, 3)])
        self.assertEqual(self.cache_values(), cache_before)

    def test_masked_content_sweeps_only_when_inpainting(self) -> None:
        """Masked content is offered for inpainting only, and the sampler in every mode."""
        assert isinstance(self.generator, SDWebUIGenerator)
        for edit_mode in (EDIT_MODE_TXT2IMG, EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT):
            self.cache.set(Cache.EDIT_MODE, edit_mode)
            self.assertIn(Cache.SAMPLING_METHOD, self.generator.sweep_keys())
            self.assertEqual(Cache.MASKED_CONTENT in self.generator.sweep_keys(), edit_mode == EDIT_MODE_INPAINT)

    def test_model_sweep_is_blocked(self) -> None:
        """The WebUI switches its model on the server, so the model is never swept, and the reason names ComfyUI."""
        assert isinstance(self.generator, SDWebUIGenerator)
        self.cache.update_options(Cache.SD_MODEL, ['first', 'second'])
        with mock.patch.object(SDWebUIGenerator, '_session', new=SimpleNamespace(generating=False)):
            self.assertFalse(self.generator.can_sweep(Cache.SD_MODEL))
        self.assertEqual(self.generator.sweep_blocked_reason(Cache.SD_MODEL), SWEEP_BLOCKED_BACKEND)

    def test_variations_give_every_value_the_same_seeds(self) -> None:
        """Several images per value make one batch per value, each starting from the sweep's seed."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.run_generate(VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (3.0, 9.0), 3, 4321, 1))
        bodies = self._generation_bodies()
        self.assertEqual([(body['seed'], body['batch_size'], body['n_iter'], body['cfg_scale']) for body in bodies],
                         [(4321, 3, 1, 3.0), (4321, 3, 1, 9.0)])
        self.assertEqual(sorted(self.generated_images), list(range(6)))
        self.assertIn({'seed': '4321', 'subseed': '5678'}, self.status.emitted)

    def test_variations_leave_out_controlnet_previews(self) -> None:
        """Images a request returns past the value's own, such as ControlNet previews, are not results."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self.cache.set(Cache.BATCH_SIZE, 4)
        assert isinstance(self.generator, SDWebUIGenerator)
        self.assertNotIn(Cache.CLIP_SKIP, self.generator.sweep_keys())
        self.backend.route('POST', Endpoints.TXT2IMG, _response_with_extra_image)
        self.run_generate(VariationSweep(Cache.SAMPLING_STEPS, 'Steps', (10, 20), 1, TEST_SEED))
        self.assertEqual(sorted(self.generated_images), [0, 1])


    def _set_controlnet_sweep_units(self) -> str:
        """Saves an off unit, a unit skipped outside Inpaint mode and then an enabled canny unit, and returns the canny
        unit's key."""
        canny = get_all_preprocessors(['canny'])[0]
        off_unit = SavedControlNetUnit.from_json(SdGeneratorTestCase.controlnet_unit(CANNY_MODEL, canny))
        off_unit.enabled = False
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, off_unit.to_json())
        self.cache.set(Cache.CONTROLNET_ARGS_1_WEBUI,
                       SdGeneratorTestCase.controlnet_unit(CANNY_MODEL, ControlNetPreprocessor(name='inpaint_only')))
        self.cache.set(Cache.CONTROLNET_ARGS_2_WEBUI, SdGeneratorTestCase.controlnet_unit(CANNY_MODEL, canny))
        return Cache.CONTROLNET_ARGS_2_WEBUI

    def test_controlnet_variations_change_only_the_unit_value(self) -> None:
        """Each value's request differs from a normal one-image request only in the swept ControlNet value, on the unit
        swept even when earlier units are skipped, and `Cache` is unchanged."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 1)
        unit_key = self._set_controlnet_sweep_units()
        self.run_generate()
        normal_body = self._generation_bodies()[0]
        self.assertEqual(len(normal_body['alwayson_scripts']['controlNet']['args']), 1)
        cache_before = self.cache_values()

        sweeps: list[tuple[str, bool, str, tuple[SweepValue, ...]]] = [
            ('control_strength', False, 'weight', (0.5, 1.5)),
            ('control_start', False, 'guidance_start', (0.0, 0.5)),
            ('control_end', False, 'guidance_end', (0.5, 1.0)),
            ('threshold_a', True, 'threshold_a', (50, 150)),
            ('control_mode', True, 'control_mode', ('My prompt is more important', 'Balanced'))]
        for field, parameter, arg_key, values in sweeps:
            with self.subTest(field=field):
                target = ControlNetTarget(unit_key, field, parameter)
                sent_before = len(self._generation_bodies())
                self.run_generate(VariationSweep(unit_key, field, values, 1, TEST_SEED, 2, target))
                sweep_bodies = self._generation_bodies()[sent_before:]
                expected_bodies = []
                for value in values:
                    expected = copy.deepcopy(normal_body)
                    expected['alwayson_scripts']['controlNet']['args'][0][arg_key] = value
                    expected_bodies.append(expected)
                self.assertEqual(sweep_bodies, expected_bodies)
        self.assertEqual(self.cache_values(), cache_before)

    def test_controlnet_variations_give_every_value_the_same_seeds(self) -> None:
        """A ControlNet sweep with several images per value makes one batch per value from the sweep's seed."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        unit_key = self._set_controlnet_sweep_units()
        target = ControlNetTarget(unit_key, 'control_end')
        self.run_generate(VariationSweep(unit_key, 'ControlNet 3 end', (0.5, 1.0), 3, 4321, 2, target))
        self.assertEqual([(body['seed'], body['batch_size'], body['n_iter'],
                           body['alwayson_scripts']['controlNet']['args'][0]['guidance_end'])
                          for body in self._generation_bodies()],
                         [(4321, 3, 1, 0.5), (4321, 3, 1, 1.0)])
        self.assertEqual(sorted(self.generated_images), list(range(6)))


def _response_with_extra_image(arguments: dict[str, Any]) -> dict[str, Any]:
    """Returns a txt2img response with one image more than the request asked for, like a ControlNet preview."""
    response = SDWebUIGeneratorTest._image_response(arguments)  # pylint: disable=protected-access
    response['images'].append(response['images'][0])
    return response
