"""Tests the hardware warnings `fit_messages` gives each verdict, and the memory sizes they name."""
from intrapaint.controller.image_generation.backend_install.install_manifest import ModelBase, load_install_manifest
from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason, FitVerdict
from intrapaint.ui.window.generator_setup.fit_messages import add_page_message, plan_page_message, sold_size
from test.base_test_case import IntraPaintTestCase

SLOW_REASONS = (FitReason.CPU, FitReason.INTEGRATED_GPU, FitReason.LOW_VRAM)


class FitMessagesTest(IntraPaintTestCase):
    """Reads messages for verdicts against the bundled manifest's thresholds."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.model_bases = load_install_manifest().model_bases

    def _verdict(self, level: FitLevel, *reasons: FitReason) -> FitVerdict:
        return FitVerdict(level, reasons, self.model_bases[ModelBase.SD15])

    def test_fine_has_no_message(self) -> None:
        """A fine verdict warns on neither page."""
        verdict = self._verdict(FitLevel.FINE)
        self.assertIsNone(plan_page_message(verdict))
        self.assertEqual(add_page_message(verdict), '')

    def test_slow_reasons(self) -> None:
        """Each slow reason has its own plan page message, and none on the add page."""
        expected = {
            FitReason.CPU: ('Generation will be very slow', 'On the CPU, each image can take minutes.'),
            FitReason.INTEGRATED_GPU: ('Generation will be slow',
                                       'Integrated graphics are much slower than a separate graphics card.'),
            FitReason.LOW_VRAM: ('Generation will be slow', 'This graphics card has less than 4\u00a0GB of memory, so '
                                                            'models may not fit on it.'),
        }
        for reason in SLOW_REASONS:
            with self.subTest(reason=reason):
                verdict = self._verdict(FitLevel.SLOW, reason)
                self.assertEqual(plan_page_message(verdict), expected[reason])
                self.assertEqual(add_page_message(verdict), '')

    def test_low_ram_wins(self) -> None:
        """Low RAM gives the same messages alone and with any slow reason."""
        for reasons in ((), *((reason,) for reason in SLOW_REASONS)):
            with self.subTest(reasons=reasons):
                verdict = self._verdict(FitLevel.NOT_ENOUGH_MEMORY, *reasons, FitReason.LOW_RAM)
                self.assertEqual(plan_page_message(verdict),
                                 ('This computer may not have enough memory',
                                  'ComfyUI needs about 8\u00a0GB of RAM. With less, it can fail to load a model or '
                                  'crash.'))
                self.assertEqual(add_page_message(verdict),
                                 'This computer may not have enough memory to run it. ComfyUI needs about 8\u00a0GB '
                                 'of RAM.')

    def test_sold_sizes(self) -> None:
        """Every bundled threshold is named by the size memory is sold in."""
        sizes = {base: (sold_size(requirements.min_reported_ram_gib), sold_size(requirements.fast_reported_vram_gib))
                 for base, requirements in self.model_bases.items()}
        self.assertEqual(sizes, {ModelBase.SD15: ('8\u00a0GB', '4\u00a0GB'),
                                 ModelBase.SDXL: ('16\u00a0GB', '8\u00a0GB')})
        self.assertEqual(sold_size(8), '8\u00a0GB')
