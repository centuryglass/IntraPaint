"""Builds `sd_backend_client` request parameters from IntraPaint's cached generation settings.

Each builder reads the `Cache` and `AppConfig` it is passed when called and returns a new model, so a caller that runs
it on the main thread can hand the result to a worker thread unchanged. Images are passed in, already cropped and scaled
to the generation resolution.
"""
from typing import Optional

from PySide6.QtGui import QImage
from sd_backend_client import ComfyUIDiffusionParams, ControlNetUnit, DiffusionParams, DiffusionRequestBody, \
    DiffusionUpscalingParams, InpaintFillOption

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import (SavedControlNetUnit, UnitOverride,
                                                                                   load_request_units)
from intrapaint.controller.image_generation.sd_adapters.image_adapter import qimage_to_pil
from intrapaint.controller.image_generation.sd_adapters.soft_inpainting_adapter import (load_parameter_defs,
                                                                                        request_values)
from intrapaint.controller.image_generation.variation_sweep import SweepValue
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT, EDIT_MODE_TXT2IMG

# `Cache.COMFYUI_MODEL_CONFIG` value that lets the server pick a config file matching the model name.
COMFYUI_MODEL_CONFIG_AUTO = 'auto'

# `Cache.SCHEDULER` value that uses the sampler's own default scheduler. The WebUI resolves it on the server. ComfyUI
# has no equivalent, so ComfyUI requests leave `DiffusionParams.scheduler` at the library default.
SCHEDULER_AUTOMATIC = 'Automatic'

# Seam-fix padding for WebUI "Ultimate SD Upscale" requests. ComfyUI requests use the library default.
WEBUI_SEAM_FIX_PADDING = 32

# The request field each sweepable `Cache` key sets, by backend. See `apply_sweep_value`. The WebUI applies CLIP skip
# through a server setting, not the request, so it can't be swept there, and neither can the model. Only the
# WebUI panel shows masked content.
_SHARED_SWEEP_FIELDS = {
    Cache.SAMPLING_STEPS: 'steps',
    Cache.GUIDANCE_SCALE: 'cfg_scale',
    Cache.DENOISING_STRENGTH: 'denoising_strength',
    Cache.SAMPLING_METHOD: 'sampler',
    Cache.SCHEDULER: 'scheduler',
}
COMFYUI_SWEEP_FIELDS = {**_SHARED_SWEEP_FIELDS, Cache.CLIP_SKIP: 'clip_skip', Cache.SD_MODEL: 'sd_model_name'}
WEBUI_SWEEP_FIELDS = {**_SHARED_SWEEP_FIELDS, Cache.MASKED_CONTENT: 'inpainting_fill'}


def _comfyui_control_keys() -> list[str]:
    return [Cache.CONTROLNET_ARGS_0_COMFYUI, Cache.CONTROLNET_ARGS_1_COMFYUI, Cache.CONTROLNET_ARGS_2_COMFYUI]


def _webui_control_keys() -> list[str]:
    return [Cache.CONTROLNET_ARGS_0_WEBUI, Cache.CONTROLNET_ARGS_1_WEBUI, Cache.CONTROLNET_ARGS_2_WEBUI]


def _check_images(edit_mode: str, source_image: Optional[QImage], mask: Optional[QImage]) -> None:
    if edit_mode != EDIT_MODE_TXT2IMG and source_image is None:
        raise ValueError(f'{edit_mode} needs a source image')
    if edit_mode == EDIT_MODE_INPAINT and mask is None:
        raise ValueError(f'{edit_mode} needs a mask')


