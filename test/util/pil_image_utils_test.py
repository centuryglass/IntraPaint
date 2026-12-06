"""Test PIL conversion edge cases and PIL scaling in pil_image_utils.

image_utils_test covers round trips of the committed test images and base64 loading.
"""
import gc
import io

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QSize
from PySide6.QtGui import QImage, QColor

from intrapaint.config.application_config import AppConfig
from intrapaint.util.shared_text import PIL_SCALING_MODES
from intrapaint.util.visual.pil_image_utils import (pil_image_to_qimage, qimage_to_pil_image, pil_qsize,
                                                    pil_image_resized, pil_image_scaling)
from test.base_test_case import IntraPaintTestCase


def _two_pixel_image() -> QImage:
    """Returns a 2x1 image, red on the left and blue on the right."""
    image = QImage(2, 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.setPixelColor(0, 0, QColor(255, 0, 0))
    image.setPixelColor(1, 0, QColor(0, 0, 255))
    return image


class TestPilImageUtils(IntraPaintTestCase):
    """Test PIL conversion edge cases and PIL scaling in pil_image_utils."""

    def test_pil_to_qimage_formats(self) -> None:
        """RGB stays RGB888, and every other mode converts through RGBA to premultiplied ARGB32."""
        rgb = pil_image_to_qimage(Image.new('RGB', (2, 1), (10, 20, 30)))
        self.assertEqual(rgb.format(), QImage.Format.Format_RGB888)
        self.assertEqual(rgb.pixelColor(1, 0), QColor(10, 20, 30))
        for mode, color, expected in (('RGBA', (10, 20, 30, 255), QColor(10, 20, 30)),
                                      ('L', 100, QColor(100, 100, 100)),
                                      ('LA', (100, 255), QColor(100, 100, 100)),
                                      ('1', 1, QColor(255, 255, 255))):
            converted = pil_image_to_qimage(Image.new(mode, (2, 1), color))
            self.assertEqual(converted.format(), QImage.Format.Format_ARGB32_Premultiplied, mode)
            self.assertEqual(converted.pixelColor(1, 0), expected, mode)

    def test_pil_to_qimage_outlives_source(self) -> None:
        """The converted image stays valid after the PIL image and its byte buffer are released."""
        pil_image = Image.new('RGB', (64, 64), (10, 20, 30))
        converted = pil_image_to_qimage(pil_image)
        del pil_image
        gc.collect()
        self.assertEqual(converted.pixelColor(63, 63), QColor(10, 20, 30))

    def test_qimage_to_pil_unpremultiplies(self) -> None:
        """Premultiplied input comes out as straight-alpha RGBA, with zero color in fully transparent pixels.

        Filters that work on this output treat transparent pixels as black (#161).
        """
        image = QImage(3, 1, QImage.Format.Format_ARGB32_Premultiplied)
        image.setPixelColor(0, 0, QColor(255, 0, 0, 128))
        image.setPixelColor(1, 0, QColor(0, 255, 0))
        image.setPixelColor(2, 0, QColor(255, 255, 255, 0))
        converted = qimage_to_pil_image(image)
        self.assertEqual(converted.mode, 'RGBA')
        self.assertEqual([converted.getpixel((x, 0)) for x in range(3)],
                         [(255, 0, 0, 128), (0, 255, 0, 255), (0, 0, 0, 0)])

    def test_qimage_to_pil_without_alpha(self) -> None:
        """Images without an alpha channel convert to RGB mode."""
        image = QImage(1, 1, QImage.Format.Format_RGB32)
        image.fill(QColor(10, 20, 30))
        converted = qimage_to_pil_image(image)
        self.assertEqual(converted.mode, 'RGB')
        self.assertEqual(converted.getpixel((0, 0)), (10, 20, 30))

    def test_qimage_to_pil_matches_png_round_trip(self) -> None:
        """Every format converted straight from its pixel buffer gives the mode and pixels of a PNG round trip, in
        an image whose rows are padded."""
        image = QImage(37, 5, QImage.Format.Format_ARGB32)
        for y in range(image.height()):
            for x in range(image.width()):
                image.setPixelColor(x, y, QColor((x * 7) % 256, (y * 50) % 256, (x * y) % 256, (x * 29 + y) % 256))
        for image_format in (QImage.Format.Format_ARGB32, QImage.Format.Format_ARGB32_Premultiplied,
                             QImage.Format.Format_RGBA8888, QImage.Format.Format_RGBA8888_Premultiplied,
                             QImage.Format.Format_RGB32, QImage.Format.Format_RGB888):
            with self.subTest(image_format=image_format):
                converted_image = image.convertToFormat(image_format)
                png_buffer = QBuffer()
                png_buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                self.assertTrue(converted_image.save(png_buffer, 'PNG'))
                expected = Image.open(io.BytesIO(png_buffer.data().data()))
                converted = qimage_to_pil_image(converted_image)
                self.assertEqual(converted.mode, expected.mode)
                self.assertEqual(converted.tobytes(), expected.tobytes())

    def test_pil_qsize(self) -> None:
        """PIL image dimensions convert to a QSize."""
        self.assertEqual(pil_qsize(Image.new('RGB', (3, 7))), QSize(3, 7))

    def test_scaling_to_same_size(self) -> None:
        """A QImage already at the target size is returned as-is, and a PIL image is only converted."""
        image = _two_pixel_image()
        self.assertIs(pil_image_resized(image, QSize(2, 1), Image.Resampling.NEAREST), image)
        self.assertIs(pil_image_scaling(self.app_config, image, QSize(2, 1)), image)
        converted = pil_image_resized(Image.new('RGB', (2, 1), (10, 20, 30)), QSize(2, 1), Image.Resampling.NEAREST)
        self.assertIsInstance(converted, QImage)
        self.assertEqual(converted.pixelColor(0, 0), QColor(10, 20, 30))

    def test_scaling_with_explicit_mode(self) -> None:
        """`pil_image_resized` uses its resampling mode for both QImage and PIL input."""
        scaled = pil_image_resized(_two_pixel_image(), QSize(4, 2), Image.Resampling.NEAREST)
        self.assertEqual(scaled.size(), QSize(4, 2))
        self.assertEqual([scaled.pixelColor(x, 1) for x in range(4)],
                         [QColor(255, 0, 0)] * 2 + [QColor(0, 0, 255)] * 2)
        pil_scaled = pil_image_resized(Image.new('RGB', (4, 4), (10, 20, 30)), QSize(2, 2), Image.Resampling.BOX)
        self.assertEqual(pil_scaled.size(), QSize(2, 2))
        self.assertEqual(pil_scaled.pixelColor(1, 1), QColor(10, 20, 30))

    def test_scaling_uses_configured_modes(self) -> None:
        """`pil_image_scaling` upscales with PIL_UPSCALE_MODE and downscales with PIL_DOWNSCALE_MODE."""
        for key in (AppConfig.PIL_UPSCALE_MODE, AppConfig.PIL_DOWNSCALE_MODE):
            self.app_config.update_options(key, list(PIL_SCALING_MODES.keys()))
        self.app_config.set(AppConfig.PIL_UPSCALE_MODE, 'Nearest')
        self.app_config.set(AppConfig.PIL_DOWNSCALE_MODE, 'Nearest')
        upscaled = pil_image_scaling(self.app_config, _two_pixel_image(), QSize(4, 1))
        self.assertEqual([upscaled.pixelColor(x, 0) for x in range(4)],
                         [QColor(255, 0, 0)] * 2 + [QColor(0, 0, 255)] * 2)

        self.app_config.set(AppConfig.PIL_UPSCALE_MODE, 'Bilinear')
        blended = pil_image_scaling(self.app_config, _two_pixel_image(), QSize(4, 1))
        self.assertNotEqual(blended.pixelColor(1, 0), QColor(255, 0, 0))

        alternating = QImage(4, 1, QImage.Format.Format_ARGB32_Premultiplied)
        for x in range(4):
            alternating.setPixelColor(x, 0, QColor(255, 0, 0) if x % 2 == 0 else QColor(0, 0, 255))
        sampled = pil_image_scaling(self.app_config, alternating, QSize(2, 1))
        self.assertEqual([sampled.pixelColor(x, 0) for x in range(2)], [QColor(0, 0, 255)] * 2)
        self.app_config.set(AppConfig.PIL_DOWNSCALE_MODE, 'Box')
        averaged = pil_image_scaling(self.app_config, alternating, QSize(2, 1))
        self.assertEqual(averaged.pixelColor(0, 0), QColor(128, 0, 128))
