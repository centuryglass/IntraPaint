"""Tests the section popovers FitToolPanel gives its subclasses, and its strip base size."""
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from intrapaint.ui.layout.panel_fit import FitItem, FitPlanner, Orientation, Placement
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.widget.panel_section import PanelSection
from test.base_test_case import IntraPaintTestCase

COLLAPSED = 1
BODY_HEIGHT = 300


class _OneSectionPanel(FitToolPanel):
    """A panel with one optional section that a plan opens when there is room, forces collapsed when there is room only
    for its header, and hides otherwise. A side panel scrolls vertically, and only optional items yield height."""

    def __init__(self) -> None:
        super().__init__()
        self.body = QWidget()
        self.body.setMinimumSize(100, BODY_HEIGHT)
        self.section = PanelSection('Section', self.body)
        layout = QVBoxLayout(self)
        layout.addWidget(self.section)
        layout.addStretch(1)
        self._add_popover_section(self.section)
        self._planner = FitPlanner([FitItem(1, 2)], self._apply_fit, self._measure_fit,
                                   finish=self._plan_finished)

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        self._orientation = orientation
        form: Optional[int] = placement[0]
        self.section.setVisible(form is not None)
        self.section.set_forced_collapsed(form == COLLAPSED)


class FitToolPanelPopoverTest(IntraPaintTestCase):
    """A section a plan forces collapsed opens in a popover, and a plan that opens it closes the popover."""

    def setUp(self) -> None:
        super().setUp()
        self.panel = _OneSectionPanel()
        self.panel.show()

    def _collapse(self) -> None:
        self.panel.set_fit_space(Orientation.SIDE, QSize(200, BODY_HEIGHT // 2))
        self.assertTrue(self.panel.section.isVisibleTo(self.panel))
        self.assertTrue(self.panel.section.is_collapsed())

    def test_collapsed_header_opens_a_popover(self) -> None:
        """Clicking the forced-collapsed header shows the body in a popover, and the body returns when it closes."""
        self._collapse()
        self.panel.section.header_button.click()
        popover = self.panel._section_popover  # pylint: disable=protected-access
        self.assertIsNotNone(popover)
        self.assertTrue(popover.isVisible())
        self.assertTrue(popover.isAncestorOf(self.panel.body))
        popover.hide()
        self.assertTrue(self.panel.section.is_collapsed())
        self.assertTrue(self.panel.section.body.isAncestorOf(self.panel.body))

    def test_plan_that_opens_the_section_closes_its_popover(self) -> None:
        """A plan with room for the section closes its popover and puts the body back."""
        self._collapse()
        self.panel.section.header_button.click()
        popover = self.panel._section_popover  # pylint: disable=protected-access
        self.panel.set_fit_space(Orientation.SIDE, QSize(200, BODY_HEIGHT * 3))
        self.assertFalse(popover.isVisible())
        self.assertFalse(self.panel.section.is_collapsed())
        self.assertTrue(self.panel.section.body.isAncestorOf(self.panel.body))


class _StripPanel(FitToolPanel):
    """A strip with a fixed-height widget beside three collapsed sections that it packs into columns."""

    def __init__(self, fixed_height: int) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        fixed = QWidget()
        fixed.setFixedSize(50, fixed_height)
        layout.addWidget(fixed)
        holder = QWidget()
        self.section_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, holder)
        self.section_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(holder)
        self.sections = [PanelSection(title, QLabel(title), expanded=False) for title in ('First', 'Second', 'Third')]
        for section in self.sections:
            self.section_layout.addWidget(section)
            self._packer.watch(section)
        self._planner = FitPlanner([FitItem(1)], self._apply_fit, self._measure_fit)

    def _apply_fit(self, orientation: Orientation, _placement: Placement) -> None:
        self._orientation = orientation
        self._arrange_box_sections(self.section_layout, self.sections, orientation)


class FitToolPanelBaseSizeTest(IntraPaintTestCase):
    """A strip's base size stacks its sections in columns no taller than the strip already is."""

    def test_sections_stack_within_the_strips_height(self) -> None:
        """Beside a widget tall enough for every header, the sections share one column."""
        header_height = PanelSection('First', QLabel()).minimumSizeHint().height()
        panel = _StripPanel(header_height * 4)
        size = panel.fit_base_size(Orientation.STRIP)
        self.assertEqual(size.height(), header_height * 4)
        self.assertEqual(len(panel._packer.plan), 1)  # pylint: disable=protected-access

    def test_sections_that_would_raise_the_height_keep_their_own_columns(self) -> None:
        """Beside a widget no taller than one header, each section keeps its own column, and the height stays."""
        header_height = PanelSection('First', QLabel()).minimumSizeHint().height()
        panel = _StripPanel(header_height)
        size = panel.fit_base_size(Orientation.STRIP)
        self.assertEqual(size.height(), header_height)
        self.assertEqual(len(panel._packer.plan), 3)  # pylint: disable=protected-access
