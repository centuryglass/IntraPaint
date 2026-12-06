"""Tests StrokeBlock's binding to Cache values, its pen pressure links and its arrangements."""
import itertools
import json
import unittest.mock
from typing import Optional

from PySide6.QtCore import QPoint, QSize
from PySide6.QtWidgets import QCheckBox, QLabel

from intrapaint.config.cache import Cache
from intrapaint.tools.filter_tool import FilterTool
from intrapaint.ui.panel.tool_control_panels.clone_stamp_preview import CloneStampStrokePreview
from intrapaint.ui.panel.tool_control_panels.clone_stamp_tool_panel import CloneStampToolPanel
from intrapaint.ui.panel.tool_control_panels.draw_tool_panel import DrawToolPanel
from intrapaint.ui.panel.tool_control_panels.eraser_tool_panel import EraserToolPanel
from intrapaint.ui.panel.tool_control_panels.fill_tool_panel import FillToolPanel
from intrapaint.ui.panel.tool_control_panels.filter_tool_panel import FilterToolPanel
from intrapaint.ui.panel.tool_control_panels.smudge_tool_panel import SmudgeToolPanel
from intrapaint.tools.draw_tool import DrawTool
from intrapaint.ui.layout.panel_fit import FitItem, Orientation, fresh_minimum_size
from intrapaint.ui.panel.tool_control_panels.stroke_block import (BELOW, BESIDE, BESIDE_FIELD_MIN_WIDTH,
                                                           FIELD_COLUMN_MAX_WIDTH, ONLY_INSIDE_SELECTION_LABEL,
                                                           StrokeBlock, StrokeToolPanel)
from intrapaint.ui.panel.tool_panel import ToolPanel
from intrapaint.ui.widget.panel_section import PanelSection
from test.base_test_case import IntraPaintTestCase
from test.tools.tool_test_case import ToolTestCase
from test.ui.panel.tool_panel_test import settle_layouts
from test.ui.panel_capture import tell_orientation


SIDE = Orientation.SIDE
STRIP = Orientation.STRIP


