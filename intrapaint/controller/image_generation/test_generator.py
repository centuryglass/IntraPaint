"""Mock generator for testing and development."""
from typing import Optional, Any

from PySide6.QtCore import SignalInstance
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.image.filter.blur import BlurFilter, MODE_GAUSSIAN
from intrapaint.image.filter.brightness_contrast import BrightnessContrastFilter
from intrapaint.image.filter.posterize import PosterizeFilter
from intrapaint.image.filter.rgb_color_balance import RGBColorBalanceFilter
from intrapaint.image.filter.sharpen import SharpenFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.panel.generators.testing_panel import TestControlPanel
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.shared_constants import RESOURCES_DIR, EDIT_MODE_TXT2IMG

# The QCoreApplication.translate context for strings in this file
TR_ID = 'controller.image_generation.test_generator'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TEST_GENERATOR_NAME = _tr('Test/development image generator')
TEST_GENERATOR_DESCRIPTION = _tr('Mock image generator, for testing and development')
TEST_GENERATOR_SETUP = _tr('No setup required.')


class TestGenerator(ImageGenerator):
    """Mock generator for testing and development."""

    __test__ = False  # Prevent pytest from trying to collect this as a test class (its name matches Test*).

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig) -> None:
        super().__init__(window, image_stack, app_state, cache, app_config)
        self._control_panel: Optional[TestControlPanel] = None
        self._test_image = QImage(f'{RESOURCES_DIR}/icons/app_icon.png').convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied)

    def get_display_name(self) -> str:
        """Returns a display name identifying the generator."""
        return TEST_GENERATOR_NAME

    def get_description(self) -> str:
        """Returns an extended description of this generator."""
        return TEST_GENERATOR_DESCRIPTION

    def get_preview_image(self) -> QImage:
        """Returns a preview image for this generator."""
        return QImage()

    def get_setup_text(self) -> str:
        """Returns a rich text description of how to set up this generator."""
        return TEST_GENERATOR_SETUP

    def is_available(self) -> bool:
        """Returns whether the generator is supported on the current system."""
        return True

    def configure_or_connect(self) -> bool:
        """Handles any required steps necessary to configure the generator, install required components, and/or
           connect to required external services, returning whether the process completed correctly."""
        return True

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a widget with inputs for controlling this generator."""
        if self._control_panel is None:
            self._control_panel = TestControlPanel(self._cache(), self._app_config())
            self._control_panel.generate_signal.connect(self.start_and_manage_image_generation)
        return self._control_panel

    def generate(self,
                 status_signal: SignalInstance,
                 source_image: QImage,
                 mask_image: Optional[QImage] = None) -> None:
        """Generates new images. Image size, image count, prompts, etc. should be loaded from AppConfig as needed.
        Implementations should call self._cache_generated_image to pass back each generated image.

        Parameters
        ----------
        status_signal : SignalInstance[dict]
            Signal to emit when status updates are available. Expected keys are 'seed' and 'progress'.
        source_image : QImage, optional
            Image used as a basis for the edited image. TestGenerator will just run this through the available
            intrapaint.image.filter classes to generate new images.
        mask_image : QImage, optional
            Mask marking edited image region.
        """
        cache = self._cache()
        edit_mode = cache.get(Cache.EDIT_MODE)
        if edit_mode == EDIT_MODE_TXT2IMG or source_image is None:
            source_image = self._test_image.scaled(cache.get(Cache.GENERATION_SIZE))

        # Create mock generated images using all available filters:
        blur_image = BlurFilter.blur(source_image, MODE_GAUSSIAN, 5)
        self._cache_generated_image(blur_image, 0)
        brightened_image = BrightnessContrastFilter.brightness_contrast_filter(source_image, 10.0, 10.0)
        self._cache_generated_image(brightened_image, 1)
        posterized_image = PosterizeFilter.posterize(source_image, 2)
        self._cache_generated_image(posterized_image, 2)
        recolored_image = RGBColorBalanceFilter.color_balance(source_image, 10.0, 1.0, 1.0, 1.0)
        self._cache_generated_image(recolored_image, 3)
        sharpened_image = SharpenFilter.sharpen(source_image, 5.0)
        self._cache_generated_image(sharpened_image, 4)

    def disconnect_or_disable(self) -> None:
        """No-op (there's nothing to disconnect/disable)."""

    def init_settings(self, settings_modal: SettingsModal) -> None:
        """No-op: no settings to initialize."""

    def refresh_settings(self, settings_modal: SettingsModal) -> None:
        """No-op: no settings to refresh."""

    def update_settings(self, changed_settings: dict[str, Any]) -> None:
        """No-op: no settings to update."""

    def unload_settings(self, settings_modal: SettingsModal) -> None:
        """No-op: no settings to unload."""
