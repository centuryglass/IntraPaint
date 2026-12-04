"""Test conversion between QImage and libmypaint image data formats."""
import sys

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from intrapaint.image.mypaint.numpy_image_utils import numpy_8bit_to_16bit, numpy_16bit_to_8bit
from intrapaint.util.visual.image_utils import image_data_as_numpy_8bit, numpy_8bit_to_qimage
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

TEST_IMAGE_PATH = 'test/resources/test_images/layer_move_test.png'


class NumpyImageUtilsTest(IntraPaintTestCase):
    """Test conversion between QImage and libmypaint image data formats."""

    def setUp(self) -> None:
        super().setUp()

    def test_lossless_conversion(self) -> None:
        """Converting from 8bit to 16bit should be possible without color corruption."""
        test_image = QImage(TEST_IMAGE_PATH).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

        np_image = image_data_as_numpy_8bit(test_image)
        # Fairly sure QImage->numpy->QImage conversion is flawless, but let's check anyway
        self.assertEqual(numpy_8bit_to_qimage(np_image), test_image,
                         'QImage->numpy->QImage conversion changes image data')

        # Check that 8bit->16bit->8bit conversion doesn't corrupt colors
        np_image16 = numpy_8bit_to_16bit(np_image)
        np_image8 = numpy_16bit_to_8bit(np_image16)

        count = 0
        max_diff = 0
        min_nonzero_diff = 99999
        total = 0

        def color_difference(color1, color2):
            """Calculate the color difference between two RGB colors."""
            return np.linalg.norm(color1 - color2)

        for y in range(test_image.height()):
            for x in range(test_image.width()):
                count += 1
                diff = color_difference(np_image[y, x, :], np_image8[y, x, :])
                max_diff = max(max_diff, diff)
                if diff > 0:
                    min_nonzero_diff = min(min_nonzero_diff, diff)
                total += diff

        average = total / count
        self.assertEqual(max_diff, 0, (f'color data distorted: max change={max_diff},'
                                       f' min nonzero={min_nonzero_diff}, average: {average}'))

    def test_saturated_channels_clamp_to_255(self) -> None:
        """libmypaint's full channel value is 1 << 15, which converts to 255 rather than wrapping to 0."""
        np_image16 = np.array([[[32768, 32768, 32768, 32768], [0, 0, 0, 0], [16384, 100, 32767, 32768]]],
                              dtype=np.uint16)
        np_image8 = numpy_16bit_to_8bit(np_image16)
        self.assertEqual(np_image8[0, 0].tolist(), [255, 255, 255, 255])
        self.assertEqual(np_image8[0, 1].tolist(), [0, 0, 0, 0])
        self.assertEqual(np_image8[0, 2].tolist(), [255, 0, 128, 255])
