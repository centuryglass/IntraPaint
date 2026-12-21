"""Interface for providing image generation capabilities."""
import logging
from abc import ABC, abstractmethod
from typing import Optional, Any

from PySide6.QtCore import QSize, Signal, QTimer, QObject, SignalInstance
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.generation_session import GenerateAction, GenerationSession
from intrapaint.controller.image_generation.result_patch import ResultLayers
from intrapaint.controller.image_generation.variation_sweep import VariationSweep
from intrapaint.image.layers.canvas_ops import scale_all_layers
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.command import CommandSet
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from intrapaint.util.shared_text import PIL_SCALING_MODES
from intrapaint.util.visual.image_utils import flatten_onto_color
from intrapaint.util.visual.pil_image_utils import pil_image_scaling

logger = logging.getLogger(__name__)


# Color that transparent generation area pixels are flattened onto before reaching a backend. Backends otherwise pick
# their own backdrop (white for the WebUI, whatever RGB is stored under the alpha for ComfyUI).
GENERATION_BACKDROP_COLOR = QColor(128, 128, 128)


class ImageGenerator(CommandSet, ABC):
    """Interface for providing image generation capabilities.

    A generator's menu commands are in the menus only while it is active.
    """

    # Used to emit additional information when anything goes wrong with an active generator.

    def __init__(self, window: MainWindow, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig, key_config: KeyConfig) -> None:
        super().__init__(app_state, key_config)
        # Held weakly, since a subclass can connect to these configs:
        self._cache = ConfigRef(cache)
        self._app_config = ConfigRef(app_config)
        self._window = window
        self._image_stack = image_stack

        class _SignalObject(QObject):
            status_signal = Signal(str)
        self._signal_object = _SignalObject()
        self._connection_error = ''

    @property
    def _session(self) -> GenerationSession:
        return self._window.generation_session

    @property
    def status_signal(self) -> SignalInstance:
        """Used to emit additional information when anything goes wrong with an active generator."""
        return self._signal_object.status_signal

    @property
    def connection_error(self) -> str:
        """Why the last `is_available` or `configure_or_connect` call failed, or '' if it didn't or the generator
        gives no reason."""
        return self._connection_error

    @abstractmethod
    def get_display_name(self) -> str:
        """Returns a display name identifying the generator."""

    @abstractmethod
    def get_description(self) -> str:
        """Returns a one-line, plain text description of this generator."""

    @abstractmethod
    def is_available(self) -> bool:
        """Returns whether the generator is supported on the current system."""


    @abstractmethod
    def configure_or_connect(self) -> bool:
        """Handles any required steps necessary to configure the generator, install required components, and/or
           connect to required external services, returning whether the process completed correctly."""

    def get_controlnet_panel(self) -> Optional[QWidget]:
        """Returns the panel the main window's ControlNet dock shows, or None if the generator has no ControlNet."""
        return None

    @abstractmethod
    def disconnect_or_disable(self) -> None:
        """Closes any connections, unloads models, or otherwise turns off this generator."""

    @abstractmethod
    def init_settings(self, settings_modal: SettingsModal) -> None:
        """Updates a settings modal to add settings relevant to this generator."""

    @abstractmethod
    def refresh_settings(self, settings_modal: SettingsModal) -> None:
        """Reloads current values for this generator's settings, and updates them in the settings modal."""

    @abstractmethod
    def update_settings(self, changed_settings: dict[str, Any]) -> None:
        """Applies any changed settings from a SettingsModal that are relevant to the image generator and require
           special handling."""

    @abstractmethod
    def unload_settings(self, settings_modal: SettingsModal) -> None:
        """Unloads this generator's settings from the settings modal."""

    @abstractmethod
    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a widget with inputs for controlling this generator."""

    def upscale(self, new_size: QSize) -> bool:
        """Optionally upscale using a custom upscaler, returning whether upscaling was attempted."""
        upscale_mode = self._cache().get(Cache.SCALING_MODE)
        if upscale_mode in PIL_SCALING_MODES:
            scale_all_layers(self._image_stack, new_size.width(), new_size.height(), PIL_SCALING_MODES[upscale_mode])
        else:
            scale_all_layers(self._image_stack, new_size.width(), new_size.height())
        return True


    @abstractmethod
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
        source_image : QImage
            Image to potentially use as a basis for the created or edited image.  This will be ignored if the editing
            mode is text-to-image and there are no ControlNet units using the generation area.
        mask_image : QImage, optional
            Mask marking the edited image region.
        """

    def get_generation_inputs(self) -> tuple[QImage, Optional[QImage]]:
        """Returns the image and inpainting mask that image generation passes to `generate`.

        Both are taken from the generation area and scaled to the generation resolution. The image is flattened onto
        `GENERATION_BACKDROP_COLOR`, so it has no transparency. The mask is None outside of inpainting mode.
        """
        cache = self._cache()
        generation_resolution = cache.get(Cache.GENERATION_SIZE)
        image = flatten_onto_color(self._image_stack.qimage_generation_area_content(), GENERATION_BACKDROP_COLOR)
        if image.size() != generation_resolution:
            image = pil_image_scaling(self._app_config(), image, generation_resolution)
        if cache.get(Cache.EDIT_MODE) != EDIT_MODE_INPAINT:
            return image, None
        mask = self._image_stack.selection_layer.mask_image
        if mask.size() != generation_resolution:
            mask = pil_image_scaling(self._app_config(), mask, generation_resolution)
        return image, mask

    def start_and_manage_image_generation(self) -> None:
        """Start inpainting/image editing based on the current state of the UI."""
        self._start_generation(self.generate)

    def _start_generation(self, action: GenerateAction, variation: Optional[VariationSweep] = None) -> None:
        """Runs `action` through the session on the current generation inputs. `variation` is the test variations
        run `action` performs, if any."""
        if self._session.generating:
            logger.error('Caught and ignored duplicate image generation request.')
            return
        image, mask = self.get_generation_inputs()
        paste_mask = self.get_paste_mask() if mask is not None else None
        blend_estimate = self.get_blend_estimate(mask) if mask is not None else None
        source_alpha = self._source_alpha(image.size()) if mask is not None else None
        self._session.generate(action, image, mask, paste_mask, blend_estimate, source_alpha, variation)

    def _source_alpha(self, size: QSize) -> QImage:
        """Returns the generation area content's transparency, scaled to `size`, before it was flattened."""
        content = self._image_stack.qimage_generation_area_content()
        return pil_image_scaling(self._app_config(), content, size) if content.size() != size else content

    def get_blend_estimate(self, mask: QImage) -> Optional[QImage]:  # pylint: disable=unused-argument,useless-return
        """Returns an estimate of the weight the backend gives generated content in its result, as the alpha of an
        image the size of `mask`, or None if the generator has none. See `make_result_patch`."""
        return None

    def get_paste_mask(self) -> QImage:
        """Returns the generation-area mask whose alpha clips a generated image when it is applied.

        Generators whose backend blends results through a blurred mask override this to cover the blur's reach.
        """
        return self._image_stack.selection_layer.mask_image

    def _load_generated_image_for_selection(self, index: int) -> None:
        """Shows the generated image at `index` once it arrives. Backends route extra results here by index."""
        self._session.deliver_result(index)

    def _cache_generated_image(self, image: QImage, index: int, layers: Optional[ResultLayers] = None,
                               full_crop: Optional[QImage] = None) -> None:
        """Stores a generated image at `index` and shows it once it arrives. Safe on any thread.

        Backends that report the unblended output and blend mask of an inpainting result pass them as `layers`.
        Generators that crop a limited-context inpaint pass the generated crop, before scaling it to fit, as
        `full_crop`.
        """
        self._session.store_result(image, index, layers, full_crop)
        # Load in main thread:
        QTimer.singleShot(0, self._session, lambda: self._load_generated_image_for_selection(index))
