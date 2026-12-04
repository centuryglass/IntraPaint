"""Tests that ControlsColumn grows to fit its controls' minimum width and never scrolls sideways."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from intrapaint.ui.modal.controls_column import ControlsColumn
from test.base_test_case import IntraPaintTestCase

COLUMN_WIDTH = 200


def _deliver_layout_request(controls: QWidget) -> None:
    """Delivers the LayoutRequest event Qt posts to `controls` when its layout changes, which the column refits on."""
    QApplication.sendPostedEvents(controls, QEvent.Type.LayoutRequest)


def _controls(minimum_width: int) -> tuple[QWidget, QWidget]:
    """Returns a controls widget holding one child, and that child, which needs `minimum_width` pixels."""
    controls = QWidget()
    layout = QVBoxLayout(controls)
    layout.setContentsMargins(0, 0, 0, 0)
    child = QWidget(controls)
    child.setMinimumWidth(minimum_width)
    layout.addWidget(child)
    return controls, child


class ControlsColumnTest(IntraPaintTestCase):
    """Tests ControlsColumn's width."""

    def test_narrow_controls_keep_the_column_width(self) -> None:
        """Controls narrower than the column leave it at its set width."""
        controls, _ = _controls(COLUMN_WIDTH // 2)
        column = ControlsColumn(controls, COLUMN_WIDTH)
        self.assertEqual(column.minimumWidth(), COLUMN_WIDTH)
        self.assertEqual(column.maximumWidth(), COLUMN_WIDTH)

    def test_wide_controls_widen_the_column_and_shrink_back(self) -> None:
        """Controls wider than the column widen it to fit them, and the column returns to its width when they
        narrow, with no horizontal scroll bar at either width."""
        controls, child = _controls(COLUMN_WIDTH + 150)
        column = ControlsColumn(controls, COLUMN_WIDTH)
        column.show()
        self.assertGreaterEqual(column.width(), COLUMN_WIDTH + 150)
        self.assertGreaterEqual(column.viewport().width(), controls.minimumSizeHint().width())
        self.assertEqual(column.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.assertFalse(column.horizontalScrollBar().isVisibleTo(column))

        child.setMinimumWidth(COLUMN_WIDTH + 250)
        _deliver_layout_request(controls)
        self.assertGreaterEqual(column.width(), COLUMN_WIDTH + 250)
        self.assertGreaterEqual(column.viewport().width(), controls.minimumSizeHint().width())

        child.setMinimumWidth(10)
        _deliver_layout_request(controls)
        self.assertEqual(column.width(), COLUMN_WIDTH)
        self.assertFalse(column.horizontalScrollBar().isVisibleTo(column))
        column.hide()

    def test_vertical_scroll_bar_adds_its_width(self) -> None:
        """Wide controls that also scroll vertically leave room for the vertical scroll bar beside them."""
        controls, child = _controls(COLUMN_WIDTH + 150)
        child.setMinimumHeight(2000)
        column = ControlsColumn(controls, COLUMN_WIDTH)
        column.resize(column.width(), 300)
        column.show()
        self.assertTrue(column.verticalScrollBar().isVisibleTo(column))
        self.assertEqual(column.width(),
                         controls.minimumSizeHint().width() + column.verticalScrollBar().sizeHint().width())
        self.assertGreaterEqual(column.viewport().width(), controls.minimumSizeHint().width())
        column.hide()

    def test_stacked_column_spans_its_parent_and_unstacks_to_fit(self) -> None:
        """A stacked column has no fixed width, and unstacking it fits it to its controls again."""
        controls, _ = _controls(COLUMN_WIDTH + 150)
        column = ControlsColumn(controls, COLUMN_WIDTH)
        column.set_stacked(True)
        self.assertEqual(column.minimumWidth(), 0)
        column.set_stacked(False)
        self.assertEqual(column.minimumWidth(), column.maximumWidth())
        self.assertGreaterEqual(column.minimumWidth(), COLUMN_WIDTH + 150)
