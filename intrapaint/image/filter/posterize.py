"""Simplify images by reducing color count."""
from typing import Callable, Optional

from PIL import ImageOps
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPainter

from intrapaint.config.key_config import KeyConfig
from intrapaint.image.filter.filter import ImageFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.pil_image_utils import pil_image_to_qimage, qimage_to_pil_image
from intrapaint.util.parameter import Parameter, TYPE_INT

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.filter.posterize'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


POSTERIZE_FILTER_TITLE = _tr('Posterize')
POSTERIZE_FILTER_DESCRIPTION = _tr('Reduce color range by reducing image color bit count.')
PARAM_LABEL = _tr('Bit count:')
PARAM_TEXT = _tr('Image color bits to preserve (1-8)')

ICON_PATH_POSTERIZE_FILTER = f'{RESOURCES_DIR}/icons/filter/posterize.png'


class PosterizeFilter(ImageFilter):
    """Filter used to reduce image color range."""

    def __init__(self, image_stack: ImageStack) -> None:
        super().__init__(image_stack, ICON_PATH_POSTERIZE_FILTER)

    def get_name(self) -> str:
        """Return the modal's title string."""
        return POSTERIZE_FILTER_TITLE

    def get_modal_description(self) -> str:
        """Returns the modal's description string."""
        return POSTERIZE_FILTER_DESCRIPTION

    def get_config_key(self) -> str:
        """Returns the KeyConfig key used to load menu item info and keybindings."""
        return KeyConfig.POSTERIZE_SHORTCUT

    def get_filter(self) -> Callable[..., QImage]:
        """Returns the filter's image variable filtering function."""
        return self.posterize

    @staticmethod
    def posterize(image: QImage, bits: int) -> QImage:
        """Reduce color depth within an image.

        Parameters
        ----------
        image: QImage | Image.Image
            Source image to adjust.
        bits: int
            The color channel bit count to keep. must be 1-8 inclusive.
        """
        assert 0 < bits <= 8, f'Invalid bit count {bits}'
        pil_image = qimage_to_pil_image(image).convert('RGB')
        posterized = ImageOps.posterize(pil_image, bits)
        filtered_image = pil_image_to_qimage(posterized).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        # Preserve transparency:
        painter = QPainter(filtered_image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(QRect(0, 0, image.width(), image.height()), image)
        painter.end()
        return filtered_image

    def get_parameters(self) -> list[Parameter]:
        """Return parameter definitions for the posterize filter."""
        return [Parameter(PARAM_LABEL, TYPE_INT, 3, PARAM_TEXT, 1, 8, 1)]
