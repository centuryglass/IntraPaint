"""Tests the test variations popup's fields, limit and Enter handling without opening it."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from src.config.cache import Cache
from src.controller.image_generation.variation_sweep import MAX_SWEEP_IMAGES
from src.ui.modal.variation_sweep_modal import DEFAULT_VALUE_COUNT, VariationSweepModal
from test.base_test_case import IntraPaintTestCase

TEST_SEED = 1234


class VariationSweepModalTest(IntraPaintTestCase):
    """Tests the popup's defaults, the run it describes, the image limit and Enter."""

    def _modal(self, key: str = Cache.GUIDANCE_SCALE, label: str = 'CFG scale', seed: int | str = TEST_SEED
               ) -> VariationSweepModal:
        return VariationSweepModal(Cache(), key, label, seed)

    def test_defaults_cover_the_config_range(self) -> None:
        """The range defaults to the setting's full range, with one image per value."""
        minimum, maximum, _step = Cache().get_range(Cache.GUIDANCE_SCALE)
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
