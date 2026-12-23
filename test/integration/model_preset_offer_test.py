"""Tests that `AppController.start_app` holds a model preset offer queued during startup until startup is over."""
from unittest import mock

from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.controller.autosave_controller import AutosaveController
from intrapaint.controller.image_generation import model_presets
from test.base_test_case import IntraPaintTestCase
from test.integration.app_harness import AppHarness

PRESET_CHECKPOINT = 'DreamShaper8_LCM.safetensors'


class ModelPresetOfferIntegrationTest(IntraPaintTestCase):
    """Covers an offer queued while the controller is built, as a generator that connects then does."""

    def test_offer_waits_for_startup_to_finish(self) -> None:
        """Events handled while the recovery question is open don't make the offer. The application's event loop
        does."""
        harness = AppHarness(self)
        self.cache.update_options(Cache.SD_MODEL, [PRESET_CHECKPOINT])
        generators = harness.controller._generators.generators  # pylint: disable=protected-access
        generators.sd_comfyui.preset_offers.queue()
        with mock.patch.object(model_presets, 'offer_model_preset') as offer:

            def _offer_recovery() -> bool:
                harness.settle()
                offer.assert_not_called()
                return False

            with mock.patch.object(AutosaveController, 'offer_recovery', side_effect=_offer_recovery) as recovery, \
                    mock.patch.object(QApplication, 'exec', side_effect=harness.settle):
                harness.controller.start_app()
            recovery.assert_called_once()
            offer.assert_called_once()
            self.assertEqual(offer.call_args.args[2], PRESET_CHECKPOINT)
            # The mocks hold the controller through a recorded call and a closure:
            offer.reset_mock()
            recovery.side_effect = None
