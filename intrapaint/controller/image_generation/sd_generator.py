"""Shared base for the Stable Diffusion generators, with optional ControlNet and upscaling support."""
import logging
import weakref
from functools import partial
from abc import ABC, abstractmethod
from argparse import Namespace
from typing import Optional, cast, Any, Protocol, Dict

from PIL import Image
from PySide6.QtCore import Signal, QSize, SignalInstance, QRect, QPoint
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtWidgets import QDialog, QApplication, QWidget
from sd_backend_client import AuthError, BackendCapabilities, CONTROLNET_MODEL_NONE, ControlNetModel, \
    ControlNetPreprocessor, \
    ControlNetUnit, ControlTypeDef, GenerationError, GenerationHandle, GenerationProgress, GenerationResult, \
    GenerationStatus, ParameterDef, PreprocessorParams, SDBackendError

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator, GENERATION_BACKDROP_COLOR
from intrapaint.config.saved_backends import BackendTarget, load_backends
from intrapaint.controller.image_generation.model_lists import ModelLists, set_backend_options
from intrapaint.controller.image_generation.model_presets import ModelPresetOffers, selected_checkpoint
from intrapaint.controller.image_generation.mask_blur import blur_extent_in_image, blurred_mask_estimate, grow_mask
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import CONTROLNET_REUSE_IMAGE_CODE, \
    SavedControlNetUnit, skip_reason
from intrapaint.controller.image_generation.sd_adapters.image_adapter import pil_to_qimage, qimage_to_pil
from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import save_parameter_defs
from intrapaint.controller.image_generation.sd_adapters.progress_adapter import progress_status_update
from intrapaint.controller.image_generation.variation_sweep import ControlNetTarget, SweepTarget, SweepValue, \
    VariationSweep, model_sweep_blocked_reason
from intrapaint.image.layers.canvas_ops import scale_all_layers
from intrapaint.image.layers.image_stack_queries import selection_gen_area
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.modal.variation_sweep_modal import parameter_popup, variation_popup
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.panel.controlnet_panel import ControlNetPanel, unit_sweep_parameter
from intrapaint.ui.panel.generators.stable_diffusion_panel import AdvancedControls, StableDiffusionPanel
from intrapaint.ui.window.extra_network_window import ExtraNetworkWindow
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.ui.window.raise_window import raise_window
from intrapaint.undo_actions import UndoAction
from intrapaint.util.application_state import AppStateTracker, APP_STATE_LOADING, APP_STATE_EDITING
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.command import CommandEffect, menu_action
from intrapaint.controller.menus.generation_menu import MENU_GENERATION
from intrapaint.util.parameter import TYPE_LIST, TYPE_STR, TYPE_FLOAT, TYPE_DICT
from intrapaint.util.result_task import ResultTaskHolder, TaskRunner
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from intrapaint.util.shared_text import (AUTH_ERROR, PIL_SCALING_MODES, UPSCALED_LAYER_NAME, UPSCALE_ERROR_TITLE,
                                         UPSCALE_OPTION_NONE)
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import flatten_onto_color
from intrapaint.util.visual.pil_image_utils import pil_image_scaling
from intrapaint.util.rich_text import rich_text_format

logger = logging.getLogger(__name__)

# The QCoreApplication.translate context for strings in this file
TR_ID = 'controller.image_generation.sd_generator'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ERROR_TITLE_PREPROCESSOR_PREVIEW_FAILED = _tr('ControlNet preview failed')
ERROR_MESSAGE_PREPROCESSOR_PREVIEW_FAILED = _tr('Loading ControlNet preprocessor preview failed: {err}')

STABLE_DIFFUSION_CONFIG_CATEGORY = QApplication.translate('config.application_config', 'Stable Diffusion')


LCM_SAMPLER = 'LCM'
LCM_LORA_1_5 = 'lcm-lora-sdv1-5'
LCM_LORA_XL = 'lcm-lora-sdxl'


class SDClient(Protocol):
    """The client methods `SDGenerator` calls, both generators' `sd_backend_client` clients."""

    @property
    def server_url(self) -> str:
        """Returns the server URL."""

    def disconnect(self) -> None:
        """Closes the client's connection. The client is unusable afterwards."""

    def submit_preprocessor_preview(self, image: Image.Image, preprocessor: PreprocessorParams,
                                    mask: Optional[Image.Image] = None) -> GenerationHandle:
        """Queues a ControlNet preprocessor preview job."""

    def get_capabilities(self) -> BackendCapabilities:
        """Reports which optional features the server has."""

    def get_soft_inpainting_parameters(self) -> list[ParameterDef]:
        """Lists the server's soft inpainting settings, empty when it has none."""


