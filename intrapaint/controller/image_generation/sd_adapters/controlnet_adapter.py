"""Converts between saved ControlNet settings and the library's `ControlNetUnit`.

`Cache.CONTROLNET_ARGS_*` and `Cache.SD_UPSCALING_CONTROLNET_TILE_SETTINGS` hold JSON in one of two formats:
- The legacy format written by `ControlNetUnit.serialize` in the removed `src.api`, in either its WebUI or ComfyUI key
  variant. The variants only rename the strength, start and end parameters, so both read the same way.
- The format `SavedControlNetUnit.to_json` writes, which wraps the library's own `ControlNetUnit` dump.

`SavedControlNetUnit.from_json` reads both formats, and `to_json` writes only the second.

"""
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from PIL import Image
from PySide6.QtGui import QImage
from sd_backend_client import CONTROLNET_MODEL_NONE, PREPROCESSOR_NONE, ControlNetModel, ControlNetPreprocessor, \
    ControlNetUnit, ParameterDef, PreprocessorParams
from sd_backend_client.api.shared_data.controlnet.controlnet_constants import STATIC_CONTROL_TYPE_DEFS

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters.image_adapter import qimage_to_pil
from intrapaint.controller.image_generation.variation_sweep import ControlNetTarget, SweepValue
from intrapaint.util.visual.pil_image_utils import PIL_OPEN_FORMATS

logger = logging.getLogger(__name__)

# Image string meaning "use the generation area content".
CONTROLNET_REUSE_IMAGE_CODE = 'SELECTION'

# Matches the names of preprocessors that need the inpainting mask, the library's "Inpaint" control type:
INPAINT_PREPROCESSOR_PATTERN = re.compile(STATIC_CONTROL_TYPE_DEFS['Inpaint']['preprocessor_pattern'])

# Keys of the format `SavedControlNetUnit.to_json` writes:
ENABLED_KEY = 'enabled'
IMAGE_KEY = 'image'
UNIT_KEY = 'unit'

# Key found only in the legacy format:
LEGACY_PREPROCESSOR_KEY = 'preprocessor_serialized'


@dataclass
class SavedControlNetUnit:
    """One saved ControlNet unit: the library unit plus the two settings that exist only in IntraPaint's UI.

    Attributes
    ----------
    enabled: bool
        Whether the unit is applied to generation.
    image_string: str
        Where the control image comes from: `CONTROLNET_REUSE_IMAGE_CODE` for the generation area content, a path
        to an image file, or the empty string for no image.
    unit: ControlNetUnit
        All other settings. Its `image` is always unset; `to_request_unit` fills it from `image_string`.
    """
    enabled: bool
    image_string: str
    unit: ControlNetUnit

    def to_json(self) -> str:
        """Serializes the unit, writing the library's `ControlNetUnit` dump."""
        return json.dumps({
            ENABLED_KEY: self.enabled,
            IMAGE_KEY: self.image_string,
            UNIT_KEY: self.unit.model_dump(mode='json', exclude={'image'})
        })

    @staticmethod
    def from_json(data_str: str) -> 'SavedControlNetUnit':
        """Parses a saved unit in either format.

        Raises
        ------
        ValueError
            If the data is not valid JSON in either format, or holds values the library rejects. pydantic's
            `ValidationError` and `JSONDecodeError` are both subclasses.
        """
        data = json.loads(data_str)
        if not isinstance(data, dict):
            raise ValueError(f'Expected a saved ControlNet unit object, found {type(data).__name__}')
        try:
            if LEGACY_PREPROCESSOR_KEY in data:
                return _from_legacy_dict(data)
            unit = ControlNetUnit.model_validate(data[UNIT_KEY])
            return SavedControlNetUnit(bool(data[ENABLED_KEY]), str(data[IMAGE_KEY]), unit)
        except (KeyError, TypeError) as err:
            raise ValueError(f'Invalid saved ControlNet unit: {err!r}') from err


def _from_legacy_dict(data: dict[str, Any]) -> SavedControlNetUnit:
    """Converts a dict in the legacy `ControlNetUnit.serialize` format."""
    model_name = data['model_name']
    model = None if model_name == CONTROLNET_MODEL_NONE else ControlNetModel(model_name)
    unit = ControlNetUnit(preprocessor=_preprocessor_from_legacy_json(data[LEGACY_PREPROCESSOR_KEY]),
                          model=model,
                          control_strength=data['control_strength'],
                          control_start=data['control_start'],
                          control_end=data['control_end'],
                          pixel_perfect=data['pixel_perfect'],
                          low_vram=data['low_vram'])
    return SavedControlNetUnit(bool(data['enabled']), str(data['image']), unit)


