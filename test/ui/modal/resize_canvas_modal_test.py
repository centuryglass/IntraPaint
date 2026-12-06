"""Tests ResizeCanvasModal's size constraints, anchor grid and preview dragging."""
from typing import cast

from PySide6.QtCore import QLocale, QPoint, QSize

from intrapaint.config.cache import Cache
from intrapaint.config.application_config import AppConfig
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.input_fields import geometry_block
from intrapaint.ui.modal.resize_canvas_modal import CONTROLS_COLUMN_WIDTH, ResizeCanvasModal
from intrapaint.undo_stack import UndoStack
from test.base_test_case import IntraPaintTestCase


def _modal(undo_stack: UndoStack, app_config: AppConfig, cache: Cache, size: QSize = QSize(100,
                                                                                           80)) -> ResizeCanvasModal:
    return ResizeCanvasModal(ImageStack(size, size, size, size, undo_stack, app_config, cache), app_config, cache)


class ResizeCanvasModalTest(IntraPaintTestCase):
    """Tests ResizeCanvasModal."""

    def test_minimum_size_does_not_follow_current_size(self) -> None:
        """Enlarging the modal leaves its minimum size hint unchanged, so it can shrink again."""
        modal = _modal(self.undo_stack, self.app_config, self.cache, QSize(1024, 1024))
        modal.show()
        initial_minimum = modal.minimumSizeHint()
        modal.resize(1200, 1200)
        modal.resize(400, 400)
        self.assertEqual(modal.minimumSizeHint(), initial_minimum)
        self.assertEqual(modal.size(), QSize(400, 400).expandedTo(initial_minimum))

    def test_offset_fields_are_labelled_as_offsets(self) -> None:
        """The X and Y fields read as offsets, since they place the image within the new canvas."""
        modal = _modal(self.undo_stack, self.app_config, self.cache)
        self.assertEqual(modal._geometry.field(geometry_block.X).label(), 'X-offset')  # pylint: disable=protected-access
        self.assertEqual(modal._geometry.field(geometry_block.Y).label(), 'Y-offset')  # pylint: disable=protected-access

    def test_anchor_places_content(self) -> None:
        """Choosing an anchor sets the offset that puts the old image at that cell."""
        modal = _modal(self.undo_stack, self.app_config, self.cache)
        modal._geometry.field(geometry_block.WIDTH).set_value(200)  # pylint: disable=protected-access
        modal._geometry.field(geometry_block.HEIGHT).set_value(100)  # pylint: disable=protected-access
        modal._anchor_grid.anchorSelected.emit(1, 1)  # pylint: disable=protected-access
        size, offset = modal._new_size(), modal._offset()  # pylint: disable=protected-access
        self.assertEqual(size, QSize(200, 100))
        self.assertEqual(offset, QPoint(50, 10))
        modal._anchor_grid.anchorSelected.emit(2, 2)  # pylint: disable=protected-access
        self.assertEqual(modal._offset(), QPoint(100, 20))  # pylint: disable=protected-access

    def test_anchor_follows_size_changes(self) -> None:
        """A selected anchor keeps the content at that cell as the size changes."""
        modal = _modal(self.undo_stack, self.app_config, self.cache)
        self.assertIn(QLocale().formattedDataSize(32000), modal._size_label.text())  # pylint: disable=protected-access
        modal._anchor_grid.anchorSelected.emit(2, 2)  # pylint: disable=protected-access
        modal._geometry.field(geometry_block.WIDTH).set_value(180)  # pylint: disable=protected-access
        self.assertEqual(modal._offset(), QPoint(80, 0))  # pylint: disable=protected-access
        self.assertIn(QLocale().formattedDataSize(57600), modal._size_label.text())  # pylint: disable=protected-access

    def test_preview_drag_moves_offset(self) -> None:
        """Dragging the preview sets the offset."""
        modal = _modal(self.undo_stack, self.app_config, self.cache)
        modal._preview.offsetDragged.emit(QPoint(7, -3))  # pylint: disable=protected-access
        self.assertEqual(modal._offset(), QPoint(7, -3))  # pylint: disable=protected-access
        self.assertIsNone(modal._anchor_grid.anchor())  # pylint: disable=protected-access

    def test_confirm_returns_values(self) -> None:
        """Confirming returns the new size and offset; cancelling returns none."""
        modal = _modal(self.undo_stack, self.app_config, self.cache)
        modal._geometry.field(geometry_block.WIDTH).set_value(120)  # pylint: disable=protected-access
        modal._confirm()  # pylint: disable=protected-access
        modal.exec = lambda: 0  # type: ignore[method-assign]
        self.assertEqual(modal.show_resize_modal(), (QSize(120, 80), QPoint(0, 0)))
        modal._cancel()  # pylint: disable=protected-access
        self.assertEqual(modal.show_resize_modal(), (None, None))

    def test_maximum_size_label_fits_the_column(self) -> None:
        """At the largest image size the size label wraps beside the anchor grid, so the controls fit the column and
        the dialog needs no more width than at the default size."""
        modal = _modal(self.undo_stack, self.app_config, self.cache, QSize(1024, 768))
        column = modal._controls  # pylint: disable=protected-access
        default_minimum_width = modal.minimumSizeHint().width()
        max_size = cast(QSize, self.app_config.get(AppConfig.MAX_IMAGE_SIZE))
        modal._geometry.field(geometry_block.WIDTH).set_value(max_size.width())  # pylint: disable=protected-access
        modal._geometry.field(geometry_block.HEIGHT).set_value(max_size.height())  # pylint: disable=protected-access
        label_text = modal._size_label.text()  # pylint: disable=protected-access
        self.assertIn(f'{max_size.width()} x {max_size.height()}', label_text)
        controls = column.widget()
        assert controls is not None
        scroll_bar_width = column.verticalScrollBar().sizeHint().width()
        self.assertLessEqual(controls.minimumSizeHint().width(), CONTROLS_COLUMN_WIDTH - scroll_bar_width)
        self.assertEqual(column.fitted_width(), CONTROLS_COLUMN_WIDTH)
        self.assertLessEqual(modal.minimumSizeHint().width(), default_minimum_width)