class SDGenerator(ImageGenerator, ABC):
    """Shared base for generators that provide Stable Diffusion image generation with possible ControlNet and upscaling
       support."""

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig, key_config: KeyConfig, args: Namespace, backend_kind: str,
                 scaling_mode_cache_key: str,
                 show_extended_controlnet_options=False) -> None:
        """Starts with the `--server_url` URL for this session if `args` has one, or else the kind's local default
        server. `set_backend_target` changes it."""
        super().__init__(window, image_stack, app_state, cache, app_config, key_config)
        self._image_stack = image_stack
        self._backend_kind = backend_kind
        server_url = getattr(args, 'server_url', '')
        self._target = BackendTarget.for_url(backend_kind, server_url, load_backends(cache)) \
            if server_url else BackendTarget.local_default(backend_kind)
        self._server_url = self._target.url
        self._lora_images: Optional[dict[str, Optional[QImage]]] = None
        self._lora_window: Optional[ExtraNetworkWindow] = None
        self._connected = False
        self._control_panel: Optional[StableDiffusionPanel] = None
        self._controlnet_panel: Optional[ControlNetPanel] = None
        self._scaling_mode_cache_key = scaling_mode_cache_key
        self._show_extended_controlnet_options = show_extended_controlnet_options
        self._active_handle: Optional[GenerationHandle] = None
        self._controlnet_preprocessors: list[ControlNetPreprocessor] = []
        self._ultimate_upscale_available = False
        self._task_holder = ResultTaskHolder()
        # Runs `refresh_model_lists`'s requests. Tests replace it with one that runs them in place:
        self._task_runner: TaskRunner = self._task_holder.run
        self._refreshing_models = False
        self._refresh_requested = False
        self._preset_offers = ModelPresetOffers(window, app_state, cache, app_config)

    @property
    def server_url(self) -> str:
        """Return the Stable Diffusion server URL."""
        return self._server_url

    @property
    def backend_kind(self) -> str:
        """The kind of server this generator connects to, `saved_backends.KIND_COMFYUI` or `KIND_WEBUI`."""
        return self._backend_kind

    @property
    def backend_target(self) -> BackendTarget:
        """The server this generator connects to."""
        return self._target

    def set_backend_target(self, target: BackendTarget) -> None:
        """Sets the server the next availability check or connection uses.

        A change of URL closes the current client, so call this only while the generator is unloaded, or just before
        `GeneratorManager` reloads it.
        """
        assert target.kind == self._backend_kind
        self._target = target
        if target.url != self._server_url:
            self._server_url = target.url
            self._connected = False
            webservice = self.get_webservice()
            if webservice is not None:
                webservice.disconnect()
                self.remove_webservice()

    @property
    def preset_offers(self) -> ModelPresetOffers:
        """Offers the presets of the checkpoints this generator's backend has selected."""
        return self._preset_offers

    def get_controlnet_panel(self) -> Optional[QWidget]:
        """Returns the ControlNet panel, if the connected backend supports ControlNet."""
        return self._controlnet_panel

    def _create_control_panel(self, panel: StableDiffusionPanel, advanced_controls: AdvancedControls
                              ) -> StableDiffusionPanel:
        """Connects a new control panel to the commands shared by the Stable Diffusion backends, and fills its Advanced
        section."""
        panel.hide()
        panel.generate_signal.connect(self.start_and_manage_image_generation)
        panel.lora_requested.connect(self.show_lora_window)
        panel.lcm_mode_requested.connect(self.set_lcm_mode)
        panel.model_chosen.connect(self._preset_offers.offer)
        panel.lcm_available_check = held_weakly(self._lcm_mode_available)
        panel.variation_hook.available_check = held_weakly(self.can_sweep)
        panel.variation_hook.blocked_reason = held_weakly(self.sweep_blocked_reason)
        panel.variation_hook.requested.connect(self.show_variation_popup)
        panel.set_advanced_content(advanced_controls)
        return panel

    @abstractmethod
    def sweep_keys(self) -> set[str]:
        """Returns the `Cache` keys a test variations run can sweep on this backend in the current edit mode."""

    def can_sweep(self, target: SweepTarget) -> bool:
        """Returns whether a test variations run can start for a config key or ControlNet value now."""
        if self._session.generating or self.sweep_blocked_reason(target) is not None:
            return False
        if isinstance(target, str):
            return target in self.sweep_keys()
        return self._controlnet_sweep_parameter(target) is not None

    def sweep_blocked_reason(self, target: SweepTarget) -> Optional[str]:
        """Returns why the model can't be swept, for its disabled menu entry, or None for a model that can be and for
        every other target."""
        if target != Cache.SD_MODEL:
            return None
        return model_sweep_blocked_reason(Cache.SD_MODEL in self.sweep_keys(),
                                          len(self._cache().get_options(Cache.SD_MODEL)))

    def _controlnet_sweep_parameter(self, target: ControlNetTarget) -> Optional[tuple[ParameterDef, SweepValue]]:
        """Returns the definition and current value of a ControlNet value a test variations run can sweep now, or None.

        The value's unit must be one of this backend's, and requests in the current edit mode must not skip it
        (`skip_reason`). A unit whose image file is missing passes: its runs log the error.
        """
        if target.cache_key not in self.get_controlnet_unit_cache_keys():
            return None
        cache = self._cache()
        try:
            saved = SavedControlNetUnit.from_json(cache.get(target.cache_key))
        except ValueError:
            return None
        if skip_reason(saved, cache.get(Cache.EDIT_MODE) == EDIT_MODE_INPAINT) is not None:
            return None
        return unit_sweep_parameter(saved.unit, target)

    def show_variation_popup(self, target: SweepTarget, label: str) -> None:
        """Opens the test variations popup for a config key or ControlNet value, and runs the sweep if the user
        confirms it."""
        if not self.can_sweep(target):
            return
        cache = self._cache()
        if isinstance(target, str):
            popup = variation_popup(cache, target, label, cache.get(Cache.SEED), self._window)
        else:
            sweep_parameter = self._controlnet_sweep_parameter(target)
            assert sweep_parameter is not None
            parameter, value = sweep_parameter
            popup = parameter_popup(target, parameter, value, label, cache.get(Cache.SEED), self._window)
        accepted = popup.exec() == QDialog.DialogCode.Accepted
        sweep = popup.sweep() if accepted else None
        popup.deleteLater()
        if sweep is not None:
            self.start_variation_sweep(sweep)

    def start_variation_sweep(self, sweep: VariationSweep) -> None:
        """Generates a test variations run on the current generation inputs, labeling each result with its value."""
        self._start_generation(partial(self.generate, variation=sweep), sweep)

    @abstractmethod
    def get_webservice(self) -> Optional[SDClient]:
        """Return the webservice object this module uses to connect to Stable Diffusion, if initialized."""

    @abstractmethod
    def remove_webservice(self) -> None:
        """Destroy and remove any active webservice object."""

    @abstractmethod
    def create_or_get_webservice(self, url: str) -> SDClient:
        """Return the webservice object this module uses to connect to Stable Diffusion.  If the webservice already
           exists but the url doesn't match, a new webservice should replace the existing one, using the new url."""

    @abstractmethod
    def describe(self) -> None:
        """Update the prompt to match image content using an AI image description model."""

    @abstractmethod
    def get_controlnet_preprocessors(self) -> list[ControlNetPreprocessor]:
        """Return the list of available Controlnet preprocessors."""

    @abstractmethod
    def get_controlnet_models(self) -> list[str]:
        """Return the list of available ControlNet models."""

    @abstractmethod
    def get_controlnet_types(self) -> dict[str, ControlTypeDef]:
        """Return available ControlNet categories."""

    @abstractmethod
    def get_controlnet_unit_cache_keys(self) -> list[str]:
        """Return keys used to cache serialized ControlNet units as strings."""

    @abstractmethod
    def get_diffusion_model_names(self) -> list[str]:
        """Return the list of available image generation models."""

    @abstractmethod
    def get_lora_model_info(self) -> list[dict[str, Any]]:
        """Return available LoRA model extensions."""

    @abstractmethod
    def get_diffusion_sampler_names(self) -> list[str]:
        """Return the list of available samplers."""

    @abstractmethod
    def get_upscale_method_names(self) -> list[str]:
        """Return the list of available upscale methods."""

    @abstractmethod
    def ultimate_upscale_script_available(self) -> bool:
        """Return whether the Stable Diffusion API will support the 'Ultimate SD Upscale' script."""

    @abstractmethod
    def cache_generator_specific_data(self) -> None:
        """When activating the generator, after the webservice is connected, this method should be implemented to
           load and cache any generator-specific API data."""

    @abstractmethod
    def clear_cached_generator_data(self) -> None:
        """Clear any cached data specific to this image generator."""

    def cancel_generation(self) -> None:
        """Cancels the job `_wait_for_job` is waiting on, if one is in progress. A job the backend hasn't started is
        dropped, and a running one is interrupted."""
        handle = self._active_handle
        if self._app_state.app_state() == APP_STATE_LOADING and handle is not None:
            try:
                handle.cancel()
            except SDBackendError as err:
                logger.error(f'Cancelling job {handle.task_id} failed: {err}')

    def load_lora_thumbnail(self, lora_info: Optional[dict[str, str]]) -> Optional[QImage]:
        """Attempt to load a LoRA model thumbnail image from the API."""
        raise NotImplementedError()

    def load_preprocessor_preview(self, preprocessor: PreprocessorParams,
                                  image: QImage, mask: Optional[QImage],
                                  status_signal: SignalInstance,
                                  image_signal: SignalInstance) -> None:
        """Requests a ControlNet preprocessor preview image. Call this outside the UI thread."""
        webservice = self.get_webservice()
        assert webservice is not None
        handle = webservice.submit_preprocessor_preview(qimage_to_pil(image), preprocessor,
                                                        None if mask is None else qimage_to_pil(mask))
        result = self._wait_for_job(handle, status_signal)
        if result is None:
            return
        if len(result.images) != 1:
            logger.warning(f'Expected one preprocessor preview image, got {len(result.images)}')
        preview_image = image if len(result.images) == 0 else pil_to_qimage(result.images[0])
        image_signal.emit(preview_image)

    def _wait_for_job(self, handle: GenerationHandle, status_signal: Optional[SignalInstance],
                      batch_index: int = 0, num_batches: int = 1) -> Optional[GenerationResult]:
        """Blocks until a job finishes, emitting progress through `status_signal`. Call this outside the UI thread.

        Returns None if the job was cancelled. `cancel_generation` cancels the job while this waits.

        Raises
        ------
        SDBackendError
            If the job fails, or a request made while waiting fails.
        """

        def _on_progress(progress: GenerationProgress) -> None:
            if status_signal is not None:
                status_signal.emit(progress_status_update(progress, batch_index, num_batches))

        self._active_handle = handle
        try:
            return handle.wait(on_progress=_on_progress)
        except GenerationError as err:
            if err.status == GenerationStatus.CANCELLED:
                logger.info(f'Job {handle.task_id} was cancelled')
                return None
            raise
        finally:
            self._active_handle = None

    @abstractmethod
    def upscale_image(self, image: QImage, new_size: QSize, status_signal: SignalInstance,
                      image_signal: SignalInstance) -> None:
        """Upscales an image using cached upscaling settings."""

    def get_gen_area_image(self, init_image: Optional[QImage] = None) -> QImage:
        """Gets the contents of the generation area, handling any necessary preprocessing."""
        if init_image is not None:
            return init_image
        return flatten_onto_color(self._image_stack.qimage_generation_area_content(), GENERATION_BACKDROP_COLOR)

    def get_gen_area_mask(self, init_mask: Optional[QImage] = None) -> QImage:
        """Gets the inpainting mask for the generation area, handling any necessary preprocessing."""
        if init_mask is not None:
            return init_mask
        return self._image_stack.selection_layer.mask_image

    def _inpaint_gen_area_crop_bounds(self, scale_to_generation_resolution=True) -> QRect:
        """Returns the inpaint context crop within the generation area, or the whole area when nothing is cropped.

        The crop is relative to the generation area's top left, scaled to Cache.GENERATION_SIZE when
        scale_to_generation_resolution is true.
        """
        cache = self._cache()
        edit_mode = cache.get(Cache.EDIT_MODE)
        gen_area = self._image_stack.generation_area
        if scale_to_generation_resolution:
            image_size = cache.get(Cache.GENERATION_SIZE)
        else:
            image_size = gen_area.size()
        if edit_mode != EDIT_MODE_INPAINT or not cache.limited_context_in_effect():
            return QRect(QPoint(), image_size)

        crop = selection_gen_area(self._image_stack)
        if crop is None or crop.size() == gen_area.size():
            return QRect(QPoint(), image_size)
        bounds = crop.translated(-gen_area.topLeft())
        if scale_to_generation_resolution and image_size != gen_area.size():
            transform = QTransform.fromScale(image_size.width()/gen_area.width(), image_size.height()/gen_area.height())
            bounds = map_rect_precise(bounds, transform).toAlignedRect()
        return bounds

    def _blend_past_selection(self) -> bool:
        return self._app_config().get(AppConfig.INPAINT_BLEND_PAST_SELECTION)

    def get_blend_estimate(self, mask: QImage) -> Optional[QImage]:
        """Returns the mask blurred as the backends blur it."""
        return blurred_mask_estimate(mask, self._app_config().get(AppConfig.MASK_BLUR))

    def get_paste_mask(self) -> QImage:
        """Returns the selection mask, grown by the mask blur band's reach if `AppConfig.INPAINT_BLEND_PAST_SELECTION`
        is set. The mask stays hard-edged.

        Results are patches that already carry the blur's soft edge, so clipping them with a soft mask would apply the
        blur twice. The reach is measured at the whole generation area's scale, the widest the backend blurs at: the
        WebUI blurs the whole area before cropping, and a client-side crop is never larger.
        """
        selection = super().get_paste_mask()
        if not self._blend_past_selection():
            return selection
        reach_x, reach_y = blur_extent_in_image(self._app_config().get(AppConfig.MASK_BLUR),
                                                self._image_stack.generation_area.size(),
                                                self._cache().get(Cache.GENERATION_SIZE))
        return grow_mask(selection, reach_x, reach_y)

    def _scale_and_crop_gen_qimage(self, image: QImage) -> QImage:
        """Crops a generation area image (at area size or generation resolution) to the inpaint crop, then scales it to
        Cache.GENERATION_SIZE."""
        gen_area = self._image_stack.generation_area
        crop_bounds = self._inpaint_gen_area_crop_bounds(gen_area.size() != image.size())
        if crop_bounds.size() != image.size():
            image = image.copy(crop_bounds)
        gen_resolution = self._cache().get(Cache.GENERATION_SIZE)
        if image.size() != gen_resolution:
            return pil_image_scaling(self._app_config(), image, gen_resolution)
        return image

    def _restore_cropped_inpainting_images(self, initial_image: QImage, crop_bounds: QRect,
                                           cropped_images: list[QImage]) -> list[QImage]:
        """Scales generated crops back to crop_bounds and draws each into a copy of initial_image.

        crop_bounds and initial_image share a coordinate space, which need not be the generation area's. Returns
        cropped_images unchanged if crop_bounds covers all of initial_image.
        """
        image_bounds = QRect(QPoint(), initial_image.size())
        assert image_bounds.contains(crop_bounds), f'{crop_bounds} not in {initial_image.size()}'
        if crop_bounds == image_bounds:
            return cropped_images
        restored_images: list[QImage] = []
        for cropped_image in cropped_images:
            if cropped_image.size() != crop_bounds.size():
                cropped_image = pil_image_scaling(self._app_config(), cropped_image, crop_bounds.size())
            final_image = initial_image.copy()
            painter = QPainter(final_image)
            painter.drawImage(crop_bounds, cropped_image)
            painter.end()
            restored_images.append(final_image)
        return restored_images

    def configure_or_connect(self) -> bool:
        """Connects to the target server and loads what it offers, returning whether it succeeded.

        It opens no dialog except the login prompt a WebUI that needs credentials shows. On failure,
        `connection_error` says why.
        """
        self._connection_error = ''
        try:
            if not self.is_available():
                return False

            # If a login is required and none is defined in the environment, the webservice will automatically request
            # one during the following setup process:
            cache = self._cache()

            sampler_names = self.get_diffusion_sampler_names()
            upscale_methods = self.get_upscale_method_names()
            sd_models = self.get_diffusion_model_names()
            lora_models = self.get_lora_model_info()
            for api_data, cache_key in ((sampler_names, Cache.SAMPLING_METHOD),
                                        (upscale_methods, Cache.GENERATOR_SCALING_MODES),
                                        (sd_models, Cache.SD_MODEL),
                                        (lora_models, Cache.LORA_MODELS)):
                cache_data_type = cache.get_data_type(cache_key)
                try:
                    if isinstance(api_data, dict):
                        cache.set(cache_key, api_data)
                        continue
                    assert isinstance(api_data, list)

                    # Sort API values.  Sampling method isn't sorted because the default order is somewhat helpful
                    # in figuring out which ones are actually useful, and because otherwise that might make DDIM
                    # the default option. We definitely don't want that, DDIM is outdated and unlikely to actually be
                    # the best option in most situations.
                    if cache_key != Cache.SAMPLING_METHOD and len(api_data) > 0 and isinstance(api_data[0], str):
                        api_data.sort(key=lambda value: str(value).lower())
                    if cache_data_type == TYPE_LIST:
                        cache.set(cache_key, api_data)
                    else:
                        assert cache_data_type == TYPE_STR
                        # Combine default options with dynamic options. This is so we can support having default
                        # options like "any"/"none"/"auto" when appropriate.
                        cache.restore_default_options(cache_key)
                        option_list = cast(list, cache.get_options(cache_key))
                        for option in api_data:
                            if option not in option_list:
                                option_list.append(option)
                        cache.update_options(cache_key, option_list)

                except (RuntimeError, KeyError) as err:
                    logger.error(f'Caching "{cache_key}" {cache_data_type} data failed: {err}')
                    if cache_data_type == TYPE_LIST:
                        cache.set(cache_key, [])
                    else:
                        assert cache_data_type == TYPE_STR
                        cache.restore_default_options(cache_key)
            self.cache_generator_specific_data()

            controlnet_model_list: list[str] = []
            controlnet_preprocessor_list: list[ControlNetPreprocessor] = []

            # Build ControlNet tab, if available through the API:
            if self._controlnet_panel is None:
                try:
                    controlnet_model_list = self.get_controlnet_models()
                    controlnet_preprocessor_list = self.get_controlnet_preprocessors()
                    control_types = self.get_controlnet_types()
                    control_keys = self.get_controlnet_unit_cache_keys()
                    if len(controlnet_preprocessor_list) > 0 and len(control_types) > 0:
                        controlnet_panel = ControlNetPanel(controlnet_preprocessor_list,
                                                           control_types,
                                                           control_keys,
                                                           self._show_extended_controlnet_options,
                                                           self._cache())
                        controlnet_panel.request_preview.connect(self.controlnet_preprocessor_preview)
                        controlnet_panel.variation_hook.available_check = held_weakly(self.can_sweep)
                        controlnet_panel.variation_hook.requested.connect(self.show_variation_popup)
                        self._controlnet_panel = controlnet_panel
                except (KeyError, RuntimeError) as err:
                    logger.error(f'Loading ControlNet failed. {err.__class__}: {err}')

            # Determine and cache Stable Diffusion upscaling capabilities:
            self._controlnet_preprocessors = controlnet_preprocessor_list
            self._ultimate_upscale_available = self.ultimate_upscale_script_available()
            self._cache_upscaling_options(controlnet_model_list)

            self._load_soft_inpainting()

            # Enable the inpaint context options:
            cache.set(Cache.INPAINT_OPTIONS_AVAILABLE, True)

            assert self._window is not None
            self._window.cancel_generation.connect(self.cancel_generation)
            self._connected = True
            self._preset_offers.queue()
            return True
        except AuthError:
            self._connection_error = AUTH_ERROR.format(url=self._server_url)
            return False

    def _load_soft_inpainting(self) -> None:
        """Caches whether the backend supports soft inpainting, and the settings it publishes."""
        cache = self._cache()
        webservice = self.get_webservice()
        assert webservice is not None
        parameters: list[ParameterDef] = []
        available = False
        try:
            available = webservice.get_capabilities().soft_inpainting
            if available:
                parameters = webservice.get_soft_inpainting_parameters()
        except SDBackendError as err:
            logger.error(f'Loading soft inpainting support failed: {err}')
        save_parameter_defs(cache, parameters)
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, available)

    def _cache_upscaling_options(self, controlnet_models: list[str]) -> None:
        """Caches which Stable Diffusion upscaling methods the backend offers, from the Ultimate SD Upscale check and
        preprocessors read while connecting and the given ControlNet models."""
        cache = self._cache()
        ultimate_sd_upscale_found = self._ultimate_upscale_available
        tile_models = [model_name for model_name in controlnet_models if 'tile' in model_name.lower()]
        tile_preprocessors = [preprocessor for preprocessor in self._controlnet_preprocessors
                              if 'tile' in preprocessor.name.lower()]
        tiled_upscaling_available = len(tile_models) > 0 and len(tile_preprocessors) > 0
        if tiled_upscaling_available:
            tile_models.append(CONTROLNET_MODEL_NONE)
        cache.set(Cache.SD_UPSCALING_AVAILABLE, ultimate_sd_upscale_found or tiled_upscaling_available)
        cache.set(Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE, ultimate_sd_upscale_found)
        cache.set(Cache.SD_UPSCALING_CONTROLNET_TILE_MODELS, tile_models)
        cache.set(Cache.SD_UPSCALING_CONTROLNET_TILE_PREPROCESSORS,
                  [preprocessor.model_dump_json() for preprocessor in tile_preprocessors])

        if tiled_upscaling_available:
            try:
                saved_tile_unit = SavedControlNetUnit.from_json(
                    cache.get(Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS))
            except ValueError:
                saved_tile_unit = SavedControlNetUnit(
                    False, '', ControlNetUnit(model=ControlNetModel(tile_models[0]),
                                              preprocessor=PreprocessorParams(typedef=tile_preprocessors[0],
                                                                              parameter_values={})))
            cache.set(Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS, saved_tile_unit.to_json())

    @abstractmethod
    def _fetch_model_lists(self, webservice: SDClient, include_controlnet: bool) -> ModelLists:
        """Reads the backend's model lists through `webservice` for `refresh_model_lists`, on a worker thread.

        It reads ControlNet models and control types only when `include_controlnet` is true. It raises
        `SDBackendError` or `ValueError` when a request fails, and touches no config and no generator state, since the
        generator can disconnect while it runs.
        """

    def _store_backend_data(self, backend_data: Any) -> None:
        """Keeps the `ModelLists.backend_data` a refresh read, on the main thread. The base generator keeps none."""

    def refresh_model_lists(self) -> None:
        """Reloads the backend's model lists without reconnecting.

        The requests run through `_task_runner`, and the lists are cached on the main thread. A failed refresh logs the
        error and keeps the current lists. A request made during a refresh runs another refresh once it finishes, and
        a result that arrives after disconnecting is dropped.
        """
        webservice = self.get_webservice()
        if not self._connected or webservice is None:
            return
        if self._refreshing_models:
            self._refresh_requested = True
            return
        self._refreshing_models = True
        self._refresh_requested = False
        include_controlnet = self._controlnet_panel is not None

        def _fetch() -> ModelLists | Exception:
            try:
                return self._fetch_model_lists(webservice, include_controlnet)
            except (SDBackendError, ValueError, KeyError) as err:
                return err

        self._task_runner(_fetch, partial(self._apply_model_lists, webservice))

    def _apply_model_lists(self, webservice: SDClient, result: ModelLists | Exception) -> None:
        """Caches the lists `refresh_model_lists` read, unless the generator disconnected while reading them, then
        runs a refresh requested meanwhile."""
        self._refreshing_models = False
        if self._connected and self.get_webservice() is webservice:
            if isinstance(result, Exception):
                logger.error(f'Refreshing model lists from {self._server_url} failed: {result}')
            else:
                self._cache_model_lists(result)
        if self._refresh_requested:
            self.refresh_model_lists()

    def _cache_model_lists(self, model_lists: ModelLists) -> None:
        cache = self._cache()
        new_loras = model_lists.options.get(Cache.LORA_MODELS)
        if new_loras is not None and new_loras != cache.get(Cache.LORA_MODELS):
            # Load thumbnails again for the new list the next time the LoRA window opens:
            self._lora_images = None
        self._store_backend_data(model_lists.backend_data)
        last_checkpoint = selected_checkpoint(cache)
        for cache_key, values in model_lists.options.items():
            set_backend_options(cache, cache_key, values)
        if model_lists.controlnet_types and self._controlnet_panel is not None:
            self._controlnet_panel.set_control_types(model_lists.controlnet_types)
        if model_lists.controlnet_models is not None:
            self._cache_upscaling_options(model_lists.controlnet_models)
        if selected_checkpoint(cache) != last_checkpoint:
            self._preset_offers.queue()
        self.evaluate()  # The LoRA and LCM commands depend on the lists.

    def disconnect_or_disable(self) -> None:
        """Closes any connections, unloads models, or otherwise turns off this generator."""
        cache = self._cache()
        self._connected = False
        self._preset_offers.clear_queue()
        self._controlnet_preprocessors = []
        self._ultimate_upscale_available = False
        webservice = self.get_webservice()
        if webservice is not None:
            webservice.disconnect()
            self.remove_webservice()
        # Turn off the inpaint context options again:
        cache.set(Cache.INPAINT_OPTIONS_AVAILABLE, False)

        # Clear cached webservice data:
        if self._lora_window is not None:
            self._lora_window.close()
            self._lora_window.deleteLater()
            self._lora_window = None
        if self._lora_images is not None:
            self._lora_images.clear()
            self._lora_images = None
        cache = self._cache()
        cache.set(Cache.SD_UPSCALING_AVAILABLE, False)
        cache.set(Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE, False)
        cache.set(Cache.SOFT_INPAINTING_AVAILABLE, False)
        save_parameter_defs(cache, [])
        for cache_key in (Cache.SD_MODEL, Cache.LORA_MODELS, Cache.HYPERNETWORK_MODELS, Cache.SAMPLING_METHOD,
                          Cache.SCHEDULER, Cache.GENERATOR_SCALING_MODES, Cache.SD_UPSCALING_CONTROLNET_TILE_MODELS,
                          Cache.SD_UPSCALING_CONTROLNET_TILE_PREPROCESSORS):
            cache_data_type = cache.get_data_type(cache_key)
            if cache_data_type == TYPE_FLOAT:
                cache.set(cache_key, -1.0)
            elif cache_data_type == TYPE_STR:
                cache.restore_default_options(cache_key)
            elif cache_data_type == TYPE_LIST:
                cache.set(cache_key, [])
            else:
                assert cache_data_type == TYPE_DICT
                cache.set(cache_key, {})
        self.clear_cached_generator_data()

        if self._controlnet_panel is not None:
            self._controlnet_panel.setParent(None)
            self._controlnet_panel.deleteLater()
            self._controlnet_panel = None
        assert self._window is not None
        self._window.cancel_generation.disconnect(self.cancel_generation)

    def controlnet_preprocessor_preview(self, preprocessor: PreprocessorParams, image_str: str) -> None:
        """Generates a ControlNet preprocessor preview, displaying it in a new window."""
        if image_str == CONTROLNET_REUSE_IMAGE_CODE:
            image = self.get_gen_area_image()
        else:
            image = QImage(image_str)
        mask = self.get_gen_area_mask()

        class _AsyncPreviewTask(AsyncTask):
            status_signal = Signal(dict)
            error_signal = Signal(Exception)
            preview_ready = Signal(QImage)

            def signals(self) -> list[SignalInstance]:
                return [self.status_signal, self.error_signal, self.preview_ready]

        def _get_preview(status_signal: SignalInstance, error_signal: SignalInstance,
                         preview_signal: SignalInstance) -> None:
            try:
                self.load_preprocessor_preview(preprocessor, image, mask, status_signal, preview_signal)
            except Exception as err:
                error_signal.emit(err)

        def _apply_status_update(status_dict: dict) -> None:
            if 'progress' in status_dict:
                self._window.set_loading_message(status_dict['progress'])

        def _handle_error(error: Exception) -> None:
            self._app_state.set_app_state(APP_STATE_EDITING)
            show_error_dialog(self._window, ERROR_TITLE_PREPROCESSOR_PREVIEW_FAILED,
                              rich_text_format(ERROR_MESSAGE_PREPROCESSOR_PREVIEW_FAILED, err=error))

        def _load_preview(preview_image: QImage) -> None:
            self._app_state.set_app_state(APP_STATE_EDITING)
            assert self._controlnet_panel is not None
            self._controlnet_panel.set_preview(preview_image)

        self._app_state.set_app_state(APP_STATE_LOADING)
        preview_task = _AsyncPreviewTask(_get_preview)
        preview_task.status_signal.connect(_apply_status_update)
        preview_task.error_signal.connect(_handle_error)
        preview_task.preview_ready.connect(_load_preview)
        preview_task.start()

    def upscale(self, new_size: QSize) -> bool:
        """Upscale using AI upscaling modes provided by the Stable Diffusion API, returning whether upscaling
        was attempted."""
        assert self._window is not None
        width = self._image_stack.width
        height = self._image_stack.height
        if new_size.width() <= width and new_size.height() <= height:
            return False

        cache = self._cache()
        upscale_method = str(cache.get(Cache.SCALING_MODE))
        generator_scaling_modes = cast(list[str], cache.get(Cache.GENERATOR_SCALING_MODES))
        if upscale_method in generator_scaling_modes and upscale_method != UPSCALE_OPTION_NONE:
            cache.set(self._scaling_mode_cache_key, upscale_method)
        if not (cache.get(Cache.SD_UPSCALING_AVAILABLE) and cache.get(Cache.USE_STABLE_DIFFUSION_UPSCALING)):
            if (upscale_method not in generator_scaling_modes and upscale_method in PIL_SCALING_MODES.keys()) \
                                                                  or upscale_method.lower() \
                                                                  == UPSCALE_OPTION_NONE.lower():
                return super().upscale(new_size)

        class _UpscaleTask(AsyncTask):
            status_signal = Signal(dict)
            image_ready = Signal(QImage)
            error_signal = Signal(Exception)

            def signals(self) -> list[SignalInstance]:
                return [self.status_signal, self.image_ready, self.error_signal]

        def _upscale(status_signal: SignalInstance, image_ready: SignalInstance, error_signal: SignalInstance) -> None:
            try:
                self.upscale_image(self._image_stack.qimage(), new_size, status_signal, image_ready)
            except (IOError, KeyError, RuntimeError) as err:
                error_signal.emit(err)
            except Exception as err:
                logger.error(f'unexpected error during upscale attempt: {err}')
                error_signal.emit(err)

        task = _UpscaleTask(_upscale, self._app_state)

        def _apply_status_update(status_dict: dict) -> None:
            if 'progress' in status_dict:
                self._window.set_loading_message(status_dict['progress'])
        task.status_signal.connect(_apply_status_update)

        def handle_error(err: IOError) -> None:
            """Show an error dialog if upscaling fails."""
            show_error_dialog(self._window, UPSCALE_ERROR_TITLE, err)

        task.error_signal.connect(handle_error)

        task.image_ready.connect(self._apply_upscaled_image)

        # The slots hold the task weakly: a strong reference would make a cycle through the task's connections.
        task_ref = weakref.ref(task)

        def _on_finish() -> None:
            assert self._window is not None
            self._window.set_is_loading(False)
            finished_task = task_ref()
            if finished_task is None:
                return
            finished_task.status_signal.disconnect(_apply_status_update)
            finished_task.error_signal.disconnect(handle_error)
            finished_task.image_ready.disconnect(self._apply_upscaled_image)
            finished_task.finish_signal.disconnect(_on_finish)

        task.finish_signal.connect(_on_finish)
        task.start()
        return True

    def _apply_upscaled_image(self, img: QImage) -> None:
        """Scales the image stack to the upscaled image's size and adds the image as a new layer, as one undo action.

        With locked layers present, only the canvas is resized."""
        with self._image_stack.undo_stack.combining_actions(UndoAction.UPSCALE):
            if self._image_stack.confirm_no_locked_layers():
                scale_all_layers(self._image_stack, img.width(), img.height())
            else:
                old_size = self._image_stack.size
                scaled_size = img.size()

                def _update_size(size=scaled_size) -> None:
                    self._image_stack.size = size

                def _revert_size(size=old_size) -> None:
                    self._image_stack.size = size

                self._image_stack.undo_stack.commit_action(_update_size, _revert_size,
                                                           UndoAction.UPSCALE_RESIZE)
            new_layer = self._image_stack.create_layer(layer_name=UPSCALED_LAYER_NAME,
                                                       layer_parent=self._image_stack.layer_stack, image_data=img)
            self._image_stack.activate_layer_as_undo_step(new_layer)

    def _lora_available(self) -> bool:
        return len(self._cache().get(Cache.LORA_MODELS)) > 0

    @menu_action(MENU_GENERATION, 'lora_shortcut', valid_app_states=[APP_STATE_EDITING],
                 condition_check=_lora_available, effects=[CommandEffect.OPENS_WINDOW])
    def show_lora_window(self) -> None:
        """Show the Lora model selection window."""
        cache = self._cache()
        loras = cache.get(Cache.LORA_MODELS).copy()
        if self._lora_images is None:
            self._lora_images = {}
            self._app_state.set_app_state(APP_STATE_LOADING)

            class _LoadingTask(AsyncTask):
                status = Signal(str)

                def signals(self) -> list[SignalInstance]:
                    return [self.status]

            def _load_and_open(status_signal: SignalInstance) -> None:
                if self._lora_images is None:
                    self._lora_images = {}
                for i, lora in enumerate(loras):
                    assert isinstance(lora, dict), f'expected dict, found {type(lora)}'
                    status_signal.emit(f'Loading thumbnail {i + 1}/{len(loras)}')
                    thumbnail = self.load_lora_thumbnail(lora)
                    if thumbnail is not None and not thumbnail.isNull():
                        self._lora_images[lora['name']] = thumbnail

            task = _LoadingTask(_load_and_open)

            def _resume_and_show() -> None:
                self._app_state.set_app_state(APP_STATE_EDITING)
                # Disconnecting by slot would make this closure refer to itself, a cycle that holds the task:
                task.status.disconnect()
                task.finish_signal.disconnect()
                self._open_lora_window(loras)

            assert self._window is not None
            task.status.connect(self._window.set_loading_message)
            task.finish_signal.connect(_resume_and_show)
            task.start()
        else:
            self._open_lora_window(loras)

    def _open_lora_window(self, loras: list[dict[str, str]]) -> None:
        """Shows the LoRA window without blocking the main window, or raises it if it is already open."""
        assert self._lora_images is not None
        if self._lora_window is not None:
            if self._lora_window.isVisible():
                raise_window(self._lora_window)
                return
            self._lora_window.deleteLater()
        self._lora_window = ExtraNetworkWindow(loras, self._lora_images, self._cache())
        self._lora_window.show()

    def _lcm_mode_available(self) -> bool:
        """Returns whether the backend has the LCM sampler and an LCM LoRA."""
        cache = self._cache()
        sampling_methods = [str(method).lower() for method in cache.get_options(Cache.SAMPLING_METHOD)]
        if LCM_SAMPLER.lower() not in sampling_methods:
            return False
        loras = [lora['name'] for lora in cache.get(Cache.LORA_MODELS)]
        return LCM_LORA_1_5 in loras or LCM_LORA_XL in loras

    @menu_action(MENU_GENERATION, 'lcm_mode_shortcut', condition_check=_lcm_mode_available,
                 effects=[CommandEffect.CHANGES_CONFIG])
    def set_lcm_mode(self) -> None:
        """Apply all settings required for using an LCM LoRA module."""
        cache = self._cache()
        loras = [lora['name'] for lora in cache.get(Cache.LORA_MODELS)]
        sampling_methods = cast(list[str], cache.get_options(Cache.SAMPLING_METHOD))
        lcm_sampler: Optional[str] = None

        # ComfyUI and WebUI use the same name but different case for the LCM sampler, so check options to find the
        # right one:
        for sampler in sampling_methods:
            if sampler.lower() == LCM_SAMPLER.lower():
                lcm_sampler = sampler
                break
        assert lcm_sampler is not None, 'LCM sampler not found'
        if LCM_LORA_1_5 in loras:
            lora_name = LCM_LORA_1_5
        else:
            lora_name = LCM_LORA_XL
        lora_key = f'<lora:{lora_name}:1>'
        prompt = cache.get(Cache.PROMPT)
        if lora_key not in prompt:
            cache.set(Cache.PROMPT, f'{prompt} {lora_key}')
        cache.set(Cache.GUIDANCE_SCALE, 1.5)
        cache.set(Cache.SAMPLING_STEPS, 8)
        cache.set(Cache.SAMPLING_METHOD, lcm_sampler)

    @menu_action(MENU_GENERATION, 'refresh_models_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_CONFIG])
    def refresh_model_lists_action(self) -> None:
        """Reload the backend's model lists, to show models added since connecting."""
        self.refresh_model_lists()

    def _load_generated_image_for_selection(self, index: int) -> None:
        cache = self._cache()
        expected_count = self._session.expected_count
        if index < expected_count:
            super()._load_generated_image_for_selection(index)
            return
        active_control_index = index - expected_count
        control_index = -1
        for i, control_key in enumerate(self.get_controlnet_unit_cache_keys()):
            try:
                enabled = SavedControlNetUnit.from_json(cache.get(control_key)).enabled
            except ValueError:
                enabled = False
            if enabled:
                active_control_index -= 1
                if active_control_index < 0:
                    control_index = i
                    break
        if control_index >= 0:
            assert self._controlnet_panel is not None
            self._controlnet_panel.set_preview(self._session.result(index), control_index)

    def load_remote_settings(self) -> Dict[str, Any]:
        """If relevant, loads a dict holding backend image generator settings."""
        return {}

    def refresh_settings(self, settings_modal: SettingsModal) -> None:
        """Reloads current values for this generator's settings, and updates them in the settings modal."""
        settings = self.load_remote_settings()
        app_config = self._app_config()
        for key in app_config.get_category_keys(STABLE_DIFFUSION_CONFIG_CATEGORY):
            settings[key] = app_config.get(key)
        settings_modal.update_settings(settings)
