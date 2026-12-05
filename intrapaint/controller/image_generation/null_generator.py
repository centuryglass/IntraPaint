"""Represents the option to run IntraPaint without an image generator."""
from typing import Optional, Any

from PySide6.QtCore import SignalInstance
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.panel.generators.generator_panel import GeneratorPanel
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.shared_constants import RESOURCES_DIR

# The QCoreApplication.translate context for strings in this file
TR_ID = 'controller.image_generation.null_generator'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


NULL_GENERATOR_NAME = _tr('No image generator')
NULL_GENERATOR_DESCRIPTION = _tr('<p>IntraPaint does not need an image generator to function.  If you don\'t want to '
                                 'set up an image generator, you can still use it like any other image editor.')
NULL_GENERATOR_SETUP = _tr('This option has no setup requirements.')
NULL_GENERATOR_PREVIEW_IMAGE = f'{RESOURCES_DIR}/generator_preview/none.png'


class NullGenerator(ImageGenerator):
    """Represents the option to run IntraPaint without an image generator."""

    def generate(self, status_signal: SignalInstance, source_image: QImage,
                 mask_image: Optional[QImage] = None) -> None:
        """No-op, NullGenerator does not generate images."""

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig) -> None:
        super().__init__(window, image_stack, app_state, cache, app_config)
        self._preview = QImage(NULL_GENERATOR_PREVIEW_IMAGE)

    def get_display_name(self) -> str:
        """Returns a display name identifying the generator."""
        return NULL_GENERATOR_NAME

    def get_description(self) -> str:
        """Returns an extended description of this generator."""
        return NULL_GENERATOR_DESCRIPTION

    def get_preview_image(self) -> QImage:
        """Returns a preview image for this generator."""
        return self._preview

    def get_setup_text(self) -> str:
        """Returns a rich text description of how to set up this generator."""
        return NULL_GENERATOR_SETUP

    def is_available(self) -> bool:
        """Returns whether the generator is supported on the current system."""
        return True

    def configure_or_connect(self) -> bool:
        """Handles any required steps necessary to configure the generator, install required components, and/or
           connect to required external services, returning whether the process completed correctly."""
        return True

    def disconnect_or_disable(self) -> None:
        """No-op (there's nothing to disconnect/disable)."""

    def get_control_panel(self) -> Optional[GeneratorPanel]:
        """Returns a widget with inputs for controlling this generator."""
        return None

    # All settings methods are no-op:

    def init_settings(self, settings_modal: SettingsModal) -> None:
        pass

    def refresh_settings(self, settings_modal: SettingsModal) -> None:
        pass

    def update_settings(self, changed_settings: dict[str, Any]) -> None:
        pass

    def unload_settings(self, settings_modal: SettingsModal) -> None:
        pass
