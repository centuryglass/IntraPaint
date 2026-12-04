"""Tests intrapaint.util.layout.add_layout, and pins the PySide layout behavior test/layout_item_calls_test.py bans."""
import sys

from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from intrapaint.util.layout import add_layout
from test.base_test_case import IntraPaintTestCase, layout_item_wrapper_count

app = QApplication.instance() or QApplication(sys.argv)


class _LayoutTestCase(IntraPaintTestCase):
    """Provides a layout with a parent widget, the case in which PySide parents item wrappers to the layout."""

    def setUp(self) -> None:
        super().setUp()
        self.host = QWidget()
        self.outer = QVBoxLayout(self.host)
        self.outer.addWidget(QLabel('label'))

    @staticmethod
    def _filled_row() -> QHBoxLayout:
        row = QHBoxLayout()
        for _ in range(3):
            row.addWidget(QLabel('label'))
        return row


class AddLayoutTest(_LayoutTestCase):
    """Tests adding child layouts with add_layout."""

    def test_filled_child_wraps_no_items(self) -> None:
        """A child layout that already holds items is added, and leaves no item wrappers."""
        wrappers = layout_item_wrapper_count()
        row = self._filled_row()
        add_layout(self.outer, row, 1)
        self.assertEqual(self.outer.indexOf(row), 1)
        self.assertEqual(self.outer.stretch(1), 1)
        self.assertEqual(layout_item_wrapper_count(), wrappers)

    def test_child_filled_after_adding_wraps_no_items(self) -> None:
        """A child layout added empty and filled afterwards leaves no item wrappers."""
        wrappers = layout_item_wrapper_count()
        row = QHBoxLayout()
        add_layout(self.outer, row)
        for _ in range(3):
            row.addWidget(QLabel('label'))
        self.assertEqual(self.outer.indexOf(row), 1)
        self.assertEqual(layout_item_wrapper_count(), wrappers)

    def test_filled_child_of_a_layout_without_a_widget_wraps_no_items(self) -> None:
        """A layout with no widget yet takes a filled child, and setting it on a widget wraps no items."""
        wrappers = layout_item_wrapper_count()
        column = QVBoxLayout()
        row = self._filled_row()
        add_layout(column, row)
        body = QWidget(self.host)
        body.setLayout(column)
        self.assertEqual(column.indexOf(row), 0)
        self.assertEqual(layout_item_wrapper_count(), wrappers)


class PySideLayoutWrapperTest(_LayoutTestCase):
    """Pins which PySide layout calls keep item wrappers alive, the hazard `test/layout_item_calls_test.py` bans."""

    def test_adding_a_filled_child_layout_wraps_no_items(self) -> None:
        """addLayout, insertLayout and addChildLayout keep no wrappers for the items already in the child.

        PySide 6.11 kept one for each item (PYSIDE-3469). If this fails after a PySide change, ban the failing method in
        `test/layout_item_calls_test.py` again and have `add_layout` refuse filled children.
        """
        wrappers = layout_item_wrapper_count()
        added = self._filled_row()
        self.outer.addLayout(added)
        inserted = self._filled_row()
        self.outer.insertLayout(0, inserted)
        child = self._filled_row()
        self.outer.addChildLayout(child)
        self.assertEqual(self.outer.indexOf(added), 2)
        self.assertEqual(self.outer.indexOf(inserted), 0)
        self.assertIs(child.parent(), self.outer)
        self.assertEqual(layout_item_wrapper_count(), wrappers)

    def test_discarded_item_at_keeps_a_wrapper(self) -> None:
        """A discarded `QLayout.itemAt` result leaves its item's wrapper alive with the layout.

        This is why `test/layout_item_calls_test.py` bans `itemAt` and `itemAtPosition`. If this fails after a PySide
        upgrade, that ban can be revisited.
        """
        wrappers = layout_item_wrapper_count()
        row = self._filled_row()
        add_layout(self.outer, row)
        for index in range(row.count()):
            row.itemAt(index)
        self.assertEqual(layout_item_wrapper_count(), wrappers + 3)
        for label in row.parentWidget().findChildren(QLabel):
            row.removeWidget(label)  # Invalidates each item's wrapper, so none outlives its item.
        self.assertEqual(layout_item_wrapper_count(), wrappers)