def _shared_params(cache: Cache, app_config: AppConfig, params: DiffusionParams, edit_mode: str,
                   source_image: Optional[QImage], mask: Optional[QImage], control_keys: list[str],
                   unit_override: Optional[UnitOverride]) -> None:
    """Sets the fields both backends read the same way, including images and ControlNet units."""
    params.batch_size = cache.get(Cache.BATCH_SIZE)
    params.steps = cache.get(Cache.SAMPLING_STEPS)
    params.cfg_scale = cache.get(Cache.GUIDANCE_SCALE)
    generation_resolution = cache.get(Cache.GENERATION_SIZE)
    params.width = generation_resolution.width()
    params.height = generation_resolution.height()
    params.prompt = cache.get(Cache.PROMPT)
    params.negative_prompt = cache.get(Cache.NEGATIVE_PROMPT)
    params.seed = cache.get(Cache.SEED)
    sampler = cache.get(Cache.SAMPLING_METHOD)
    if sampler != '':
        params.sampler = sampler

    uses_init_image = edit_mode != EDIT_MODE_TXT2IMG
    if uses_init_image:
        assert source_image is not None
        params.init_images = [qimage_to_pil(source_image)]
        params.denoising_strength = cache.get(Cache.DENOISING_STRENGTH)
    if edit_mode == EDIT_MODE_INPAINT:
        assert mask is not None
        params.mask = qimage_to_pil(mask)
        params.mask_blur = app_config.get(AppConfig.MASK_BLUR)
        if cache.get(Cache.SOFT_INPAINTING) and cache.get(Cache.SOFT_INPAINTING_AVAILABLE):
            params.soft_inpainting = True
            params.soft_inpainting_params = request_values(cache, load_parameter_defs(cache))
    params.controlnet_units = load_request_units(cache, control_keys, source_image, uses_init_image,
                                                 edit_mode == EDIT_MODE_INPAINT, unit_override)


def build_comfy_params(cache: Cache, app_config: AppConfig, edit_mode: str, source_image: Optional[QImage] = None,
                       mask: Optional[QImage] = None, seed: Optional[int] = None,
                       unit_override: Optional[UnitOverride] = None) -> ComfyUIDiffusionParams:
    """Returns ComfyUI parameters for a txt2img, img2img or inpainting request.

    Parameters
    ----------
    cache: Cache
        Holds the generation settings.
    app_config: AppConfig
        Holds `AppConfig.MASK_BLUR`.
    edit_mode: str
        `EDIT_MODE_TXT2IMG`, `EDIT_MODE_IMG2IMG` or `EDIT_MODE_INPAINT`. Pass the mode to generate with, which can
        differ from `Cache.EDIT_MODE`.
    source_image: Optional[QImage]
        Generation area content. Required except for txt2img, where it is used only as the control image of units set
        to `CONTROLNET_REUSE_IMAGE_CODE`.
    mask: Optional[QImage]
        Inpainting mask, opaque where content changes. Required for inpainting. The library applies
        `AppConfig.MASK_BLUR`, so pass it unblurred. Don't invert it: the library converts it for ComfyUI.
    seed: Optional[int]
        Seed to use in place of `Cache.SEED`, such as the next seed of a multi-batch request.
    unit_override: Optional[UnitOverride]
        A ControlNet unit value to send in place of the cached one, for a test variations run.

    Raises
    ------
    ValueError
        If `source_image` or `mask` is missing for an edit mode that needs it, or `unit_override` can't be applied
        (`UnitOverride.apply`).
    """
    _check_images(edit_mode, source_image, mask)
    params = ComfyUIDiffusionParams()
    _shared_params(cache, app_config, params, edit_mode, source_image, mask, _comfyui_control_keys(), unit_override)
    params.sd_model_name = cache.get(Cache.SD_MODEL)
    scheduler = cache.get(Cache.SCHEDULER)
    if scheduler not in ('', SCHEDULER_AUTOMATIC):
        params.scheduler = scheduler
    if seed is not None:
        params.seed = seed
    params.load_as_inpainting_model = cache.get(Cache.COMFYUI_INPAINTING_MODEL)
    params.vae_tiling_enabled = cache.get(Cache.COMFYUI_TILED_VAE)
    params.vae_tile_size = cache.get(Cache.COMFYUI_TILED_VAE_TILE_SIZE)
    params.clip_skip = cache.get(Cache.CLIP_SKIP)
    model_config = cache.get(Cache.COMFYUI_MODEL_CONFIG)
    params.sd_model_config = None if model_config in ('', COMFYUI_MODEL_CONFIG_AUTO) else model_config
    # Results then carry the unblended output and blend mask that `make_exact_result_patch` builds patches from:
    params.return_uncomposited = edit_mode == EDIT_MODE_INPAINT
    return params


