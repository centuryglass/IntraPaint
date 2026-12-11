"""Tests reading and writing saved ControlNet units, and turning them into sd_backend_client request units.

The `legacy_*` fixtures under `UNIT_DIR` were written by `ControlNetUnit.serialize` in the removed `src.api`, and
`SavedControlNetUnit.from_json` still has to read them.
"""
import json
import os
import tempfile

from PIL import Image
from PySide6.QtGui import QImage, QColor
from sd_backend_client import ControlNetModel, ControlNetPreprocessor, ControlNetUnit, ParameterDef, \
    PreprocessorParams

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters import controlnet_adapter
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import (SavedControlNetUnit, to_request_unit,
                                                                                   load_request_units,
                                                                                   count_enabled_units,
                                                                                   needs_inpainting_mask,
                                                                                   skip_reason, UnitOverride,
                                                                                   CONTROLNET_REUSE_IMAGE_CODE,
                                                                                   SKIP_NEEDS_MASK, SKIP_NO_MODEL,
                                                                                   SKIP_OFF)
from intrapaint.controller.image_generation.variation_sweep import ControlNetTarget
from test.base_test_case import IntraPaintTestCase, TEST_RESOURCE_DIR

UNIT_DIR = os.path.join(TEST_RESOURCE_DIR, 'controlnet_units')


def _fixture(name: str) -> str:
    with open(os.path.join(UNIT_DIR, f'{name}.json'), encoding='utf-8') as file:
        return file.read()


def _source_image() -> QImage:
    image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(10, 20, 30))
    return image


def _saved_unit(image_string: str = CONTROLNET_REUSE_IMAGE_CODE, model: bool = True,
                model_free: bool = False, preprocessor: str = 'canny') -> SavedControlNetUnit:
    """Returns an enabled saved unit with a preprocessor and, optionally, a model."""
    typedef = ControlNetPreprocessor(name=preprocessor, model_free=model_free,
                                     parameters=[ParameterDef(key='threshold_a', default_value=100)])
    unit = ControlNetUnit(preprocessor=PreprocessorParams(typedef=typedef, parameter_values={}),
                          model=ControlNetModel('control_canny') if model else None)
    return SavedControlNetUnit(True, image_string, unit)


