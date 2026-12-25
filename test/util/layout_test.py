"""Tests intrapaint.util.layout, and pins the PySide layout behavior test/layout_item_calls_test.py bans."""
import sys

from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLabel, QSpacerItem, QVBoxLayout, QWidget,
                               QWidgetItem)
from shiboken6 import isValid

from intrapaint.util.layout import add_layout, clear_layout, take_item, take_items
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


class TakeItemTest(_LayoutTestCase):
    """Tests taking items out of layouts with take_item, take_items and clear_layout."""

    def test_widget_item_is_deleted_and_its_widget_kept(self) -> None:
        """Taking a widget's item deletes the item, and leaves the widget with its parent."""
        widget = QLabel('taken', self.host)
        item = QWidgetItem(widget)
        self.outer.addItem(item)
        self.assertIs(take_item(self.outer, 1), widget)
        self.assertFalse(isValid(item))
        self.assertTrue(isValid(widget))
        self.assertIs(widget.parentWidget(), self.host)
        self.assertEqual(self.outer.count(), 1)

    def test_spacer_is_deleted(self) -> None:
        """Taking a spacer deletes it and returns None."""
        spacer = QSpacerItem(5, 5)
        self.outer.addItem(spacer)
        self.assertIsNone(take_item(self.outer, 1))
        self.assertFalse(isValid(spacer))

    def test_nested_layout_is_returned_intact(self) -> None:
        """Taking a nested layout returns it with its items, ready to add again."""
        row = self._filled_row()
        add_layout(self.outer, row)
        self.assertIs(take_item(self.outer, 1), row)
        self.assertTrue(isValid(row))
        self.assertEqual(row.count(), 3)
        add_layout(self.outer, row)
        self.assertEqual(self.outer.indexOf(row), 1)

    def test_index_out_of_range_takes_nothing(self) -> None:
        """An index the layout doesn't have returns None and leaves the layout alone."""
        self.assertIsNone(take_item(self.outer, 1))
        self.assertEqual(self.outer.count(), 1)

    def test_take_items_returns_contents_in_order(self) -> None:
        """Every item is taken, and widgets, hidden ones included, and nested layouts are returned without spacers."""
        label = take_item(self.outer)
        hidden = QLabel('hidden', self.host)
        hidden.hide()
        row = self._filled_row()
        self.outer.addWidget(label)
        self.outer.addStretch(1)
        self.outer.addWidget(hidden)
        add_layout(self.outer, row)
        self.assertEqual(take_items(self.outer), [label, hidden, row])
        self.assertEqual(self.outer.count(), 0)

    def _assert_height_for_width_follows_text(self, layout: QVBoxLayout | QGridLayout, label: QLabel) -> None:
        """Adds a wrapping label to a layout that measures it, then checks that the layout sees its new height."""
        layout.addWidget(label)
        short = layout.heightForWidth(100)
        label.setText('word ' * 50)
        self.assertGreater(layout.heightForWidth(100), short)

    def test_re_added_widget_updates_height_for_width(self) -> None:
        """A layout measures the current height for width of a widget that was taken out and added again."""
        label = QLabel('word')
        label.setWordWrap(True)
        self.outer.addWidget(label)
        self.assertIs(take_item(self.outer, 1), label)
        self._assert_height_for_width_follows_text(self.outer, label)

    def test_cleared_widget_updates_height_for_width(self) -> None:
        """A layout measures the current height for width of a widget that clear_layout took out and was added again."""
        grid = QGridLayout(QWidget(self.host))
        label = QLabel('word')
        label.setWordWrap(True)
        grid.addWidget(label, 0, 0)
        clear_layout(grid, unparent=False)
        self._assert_height_for_width_follows_text(grid, label)

    def test_clear_layout_empties_nested_layouts(self) -> None:
        """clear_layout unparents a nested layout's widgets too."""
        row = self._filled_row()
        add_layout(self.outer, row)
        labels = self.host.findChildren(QLabel)
        clear_layout(self.outer)
        self.assertEqual((self.outer.count(), row.count()), (0, 0))
        self.assertEqual([label.parentWidget() for label in labels], [None] * 4)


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