def build_webui_body(cache: Cache, app_config: AppConfig, edit_mode: str, source_image: Optional[QImage] = None,
                     mask: Optional[QImage] = None, unit_override: Optional[UnitOverride] = None
                     ) -> DiffusionRequestBody:
    """Returns a WebUI request body for a txt2img, img2img or inpainting request.

    The body leaves `sd_model_name` empty, since the WebUI generator selects the model through the server's settings.

    Parameters
    ----------
    cache: Cache
        Holds the generation settings.
    app_config: AppConfig
        Holds `AppConfig.MASK_BLUR`.
    edit_mode: str
        `EDIT_MODE_TXT2IMG`, `EDIT_MODE_IMG2IMG` or `EDIT_MODE_INPAINT`. Pass the mode to generate with, which can
        differ from `Cache.EDIT_MODE`.
    source_image: Optional[QImage]
        Generation area content. Required except for txt2img, where it is used only as the control image of units set
        to `CONTROLNET_REUSE_IMAGE_CODE`.
    mask: Optional[QImage]
        Inpainting mask, opaque where content changes. Required for inpainting. The server applies
        `AppConfig.MASK_BLUR`, so pass it unblurred.
    unit_override: Optional[UnitOverride]
        A ControlNet unit value to send in place of the cached one, for a test variations run.

    Raises
    ------
    ValueError
        If `source_image` or `mask` is missing for an edit mode that needs it, or `unit_override` can't be applied
        (`UnitOverride.apply`).
    """
    _check_images(edit_mode, source_image, mask)
    body = DiffusionRequestBody()
    _shared_params(cache, app_config, body, edit_mode, source_image, mask, _webui_control_keys(), unit_override)
    scheduler = cache.get(Cache.SCHEDULER)
    body.scheduler = SCHEDULER_AUTOMATIC if scheduler == '' else scheduler
    body.n_iter = cache.get(Cache.BATCH_COUNT)
    body.restore_faces = cache.get(Cache.WEBUI_RESTORE_FACES)
    body.tiling = cache.get(Cache.WEBUI_TILING)
    if edit_mode != EDIT_MODE_TXT2IMG:
        body.include_init_images = False
    if edit_mode == EDIT_MODE_INPAINT:
        body.inpainting_mask_invert = 0
        body.inpaint_full_res = cache.limited_context_in_effect()
        body.inpaint_full_res_padding = cache.get(Cache.INPAINT_FULL_RES_PADDING)
        body.inpainting_fill = InpaintFillOption(cache.get_option_index(Cache.MASKED_CONTENT))
    else:
        body.inpainting_fill = None
    subseed = cache.get(Cache.WEBUI_SUBSEED)
    if subseed != -1:
        body.subseed = subseed
        body.subseed_strength = cache.get(Cache.WEBUI_SUBSEED_STRENGTH)
    if cache.get(Cache.WEBUI_SEED_RESIZE_ENABLED):
        seed_resize = cache.get(Cache.WEBUI_SEED_RESIZE)
        body.seed_resize_from_w = seed_resize.width()
        body.seed_resize_from_h = seed_resize.height()
    return body


def backend_sweep_keys(edit_mode: str, webui: bool) -> set[str]:
    """Returns the `Cache` keys a test variations run can sweep on a backend, in an edit mode.

    Denoising strength is left out of text to image, which has no source image to denoise, and masked content is
    left out of every mode but inpainting.
    """
    keys = set(WEBUI_SWEEP_FIELDS if webui else COMFYUI_SWEEP_FIELDS)
    if edit_mode == EDIT_MODE_TXT2IMG:
        keys.discard(Cache.DENOISING_STRENGTH)
    if edit_mode != EDIT_MODE_INPAINT:
        keys.discard(Cache.MASKED_CONTENT)
    return keys


