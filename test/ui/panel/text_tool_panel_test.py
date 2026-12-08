"""Tests TextToolPanel: the box-fit choice and the stored text rect, the font filter, the overflow badge, the text
and background gradients, and the arrangements fit planning picks."""
import json
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.cache import Cache
from intrapaint.image.text_rect import (SCALE_MODE_BOUNDS_TO_TEXT, SCALE_MODE_NONE, SCALE_MODE_TEXT_TO_BOUNDS, TextRect,
                                 TextRectKeys)
from intrapaint.ui.input_fields.segmented_control import DisplayMode
from intrapaint.ui.layout.panel_fit import Orientation
from intrapaint.ui.panel.tool_control_panels.text_tool_panel import (GRADIENT_TARGET_BACKGROUND, GRADIENT_TARGET_TEXT,
                                                                    PAINT_COLOR, PAINT_GRADIENT, PAINT_NONE,
                                                                    TextToolPanel)
from intrapaint.util.visual.gradient import Gradient
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

RED_TO_BLUE = Gradient(stops=((0.0, QColor(Qt.GlobalColor.red)), (1.0, QColor(Qt.GlobalColor.blue))),
                       follows_color_pair=False)
# The toggles, Text, Background, Box fit and the overflow badge:
ROOMY_STYLE_ROWS = 5


