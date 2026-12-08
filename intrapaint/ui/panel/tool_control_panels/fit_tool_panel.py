"""A base for tool control panels that plan their own layout by fit, as `intrapaint.ui.layout.panel_fit.FitContent`.

The Tools panel measures such a panel at `fit_base_size`, then passes it the space left over with `set_fit_space`.
Outside a `DockPanel`, the panel plans for its own size when resized. Subclasses create `_planner`, a `FitPlanner` over
their items, and arrange their widgets in its `apply` callback.

A section a plan can force collapsed opens its body in a popover under its header when clicked. A subclass registers
each such section with `_add_popover_section`, and passes `finish=self._plan_finished` to its `FitPlanner`, so a plan
that expands the section or hides it closes the popover and returns the body.

A subclass whose strip stacks sections in columns (`intrapaint.ui.layout.column_packing`) uses `_packer`: it passes its
sections to `_packer.watch` once, calls `_packer.pack` when it arranges a strip and `_packer.release` when it arranges a
side panel. The column budget is the planned height. `fit_base_size` stacks a strip's sections in columns as tall as
the strip is with every section in its own column, so the strip's minimum width counts each column once.
A subclass whose sections are packed by a child widget passes that child's packer to `__init__`, and gives it the
budget.
"""
from functools import partial
from typing import Collection, Optional, Sequence

from PySide6.QtCore import QEvent, QMargins, QSize, Qt
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QVBoxLayout, QWidget
from shiboken6 import delete

from intrapaint.ui.layout.column_packing import PackedColumns, SectionPacker
from intrapaint.ui.layout.dock_panel import host_dock_panel
from intrapaint.ui.layout.panel_fit import (QWIDGETSIZE_MAX, strip_section_max_width, FitPlanner, Orientation,
                                            cap_side_column, fresh_minimum_size, orientation_for_size)
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.section_popover import SectionPopover


