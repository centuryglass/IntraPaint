"""Dialog asking how to open .ora text layers whose font isn't installed: as image layers, or with a fallback font."""
import html
from typing import Optional

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QGridLayout, QLabel, QVBoxLayout, QWidget

from intrapaint.image.open_raster import MissingFont, MissingFontChoice
from intrapaint.ui.modal.dialog_footer import DialogFooter
from intrapaint.ui.modal.modal_parent import modal_parent
from intrapaint.ui.widget.image_widget import ImageWidget
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import APP_ICON_PATH

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.modal.missing_font_modal'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


WINDOW_TITLE = _tr('Font not installed')
SAVED_LABEL = _tr('Saved')
FALLBACK_LABEL = _tr('With {fallback_family}')
BUTTON_RASTERIZE = _tr('Convert to image layers')
BUTTON_USE_FALLBACK = _tr('Use {fallback_family}')


def missing_font_message(layer_count: int) -> str:
    """Returns the dialog's message, with `{family}` and `{fallback_family}` left to format."""
    return _tr('%n text layer(s) use the font "{family}", which isn\'t installed.\n\n'
               'Convert to image layers to keep the saved appearance, which can no longer be edited as text. Use'
               ' {fallback_family} to keep the text editable, drawn with a different font.', None, layer_count)


# Largest size of each preview. Larger images shrink to fit, and both previews of a layer share one size:
PREVIEW_SIZE = QSize(320, 160)


class MissingFontModal(QDialog):
    """Shows one missing font's layer count and a before and after preview of its first layer.

    Closing the dialog without choosing converts the layers to images, which loses nothing visible.
    """

    def __init__(self, parent: Optional[QWidget], missing_font: MissingFont) -> None:
        super().__init__(modal_parent(parent))
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setModal(True)
        self.setWindowTitle(WINDOW_TITLE)
        self.choice = MissingFontChoice.RASTERIZE

        layout = QVBoxLayout(self)
        message = missing_font_message(len(missing_font.layers)).format(family=missing_font.family,
                                                                         fallback_family=missing_font.fallback_family)
        message_label = QLabel(message, self)
        message_label.setWordWrap(True)
        layout.addWidget(message_label)

        if len(missing_font.layers) > 0:
            preview_layer = missing_font.layers[0]
            preview_size = preview_layer.saved_image.size()
            if preview_size.width() > PREVIEW_SIZE.width() or preview_size.height() > PREVIEW_SIZE.height():
                preview_size = preview_size.scaled(PREVIEW_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
            preview_grid = QGridLayout()
            add_layout(layout, preview_grid)
            columns = ((SAVED_LABEL, preview_layer.saved_image),
                       (FALLBACK_LABEL.format(fallback_family=missing_font.fallback_family),
                        preview_layer.fallback_image))
            for column, (label_text, image) in enumerate(columns):
                label = QLabel(f'<b>{html.escape(label_text)}</b>', self)
                label.setTextFormat(Qt.TextFormat.RichText)
                preview_grid.addWidget(label, 0, column)
                preview = ImageWidget(image, self)
                preview.setFixedSize(preview_size)
                preview_grid.addWidget(preview, 1, column)

        footer = DialogFooter(BUTTON_RASTERIZE, self, cancel_text=None)
        fallback_button = footer.add_secondary_button(
            BUTTON_USE_FALLBACK.format(fallback_family=missing_font.fallback_family))
        fallback_button.clicked.connect(self._use_fallback)
        footer.accepted.connect(self.accept)
        footer.rejected.connect(self.reject)
        layout.addWidget(footer)

    def _use_fallback(self) -> None:
        self.choice = MissingFontChoice.USE_FALLBACK
        self.accept()


def request_missing_font_choice(parent: Optional[QWidget], missing_font: MissingFont) -> MissingFontChoice:
    """Asks how to load the text layers that use a missing font. Returns `MissingFontChoice.RASTERIZE` if closed."""
    modal = MissingFontModal(parent, missing_font)
    modal.exec()
    choice = modal.choice
    modal.deleteLater()
    return choice