class StrokeBlockTest(IntraPaintTestCase):
    """Tests the Draw panel's stroke block."""

    def setUp(self) -> None:
        super().setUp()
        self.panel = DrawToolPanel(self.app_config, self.cache, self.key_config)
        self.block = self.panel.stroke_block

    def test_fields_follow_cache_both_ways(self) -> None:
        """A field change sets the Cache value, and a Cache change moves the field."""
        size_field = self.block.field(Cache.DRAW_TOOL_BRUSH_SIZE)
        size_field.set_value(77)
        self.assertEqual(self.cache.get(Cache.DRAW_TOOL_BRUSH_SIZE), 77)
        self.cache.set(Cache.DRAW_TOOL_OPACITY, 0.5)
        self.assertEqual(self.block.field(Cache.DRAW_TOOL_OPACITY).value(), 0.5)

    def test_field_order_is_fixed(self) -> None:
        """Size, Opacity and Hardness appear in that order."""
        self.assertEqual([field.label() for field in self.block.fields()], ['Size', 'Opacity', 'Hardness'])

    def test_pressure_links_follow_cache_and_appear_with_a_tablet(self) -> None:
        """Links are hidden until a tablet is seen, and toggling one sets its Cache value."""
        self.cache.set(Cache.EXPECT_TABLET_INPUT, False)
        panel = DrawToolPanel(self.app_config, self.cache, self.key_config)
        field = panel.stroke_block.field(Cache.DRAW_TOOL_BRUSH_SIZE)
        self.assertFalse(field.pressure_link_available())
        self.cache.set(Cache.EXPECT_TABLET_INPUT, True)
        self.assertTrue(field.pressure_link_available())
        field.set_pressure_link_enabled(False)
        self.assertFalse(self.cache.get(Cache.DRAW_TOOL_PRESSURE_SIZE))

    def test_revealing_pressure_links_plans_once(self) -> None:
        """Pen use sets EXPECT_TABLET_INPUT on every tablet event, but only the first change replans.

        The reveal changes no measured size, and a forced replan on every event rearranges the panel in a stream,
        flickering it.
        """
        self.cache.set(Cache.EXPECT_TABLET_INPUT, False)
        panel = DrawToolPanel(self.app_config, self.cache, self.key_config)
        panel.set_fit_space(SIDE, QSize(340, 700))
        panel.show()
        settle_layouts(panel)
        planner = panel._planner  # pylint: disable=protected-access
        updates = []
        original_update = planner.update

        def _update(*args, **kwargs):
            updates.append(args)
            return original_update(*args, **kwargs)

        planner.update = _update  # type: ignore[method-assign]
        for _ in range(10):
            self.cache.set(Cache.EXPECT_TABLET_INPUT, True)
            settle_layouts(panel)
        self.assertEqual(len(updates), 1, 'only the first tablet event replans the panel')
        self.assertTrue(panel.stroke_block.fields()[0].pressure_link_available())

    def test_every_panel_reveals_links_when_a_tablet_is_seen(self) -> None:
        """A tablet seen through one tool reveals the links on the other panels, built before it was seen."""
        self.cache.set(Cache.EXPECT_TABLET_INPUT, False)
        panels = [panel_class(self.app_config, self.cache, self.key_config)
                  for panel_class in (DrawToolPanel, EraserToolPanel, SmudgeToolPanel)]
        for panel in panels:
            self.assertFalse(any(f.pressure_link_available() for f in panel.stroke_block.fields()))
        self.cache.set(Cache.EXPECT_TABLET_INPUT, True)
        for panel in panels:
            with self.subTest(panel=type(panel).__name__):
                self.assertTrue(any(f.pressure_link_available() for f in panel.stroke_block.fields()))

    def test_selection_checkbox_uses_the_shared_label(self) -> None:
        """The selection option reads the same in every tool."""
        texts = [box.text() for box in self.block.findChildren(QCheckBox)]
        self.assertIn(ONLY_INSIDE_SELECTION_LABEL, texts)

    def test_preview_takes_whichever_room_the_panel_has(self) -> None:
        """A side panel puts the preview below the fields where it is tall enough, even if it is wide enough to go
        beside them. It goes beside them only where below doesn't fit, and hides where neither fits. A strip puts it
        beside them."""
        cases = {
            'side_tall_narrow': (SIDE, QSize(260, 900), BELOW),
            'side_tall_wide': (SIDE, QSize(420, 900), BELOW),
            'side_short_wide': (SIDE, QSize(420, 240), BESIDE),
            'side_short': (SIDE, QSize(260, 200), None),
            'strip_wide': (STRIP, QSize(1400, 160), BESIDE),
        }
        for name, (orientation, size, preview) in cases.items():
            with self.subTest(size=name):
                self.panel.set_fit_space(orientation, size)
                arrangement = self.block.arrangement
                self.assertEqual(arrangement.orientation, orientation)
                self.assertEqual(arrangement.preview, preview)
                preview_widget = self.block._preview  # pylint: disable=protected-access
                assert preview_widget is not None
                self.assertEqual(preview_widget.isHidden(), preview is None)

    def test_eraser_panel_has_an_erase_preview(self) -> None:
        """The Eraser panel's preview takes the same arrangements as Draw's."""
        panel = EraserToolPanel(self.app_config, self.cache, self.key_config)
        preview_widget = panel.stroke_block._preview  # pylint: disable=protected-access
        assert preview_widget is not None
        for size, preview in ((QSize(260, 900), BELOW), (QSize(420, 900), BELOW), (QSize(420, 240), BESIDE), (QSize(260, 200), None)):
            with self.subTest(size=size):
                panel.set_fit_space(SIDE, size)
                self.assertEqual(panel.stroke_block.arrangement.preview, preview)
                self.assertEqual(preview_widget.isHidden(), preview is None)

    def test_smudge_panel_has_a_smudge_preview(self) -> None:
        """The Smudge panel's preview takes the same arrangements as Draw's."""
        panel = SmudgeToolPanel(self.app_config, self.cache, self.key_config)
        preview_widget = panel.stroke_block._preview  # pylint: disable=protected-access
        assert preview_widget is not None
        for size, preview in ((QSize(260, 900), BELOW), (QSize(420, 900), BELOW), (QSize(420, 240), BESIDE), (QSize(260, 200), None)):
            with self.subTest(size=size):
                panel.set_fit_space(SIDE, size)
                self.assertEqual(panel.stroke_block.arrangement.preview, preview)
                self.assertEqual(preview_widget.isHidden(), preview is None)

    def test_preview_beside_keeps_the_fields_usable(self) -> None:
        """Beside the preview, the fields are at least BESIDE_FIELD_MIN_WIDTH and at most FIELD_COLUMN_MAX_WIDTH
        wide."""
        self.panel.set_fit_space(SIDE, QSize(1000, 240))
        self.assertEqual(self.block.arrangement.preview, BESIDE)
        fields = self.block._fields_widget  # pylint: disable=protected-access
        section = self.block._stroke_section  # pylint: disable=protected-access
        self.assertEqual((fields.minimumWidth(), section.maximumWidth()), (BESIDE_FIELD_MIN_WIDTH,
                                                                           FIELD_COLUMN_MAX_WIDTH))

    def test_controls_stay_grouped_in_the_fields_column(self) -> None:
        """Side panels keep the color pair and checkboxes under the fields at the same width, and no control column
        grows past FIELD_COLUMN_MAX_WIDTH in a wide panel or strip."""
        self.panel.resize(1000, 900)
        self.panel.show()
        for orientation, size in ((SIDE, QSize(1000, 900)), (SIDE, QSize(430, 900)), (STRIP, QSize(1400, 160))):
            with self.subTest(orientation=orientation, size=size):
                self.panel.set_fit_space(orientation, size)
                settle_layouts(self.panel)
                columns = [self.block._fields_widget, self.block._paint_widget,  # pylint: disable=protected-access
                           self.block._checks_widget]  # pylint: disable=protected-access
                for widget in columns:
                    assert widget is not None
                    self.assertLessEqual(widget.width(), FIELD_COLUMN_MAX_WIDTH)
                if orientation == SIDE:
                    fields, paint = columns[:2]
                    assert paint is not None
                    self.assertEqual(paint.mapTo(self.block, paint.rect().topLeft()).x(),
                                     fields.mapTo(self.block, fields.rect().topLeft()).x())
                    self.assertEqual(paint.width(), fields.width())
                else:
                    paint = columns[1]
                    assert paint is not None
                    fields_right = columns[0].mapTo(self.block, columns[0].rect().topRight()).x()
                    paint_left = paint.mapTo(self.block, paint.rect().topLeft()).x()
                    self.assertLess(paint_left - fields_right, 2 * FIELD_COLUMN_MAX_WIDTH - columns[0].width())

    def test_sections_have_headers_except_in_short_strips(self) -> None:
        """Side panels and tall strips title the Stroke and options sections. A strip too short for the headers hides
        them and shows the controls whatever the remembered choice."""
        stroke = self.block._stroke_section  # pylint: disable=protected-access
        options = self.block._options_section  # pylint: disable=protected-access
        self.assertEqual((stroke.title, options.title), ('Stroke', 'Color and options'))
        for orientation, size, headers in ((SIDE, QSize(300, 900), True), (STRIP, QSize(1000, 320), True),
                                           (STRIP, QSize(1000, 90), False)):
            with self.subTest(orientation=orientation, size=size):
                self.panel.set_fit_space(orientation, size)
                self.assertEqual(self.block.arrangement.headers, headers)
                self.assertEqual(stroke.is_header_visible(), headers)
        stroke.set_expanded(False)
        self.assertFalse(stroke.is_collapsed())
        self.panel.set_fit_space(STRIP, QSize(1000, 320))
        self.assertTrue(stroke.is_collapsed())

    def test_collapsed_stroke_section_summarizes_its_fields(self) -> None:
        """The Stroke header shows the fields' values while collapsed."""
        self.cache.set(Cache.DRAW_TOOL_BRUSH_SIZE, 48)
        summary = self.block._stroke_section.summary()  # pylint: disable=protected-access
        self.assertIn('Size 48 px', summary)
        self.assertIn('Opacity', summary)

    def test_eraser_options_section_has_no_color_title(self) -> None:
        """A tool with no color row titles the second section "Options"."""
        eraser = EraserToolPanel(self.app_config, self.cache, self.key_config)
        self.assertEqual(eraser.stroke_block._options_section.title, 'Options')  # pylint: disable=protected-access

    def test_resize_during_a_plan_does_not_plan_again(self) -> None:
        """A resize that trial placements cause while a plan runs is ignored, so planning can't recurse."""
        self.panel.show()
        self.panel.resize(300, 400)
        planner = self.panel._planner  # pylint: disable=protected-access
        calls = []
        original = planner.update

        def _update(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                self.panel.resize(self.panel.width() + 7, self.panel.height())
            return original(*args, **kwargs)

        planner.update = _update  # type: ignore[method-assign]
        self.panel.resize(320, 400)
        self.assertEqual(len(calls), 1)

    def test_rows_stack_when_they_do_not_fit_across(self) -> None:
        """A narrow side panel stacks the checkboxes into a column and a wider one keeps them in a row. A strip keeps
        the color pair row and, in Draw's case, the checkboxes in a row, however narrow."""
        self.panel.set_fit_space(SIDE, QSize(170, 900))
        self.assertTrue(self.block.arrangement.checks_stacked)
        self.panel.set_fit_space(SIDE, QSize(500, 900))
        self.assertFalse(self.block.arrangement.checks_stacked)
        self.panel.set_fit_space(STRIP, QSize(170, 300))
        self.assertFalse(self.block.arrangement.checks_stacked)
        self.assertFalse(self.block.arrangement.paint_stacked)

    def test_strip_stacks_checks_of_tools_without_a_color_pair(self) -> None:
        """The Eraser's checkboxes take a row each in a strip with room for the extra row."""
        eraser = EraserToolPanel(self.app_config, self.cache, self.key_config)
        for height in (90, 160, 300):
            with self.subTest(height=height):
                eraser.set_fit_space(STRIP, QSize(1400, height))
                self.assertTrue(eraser.stroke_block.arrangement.checks_stacked)
        eraser.set_fit_space(SIDE, QSize(500, 900))
        self.assertFalse(eraser.stroke_block.arrangement.checks_stacked)

    def test_strip_keeps_checks_inline_when_the_extra_row_does_not_fit(self) -> None:
        """A strip as tall as the options section needs for one row of checkboxes keeps them in a row, and a strip with
        room for a second row stacks them. The block has one field, so the options section sets the height."""
        block = StrokeBlock(self.app_config, self.cache, self.key_config, size_key=Cache.ERASER_TOOL_SIZE,
                            antialias_key=Cache.ERASER_TOOL_ANTIALIAS)
        panel = StrokeToolPanel(block, self.cache)
        base = panel.fit_base_size(STRIP)
        panel.set_fit_space(STRIP, QSize(1400, base.height()))
        self.assertFalse(block.arrangement.checks_stacked)
        panel.set_fit_space(STRIP, QSize(1400, base.height() + 400))
        self.assertTrue(block.arrangement.checks_stacked)

    def test_strip_stacks_color_tool_checks_only_when_the_row_would_be_cut_off(self) -> None:
        """Draw keeps its checkboxes in a row in a tall strip, since the row fits the options column. They take a row
        each only where the row is wider than the column's cap."""
        self.panel.set_fit_space(STRIP, QSize(1400, 400))
        self.assertFalse(self.block.arrangement.checks_stacked)
        with unittest.mock.patch.object(StrokeBlock, '_inline_checks_width', return_value=FIELD_COLUMN_MAX_WIDTH + 1):
            self.panel.set_fit_space(STRIP, QSize(1401, 400))
            self.assertTrue(self.block.arrangement.checks_stacked)

    def test_tool_sections_arrange_for_the_planned_orientation(self) -> None:
        """Planning passes the planner's orientation to `_arrange_tool_sections`: the Clone stamp panel puts Source X
        and Y side by side in a strip, and stacks them in a side panel."""
        # pylint: disable=protected-access
        panel = CloneStampToolPanel(self.app_config, self.cache, self.key_config)
        fields = panel._fields_layout
        panel.set_fit_space(STRIP, QSize(1400, 160))
        self.assertEqual(panel.stroke_block.arrangement.orientation, STRIP)
        self.assertEqual(fields.getItemPosition(fields.indexOf(panel._y_field))[:2], (0, 1))
        panel.set_fit_space(SIDE, QSize(340, 900))
        self.assertEqual(fields.getItemPosition(fields.indexOf(panel._y_field))[:2], (1, 0))

    def test_tool_sections_join_the_arrangement(self) -> None:
        """A tool section goes below the block's sections in a side panel and in the next column in a strip, an
        optional one is planned with the block's items, and a hidden one takes no column."""
        def corner(widget: PanelSection) -> QPoint:
            return widget.mapTo(self.block, QPoint(0, 0))

        section = PanelSection('Tool', QLabel('Tool controls'))
        forms: list[tuple[Orientation, Optional[int]]] = []

        def _apply(orientation: Orientation, form: Optional[int]) -> None:
            forms.append((orientation, form))
            section.setVisible(form is not None)

        self.panel.add_tool_section(section, FitItem(1), _apply)
        self.panel.set_fit_space(SIDE, QSize(400, 900))
        settle_layouts(self.panel)
        options = self.block._options_section  # pylint: disable=protected-access
        self.assertEqual(forms[-1], (SIDE, 0))
        self.assertGreaterEqual(corner(section).y(), corner(options).y() + options.height())
        self.assertEqual(corner(section).x(), corner(options).x())
        self.panel.set_fit_space(STRIP, QSize(1400, 200))
        settle_layouts(self.panel)
        self.assertEqual(forms[-1], (STRIP, 0))
        self.assertEqual(corner(section).x(), corner(options).x())
        self.assertGreater(corner(section).y(), corner(options).y())
        self.panel.set_fit_space(STRIP, QSize(1400, 120))
        settle_layouts(self.panel)
        self.assertEqual(forms[-1], (STRIP, 0))
        self.assertGreater(corner(section).x(), corner(options).x() + options.width())
        self.assertEqual(corner(section).y(), corner(options).y())
        base = self.panel.fit_base_size(STRIP)
        self.panel.set_fit_space(STRIP, QSize(base.width(), 120))
        self.assertEqual(forms[-1], (STRIP, None))
        self.assertNotIn(section, [packed for column in self.block._packer.plan for packed in column])  # pylint: disable=protected-access


class StrokeBlockPackingTest(IntraPaintTestCase):
    """Tests how a strip stacks the Draw panel's sections in columns."""

    def setUp(self) -> None:
        super().setUp()
        self.panel = DrawToolPanel(self.app_config, self.cache, self.key_config)
        self.block = self.panel.stroke_block
        self.panel.show()

    def _shape(self) -> list[int]:
        """Returns how many sections each column holds."""
        return [len(column) for column in self.block._packer.plan]  # pylint: disable=protected-access

    def _plan_strip(self, height: int) -> None:
        self.panel.set_fit_space(STRIP, QSize(1400, height))
        settle_layouts(self.panel)

    def _tight_height(self) -> int:
        """Returns a strip height where Stroke and Options can't stack, but a collapsed Stroke and Options can."""
        stroke = self.block._stroke_section  # pylint: disable=protected-access
        options = self.block._options_section  # pylint: disable=protected-access
        self._plan_strip(1000)
        stroke.set_expanded(False)
        collapsed = fresh_minimum_size(stroke).height()
        stroke.set_expanded(True)
        both = fresh_minimum_size(stroke).height() + fresh_minimum_size(options).height()
        self.assertLess(collapsed, fresh_minimum_size(stroke).height())
        return both - 4 + 22

    def test_collapsing_a_section_lets_the_next_move_beneath_it(self) -> None:
        """Collapsing Stroke stacks Options under it and narrows the block, and opening it again undoes that."""
        stroke = self.block._stroke_section  # pylint: disable=protected-access
        options = self.block._options_section  # pylint: disable=protected-access
        self._plan_strip(self._tight_height())
        self.assertEqual(self._shape(), [1, 1])
        wide = fresh_minimum_size(self.block).width()
        stroke.set_expanded(False)
        settle_layouts(self.panel)
        self.assertEqual(self._shape(), [2])
        self.assertGreater(options.mapTo(self.block, QPoint(0, 0)).y(), stroke.mapTo(self.block, QPoint(0, 0)).y())
        self.assertLess(fresh_minimum_size(self.block).width(), wide)
        stroke.set_expanded(True)
        settle_layouts(self.panel)
        self.assertEqual(self._shape(), [1, 1])
        self.assertEqual(fresh_minimum_size(self.block).width(), wide)

    def test_a_tall_strip_stacks_expanded_sections(self) -> None:
        """Sections that both fit the strip's height share a column, and a short strip gives each its own."""
        self._plan_strip(600)
        self.assertEqual(self._shape(), [2])
        self._plan_strip(150)
        self.assertEqual(self._shape(), [1, 1])

    def test_side_layout_leaves_the_columns(self) -> None:
        """A side panel puts the sections back in the block's grid, shown."""
        self._plan_strip(600)
        self.panel.set_fit_space(SIDE, QSize(400, 900))
        settle_layouts(self.panel)
        for section in (self.block._stroke_section, self.block._options_section):  # pylint: disable=protected-access
            self.assertIs(section.parentWidget(), self.block)
            self.assertFalse(section.isHidden())

    def test_packing_changes_once_per_boundary_while_a_strip_grows(self) -> None:
        """Growing a strip a few pixels at a time never returns to an earlier packing."""
        shapes: list[list[int]] = []
        for height in range(100, 500, 3):
            self._plan_strip(height)
            if len(shapes) == 0 or shapes[-1] != self._shape():
                shapes.append(self._shape())
        self.assertEqual(len(shapes), len({tuple(shape) for shape in shapes}), shapes)


class ToolPanelsOnStrokeBlockTest(ToolTestCase):
    """Tests the panels that share the stroke block with Draw, and the tool-specific sections after it."""

    def _filter_panel(self) -> FilterToolPanel:
        panel = FilterTool(self.image_stack, self.image_viewer, self.app_config, self.cache,
                           self.key_config).get_control_panel()
        assert isinstance(panel, FilterToolPanel)
        return panel

    def test_filter_panel_has_a_filter_preview(self) -> None:
        """The Filter panel's preview takes the same arrangements as Draw's."""
        panel = self._filter_panel()
        preview_widget = panel.stroke_block._preview  # pylint: disable=protected-access
        assert preview_widget is not None
        for size, preview in ((QSize(260, 900), BELOW), (QSize(420, 900), BELOW), (QSize(420, 240), BESIDE), (QSize(260, 200), None)):
            with self.subTest(size=size):
                panel.set_fit_space(SIDE, size)
                self.assertEqual(panel.stroke_block.arrangement.preview, preview)
                self.assertEqual(preview_widget.isHidden(), preview is None)

    def test_clone_stamp_panel_has_a_clone_stamp_preview(self) -> None:
        """The Clone stamp panel's preview takes the same arrangements as Draw's in every source mode."""
        self.cache.update_options(Cache.CLONE_STAMP_TOOL_SOURCE_MODE,
                               ['Fixed offset', 'Dynamic offset', 'Fixed position'])
        panel = CloneStampToolPanel(self.app_config, self.cache, self.key_config)
        preview_widget = panel.stroke_block._preview  # pylint: disable=protected-access
        assert isinstance(preview_widget, CloneStampStrokePreview)
        for mode in ('Fixed offset', 'Dynamic offset', 'Fixed position'):
            self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, mode)
            for size, preview in ((QSize(260, 900), BELOW), (QSize(420, 900), BELOW), (QSize(420, 240), BESIDE), (QSize(260, 200), None)):
                with self.subTest(mode=mode, size=size):
                    panel.set_fit_space(SIDE, size)
                    self.assertEqual(panel.stroke_block.arrangement.preview, preview)
                    self.assertEqual(preview_widget.isHidden(), preview is None)

    def test_strip_puts_the_preview_after_the_tool_columns(self) -> None:
        """In a strip wide enough for the preview, it sits right of the Filter and Source sections."""
        for name, panel in (('Filter', self._filter_panel()),
                            ('Clone stamp', CloneStampToolPanel(self.app_config, self.cache, self.key_config))):
            with self.subTest(panel=name):
                panel.show()
                panel.set_fit_space(STRIP, QSize(1400, 200))
                settle_layouts(panel)
                block = panel.stroke_block
                preview_widget = block._preview  # pylint: disable=protected-access
                assert preview_widget is not None
                self.assertEqual(block.arrangement.preview, BESIDE)
                sections = [section for section, _ in block._tool_sections]  # pylint: disable=protected-access
                self.assertGreater(len(sections), 0)
                for section in sections:
                    self.assertGreater(preview_widget.x(), section.geometry().right())

    def _stroke_panels(self) -> dict[str, StrokeToolPanel]:
        """Returns shown panels, because Qt only hides a reparented widget that is visible."""
        panels = {'Draw': DrawToolPanel(self.app_config, self.cache, self.key_config), 'Filter': self._filter_panel(),
                  'Clone stamp': CloneStampToolPanel(self.app_config, self.cache, self.key_config)}
        for panel in panels.values():
            panel.show()
        return panels

    def test_placements_measure_the_same_whatever_came_before(self) -> None:
        """Measuring a placement gives the same size after every other placement."""
        for name, panel in self._stroke_panels().items():
            for orientation, size in ((SIDE, QSize(420, 900)), (STRIP, QSize(1000, 150))):
                panel.set_fit_space(orientation, size)
                planner = panel._planner  # pylint: disable=protected-access
                items = planner._items  # pylint: disable=protected-access
                placements = list(itertools.product(*((None, *range(item.form_count)) if not item.required
                                                      else tuple(range(item.form_count)) for item in items)))
                for placement in placements:
                    reference = planner.measure_placement(placement)
                    for other in placements:
                        planner.measure_placement(other)
                        with self.subTest(panel=name, orientation=orientation, placement=placement, after=other):
                            self.assertEqual(planner.measure_placement(placement), reference)

    def test_preview_changes_form_at_most_once_while_a_panel_grows(self) -> None:
        """Growing a panel a few pixels at a time never flips the preview between beside and below."""
        for name, panel in self._stroke_panels().items():
            for orientation, height, widths in ((SIDE, 700, range(300, 560, 3)), (STRIP, 150, range(500, 1100, 3))):
                forms = []
                for width in widths:
                    panel.set_fit_space(orientation, QSize(width, height))
                    form = panel.stroke_block.arrangement.preview
                    if len(forms) == 0 or forms[-1] != form:
                        forms.append(form)
                with self.subTest(panel=name, orientation=orientation):
                    self.assertLessEqual(len(forms) - 1, 1, forms)

    def test_size_field_keeps_its_position_between_tools(self) -> None:
        """Draw, Eraser, Smudge, Clone stamp and Filter put Size first with the same label and geometry."""
        panels: list[StrokeToolPanel] = [panel_class(self.app_config, self.cache, self.key_config) for panel_class in
                                         (DrawToolPanel, EraserToolPanel, SmudgeToolPanel, CloneStampToolPanel)]
        panels.append(self._filter_panel())
        positions = []
        for panel in panels:
            panel.resize(340, 600)
            panel.show()
            settle_layouts(panel)
            size_field = panel.stroke_block.fields()[0]
            self.assertEqual(size_field.label(), 'Size')
            positions.append(size_field.mapTo(panel, size_field.rect().topLeft()))
        self.assertEqual(len(set((point.x(), point.y()) for point in positions)), 1)

    def test_smudge_and_filter_read_opacity_as_strength(self) -> None:
        """The second field is Strength, bound to the opacity value."""
        for panel, key in ((SmudgeToolPanel(self.app_config, self.cache, self.key_config), Cache.SMUDGE_TOOL_OPACITY),
                           (self._filter_panel(), Cache.FILTER_TOOL_OPACITY)):
            field = panel.stroke_block.field(key)
            self.assertEqual(field.label(), 'Strength')
            field.set_value(0.75)
            self.assertEqual(self.cache.get(key), 0.75)

    def test_clone_stamp_mode_binds_raw_values(self) -> None:
        """The source mode control stores the raw option, and the X/Y labels follow it."""
        self.cache.update_options(Cache.CLONE_STAMP_TOOL_SOURCE_MODE,
                               ['Fixed offset', 'Dynamic offset', 'Fixed position'])
        panel = CloneStampToolPanel(self.app_config, self.cache, self.key_config)
        control = panel._source_mode_control
        control.set_value('Fixed position')
        self.assertEqual(self.cache.get(Cache.CLONE_STAMP_TOOL_SOURCE_MODE), 'Fixed position')
        self.assertEqual(panel._x_field.label(), 'Source X')
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, 'Dynamic offset')
        self.assertEqual(control.value(), 'Dynamic offset')
        self.assertEqual(panel._y_field.label(), 'Offset Y')

    def test_clone_stamp_source_xy_signal(self) -> None:
        """Editing a field emits the combined point, and the setter fills both fields."""
        panel = CloneStampToolPanel(self.app_config, self.cache, self.key_config)
        points = []
        panel.source_xy_change.connect(points.append)
        panel._x_field.set_value(5)
        self.assertEqual(points[-1], QPoint(5, 0))
        panel.source_xy = QPoint(7, 9)
        self.assertEqual(panel.source_xy, QPoint(7, 9))

    def test_clone_stamp_source_xy_reaches_the_preview(self) -> None:
        """A new offset in the fields makes the preview's render stale."""
        self.cache.set(Cache.CLONE_STAMP_TOOL_SOURCE_MODE, 'Fixed offset')
        panel = CloneStampToolPanel(self.app_config, self.cache, self.key_config)
        preview = panel.stroke_block._preview  # pylint: disable=protected-access
        assert preview is not None
        preview.setFixedSize(QSize(200, 80))
        preview.render_now()
        self.assertTrue(preview.is_current)
        panel.source_xy = QPoint(-40, 12)
        self.assertFalse(preview.is_current)

    def test_fill_panel_strip_packs_its_sections(self) -> None:
        """The fill panel's strip puts Paint and Region side by side at its base height and stacks them in a tall
        strip."""
        # pylint: disable=protected-access
        panel = FillToolPanel(self.app_config, self.cache, self.key_config)
        base = panel.fit_base_size(Orientation.STRIP)
        panel.set_fit_space(Orientation.STRIP, base)
        self.assertEqual([len(column) for column in panel._packer.plan], [1, 1])
        panel.set_fit_space(Orientation.STRIP, QSize(base.width(), 2000))
        self.assertEqual([len(column) for column in panel._packer.plan], [2])

    def test_fill_threshold_is_a_decimal_field_bound_to_cache(self) -> None:
        """The Color threshold field uses the Cache range, keeps one decimal place between steps, and stores a
        float."""
        panel = FillToolPanel(self.app_config, self.cache, self.key_config)
        field = panel.threshold_field
        minimum, maximum, step = self.cache.get_range(Cache.FILL_THRESHOLD)
        self.assertEqual((field.minimum(), field.maximum(), field.step()), (minimum, maximum, step))
        field.set_value(2.54)
        self.assertEqual(self.cache.get(Cache.FILL_THRESHOLD), 2.5)
        self.assertEqual(field.value_text(), '2.5')
        self.cache.set(Cache.FILL_THRESHOLD, 7.5)
        self.assertEqual(field.value(), 7.5)
        self.assertIsInstance(self.cache.get(Cache.FILL_THRESHOLD), float)

    def test_fill_gradient_checkbox_shows_editor(self) -> None:
        """The fill panel's Gradient checkbox follows `Cache.FILL_TOOL_USE_GRADIENT` and shows the gradient editor
        while checked, and the panel's side minimum grows to fit it."""
        self.cache.set(Cache.FILL_TOOL_USE_GRADIENT, False)
        panel = FillToolPanel(self.app_config, self.cache, self.key_config)
        panel.show()
        unchecked_height = panel.fit_base_size(SIDE).height()
        self.assertFalse(panel.gradient_checkbox.isChecked())
        self.assertFalse(panel.gradient_editor.isVisible())
        panel.gradient_checkbox.setChecked(True)
        self.assertTrue(self.cache.get(Cache.FILL_TOOL_USE_GRADIENT))
        self.assertTrue(panel.gradient_editor.isVisible())
        self.assertGreater(panel.fit_base_size(SIDE).height(), unchecked_height)
        self.cache.set(Cache.FILL_TOOL_USE_GRADIENT, False)
        self.assertFalse(panel.gradient_checkbox.isChecked())
        self.assertFalse(panel.gradient_editor.isVisible())

    def test_filter_parameters_follow_the_cached_json(self) -> None:
        """Changing a parameter field rewrites the cached parameters, and a cache change moves the field."""
        panel = self._filter_panel()
        assert panel._current_filter is not None
        filter_name = panel._current_filter.get_name()
        field = panel._parameter_widgets[0]
        field.set_value(3.0)
        self.assertEqual(json.loads(self.cache.get(Cache.FILTER_TOOL_CACHED_PARAMETERS))[filter_name][0],
                         3.0)
        params = json.loads(self.cache.get(Cache.FILTER_TOOL_CACHED_PARAMETERS))
        params[filter_name][0] = 2.0
        self.cache.set(Cache.FILTER_TOOL_CACHED_PARAMETERS, json.dumps(params))
        self.assertEqual(field.value(), 2.0)

    def test_tools_panel_gives_the_preview_spare_room(self) -> None:
        """In the Tools panel, a tall, narrow side dock shows the Draw preview below the fields, and a wide strip under
        170 px tall shows it beside them."""
        tool = DrawTool(self.image_stack, self.image_viewer, self.app_config, self.cache, self.key_config)
        tool_panel = ToolPanel(self.app_config, self.cache, self.key_config)
        tool_panel.add_tool_button(tool)
        tool_panel.setup_active_tool(tool)
        control_panel = tool.get_control_panel()
        assert isinstance(control_panel, DrawToolPanel)
        for orientation, size, preview in ((SIDE, QSize(260, 1000), BELOW), (STRIP, QSize(1400, 160), BESIDE)):
            with self.subTest(orientation=orientation):
                tell_orientation(tool_panel, orientation, size)
                self.assertEqual(control_panel.stroke_block.arrangement.preview, preview)
