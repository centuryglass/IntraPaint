"""Tests FillToolPanel's Gradient section: shown with the Gradient checkbox, collapsed where the editor doesn't fit."""
from PySide6.QtCore import QSize

from intrapaint.config.cache import Cache
from intrapaint.ui.layout.panel_fit import Orientation
from intrapaint.ui.panel.tool_control_panels.fill_tool_panel import FillToolPanel
from intrapaint.ui.widget.gradient_editor import gradient_summary
from intrapaint.util.visual.gradient import Gradient, GradientKind
from test.base_test_case import IntraPaintTestCase

SIDE = Orientation.SIDE
STRIP = Orientation.STRIP
ROOMY_SIDE = QSize(400, 1600)
WIDE_STRIP_WIDTH = 1400


class FillToolPanelTest(IntraPaintTestCase):
    """Tests FillToolPanel's Gradient section."""

    def _panel(self, use_gradient: bool) -> FillToolPanel:
        """Returns a hidden panel. Shown without a host, a panel plans for its own size whenever it is resized."""
        self.cache.set(Cache.FILL_TOOL_USE_GRADIENT, use_gradient)
        return FillToolPanel(self.app_config, self.cache, self.key_config)

    def _hosted_panel(self, orientation: Orientation, size: QSize) -> FillToolPanel:
        """Returns a shown panel with the gradient on, planned for a host's space."""
        panel = self._panel(True)
        panel.set_fit_space(orientation, size)
        panel.show()
        return panel

    def test_gradient_checkbox_shows_the_section(self) -> None:
        """The Gradient section shows while the Gradient checkbox is checked, and holds the gradient editor."""
        panel = self._panel(False)
        panel.show()
        self.assertFalse(panel.gradient_checkbox.isChecked())
        self.assertTrue(panel.gradient_section.isHidden())
        panel.gradient_checkbox.setChecked(True)
        self.assertTrue(self.cache.get(Cache.FILL_TOOL_USE_GRADIENT))
        self.assertFalse(panel.gradient_section.isHidden())
        self.assertTrue(panel.gradient_section.body.isAncestorOf(panel.gradient_editor))
        self.cache.set(Cache.FILL_TOOL_USE_GRADIENT, False)
        self.assertFalse(panel.gradient_checkbox.isChecked())
        self.assertTrue(panel.gradient_section.isHidden())

    def test_gradient_leaves_the_strip_minimum_height_unchanged(self) -> None:
        """Turning the gradient on doesn't make a strip's minimum taller."""
        off_height = self._panel(False).fit_base_size(STRIP).height()
        self.assertEqual(self._panel(True).fit_base_size(STRIP).height(), off_height)

    def test_short_strip_collapses_the_section_into_a_popover(self) -> None:
        """A strip at its minimum height collapses the Gradient section, and its header opens the editor in a
        popover."""
        height = self._panel(True).fit_base_size(STRIP).height()
        panel = self._hosted_panel(STRIP, QSize(WIDE_STRIP_WIDTH, height))
        section = panel.gradient_section
        self.assertTrue(section.isVisibleTo(panel))
        self.assertTrue(section.is_collapsed())
        section.header_button.click()
        popover = panel._section_popover  # pylint: disable=protected-access
        self.assertIsNotNone(popover)
        assert popover is not None
        self.assertTrue(popover.isVisible())
        self.assertTrue(popover.isAncestorOf(panel.gradient_editor))
        popover.hide()
        self.assertTrue(section.body.isAncestorOf(panel.gradient_editor))

    def test_roomy_side_panel_shows_the_editor_inline(self) -> None:
        """A side panel with room for the editor shows the Gradient section open."""
        panel = self._hosted_panel(SIDE, ROOMY_SIDE)
        self.assertFalse(panel.gradient_section.is_collapsed())
        self.assertTrue(panel.gradient_editor.isVisible())

    def test_summary_follows_the_gradient(self) -> None:
        """The Gradient section's summary names the cached gradient's type and angle."""
        panel = self._panel(True)
        self.assertEqual(panel.gradient_section.summary(), gradient_summary(Gradient()))
        radial = Gradient(kind=GradientKind.RADIAL)
        self.cache.set(Cache.GRADIENT, radial.serialize())
        self.assertEqual(panel.gradient_section.summary(), gradient_summary(radial))
