"""Tests the dialog asking how to open .ora text layers whose font isn't installed."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QLabel, QPushButton

from intrapaint.image.open_raster import MissingFont, MissingFontChoice, MissingFontLayer
from intrapaint.ui.modal.missing_font_modal import MissingFontModal, PREVIEW_SIZE, BUTTON_RASTERIZE, BUTTON_USE_FALLBACK
from intrapaint.ui.widget.image_widget import ImageWidget
from test.base_test_case import IntraPaintTestCase


def _missing_font(layer_count: int, image_size: QSize) -> MissingFont:
    saved = QImage(image_size, QImage.Format.Format_ARGB32_Premultiplied)
    saved.fill(Qt.GlobalColor.red)
    fallback = QImage(image_size, QImage.Format.Format_ARGB32_Premultiplied)
    fallback.fill(Qt.GlobalColor.blue)
    return MissingFont('Missing Family', 'Fallback Family',
                       [MissingFontLayer(f'layer {i}', saved, fallback) for i in range(layer_count)])


class MissingFontModalTest(IntraPaintTestCase):
    """The dialog reports the font and layer count, previews one layer both ways, and returns the choice."""

    def _button(self, modal: MissingFontModal, text: str) -> QPushButton:
        buttons = [button for button in modal.findChildren(QPushButton) if button.text() == text]
        self.assertEqual(1, len(buttons), f'buttons labeled "{text}"')
        return buttons[0]

    def test_shows_font_count_and_previews(self) -> None:
        """The message names both families and the layer count, and the two previews hold the first layer's images."""
        missing_font = _missing_font(3, QSize(40, 20))
        modal = MissingFontModal(None, missing_font)
        message = '\n'.join(label.text() for label in modal.findChildren(QLabel))
        self.assertIn('Missing Family', message)
        self.assertIn('Fallback Family', message)
        self.assertIn('3', message)
        previews = modal.findChildren(ImageWidget)
        self.assertEqual([missing_font.layers[0].saved_image, missing_font.layers[0].fallback_image],
                         [preview.image for preview in previews])
        self.assertTrue(all(preview.size() == QSize(40, 20) for preview in previews))

    def test_large_preview_shrinks_to_fit(self) -> None:
        """A layer larger than the preview area shrinks to fit it, keeping its aspect ratio."""
        modal = MissingFontModal(None, _missing_font(1, QSize(PREVIEW_SIZE.width() * 4, PREVIEW_SIZE.height())))
        for preview in modal.findChildren(ImageWidget):
            self.assertEqual(QSize(PREVIEW_SIZE.width(), PREVIEW_SIZE.height() // 4), preview.size())

    def test_choices(self) -> None:
        """The fallback button chooses the fallback font. Converting or closing the dialog rasterizes."""
        fallback_label = BUTTON_USE_FALLBACK.format(fallback_family='Fallback Family')
        for label, expected in ((fallback_label, MissingFontChoice.USE_FALLBACK),
                                (BUTTON_RASTERIZE, MissingFontChoice.RASTERIZE),
                                (None, MissingFontChoice.RASTERIZE)):
            with self.subTest(button=label):
                modal = MissingFontModal(None, _missing_font(1, QSize(10, 10)))
                if label is None:
                    modal.reject()
                else:
                    self._button(modal, label).click()
                self.assertEqual(expected, modal.choice)