class FitToolPanel(QWidget):
    """A tool control panel planned by fit. Optional controls a plan leaves out go in `overflow_content`, which the
    Tools panel shows in its More popover."""

    def __init__(self, parent: Optional[QWidget] = None, packer: Optional[SectionPacker] = None) -> None:
        super().__init__(parent)
        self._space: Optional[QSize] = None
        self._planning = False
        self._orientation = Orientation.SIDE
        self._planner: Optional[FitPlanner] = None
        self._overflow = QWidget()
        self._overflow_layout = QVBoxLayout(self._overflow)
        self._overflow_layout.setContentsMargins(0, 0, 0, 0)
        self._packer = packer if packer is not None else SectionPacker(self._column_budget, self._refit)
        self._section_popover: Optional[SectionPopover] = None

    def fit_base_size(self, orientation: Orientation) -> QSize:
        """Returns the minimum size with required items in their smallest forms and optional items left out, and keeps
        that arrangement until the next `set_fit_space`. See `_packed_base_size` for a strip's packed sections."""
        return self._packed_base_size(orientation)

    def _packed_base_size(self, orientation: Orientation) -> QSize:
        """Returns the planner's base size, with a strip's packed sections stacked in columns no taller than the strip
        is with each section in its own column, and keeps that arrangement.

        Stacking narrows the strip without raising its height. A subclass whose columns get less than the layout's
        height can still come out taller, and then keeps every section in its own column.
        """
        assert self._planner is not None
        with self._packer.base_measurement():
            single = self._planner.base_size(orientation)
        if orientation != Orientation.STRIP:
            return single
        layout = self.layout()
        margins = layout.contentsMargins() if layout is not None else QMargins()
        with self._packer.base_measurement(single.height() - margins.top() - margins.bottom()):
            stacked = self._planner.base_size(orientation)
        if stacked.height() <= single.height():
            return stacked
        with self._packer.base_measurement():
            return self._planner.base_size(orientation)

    def _column_budget(self) -> int:
        """Returns the height a strip's packed columns have: the planned space's less the layout's margins, or zero
        before the first plan."""
        space = None if self._planner is None else self._planner.available
        if space is None:
            return 0
        layout = self.layout()
        margins = layout.contentsMargins() if layout is not None else QMargins()
        return space.height() - margins.top() - margins.bottom()

    def set_fit_space(self, orientation: Orientation, size: QSize) -> None:
        """Plans for the space the Tools panel gives the panel."""
        assert self._planner is not None
        self._space = QSize(size)
        self._planner.update(orientation, size)

    def overflow_content(self) -> QWidget:
        """Returns the widget holding the controls the latest plan left out."""
        return self._overflow

    def _add_popover_section(self, section: PanelSection) -> None:
        """Opens the section's body in a popover when its header is clicked while a plan forces it collapsed."""
        section.forced_header_clicked.connect(partial(self._open_section_popover, section))

    def _open_section_popover(self, section: PanelSection) -> None:
        """Shows a forced-collapsed section's body in a popover under its header."""
        if self._section_popover is None:
            self._section_popover = SectionPopover(self)
        self._section_popover.open_section(section)

    def _reveal_section(self, section: PanelSection) -> None:
        """Shows a collapsed section's body: in a popover if a plan forces it collapsed, or else by expanding it."""
        if not section.is_collapsed():
            return
        if section.is_expanded():
            self._open_section_popover(section)
        else:
            section.set_expanded(True)

    def _plan_finished(self, _orientation: Orientation) -> None:
        """Closes the section popover once the final plan no longer collapses its section. Trial placements expand
        sections the final plan collapses, so only the final plan decides."""
        popover = self._section_popover
        section = None if popover is None else popover.section
        if section is not None and (section.isHidden() or not section.is_collapsed()):
            popover.close_section()

    def _measure_fit(self) -> QSize:
        return fresh_minimum_size(self)

    def _refit(self) -> None:
        """Plans again after a row or section's body appears or disappears: the hosting panel if there is one, or else
        this panel."""
        host = host_dock_panel(self)
        if host is not None:
            host.refit()
        elif self._planner is not None and self._planner.placement is not None:
            self._plan_own_size(force=True)

    def _plan_own_size(self, force: bool = False) -> None:
        """Plans for the space the host gave the panel, or for its own size without a host. Trial placements can
        resize the panel, and the resize this causes doesn't start another plan."""
        if self._planning or self._planner is None:
            return
        self._planning = True
        try:
            if self._space is not None:
                self._planner.update(self._orientation, self._space, force)
            else:
                self._planner.update(orientation_for_size(self.size(), self._orientation), self.size(), force)
        finally:
            self._planning = False

    def _arrange_box_sections(self, layout: QBoxLayout, sections: Sequence[QWidget], orientation: Orientation) -> None:
        """Stacks sections top to bottom in a side panel, capped by `cap_side_column`, or packs a strip's into columns
        of up to `strip_section_max_width()` each. Spare room goes after them. `layout` holds only the sections, in
        order, and the spare room."""
        if orientation == Orientation.STRIP:
            layout.setDirection(QBoxLayout.Direction.LeftToRight)
            if not self._packer.packing:
                self._take_items(layout)
            for section in sections:
                self._cap_width(section, True)
            spacing = max(layout.spacing(), 0)
            if self._packer.pack(sections, spacing, layout.addWidget, lambda: self._take_items(layout)):
                layout.addStretch(1)
            return
        layout.setDirection(QBoxLayout.Direction.TopToBottom)
        for section in sections:
            section.setMaximumWidth(QWIDGETSIZE_MAX)
            cap_side_column(section)
        if not self._packer.packing:
            return
        self._packer.release()
        self._take_items(layout)
        for section in sections:
            PackedColumns.detach(section)
            layout.addWidget(section)
        layout.addStretch(1)

    @staticmethod
    def _take_items(layout: QBoxLayout) -> None:
        """Takes every item out of a layout and deletes it, leaving its widgets where they are.

        A taken item stays alive unless deleted, and a widget reports size changes only to the first item made for it.
        Adding the widget to a layout again would leave the new item's cached sizes stale.
        """
        while layout.count() > 0:
            item = layout.takeAt(0)
            if item is not None:
                delete(item)

    def _pack_grid_columns(self, grid: QGridLayout, sections: Sequence[QWidget], first_column: int = 0,
                           row_span: int = 1, alone: Collection[QWidget] = ()) -> int:
        """Packs a strip's sections into columns in the grid's first row, from `first_column`, and returns the column
        after the last. Each column spans `row_span` rows and is as wide as its widest section allows. A column holding
        a section in `alone` takes the rows' height, and the others sit at the top.

        The caller took the columns out of the grid first, with `_packer.clear_grid`."""
        added = first_column

        def _add_column(column: QWidget) -> None:
            nonlocal added
            members = self._packer.plan[added - first_column]
            if any(section in alone for section in members):
                grid.addWidget(column, 0, added, row_span, 1)
            else:
                grid.addWidget(column, 0, added, row_span, 1, Qt.AlignmentFlag.AlignTop)
            added += 1

        self._packer.pack(sections, max(grid.verticalSpacing(), 0), _add_column, alone=alone)
        return first_column + len(self._packer.plan)

    @staticmethod
    def _stretch_grid_columns(grid: QGridLayout, used_columns: int, strip: bool) -> None:
        """Shares spare width equally between a grid's used columns. In a strip, width past the columns' caps goes to
        the column after them, or the grid would spread it between them."""
        for column in range(used_columns):
            grid.setColumnStretch(column, 1)
        grid.setColumnStretch(used_columns, 1 if strip else 0)

    @staticmethod
    def _body_grid(body: QWidget) -> QGridLayout:
        layout = QGridLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        return layout

    @staticmethod
    def _cap_width(widget: QWidget, strip: bool) -> None:
        """Caps a section or column at `strip_section_max_width()` in a strip, or with `cap_side_column` in a side
        panel, or at its minimum width if that is wider."""
        if not strip:
            cap_side_column(widget)
            return
        widget.setMaximumWidth(QWIDGETSIZE_MAX)
        widget.setMaximumWidth(max(strip_section_max_width(), fresh_minimum_size(widget).width()))

    def event(self, event: QEvent) -> bool:
        """Forgets the host's space when the panel moves to a new parent, and plans for its own size when resized
        without a host.

        A panel inside a `DockPanel` waits for `set_fit_space` instead: the host's trial placements resize it, and
        planning then would replace the base arrangement the host is measuring.
        """
        if event.type() == QEvent.Type.ParentChange:
            self._space = None
        handled = super().event(event)
        if event.type() == QEvent.Type.Resize and self._space is None and host_dock_panel(self) is None:
            self._plan_own_size()
        return handled