class ControlNetAdapterTest(IntraPaintTestCase):
    """Tests reading and writing saved ControlNet units, and turning them into sd_backend_client request units."""

    def test_reads_legacy_webui_format(self) -> None:
        """A unit saved with WebUI keys keeps its settings, model, preprocessor and parameter values."""
        saved = SavedControlNetUnit.from_json(_fixture('legacy_webui_unit'))
        self.assertTrue(saved.enabled)
        self.assertEqual(saved.image_string, CONTROLNET_REUSE_IMAGE_CODE)
        unit = saved.unit
        assert unit.model is not None and unit.preprocessor is not None
        self.assertEqual(unit.model.full_model_name, 'control_v11p_sd15_canny [d14c016b]')
        self.assertEqual((unit.control_strength, unit.control_start, unit.control_end), (0.75, 0.1, 0.9))
        self.assertEqual(unit.preprocessor.typedef.name, 'canny')
        self.assertEqual(unit.preprocessor.parameter_values,
                         {'control_mode': 'Balanced', 'resize_mode': 'Crop and Resize', 'processor_res': 512,
                          'threshold_a': 50, 'threshold_b': 200})
        control_mode = unit.preprocessor.typedef.parameters[0]
        self.assertEqual(control_mode.description, 'Control mode')
        self.assertEqual(control_mode.option_list,
                         ['Balanced', 'My prompt is more important', 'ControlNet is more important'])

    def test_reads_legacy_comfyui_format(self) -> None:
        """A unit saved with ComfyUI keys keeps its node inputs, their limits and the preprocessor's inputs."""
        saved = SavedControlNetUnit.from_json(_fixture('legacy_comfyui_unit'))
        unit = saved.unit
        assert unit.model is not None and unit.preprocessor is not None
        self.assertEqual(unit.model.full_model_name, 'control_v11p_sd15_canny_fp16.safetensors')
        self.assertEqual((unit.control_strength, unit.control_start, unit.control_end), (0.75, 0.1, 0.9))
        typedef = unit.preprocessor.typedef
        self.assertEqual(typedef.name, 'CannyEdgePreprocessor')
        self.assertEqual(typedef.category_name, 'ControlNet Preprocessors/Line Extractors')
        self.assertFalse(typedef.has_mask_input)
        self.assertEqual(unit.preprocessor.parameter_values,
                         {'low_threshold': 80, 'high_threshold': 200, 'resolution': 512})
        low_threshold = typedef.parameters[0]
        self.assertEqual((low_threshold.default_value, low_threshold.min_val, low_threshold.max_val,
                          low_threshold.step_val), (100, 0, 255, 1))

    def test_reads_legacy_none_values_as_unset(self) -> None:
        """The legacy "None" model and preprocessor become unset fields."""
        saved = SavedControlNetUnit.from_json(_fixture('legacy_default_unit'))
        self.assertFalse(saved.enabled)
        self.assertIsNone(saved.unit.model)
        self.assertIsNone(saved.unit.preprocessor)

    def test_written_format_round_trips(self) -> None:
        """`to_json` output reads back as an equal unit, from either legacy format."""
        for fixture in ('legacy_webui_unit', 'legacy_comfyui_unit', 'legacy_default_unit'):
            saved = SavedControlNetUnit.from_json(_fixture(fixture))
            written = saved.to_json()
            self.assertNotIn('preprocessor_serialized', json.loads(written), fixture)
            self.assertEqual(SavedControlNetUnit.from_json(written), saved, fixture)

    def test_invalid_data_raises_value_error(self) -> None:
        """Malformed JSON, missing keys and values the library rejects all raise ValueError."""
        legacy = json.loads(_fixture('legacy_webui_unit'))
        out_of_range = {**legacy, 'control_start': 0.95}
        missing_key = {key: value for key, value in legacy.items() if key != 'model_name'}
        for data_str in ('{', '[]', json.dumps(missing_key), json.dumps(out_of_range), json.dumps({'unit': {}})):
            with self.assertRaises(ValueError, msg=data_str):
                SavedControlNetUnit.from_json(data_str)

    def test_reuse_image_code(self) -> None:
        """The generation area image is sent only when the request doesn't already send it as the init image."""
        saved = _saved_unit()
        txt2img_unit = to_request_unit(saved, _source_image(), False)
        assert txt2img_unit is not None and txt2img_unit.image is not None
        self.assertEqual(txt2img_unit.image.getpixel((0, 0)), (10, 20, 30, 255))
        img2img_unit = to_request_unit(saved, _source_image(), True)
        assert img2img_unit is not None
        self.assertIsNone(img2img_unit.image)
        self.assertIsNone(saved.unit.image, 'the saved unit must not change')

    def test_image_file(self) -> None:
        """A saved image path loads as RGBA, and a missing file skips the unit."""
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = os.path.join(temp_dir, 'control.png')
            Image.new('RGB', (2, 2), (1, 2, 3)).save(image_path)
            unit = to_request_unit(_saved_unit(image_path), _source_image(), True)
            missing_unit = to_request_unit(_saved_unit(os.path.join(temp_dir, 'missing.png')), _source_image(), True)
        assert unit is not None and unit.image is not None
        self.assertEqual(unit.image.mode, 'RGBA')
        self.assertEqual(unit.image.getpixel((0, 0)), (1, 2, 3, 255))
        self.assertIsNone(missing_unit)

    def test_skips_unusable_units(self) -> None:
        """Disabled units, and units with no model whose preprocessor needs one, are skipped."""
        disabled = _saved_unit()
        disabled.enabled = False
        self.assertIsNone(to_request_unit(disabled, _source_image(), True))
        self.assertIsNone(to_request_unit(_saved_unit(model=False), _source_image(), True))
        self.assertIsNotNone(to_request_unit(_saved_unit(model=False, model_free=True), _source_image(), True))

    def test_load_request_units_skips_invalid_entries(self) -> None:
        """Invalid and disabled cached units are skipped, and the rest load in key order."""
        cache = self.cache
        cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, 'not json')
        cache.set(Cache.CONTROLNET_ARGS_1_WEBUI, _fixture('legacy_default_unit'))
        cache.set(Cache.CONTROLNET_ARGS_2_WEBUI, _fixture('legacy_webui_unit'))
        units = load_request_units(self.cache, [Cache.CONTROLNET_ARGS_0_WEBUI, Cache.CONTROLNET_ARGS_1_WEBUI,
                                    Cache.CONTROLNET_ARGS_2_WEBUI], _source_image(), True)
        self.assertEqual(len(units), 1)
        assert units[0].preprocessor is not None
        self.assertEqual(units[0].preprocessor.typedef.name, 'canny')

    def test_load_request_units_skips_empty_entries_quietly(self) -> None:
        """A unit the user never configured holds the empty default, which loads no unit and logs no error."""
        self.cache.set(Cache.CONTROLNET_ARGS_0_WEBUI, '')
        with self.assertNoLogs(controlnet_adapter.logger):
            units = load_request_units(self.cache, [Cache.CONTROLNET_ARGS_0_WEBUI], _source_image(), True)
        self.assertEqual(units, [])

    def test_needs_inpainting_mask(self) -> None:
        """WebUI and ComfyUI inpainting preprocessors need the mask. Other preprocessors and no preprocessor don't."""
        for name in ('inpaint_only+lama', 'inpaint_global_harmonious', 'InpaintPreprocessor'):
            self.assertTrue(needs_inpainting_mask(_saved_unit(preprocessor=name).unit), name)
        self.assertFalse(needs_inpainting_mask(_saved_unit().unit))
        self.assertFalse(needs_inpainting_mask(ControlNetUnit()))

    def test_skips_inpainting_units_outside_inpainting(self) -> None:
        """An inpainting unit is sent only with an inpainting request. Other units are sent either way."""
        inpaint = _saved_unit(preprocessor='InpaintPreprocessor')
        self.assertIsNotNone(to_request_unit(inpaint, _source_image(), True, inpainting=True))
        self.assertIsNone(to_request_unit(inpaint, _source_image(), True, inpainting=False))
        self.assertIsNone(to_request_unit(inpaint, _source_image(), False, inpainting=False))
        self.assertIsNotNone(to_request_unit(_saved_unit(), _source_image(), True, inpainting=False))

    def test_load_request_units_skips_inpainting_units_outside_inpainting(self) -> None:
        """Outside inpainting, the other units still load."""
        cache = self.cache
        cache.set(Cache.CONTROLNET_ARGS_0_COMFYUI, _saved_unit(preprocessor='InpaintPreprocessor').to_json())
        cache.set(Cache.CONTROLNET_ARGS_1_COMFYUI, _saved_unit().to_json())
        keys = [Cache.CONTROLNET_ARGS_0_COMFYUI, Cache.CONTROLNET_ARGS_1_COMFYUI]
        units = load_request_units(self.cache, keys, _source_image(), True, inpainting=False)
        self.assertEqual([unit.preprocessor.typedef.name for unit in units if unit.preprocessor is not None],
                         ['canny'])
        self.assertEqual(len(load_request_units(self.cache, keys, _source_image(), True, inpainting=True)), 2)

    def test_count_enabled_units(self) -> None:
        """Only parseable units with `enabled` set are counted, and enabled inpainting units count as skipped outside
        inpainting."""
        on = SavedControlNetUnit(True, '', ControlNetUnit()).to_json()
        off = SavedControlNetUnit(False, '', ControlNetUnit()).to_json()
        inpaint_on = _saved_unit(preprocessor='inpaint_only').to_json()
        inpaint_off_unit = _saved_unit(preprocessor='inpaint_only')
        inpaint_off_unit.enabled = False
        inpaint_off = inpaint_off_unit.to_json()
        self.assertEqual(count_enabled_units([on, off, on, 'not json', '']), (2, 0))
        self.assertEqual(count_enabled_units([]), (0, 0))
        self.assertEqual(count_enabled_units([on, inpaint_on, inpaint_off]), (2, 0))
        self.assertEqual(count_enabled_units([on, inpaint_on, inpaint_off], inpainting=False), (2, 1))

    def test_skip_reason(self) -> None:
        """A unit is skipped while off, while it needs the mask outside inpainting, or with no usable model."""
        off = _saved_unit()
        off.enabled = False
        self.assertEqual(skip_reason(off), SKIP_OFF)
        inpaint = _saved_unit(preprocessor='InpaintPreprocessor')
        self.assertEqual(skip_reason(inpaint, inpainting=False), SKIP_NEEDS_MASK)
        self.assertIsNone(skip_reason(inpaint, inpainting=True))
        self.assertEqual(skip_reason(_saved_unit(model=False)), SKIP_NO_MODEL)
        self.assertIsNone(skip_reason(_saved_unit(model=False, model_free=True)))
        self.assertIsNone(skip_reason(_saved_unit(image_string='/no/such/image.png')))

    def test_override_sets_only_its_unit(self) -> None:
        """An override changes the request unit loaded from its key, after skipped units, and leaves `Cache` as it
        was."""
        cache = self.cache
        keys = [Cache.CONTROLNET_ARGS_0_COMFYUI, Cache.CONTROLNET_ARGS_1_COMFYUI, Cache.CONTROLNET_ARGS_2_COMFYUI]
        cache.set(keys[0], _saved_unit(preprocessor='InpaintPreprocessor').to_json())
        cache.set(keys[1], _saved_unit().to_json())
        cache.set(keys[2], _saved_unit().to_json())
        saved_before = [cache.get(key) for key in keys]
        for override, expected in ((UnitOverride(ControlNetTarget(keys[2], 'control_strength'), 0.4),
                                    [(1.0, 100), (0.4, 100)]),
                                   (UnitOverride(ControlNetTarget(keys[1], 'threshold_a', True), 30),
                                    [(1.0, 30), (1.0, 100)])):
            units = load_request_units(cache, keys, _source_image(), True, inpainting=False, override=override)
            self.assertEqual([(unit.control_strength, unit.preprocessor.parameter_values['threshold_a'])
                              for unit in units if unit.preprocessor is not None], expected)
        self.assertEqual([cache.get(key) for key in keys], saved_before)

    def test_override_of_a_missing_parameter_raises(self) -> None:
        """An override naming a preprocessor parameter its unit doesn't have raises, as does one with no
        preprocessor."""
        self.cache.set(Cache.CONTROLNET_ARGS_0_COMFYUI, _saved_unit().to_json())
        override = UnitOverride(ControlNetTarget(Cache.CONTROLNET_ARGS_0_COMFYUI, 'low_threshold', True), 30)
        with self.assertRaises(ValueError):
            load_request_units(self.cache, [Cache.CONTROLNET_ARGS_0_COMFYUI], _source_image(), True, override=override)
        with self.assertRaises(ValueError):
            override.apply(SavedControlNetUnit(True, '', ControlNetUnit()))
