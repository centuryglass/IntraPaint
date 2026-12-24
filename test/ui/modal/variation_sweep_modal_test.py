"""Tests the test variations popups' fields, limit and Enter handling without opening them."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel
from sd_backend_client import ControlNetModel, ControlNetPreprocessor, ControlNetUnit, ParameterDef, PreprocessorParams

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.variation_sweep import MAX_SWEEP_IMAGES, ControlNetTarget
from intrapaint.ui.modal.variation_sweep_modal import DEFAULT_VALUE_COUNT, DESCRIPTION_MODEL_LOADING, OPTION_OFF, \
    OPTION_ON, OptionSweepModal, SweepPopup, VariationSweepModal, parameter_popup, variation_popup
from intrapaint.ui.panel.controlnet_panel import unit_sweep_parameter
from test.base_test_case import IntraPaintTestCase

TEST_SEED = 1234


class VariationSweepModalTest(IntraPaintTestCase):
    """Tests the popup's defaults, the run it describes, the image limit and Enter."""

    def _modal(self, key: str = Cache.GUIDANCE_SCALE, label: str = 'CFG scale', seed: int | str = TEST_SEED
               ) -> VariationSweepModal:
        modal = variation_popup(self.cache, key, label, seed)
        assert isinstance(modal, VariationSweepModal)
        return modal

    def test_defaults_cover_the_config_range(self) -> None:
        """The range defaults to the setting's full range, with one image per value."""
        minimum, maximum, _step = self.cache.get_range(Cache.GUIDANCE_SCALE)
        sweep = self._modal().sweep()
        assert sweep is not None
        self.assertEqual(sweep.values[0], minimum)
        self.assertEqual(sweep.values[-1], maximum)
        self.assertEqual(len(sweep.values), DEFAULT_VALUE_COUNT)
        self.assertEqual(sweep.images_per_value, 1)
        self.assertEqual(sweep.seed, TEST_SEED)
        self.assertEqual(sweep.key, Cache.GUIDANCE_SCALE)

    def test_shrinking_the_dialog_keeps_the_fields_apart(self) -> None:
        """Shrinking the dialog as far as it goes leaves every field at full size, with a gap between rows."""
        for key, label in ((Cache.GUIDANCE_SCALE, 'CFG scale'), (Cache.SAMPLING_STEPS, 'Steps')):
            modal = self._modal(key, label)
            modal.show()
            modal.resize(1, 1)
            modal.layout().activate()
            fields = modal.range_fields()
            for field in fields:
                self.assertGreaterEqual(field.width(), field.sizeHint().width())
                self.assertGreaterEqual(field.height(), field.sizeHint().height())
            for upper, lower in zip(fields, fields[1:]):
                self.assertGreater(lower.geometry().top(), upper.geometry().bottom() + 1)
            modal.close()

    def test_fields_set_the_run(self) -> None:
        """The run tests the values the fields give, and the Generate button names the image count."""
        modal = self._modal(Cache.SAMPLING_STEPS, 'Steps')
        modal.set_range(10, 30, 3, 2)
        sweep = modal.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, (10, 20, 30))
        self.assertEqual(sweep.image_count, 6)
        self.assertTrue(modal.generate_button_enabled)
        self.assertIn('6', modal._footer.confirm_button.text())  # pylint: disable=protected-access

    def test_random_seed_is_resolved_once(self) -> None:
        """A seed of -1 becomes one fixed seed, shared by every run the popup describes."""
        modal = self._modal(seed='-1')
        self.assertGreaterEqual(modal.seed, 0)
        first, second = modal.sweep(), modal.sweep()
        assert first is not None and second is not None
        self.assertEqual(first.seed, modal.seed)
        self.assertEqual(second.seed, modal.seed)

    def test_refuses_a_run_over_the_limit(self) -> None:
        """A run of more than `MAX_SWEEP_IMAGES` images can't be generated or accepted."""
        modal = self._modal(Cache.SAMPLING_STEPS, 'Steps')
        modal.set_range(1, 150, 10, MAX_SWEEP_IMAGES // 10 + 1)
        self.assertIsNone(modal.sweep())
        self.assertFalse(modal.generate_button_enabled)
        modal._accept_sweep()  # pylint: disable=protected-access
        self.assertNotEqual(modal.result(), VariationSweepModal.DialogCode.Accepted)
        modal.set_range(1, 150, 10, MAX_SWEEP_IMAGES // 10)
        self.assertTrue(modal.generate_button_enabled)

    def test_enter_in_a_range_field_does_not_start_the_run(self) -> None:
        """Pressing Enter in any range field leaves the popup open and the run unstarted.

        The popup is shown, since a dialog only presses a default button that is visible.
        """
        modal = self._modal()
        modal.show()
        accepted: list[bool] = []
        modal.accepted.connect(lambda: accepted.append(True))
        for field in modal.range_fields():
            field.setFocus()
            for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(accepted, [])
        self.assertTrue(modal.isVisible())
        self.assertNotEqual(modal.result(), VariationSweepModal.DialogCode.Accepted)
        modal.hide()

    def test_generate_button_accepts(self) -> None:
        """The Generate button is what accepts the popup."""
        modal = self._modal()
        modal._footer.confirm_button.click()  # pylint: disable=protected-access
        self.assertEqual(modal.result(), VariationSweepModal.DialogCode.Accepted)


SAMPLERS = ['Euler a', 'DPM++ 2M', 'DDIM', 'LMS']


class OptionSweepModalTest(IntraPaintTestCase):
    """Tests the dropdown popup's checkboxes, the run they describe, the image limit and Enter."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.update_options(Cache.SAMPLING_METHOD, SAMPLERS)
        self.cache.set(Cache.SAMPLING_METHOD, 'DDIM')

    def _modal(self, key: str = Cache.SAMPLING_METHOD, label: str = 'Sampling method') -> OptionSweepModal:
        modal = variation_popup(self.cache, key, label, TEST_SEED)
        assert isinstance(modal, OptionSweepModal)
        return modal

    def test_variation_popup_picks_by_setting(self) -> None:
        """A dropdown setting gets the option popup, and a numeric one the range popup."""
        self.assertIsInstance(variation_popup(self.cache, Cache.SAMPLING_METHOD, 'Sampling method', TEST_SEED),
                              OptionSweepModal)
        self.assertIsInstance(variation_popup(self.cache, Cache.GUIDANCE_SCALE, 'CFG scale', TEST_SEED),
                              VariationSweepModal)

    def test_lists_every_option_with_the_current_one_checked(self) -> None:
        """Every option is listed in order, and only the current value starts checked."""
        modal = self._modal()
        self.assertEqual([box.text() for box in modal.option_boxes()], SAMPLERS)
        self.assertEqual([box.isChecked() for box in modal.option_boxes()], [False, False, True, False])
        sweep = modal.sweep()
        assert sweep is not None
        self.assertEqual((sweep.key, sweep.values, sweep.images_per_value, sweep.seed),
                         (Cache.SAMPLING_METHOD, ('DDIM',), 1, TEST_SEED))

    def test_translated_options_show_their_display_text(self) -> None:
        """Each checkbox shows the option as the dropdown does, and the run holds the untranslated option."""
        modal = self._modal(Cache.MASKED_CONTENT, 'Masked content')
        self.assertEqual([box.text() for box in modal.option_boxes()],
                         [self.cache.get_option_display(Cache.MASKED_CONTENT, option)
                          for option in self.cache.get_options(Cache.MASKED_CONTENT)])
        modal.set_checked(['fill', 'latent nothing'])
        sweep = modal.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, ('fill', 'latent nothing'))

    def test_model_popup_warns_about_loading(self) -> None:
        """Only the model's popup has the load time note, and a model name's & is shown as typed."""
        self.cache.update_options(Cache.SD_MODEL, ['a&b.safetensors', 'c.safetensors'])
        self.cache.set(Cache.SD_MODEL, 'c.safetensors')
        modal = self._modal(Cache.SD_MODEL, 'Model')
        self.assertIn(DESCRIPTION_MODEL_LOADING, [label.text() for label in modal.findChildren(QLabel)])
        self.assertEqual([box.text() for box in modal.option_boxes()], ['a&&b.safetensors', 'c.safetensors'])
        modal.set_checked(['a&b.safetensors', 'c.safetensors'])
        sweep = modal.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, ('a&b.safetensors', 'c.safetensors'))
        sampler_modal = self._modal()
        self.assertNotIn(DESCRIPTION_MODEL_LOADING, [label.text() for label in sampler_modal.findChildren(QLabel)])

    def test_only_checked_options_run_in_option_order(self) -> None:
        """The run tests the checked options in option order, and Generate names the image count."""
        modal = self._modal()
        modal.set_checked(['LMS', 'Euler a'], 3)
        sweep = modal.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, ('Euler a', 'LMS'))
        self.assertEqual(sweep.image_count, 6)
        self.assertTrue(modal.generate_button_enabled)
        self.assertIn('6', modal._footer.confirm_button.text())  # pylint: disable=protected-access

    def test_no_checked_options_disables_generate(self) -> None:
        """With every option unchecked there is no run to start."""
        modal = self._modal()
        modal.set_checked([])
        self.assertIsNone(modal.sweep())
        self.assertFalse(modal.generate_button_enabled)
        modal._accept_sweep()  # pylint: disable=protected-access
        self.assertNotEqual(modal.result(), OptionSweepModal.DialogCode.Accepted)

    def test_refuses_a_run_over_the_limit(self) -> None:
        """A run of more than `MAX_SWEEP_IMAGES` images can't be generated."""
        modal = self._modal()
        modal.set_checked(SAMPLERS, MAX_SWEEP_IMAGES // len(SAMPLERS) + 1)
        self.assertIsNone(modal.sweep())
        self.assertFalse(modal.generate_button_enabled)
        modal.set_checked(SAMPLERS, MAX_SWEEP_IMAGES // len(SAMPLERS))
        self.assertTrue(modal.generate_button_enabled)

    def test_enter_on_a_checkbox_does_not_start_the_run(self) -> None:
        """Pressing Enter with focus on a checkbox or the image count leaves the popup open and the run unstarted."""
        modal = self._modal()
        modal.show()
        accepted: list[bool] = []
        modal.accepted.connect(lambda: accepted.append(True))
        for field in [*modal.option_boxes(), modal.images_box]:
            field.setFocus()
            for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(accepted, [])
        self.assertTrue(modal.isVisible())
        modal.hide()


UNIT_KEY = Cache.CONTROLNET_ARGS_1_COMFYUI
MODES = ['fast', 'balanced', 'precise']


def _unit() -> ControlNetUnit:
    """Returns a unit with steps 0.2-0.7 and a preprocessor with each kind of parameter."""
    typedef = ControlNetPreprocessor(name='lineart', parameters=[
        ParameterDef(key='low_threshold', default_value=100, min_val=0, max_val=255, step_val=1),
        ParameterDef(key='mode', default_value='balanced', option_list=MODES),
        ParameterDef(key='invert', default_value=False),
        ParameterDef(key='gamma', default_value=1.0)])
    return ControlNetUnit(preprocessor=PreprocessorParams(typedef=typedef, parameter_values={'invert': True}),
                          model=ControlNetModel('control_lineart'), control_start=0.2, control_end=0.7)


class ControlNetSweepPopupTest(IntraPaintTestCase):
    """Tests the popups for a ControlNet unit's weight, step range and preprocessor parameters."""

    def _popup(self, field: str, preprocessor_parameter: bool = False) -> SweepPopup:
        target = ControlNetTarget(UNIT_KEY, field, preprocessor_parameter)
        sweep_parameter = unit_sweep_parameter(_unit(), target)
        assert sweep_parameter is not None
        parameter, value = sweep_parameter
        return parameter_popup(target, parameter, value, f'ControlNet 2 {field}', TEST_SEED)

    def _range_popup(self, field: str, preprocessor_parameter: bool = False) -> VariationSweepModal:
        popup = self._popup(field, preprocessor_parameter)
        assert isinstance(popup, VariationSweepModal)
        return popup

    def _option_popup(self, field: str) -> OptionSweepModal:
        popup = self._popup(field, True)
        assert isinstance(popup, OptionSweepModal)
        return popup

    def test_weight_covers_its_range_on_the_unit(self) -> None:
        """The weight popup offers the field's full range, and its run targets the unit's weight."""
        sweep = self._range_popup('control_strength').sweep()
        assert sweep is not None
        self.assertEqual((sweep.values[0], sweep.values[-1]), (0.0, 2.0))
        self.assertEqual((sweep.key, sweep.controlnet), (UNIT_KEY, ControlNetTarget(UNIT_KEY, 'control_strength')))
        self.assertEqual(sweep.caption(0.5), 'ControlNet 2 control_strength 0.5')

    def test_step_range_is_limited_by_the_other_bound(self) -> None:
        """Start's range ends at the unit's end, and end's range starts at the unit's start."""
        start = self._range_popup('control_start')
        start.set_range(0.0, 1.0, 3)
        sweep = start.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, (0.0, 0.35, 0.7))
        end = self._range_popup('control_end')
        end.set_range(0.0, 1.0, 3)
        sweep = end.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, (0.2, 0.6, 1.0))

    def test_numeric_parameter_takes_its_range_and_step(self) -> None:
        """A bounded int parameter offers its range and sweeps ints."""
        sweep = self._range_popup('low_threshold', True).sweep()
        assert sweep is not None
        self.assertEqual((sweep.values[0], sweep.values[-1]), (0, 255))
        self.assertTrue(all(isinstance(value, int) for value in sweep.values))
        self.assertEqual(sweep.controlnet, ControlNetTarget(UNIT_KEY, 'low_threshold', True))

    def test_option_parameter_lists_its_options(self) -> None:
        """A dropdown parameter lists its options with the current one checked, and its run captions them."""
        popup = self._option_popup('mode')
        self.assertEqual([box.text() for box in popup.option_boxes()], MODES)
        self.assertEqual([box.isChecked() for box in popup.option_boxes()], [False, True, False])
        popup.set_checked(['precise', 'fast'], 2)
        sweep = popup.sweep()
        assert sweep is not None
        self.assertEqual((sweep.values, sweep.image_count), (('fast', 'precise'), 4))
        self.assertEqual(sweep.caption('fast'), 'ControlNet 2 mode fast')

    def test_bool_parameter_lists_on_and_off(self) -> None:
        """A checkbox parameter lists On and Off with its value checked, and its run captions them the same way."""
        popup = self._option_popup('invert')
        self.assertEqual([box.text() for box in popup.option_boxes()], [OPTION_ON, OPTION_OFF])
        self.assertEqual([box.isChecked() for box in popup.option_boxes()], [True, False])
        popup.set_checked([False, True])
        sweep = popup.sweep()
        assert sweep is not None
        self.assertEqual(sweep.values, (True, False))
        self.assertEqual(sweep.caption(False), f'ControlNet 2 invert {OPTION_OFF}')

    def test_unbounded_parameter_has_no_popup(self) -> None:
        """An unbounded numeric parameter, or one the preprocessor lacks, can't be swept."""
        unit = _unit()
        for field in ('gamma', 'missing'):
            self.assertIsNone(unit_sweep_parameter(unit, ControlNetTarget(UNIT_KEY, field, True)), field)
        with self.assertRaises(ValueError):
            parameter_popup(ControlNetTarget(UNIT_KEY, 'gamma', True), ParameterDef(key='gamma', default_value=1.0),
                            1.0, 'ControlNet 2 gamma', TEST_SEED)

    def test_option_parameter_keeps_the_image_cap_and_enter_rules(self) -> None:
        """An option parameter's popup refuses a run over the limit, and Enter doesn't start a run."""
        popup = self._option_popup('mode')
        popup.set_checked(MODES, MAX_SWEEP_IMAGES // len(MODES) + 1)
        self.assertIsNone(popup.sweep())
        self.assertFalse(popup.generate_button_enabled)
        popup.set_checked(MODES, MAX_SWEEP_IMAGES // len(MODES))
        self.assertTrue(popup.generate_button_enabled)
        popup.show()
        accepted: list[bool] = []
        popup.accepted.connect(lambda: accepted.append(True))
        for field in [*popup.option_boxes(), popup.images_box]:
            field.setFocus()
            for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(accepted, [])
        self.assertTrue(popup.isVisible())
        popup.hide()