def apply_sweep_value(cache: Cache, params: DiffusionParams, key: str, value: SweepValue) -> None:
    """Sets the request field a sweepable `Cache` key controls to `value`, leaving `cache` unchanged.

    A ControlNet sweep can't patch a built request, whose units don't say which `Cache` key each came from. Build its
    requests with a `UnitOverride` instead.

    A dropdown key's `value` is one of its `Cache` options. A masked content option is sent as the `InpaintFillOption`
    at its option index, and `SCHEDULER_AUTOMATIC` leaves a ComfyUI request's scheduler at the library default.

    Raises
    ------
    KeyError
        If `params` is for a backend that can't sweep `key`.
    """
    fields = WEBUI_SWEEP_FIELDS if isinstance(params, DiffusionRequestBody) else COMFYUI_SWEEP_FIELDS
    field = fields[key]
    if key == Cache.MASKED_CONTENT:
        setattr(params, field, InpaintFillOption(cache.get_options(key).index(value)))
    elif key == Cache.SCHEDULER and value == SCHEDULER_AUTOMATIC and fields is COMFYUI_SWEEP_FIELDS:
        setattr(params, field, type(params).model_fields[field].default)
    else:
        setattr(params, field, value)


def build_upscale_params(cache: Cache, diffusion_params: DiffusionParams) -> DiffusionUpscalingParams:
    """Returns upscaling parameters from the cached upscale settings.

    Parameters
    ----------
    cache: Cache
        Holds the upscale settings.
    diffusion_params: DiffusionParams
        Base parameters for the Stable Diffusion pass, from `build_comfy_params` or `build_webui_body` with
        `EDIT_MODE_TXT2IMG`. The upscale request sends a copy without its ControlNet units; the cached tile unit is
        the only ControlNet unit an upscale applies.
    """
    tile_size = cache.get(Cache.GENERATION_SIZE)
    upscale_model = cache.get(Cache.SCALING_MODE)
    if upscale_model not in cache.get(Cache.GENERATOR_SCALING_MODES):
        upscale_model = ''
    pass_params = diffusion_params.model_copy(deep=True)
    pass_params.controlnet_units = []
    params = DiffusionUpscalingParams(
        upscaling_mode=upscale_model,
        use_stable_diffusion_upscaling=(cache.get(Cache.SD_UPSCALING_AVAILABLE)
                                        and cache.get(Cache.USE_STABLE_DIFFUSION_UPSCALING)),
        use_ultimate_upscale_script=(cache.get(Cache.ULTIMATE_UPSCALE_SCRIPT_AVAILABLE)
                                     and cache.get(Cache.USE_ULTIMATE_UPSCALE_SCRIPT)),
        diffusion_params=pass_params,
        denoising_strength=cache.get(Cache.SD_UPSCALING_DENOISING_STRENGTH),
        step_count=cache.get(Cache.SD_UPSCALING_STEP_COUNT),
        tile_width=tile_size.width(),
        tile_height=tile_size.height(),
        tile_controlnet=_tile_controlnet_unit(cache))
    if isinstance(diffusion_params, DiffusionRequestBody):
        params.seam_fix_padding = WEBUI_SEAM_FIX_PADDING
    return params


def _tile_controlnet_unit(cache: Cache) -> Optional[ControlNetUnit]:
    """Returns the cached upscale tile unit, or None if it is invalid or has no model or preprocessor.

    The saved unit's `enabled` and `image_string` are ignored: the tile unit has no toggle in the UI, and it always
    reads the image being upscaled.
    """
    try:
        saved = SavedControlNetUnit.from_json(cache.get(Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS))
    except (KeyError, ValueError):
        return None
    if saved.unit.model is None or saved.unit.preprocessor is None:
        return None
    return saved.unit