def _preprocessor_from_legacy_json(data_str: str) -> Optional[PreprocessorParams]:
    """Converts a legacy `ControlNetPreprocessor.serialize` string, returning None for the "None" preprocessor.

    Each parameter's `ParameterDef.description` takes its legacy `description`, or its `name` when that is empty. That
    matches the library: ComfyUI parameters keep their tooltip in `description`, and WebUI parameters keep their label
    in `name`.
    """
    data = json.loads(data_str)
    if data['name'].lower() == PREPROCESSOR_NONE.lower():
        return None
    typedef, parameter_values = _typedef_from_legacy_data(data)
    return PreprocessorParams(typedef=typedef, parameter_values=parameter_values)


def _typedef_from_legacy_data(data: dict[str, Any]) -> tuple[ControlNetPreprocessor, dict[str, Any]]:
    """Converts parsed legacy preprocessor data into a library preprocessor and its parameter values."""
    parameters: list[ParameterDef] = []
    parameter_values: dict[str, Any] = {}
    for param_str in data['parameters_serialized']:
        param_data = json.loads(param_str)
        param_def = json.loads(param_data['parameter'])
        key = param_data['key']
        value = param_data['value']
        parameters.append(ParameterDef(key=key,
                                       default_value=param_def.get('default_value', value),
                                       description=param_def.get('description') or param_def['name'],
                                       option_list=param_def.get('options'),
                                       min_val=param_def.get('minimum'),
                                       max_val=param_def.get('maximum'),
                                       step_val=param_def.get('step')))
        parameter_values[key] = value
    typedef = ControlNetPreprocessor(name=data['name'],
                                     category_name=data.get('category_name') or '',
                                     description=data.get('description') or data.get('display_name') or '',
                                     has_image_input=data['has_image'],
                                     has_mask_input=data['has_mask'],
                                     model_free=data['model_free'],
                                     parameters=parameters)
    return typedef, parameter_values


def select_preprocessor(typedef: ControlNetPreprocessor, previous: Optional[PreprocessorParams]
                        ) -> PreprocessorParams:
    """Returns settings for a selected preprocessor, keeping the previous values if they are for the same preprocessor.

    Values the preprocessor rejects are replaced by its defaults.
    """
    values = {} if previous is None or previous.typedef.name != typedef.name else dict(previous.parameter_values)
    try:
        return PreprocessorParams(typedef=typedef, parameter_values=values)
    except ValueError as err:
        logger.warning(f'Resetting saved "{typedef.name}" preprocessor values: {err}')
        return PreprocessorParams(typedef=typedef, parameter_values={})


def needs_inpainting_mask(unit: ControlNetUnit) -> bool:
    """Returns whether a unit's preprocessor needs the inpainting mask, so the unit only works when inpainting.

    Without the mask, ComfyUI rejects the whole workflow and the WebUI ignores the unit.
    """
    return unit.preprocessor is not None and INPAINT_PREPROCESSOR_PATTERN.search(unit.preprocessor.typedef.name) \
        is not None


# `skip_reason` results:
SKIP_OFF = 'Skipping ControlNet unit: it is off.'
SKIP_NEEDS_MASK = 'Skipping ControlNet unit: its inpainting preprocessor needs the inpainting mask.'
SKIP_NO_MODEL = 'Skipping ControlNet unit: no model is set, and its preprocessor needs one.'


def skip_reason(saved: SavedControlNetUnit, inpainting: bool = True) -> Optional[str]:
    """Returns why requests skip a saved unit whatever its image, or None if they send it.

    A unit is skipped when it is off (`SKIP_OFF`), when it `needs_inpainting_mask` and `inpainting` is False
    (`SKIP_NEEDS_MASK`), or when it has no model and no model-free preprocessor (`SKIP_NO_MODEL`). `to_request_unit`
    also skips a unit whose image file can't be loaded.
    """
    if not saved.enabled:
        return SKIP_OFF
    unit = saved.unit
    if not inpainting and needs_inpainting_mask(unit):
        return SKIP_NEEDS_MASK
    if unit.model is None and (unit.preprocessor is None or not unit.preprocessor.typedef.model_free):
        return SKIP_NO_MODEL
    return None


