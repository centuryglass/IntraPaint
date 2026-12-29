"""QLayout utility functions."""
from typing import Iterable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QLayout, QWidget
from shiboken6 import delete


def layout_contents(layout: QLayout) -> list[QWidget | QLayout | None]:
    """Returns what a layout holds, indexed by layout position: a widget, a nested layout, or None for a spacer.

    Never call `QLayout.itemAt` or `QGridLayout.itemAtPosition`. The wrapper they return outlives its item when Qt
    deletes the item with its widget, and the stale wrapper corrupts the heap. This finds contents with
    `QLayout.indexOf` instead. `test/layout_item_calls_test.py` fails on new calls.
    """
    contents: list[QWidget | QLayout | None] = [None] * layout.count()
    parent = layout.parentWidget()
    if parent is not None:
        for child in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            index = layout.indexOf(child)
            if 0 <= index < len(contents):
                contents[index] = child
    for nested in layout.findChildren(QLayout, options=Qt.FindChildOption.FindDirectChildrenOnly):
        index = layout.indexOf(nested)
        if 0 <= index < len(contents):
            contents[index] = nested
    return contents


def add_layout(parent: QBoxLayout | QGridLayout, child: QLayout, *args, **kwargs) -> None:
    """Adds a child layout to a parent layout, forwarding the rest of the arguments to `addLayout`.

    The child may already hold items. `test/util/layout_test.py` pins that PySide's `addLayout` keeps no wrappers for
    them.
    """
    parent.addLayout(child, *args, **kwargs)


def take_item(layout: QLayout, index: int = 0) -> QWidget | QLayout | None:
    """Takes an item out of a layout and deletes it, returning the widget or nested layout it held.

    Returns None for a spacer. The widget keeps its parent. A nested layout is its own item, so it is returned intact.

    Never call `QLayout.takeAt` directly. PySide doesn't own the item it returns, so a dropped one leaks. Qt caches a
    widget's sizes only in the first item made for it. While a taken item is alive, an item made by adding its widget
    to a layout again measures the widget's size hints on every pass, and keeps a stale height for width.
    `test/layout_item_calls_test.py` fails on new calls.
    """
    item = layout.takeAt(index)
    if item is None:
        return None
    nested = item.layout()
    if nested is not None:
        return nested
    widget = item.widget()
    delete(item)
    return widget


def take_items(layout: QLayout) -> list[QWidget | QLayout]:
    """Empties a layout with `take_item`, returning the widgets and nested layouts it held, in order."""
    contents = []
    while layout.count() > 0:
        content = take_item(layout)
        if content is not None:
            contents.append(content)
    return contents


def clear_layout(layout: QLayout, recursive=True, unparent=True, hide=False, clear_stretch=True):
    """Removes all items in a layout, optionally doing the same for recursive inner items."""
    for item in take_items(layout):
        if recursive and isinstance(item, QLayout):
            clear_layout(item, recursive, unparent, hide)
        elif isinstance(item, QWidget):
            if unparent:
                item.setParent(None)
            if hide:
                item.hide()
    if clear_stretch and isinstance(layout, QGridLayout):
        for row in range(layout.rowCount()):
            layout.setRowStretch(row, 0)
        for column in range(layout.columnCount()):
            layout.setColumnStretch(column, 0)


def clear_grid(layout: QGridLayout, widgets: Iterable[Optional[QWidget]]) -> None:
    """Takes widgets out of a grid and clears its stretch factors, so an arrangement leaves no trace of the last. The
    widgets keep their parent."""
    for widget in widgets:
        if widget is not None:
            layout.removeWidget(widget)
    for row in range(layout.rowCount()):
        layout.setRowStretch(row, 0)
    for column in range(layout.columnCount()):
        layout.setColumnStretch(column, 0)


def synchronize_widths(widgets: list[Optional[QWidget]]) -> None:
    """Synchronizes the widths of several widgets."""
    min_width = 0
    for widget in widgets:
        if widget is None:
            continue
        min_width = max(min_width, widget.sizeHint().width())
    for widget in widgets:
        if widget is None:
            continue
        widget.setMinimumWidth(min_width)


def synchronize_row_widths(rows: list[list[Optional[QWidget]]]) -> None:
    """Synchronizes the widths of column widgets within several equal_sized rows."""
    if len(rows) < 2:
        return
    column_count = len(rows[0])
    assert all(len(row) == column_count for row in rows)
    columns: list[list[Optional[QWidget]]] = []
    for i in range(column_count):
        columns.append([])
    for row in rows:
        for i, widget in enumerate(row):
            columns[i].append(widget)
    for column in columns:
        synchronize_widths(column)
