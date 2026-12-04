"""Tests the section popovers FitToolPanel gives its subclasses."""
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QVBoxLayout, QWidget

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