@dataclass(frozen=True)
class UnitOverride:
    """A value a test variations run sends in place of one of a saved unit's own values."""
    target: ControlNetTarget
    value: SweepValue

    def apply(self, saved: SavedControlNetUnit) -> None:
        """Sets the target value of `saved`, a unit parsed from `target.cache_key`.

        Raises
        ------
        ValueError
            If the unit has no preprocessor parameter named by the target, or the library rejects the value, such as a
            starting step above the ending step.
        """
        target = self.target
        if not target.preprocessor_parameter:
            setattr(saved.unit, target.field, self.value)
            return
        preprocessor = saved.unit.preprocessor
        if preprocessor is None or all(parameter.key != target.field for parameter in preprocessor.typedef.parameters):
            raise ValueError(f'ControlNet unit "{target.cache_key}" has no preprocessor parameter "{target.field}"')
        preprocessor.parameter_values[target.field] = self.value


def to_request_unit(saved: SavedControlNetUnit, source_image: Optional[QImage],
                    source_is_init_image: bool, inpainting: bool = True) -> Optional[ControlNetUnit]:
    """Returns the library unit to send for a saved unit, or None if `skip_reason` gives a reason to skip it, or its
    image file can't be loaded.

    Parameters
    ----------
    saved: SavedControlNetUnit
        The saved unit.
    source_image: Optional[QImage]
        Generation area content, used for `CONTROLNET_REUSE_IMAGE_CODE` when it isn't already the init image.
    source_is_init_image: bool
        Whether the request already sends `source_image` as its init image. `CONTROLNET_REUSE_IMAGE_CODE` then leaves
        the unit's image unset, so both backends reuse the init image and, when inpainting, its mask. Inpainting
        preprocessors fail server-side without that mask.
    inpainting: bool
        Whether the request inpaints. Without inpainting, units that `needs_inpainting_mask` are skipped.
    """
    reason = skip_reason(saved, inpainting)
    if reason is not None:
        if reason != SKIP_OFF:
            logger.info(reason)
        return None
    unit = saved.unit
    image: Optional[Image.Image] = None
    if saved.image_string == CONTROLNET_REUSE_IMAGE_CODE:
        if not source_is_init_image and source_image is not None:
            image = qimage_to_pil(source_image)
    elif saved.image_string != '':
        if not os.path.isfile(saved.image_string):
            logger.error(f'Skipping ControlNet unit: image file "{saved.image_string}" not found')
            return None
        try:
            with Image.open(saved.image_string, formats=PIL_OPEN_FORMATS) as file_image:
                image = file_image.convert('RGBA')
        except (OSError, ValueError) as err:
            logger.error(f'Skipping ControlNet unit: loading image "{saved.image_string}" failed: {err}')
            return None
    request_unit = unit.model_copy(deep=True)
    request_unit.image = image
    return request_unit


def load_request_units(cache: Cache, cache_keys: list[str], source_image: Optional[QImage],
                       source_is_init_image: bool, inpainting: bool = True,
                       override: Optional[UnitOverride] = None) -> list[ControlNetUnit]:
    """Returns the library units to send for the saved units under a list of cache keys, skipping unusable units.

    An empty cached value, the default for a unit the user never configured, is skipped without logging an error.
    `override` is applied to the parsed unit under its target's key before conversion, never to `cache`, and raises
    `ValueError` as `UnitOverride.apply` describes. See `to_request_unit` for the other parameters.
    """
    units: list[ControlNetUnit] = []
    for cache_key in cache_keys:
        saved_json = cache.get(cache_key)
        if saved_json == '':
            continue
        try:
            saved = SavedControlNetUnit.from_json(saved_json)
        except (KeyError, ValueError) as err:
            logger.error(f'Skipping invalid ControlNet unit "{cache_key}": {err}')
            continue
        if override is not None and override.target.cache_key == cache_key:
            override.apply(saved)
        request_unit = to_request_unit(saved, source_image, source_is_init_image, inpainting)
        if request_unit is not None:
            units.append(request_unit)
    return units


def count_enabled_units(saved_units: Sequence[str], inpainting: bool = True) -> tuple[int, int]:
    """Returns how many saved units have `enabled` set, and how many of those are skipped because they need the
    inpainting mask and `inpainting` is False. Units that fail to parse count as off."""
    enabled = 0
    skipped = 0
    for data in saved_units:
        try:
            saved = SavedControlNetUnit.from_json(data)
        except ValueError:
            continue
        if saved.enabled:
            enabled += 1
            if not inpainting and needs_inpainting_mask(saved.unit):
                skipped += 1
    return enabled, skipped
