"""Tests that modals show the stored config values they are built from, and write the ones they change."""
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.input_fields import geometry_block
from intrapaint.ui.modal.image_scale_modal import ImageScaleModal
from intrapaint.ui.modal.new_image_modal import BACKGROUND_COLOR_OPTION_BACKGROUND, NewImageModal
from intrapaint.ui.modal.resize_canvas_modal import ResizeCanvasModal
from intrapaint.ui.modal.save_loss_modal import SAVE_ANYWAY, SaveLoss, SaveLossModal, request_save_loss_choice
from intrapaint.undo_stack import UndoStack
from test.base_test_case import IntraPaintTestCase

MAX_SIZE = QSize(3000, 2000)
STORED_BACKGROUND = '#ff123456'


class ModalConfigTest(IntraPaintTestCase):
    """Builds each modal after setting non-default values, and checks it shows them.

    These pin what a modal reads while it is built, so a modal wired to the wrong config shows the wrong values.
    """

    def setUp(self) -> None:
        super().setUp()
        self.app_config.set(AppConfig.MAX_IMAGE_SIZE, MAX_SIZE)

    def test_resize_canvas_modal(self) -> None:
        """The canvas size fields stop at the stored maximum image size, and crop-layers starts at the stored value."""
        self.cache.set(Cache.CANVAS_RESIZE_CROP_LAYERS, False)
        size = QSize(100, 80)
        modal = ResizeCanvasModal(ImageStack(size, size, size, size, UndoStack(), self.app_config, self.cache),
                                  self.app_config,
                                  self.cache)
        # pylint: disable=protected-access
        width_field = modal._geometry.field(geometry_block.WIDTH)
        height_field = modal._geometry.field(geometry_block.HEIGHT)
        width_field.set_value(MAX_SIZE.width() * 2)
        height_field.set_value(MAX_SIZE.height() * 2)
        self.assertEqual(width_field.value(), MAX_SIZE.width())
        self.assertEqual(height_field.value(), MAX_SIZE.height())
        self.assertFalse(modal._crop_checkbox.isChecked())

    def test_image_scale_modal(self) -> None:
        """The scaled size fields stop at the stored maximum image size."""
        modal = ImageScaleModal(512, 512, self.app_config, self.cache)
        # pylint: disable=protected-access
        width_field = modal._geometry.field(geometry_block.WIDTH)
        height_field = modal._geometry.field(geometry_block.HEIGHT)
        width_field.set_value(MAX_SIZE.width() * 2)
        height_field.set_value(MAX_SIZE.height() * 2)
        self.assertEqual(width_field.value(), MAX_SIZE.width())
        self.assertEqual(height_field.value(), MAX_SIZE.height())

    def test_new_image_modal(self) -> None:
        """Presets beyond the stored maximum image size are clamped, and the stored custom background is selected."""
        self.cache.set(Cache.NEW_IMAGE_USES_BACKGROUND_COLOR, False)
        self.cache.set(Cache.NEW_IMAGE_BACKGROUND_COLOR, STORED_BACKGROUND)
        modal = NewImageModal(512, 512, self.app_config, self.cache, QSize(MAX_SIZE.width() + 100, 64))
        modal._preset_buttons[-1].click()  # pylint: disable=protected-access
        self.assertEqual(modal.new_size(), QSize(MAX_SIZE.width(), 64))
        self.assertEqual(modal.background_color(), QColor(STORED_BACKGROUND))

    def test_new_image_modal_uses_background(self) -> None:
        """With the background color stored as the choice, the Background swatch starts selected."""
        self.cache.set(Cache.NEW_IMAGE_USES_BACKGROUND_COLOR, True)
        modal = NewImageModal(512, 512, self.app_config, self.cache)
        # pylint: disable=protected-access
        self.assertTrue(modal._swatches[BACKGROUND_COLOR_OPTION_BACKGROUND].isChecked())

    def test_save_loss_skips_disabled_warnings(self) -> None:
        """A loss whose warning setting is off opens no dialog."""
        self.app_config.set(AppConfig.WARN_BEFORE_METADATA_LOSS, False)
        losses = [SaveLoss('Title', 'Message', AppConfig.WARN_BEFORE_METADATA_LOSS)]
        self.assertEqual(request_save_loss_choice(None, losses, False, self.app_config), SAVE_ANYWAY)

    def test_save_loss_stores_dont_warn_again(self) -> None:
        """Checking a loss's "don't warn again" box turns its warning setting off when the dialog closes."""
        self.app_config.set(AppConfig.WARN_BEFORE_METADATA_LOSS, True)
        modal = SaveLossModal(None, [SaveLoss('Title', 'Message', AppConfig.WARN_BEFORE_METADATA_LOSS)], False,
                              self.app_config)
        # pylint: disable=protected-access
        for _, checkbox in modal._checkboxes:
            checkbox.setChecked(True)
        modal.done(0)
        self.assertFalse(self.app_config.get(AppConfig.WARN_BEFORE_METADATA_LOSS))