class TextToolPanelTest(IntraPaintTestCase):
    """Tests TextToolPanel."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.TEXT_TOOL_PARAMS, '')
        self.panel = TextToolPanel(self.undo_stack, self.hotkey_filter, self.app_config, self.cache, self.key_config)

    def _stored_scale_mode(self) -> str:
        return json.loads(self.cache.get(Cache.TEXT_TOOL_PARAMS))[TextRectKeys.AUTO_SCALE_MODE]

    def _arrange(self, orientation: Orientation, size: QSize) -> None:
        self.panel.set_fit_space(orientation, size)
        self.panel.resize(size)

    def test_box_fit_round_trips(self) -> None:
        """Each box-fit choice sets the text rect's scale mode and stores it, and a text rect loaded with either mode
        shows its choice."""
        control = self.panel.box_fit_control
        for mode, text_to_bounds, bounds_to_text in ((SCALE_MODE_TEXT_TO_BOUNDS, True, False),
                                                     (SCALE_MODE_BOUNDS_TO_TEXT, False, True),
                                                     (SCALE_MODE_NONE, False, False)):
            control.set_value(mode)
            self.assertEqual(self.panel.text_rect.scale_text_to_bounds, text_to_bounds, mode)
            self.assertEqual(self.panel.text_rect.scale_bounds_to_text, bounds_to_text, mode)
            self.assertEqual(self._stored_scale_mode(), mode)
        for mode in (SCALE_MODE_TEXT_TO_BOUNDS, SCALE_MODE_BOUNDS_TO_TEXT, SCALE_MODE_NONE):
            text_rect = TextRect()
            text_rect.scale_text_to_bounds = mode == SCALE_MODE_TEXT_TO_BOUNDS
            text_rect.scale_bounds_to_text = mode == SCALE_MODE_BOUNDS_TO_TEXT
            self.panel.text_rect = text_rect
            self.assertEqual(control.value(), mode)

    def test_stored_box_fit_loads(self) -> None:
        """A new panel shows the box-fit choice stored by the last one."""
        self.panel.box_fit_control.set_value(SCALE_MODE_BOUNDS_TO_TEXT)
        self.assertEqual(TextToolPanel(self.undo_stack, self.hotkey_filter, self.app_config, self.cache,
                                       self.key_config).box_fit_control.value(), SCALE_MODE_BOUNDS_TO_TEXT)

    def test_fit_box_resizes_the_box(self) -> None:
        """With Fit box, typing resizes the W and H fields to the text."""
        self.panel.box_fit_control.set_value(SCALE_MODE_BOUNDS_TO_TEXT)
        self.panel.text_box.setPlainText('A much longer line of text')
        size = self.panel.text_rect.size
        geometry = self.panel.geometry_block
        self.assertEqual((geometry.value('w'), geometry.value('h')), (size.width(), size.height()))

    def test_font_filter_narrows_the_list(self) -> None:
        """Typing in the filter field hides the families that don't contain it, ignoring case, and clearing it shows
        them all again."""
        font_list = self.panel.font_list
        families = [font_list.item(row).text() for row in range(font_list.count())]
        self.assertGreater(len(families), 1)
        target = families[len(families) // 2]
        self.panel.font_filter.setText(target.upper())
        shown = [font_list.item(row).text() for row in range(font_list.count()) if not font_list.item(row).isHidden()]
        self.assertIn(target, shown)
        self.assertLess(len(shown), len(families))
        self.assertTrue(all(target.casefold() in family.casefold() for family in shown))
        self.panel.font_filter.setText('')
        self.assertFalse(any(font_list.item(row).isHidden() for row in range(font_list.count())))

    def test_font_combo_selects_family(self) -> None:
        """Picking a family in the font combo sets the font and selects it in the list."""
        combo = self.panel.font_combo
        row = combo.count() - 1
        combo.setCurrentIndex(row)
        family = self.panel.font_list.item(row).text()
        self.assertEqual(self.panel.text_rect.font.family(), family)
        self.assertEqual(self.panel.font_list.currentItem().text(), family)

    def test_overflow_badge_shows_for_overflowing_text(self) -> None:
        """The Overflows badge shows while the text is larger than a free box, and hides once Fit box resizes it."""
        badge = self.panel.overflow_badge
        text_rect = self.panel.text_rect
        text_rect.size = QSize(10, 10)
        self.panel.text_rect = text_rect
        self.panel.text_box.setPlainText('Too much text for a tiny box')
        self.assertFalse(badge.isHidden())
        self.panel.box_fit_control.set_value(SCALE_MODE_BOUNDS_TO_TEXT)
        self.assertTrue(badge.isHidden())

    def test_wide_side_panel_uses_two_columns(self) -> None:
        """A wide side panel puts Style beside Font, and a narrow one stacks them."""
        # pylint: disable=protected-access
        grid = self.panel._grid

        def _row(widget) -> int:
            return grid.getItemPosition(grid.indexOf(widget))[0]
        self._arrange(Orientation.SIDE, QSize(800, 1200))
        self.assertEqual(_row(self.panel._font_section), _row(self.panel._style_section))
        self._arrange(Orientation.SIDE, QSize(self.panel.fit_base_size(Orientation.SIDE).width(), 1200))
        self.assertLess(_row(self.panel._font_section), _row(self.panel._style_section))

    def test_short_strip_uses_combo_and_overflow(self) -> None:
        """A strip at its base size shows the font combo and icon-only box fit, moves Advanced to the overflow content
        and hides the preview. A tall strip shows them all."""
        base = self.panel.fit_base_size(Orientation.STRIP)
        self._arrange(Orientation.STRIP, base)
        self.assertTrue(self.panel.font_list.isHidden())
        self.assertFalse(self.panel.font_combo.isHidden())
        self.assertEqual(self.panel.box_fit_control.display_mode, DisplayMode.ICON)
        self.assertIs(self.panel.advanced_section.parentWidget(), self.panel.overflow_content())
        self.assertTrue(self.panel.preview_section.isHidden())
        self._arrange(Orientation.STRIP, QSize(1400, 800))
        self.assertFalse(self.panel.font_list.isHidden())
        self.assertIsNot(self.panel.advanced_section.parentWidget(), self.panel.overflow_content())
        self.assertFalse(self.panel.advanced_section.isHidden())
        self.assertFalse(self.panel.preview_section.isHidden())

    def test_preview_respects_its_minimum_size(self) -> None:
        """Wherever the preview shows, it is at least its minimum size."""
        # pylint: disable=protected-access
        preview = self.panel._preview
        for orientation, size in ((Orientation.SIDE, QSize(360, 1400)), (Orientation.STRIP, QSize(1400, 400))):
            self._arrange(orientation, size)
            for widget in (self.panel, *self.panel.findChildren(QWidget)):
                if widget.layout() is not None:
                    widget.layout().activate()
            self.assertFalse(self.panel.preview_section.isHidden(), orientation)
            self.assertGreaterEqual(preview.height(), preview.minimumSizeHint().height(), orientation)
            self.assertGreaterEqual(preview.width(), preview.minimumSizeHint().width(), orientation)

    def test_fill_switch_sets_background(self) -> None:
        """None turns the background fill off, Color fills with the background color, and Gradient fills with a copy
        of the secondary shared gradient."""
        self.cache.set(Cache.GRADIENT_SECONDARY, RED_TO_BLUE.serialize())
        control = self.panel.fill_control
        for fill, fill_background, gradient in ((PAINT_GRADIENT, True, RED_TO_BLUE), (PAINT_COLOR, True, None),
                                                (PAINT_NONE, False, None), (PAINT_GRADIENT, True, RED_TO_BLUE),
                                                (PAINT_NONE, False, None)):
            control.set_value(fill)
            self.assertEqual(fill_background, self.panel.text_rect.fill_background, fill)
            self.assertEqual(gradient, self.panel.text_rect.background_gradient, fill)
            self.assertEqual(fill == PAINT_GRADIENT, self.panel.gradient_section.isVisibleTo(self.panel), fill)

    def test_text_switch_copies_the_shared_gradient(self) -> None:
        """Gradient copies the main shared gradient into the text rect, frozen to the color pair, and later changes to
        the shared gradient follow while the text uses it."""
        self.cache.set(Cache.GRADIENT, '')
        self.cache.set(Cache.LAST_BRUSH_COLOR, QColor(Qt.GlobalColor.red).name())
        self.cache.set(Cache.BACKGROUND_COLOR, QColor(Qt.GlobalColor.blue).name())
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        gradient = self.panel.text_rect.text_gradient
        assert gradient is not None
        self.assertFalse(gradient.follows_color_pair)
        self.assertEqual([QColor(Qt.GlobalColor.red), QColor(Qt.GlobalColor.blue)], [c for _, c in gradient.stops])
        self.cache.set(Cache.GRADIENT, RED_TO_BLUE.serialize())
        self.assertEqual(RED_TO_BLUE, self.panel.text_rect.text_gradient)
        self.panel.text_paint_control.set_value(PAINT_COLOR)
        self.assertIsNone(self.panel.text_rect.text_gradient)
        self.cache.set(Cache.GRADIENT, '')
        self.assertIsNone(self.panel.text_rect.text_gradient)

    def test_target_switch(self) -> None:
        """With one gradient target the switch hides and the editor edits that target's key. With both, the switch
        picks the key, a new panel opens on the saved target, and clicking a target's swatch selects it."""
        switch = self.panel.gradient_target_control
        editor = self.panel.gradient_editor
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertTrue(switch.isHidden())
        self.assertEqual(Cache.GRADIENT_SECONDARY, editor.key)
        self.panel.fill_control.set_value(PAINT_NONE)
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.assertTrue(switch.isHidden())
        self.assertEqual(Cache.GRADIENT, editor.key)
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertFalse(switch.isHidden())
        self.assertEqual(Cache.GRADIENT_SECONDARY, editor.key)
        switch.set_value(GRADIENT_TARGET_TEXT)
        self.assertEqual(Cache.GRADIENT, editor.key)
        self.assertEqual(GRADIENT_TARGET_TEXT, self.cache.get(Cache.TEXT_TOOL_GRADIENT_TARGET))
        self.panel.gradient_source_swatch(GRADIENT_TARGET_BACKGROUND).clicked.emit()
        self.assertEqual(Cache.GRADIENT_SECONDARY, editor.key)
        self.assertEqual(GRADIENT_TARGET_BACKGROUND, switch.value())
        new_panel = TextToolPanel(self.undo_stack, self.hotkey_filter, self.app_config, self.cache, self.key_config)
        self.assertEqual(GRADIENT_TARGET_BACKGROUND, new_panel.gradient_target_control.value())
        self.assertEqual(Cache.GRADIENT_SECONDARY, new_panel.gradient_editor.key)

    def test_swatches_swap_for_gradients(self) -> None:
        """While a target uses a gradient, its Style row shows the gradient's preview in place of its color swatch."""
        # pylint: disable=protected-access
        text_swatch = self.panel.gradient_source_swatch(GRADIENT_TARGET_TEXT)
        background_swatch = self.panel.gradient_source_swatch(GRADIENT_TARGET_BACKGROUND)
        self.assertTrue(text_swatch.isHidden())
        self.assertTrue(background_swatch.isHidden())
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertFalse(text_swatch.isHidden())
        self.assertFalse(background_swatch.isHidden())
        self.assertTrue(self.panel._text_color_button.isHidden())
        self.assertTrue(self.panel._background_color_button.isHidden())

    def test_roomy_style_rows_unchanged(self) -> None:
        """The roomy Style form keeps its rows: the toggles, Text, Background, Box fit and the badge."""
        # pylint: disable=protected-access
        self._arrange(Orientation.SIDE, QSize(800, 1400))
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertEqual(ROOMY_STYLE_ROWS, self.panel._style_layout.rowCount())

    def test_short_strip_collapses_gradient_section(self) -> None:
        """At a strip's base size the Gradient section collapses to its header, and turning gradients on doesn't make
        the strip's base taller."""
        base = self.panel.fit_base_size(Orientation.STRIP)
        self.panel.text_paint_control.set_value(PAINT_GRADIENT)
        self.panel.fill_control.set_value(PAINT_GRADIENT)
        self.assertLessEqual(self.panel.fit_base_size(Orientation.STRIP).height(), base.height())
        self._arrange(Orientation.STRIP, self.panel.fit_base_size(Orientation.STRIP))
        self.assertTrue(self.panel.gradient_section.is_collapsed())
        self.assertFalse(self.panel.gradient_section.isHidden())
        self._arrange(Orientation.STRIP, QSize(1800, 600))
        self.assertFalse(self.panel.gradient_section.is_collapsed())
