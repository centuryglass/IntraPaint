"""Adjust image brightness/contrast."""
from typing import Callable, Optional
from PIL import Image, ImageEnhance
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage

from intrapaint.config.key_config import KeyConfig
from intrapaint.image.filter.filter import ImageFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.pil_image_utils import pil_image_to_qimage, qimage_to_pil_image
from intrapaint.util.parameter import Parameter, TYPE_FLOAT

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.filter.brightness_contrast'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


BRIGHTNESS_CONTRAST_FILTER_TITLE = _tr('Brightness/contrast')
BRIGHTNESS_CONTRAST_FILTER_DESCRIPTION = _tr('Adjust image brightness and contrast.')

BRIGHTNESS_LABEL = _tr('Brightness:')
CONTRAST_LABEL = _tr('Contrast')

# Contrast scales pixel values away from this gray, so each pixel's result is independent of the rest of the image.
CONTRAST_PIVOT = 128

ICON_PATH_BRIGHTNESS_CONTRAST_FILTER = f'{RESOURCES_DIR}/icons/filter/brightness_contrast_icon.svg'


class BrightnessContrastFilter(ImageFilter):
    """Filter used to adjust image brightness and contrast."""

    def __init__(self, image_stack: ImageStack) -> None:
        super().__init__(image_stack, ICON_PATH_BRIGHTNESS_CONTRAST_FILTER)

    def get_name(self) -> str:
        """Return the modal's title string."""
        return BRIGHTNESS_CONTRAST_FILTER_TITLE

    def get_modal_description(self) -> str:
        """Returns the modal's description string."""
        return BRIGHTNESS_CONTRAST_FILTER_DESCRIPTION

    def get_config_key(self) -> str:
        """Returns the KeyConfig key used to load menu item info and keybindings."""
        return KeyConfig.BRIGHTNESS_CONTRAST_SHORTCUT

    def get_filter(self) -> Callable[..., QImage]:
        """Returns the filter's image variable filtering function."""
        return self.brightness_contrast_filter

    @staticmethod
    def brightness_contrast_filter(image: QImage, brightness: float, contrast: float) -> QImage:
        """Adjusts image brightness, then contrast around a fixed mid-gray."""
        pil_image = qimage_to_pil_image(image).convert('RGBA')
        pil_image = ImageEnhance.Brightness(pil_image).enhance(brightness)
        pivot = Image.new('RGBA', pil_image.size, (CONTRAST_PIVOT,) * 3 + (255,))
        pil_image = Image.blend(pivot, pil_image, contrast)
        return pil_image_to_qimage(pil_image)

    def get_parameters(self) -> list[Parameter]:
        """Return parameter definitions for the brightness/contrast filter."""
        return [
            Parameter(BRIGHTNESS_LABEL,
                      TYPE_FLOAT,
                      1.0,
                      '',
                      0.0,
                      50.0,
                      0.05),
            Parameter(CONTRAST_LABEL,
                      TYPE_FLOAT,
                      1.0,
                      '',
                      0.0,
                      50.0,
                      0.05),
        ]
