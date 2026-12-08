"""Tests ColorPickerParts' shared color, ColorControlPanel's planned sections, and ColorDialog."""
from typing import Optional

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow, QScrollArea, QWidget
from PySide6 import QtTest

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.ui.modal.color_dialog import ColorDialog
from intrapaint.ui.layout.panel_fit import FitContent, Orientation
from intrapaint.ui.panel.color_panel import ColorControlPanel
from intrapaint.ui.panel.tool_panel import ToolPanel
from intrapaint.ui.widget.color_pair_widget import ColorPairWidget
from intrapaint.ui.widget.color_picker.color_comparison import ColorComparison
from intrapaint.ui.widget.color_picker.color_picker_parts import ColorPickerParts
from intrapaint.ui.widget.color_picker.color_slider_block import MODE_RGB
from intrapaint.ui.widget.color_picker.okhsv_ring_square import MIN_SIZE as RING_MIN_SIZE
from test.base_test_case import IntraPaintTestCase
from test.ui.widget.color_picker_test_utils import press, move, release, SignalRecorder

WIDGET_SIZE = 200
SLIDER_WIDTH = 300


class ColorPickerPartsTest(IntraPaintTestCase):
    """Tests that every part of ColorPickerParts edits one color."""

    def setUp(self) -> None:
        super().setUp()
        self.picker = ColorPickerParts(self.app_config, self.cache)
        self.picker.set_current_color(QColor('#336699'))
        self.picker.ring_square.resize(WIDGET_SIZE, WIDGET_SIZE)
        self.selected = SignalRecorder(self.picker.color_selected)
        self.committed = SignalRecorder(self.picker.color_committed)

    def _enter_hex(self, text: str) -> None:
        field = self.picker.header.hex_field
        field.setText(text)
        QtTest.QTest.keyClick(field, Qt.Key.Key_Return)

    def test_set_color_round_trips_and_shows_everywhere(self) -> None:
        """Setting a color reads back unchanged and shows in every part, without committing."""
        color = QColor('#80cc3366')
        self.picker.set_current_color(color)
        self.assertEqual(self.picker.selected_color(), color)
        self.assertEqual(self.picker.ring_square.color(), color)
        self.assertEqual(self.picker.slider_block.selected_color(), color)
        self.assertEqual(self.picker.header.hex_field.color(), color)
        self.assertEqual(self.picker.slider_block.alpha_slider.value(), 0x80)
        self.assertEqual(self.picker.header.hex_field.text(), '#80cc3366')
        self.assertEqual(self.selected.colors, [color])
        self.assertEqual(self.committed.colors, [])

    def test_hex_field_accepts_argb(self) -> None:
        """Entering #AARRGGBB selects that color and alpha, and commits it."""
        self._enter_hex('#80112233')
        expected = QColor(0x11, 0x22, 0x33, 0x80)
        self.assertEqual(self.picker.selected_color(), expected)
        self.assertEqual(self.picker.slider_block.alpha_slider.value(), 0x80)
        self.assertEqual(self.picker.ring_square.color(), expected)
        self.assertEqual(self.selected.colors, [expected])
        self.assertEqual(self.committed.colors, [expected])

    def test_invalid_hex_restores_field(self) -> None:
        """Invalid hex text reverts to the current color without emitting."""
        self._enter_hex('nonsense')
        self.assertEqual(self.picker.header.hex_field.text(), '#336699')
        self.assertEqual(self.selected.colors, [])
        self.assertEqual(self.committed.colors, [])

    def test_alpha_slider_drag_commits_on_release(self) -> None:
        """Dragging the alpha slider changes alpha everywhere without committing; releasing it commits."""
        slider = self.picker.slider_block.alpha_slider
        slider.resize(SLIDER_WIDTH, slider.sizeHint().height())
        press(slider, QPointF(slider.x_for_value(200), 5))
        move(slider, QPointF(slider.x_for_value(100), 5))
        self.assertEqual(self.picker.selected_color().alpha(), 100)
        self.assertEqual(self.picker.ring_square.color().alpha(), 100)
        self.assertEqual(self.picker.header.hex_field.text(), '#64336699')
        self.assertEqual(self.committed.colors, [])
        release(slider, QPointF(slider.x_for_value(100), 5))
        self.assertEqual([color.alpha() for color in self.committed.colors], [100])

    def test_ring_drag_updates_other_parts_and_commits_on_release(self) -> None:
        """Dragging in the square updates the sliders and hex field; only the release commits."""
        ring_square = self.picker.ring_square
        press(ring_square, ring_square.point_for_saturation_value(0.0, 1.0))
        self.assertEqual(self.picker.selected_color(), QColor('#ffffff'))
        self.assertEqual(self.picker.header.hex_field.text(), '#ffffff')
        self.assertEqual(self.picker.slider_block.selected_color(), QColor('#ffffff'))
        self.assertEqual(self.committed.colors, [])
        release(ring_square, ring_square.point_for_saturation_value(0.0, 1.0))
        self.assertEqual(self.committed.colors, [QColor('#ffffff')])

    def test_slider_drag_updates_ring(self) -> None:
        """Dragging a slider updates the ring; releasing it commits."""
        block = self.picker.slider_block
        block.set_mode(MODE_RGB)
        block.resize(SLIDER_WIDTH, block.sizeHint().height())
        red = block.sliders[0]
        point = QPointF(red.x_for_value(255), red.height() / 2)
        press(red, point)
        self.assertEqual(self.picker.ring_square.color(), QColor('#ff6699'))
        self.assertEqual(self.committed.colors, [])
        release(red, point)
        self.assertEqual(self.committed.colors, [QColor('#ff6699')])

    def test_screen_pick_commits(self) -> None:
        """A picked screen color is selected and committed."""
        self.picker.header.screen_color_picked.emit(QColor('#123456'))
        self.assertEqual(self.picker.selected_color(), QColor('#123456'))
        self.assertEqual(self.committed.colors, [QColor('#123456')])

    def test_screen_pick_preview_shows_cursor_position(self) -> None:
        """While picking, the header shows the cursor position, and hides it when picking stops."""
        label = self.picker.header.picking_label
        self.picker.header.color_previewed.emit(QPoint(12, 34), QColor('#000000'))
        self.assertFalse(label.isHidden())
        self.assertIn('12,34', label.text())
        self.picker.header.stopped_color_picking.emit()
        self.assertTrue(label.isHidden())


    def test_slider_summary_names_components_and_alpha(self) -> None:
        """The sliders' summary gives the mode, its three components and alpha."""
        self.picker.slider_block.set_mode(MODE_RGB)
        self.picker.set_current_color(QColor(0x33, 0x66, 0x99, 0x80))
        self.assertEqual(self.picker.slider_block.summary(), 'RGB 51, 102, 153, alpha 128')


def _overflows(need: QSize, space: QSize) -> bool:
    return need.width() > space.width() or need.height() > space.height()


class ColorControlPanelTest(IntraPaintTestCase):
    """Tests ColorControlPanel's header, its sections' planning and its size hints."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.LAST_BRUSH_COLOR, '#ff336699')
        self.cache.set(Cache.RECENT_COLORS, ['#ff112233', '#ff445566'])
        self.app_config.set(AppConfig.SAVED_COLORS, ['#ffaabbcc'])
        self.panel = ColorControlPanel(self.app_config, self.cache, self.key_config)

    def _collapsed(self) -> list[str]:
        return [section.title for section in self.panel.sections if section.is_collapsed()]

    def test_header_shows_color_pair(self) -> None:
        """The foreground panel's header holds the color pair and the foreground's hex value."""
        header = self.panel.parts.header
        self.assertIsNotNone(header.findChild(ColorPairWidget))
        self.assertEqual(header.hex_field.text(), '#336699')
        self.cache.set(Cache.LAST_BRUSH_COLOR, '#ff112233')
        self.assertEqual(header.hex_field.text(), '#112233')

    def test_sections_in_order_with_summaries(self) -> None:
        """Wheel, Sliders, Recent and Saved, each with a summary for its collapsed header."""
        self.assertEqual([section.title for section in self.panel.sections], ['Wheel', 'Sliders', 'Recent', 'Saved'])
        for section in self.panel.sections:
            with self.subTest(section=section.title):
                self.assertNotEqual(section.summary(), '')
        self.assertEqual(self.panel.sections[2].summary(), '2 colors')
        self.assertEqual(self.panel.sections[3].summary(), '1 of 64')

    def test_roomy_space_expands_every_section(self) -> None:
        """With room for everything, no section collapses, and the ring grows past its smallest size."""
        for orientation, space in ((Orientation.SIDE, QSize(320, 1000)), (Orientation.STRIP, QSize(1400, 320))):
            with self.subTest(orientation=orientation):
                self.panel.set_fit_space(orientation, space)
                self.assertEqual(self._collapsed(), [])
                self.assertGreater(self.panel.parts.ring_square.width(), RING_MIN_SIZE)

    def test_a_section_collapses_only_when_it_does_not_fit(self) -> None:
        """Each section a plan collapses would make the content overflow its space if expanded, and the planned
        content itself fits. Each size gets a new panel, since a plan keeps the previous one's placement within
        `HYSTERESIS` of fitting."""
        spaces = {Orientation.SIDE: (QSize(260, 300), QSize(260, 420), QSize(260, 560), QSize(400, 360)),
                  Orientation.STRIP: (QSize(500, 200), QSize(700, 200), QSize(900, 240))}
        for orientation, sizes in spaces.items():
            for space in sizes:
                with self.subTest(orientation=orientation, space=space):
                    panel = ColorControlPanel(self.app_config, self.cache, self.key_config)
                    planner = panel._planner  # pylint: disable=protected-access
                    panel.set_fit_space(orientation, space)
                    placement = planner.placement
                    assert placement is not None
                    self.assertFalse(_overflows(planner.measure_placement(placement), space))
                    for index, form in enumerate(placement):
                        if form is None:
                            expanded = tuple(0 if i == index else f for i, f in enumerate(placement))
                            self.assertTrue(_overflows(planner.measure_placement(expanded), space),
                                            panel.sections[index].title)

    def test_grown_ring_keeps_the_content_in_its_space(self) -> None:
        """The ring grows into spare room only as far as the content still fits the space."""
        for orientation, space in ((Orientation.SIDE, QSize(300, 700)), (Orientation.STRIP, QSize(900, 260))):
            with self.subTest(orientation=orientation):
                self.panel.set_fit_space(orientation, space)
                self.panel.resize(space)
                self.assertFalse(_overflows(self.panel.layout().minimumSize(), space))

    def test_strip_puts_sections_side_by_side(self) -> None:
        """A strip stacks the header in its first column and puts the sections in columns after it."""
        self.panel.resize(1400, 260)
        self.panel.show()
        self.panel.set_fit_space(Orientation.STRIP, QSize(1400, 260))
        self.panel.layout().activate()
        header = self.panel.parts.header
        wheel, sliders = self.panel.sections[:2]
        self.assertLess(header.geometry().right(), wheel.mapTo(self.panel, QPoint()).x())
        self.assertLess(wheel.mapTo(self.panel, QPoint()).x(), sliders.mapTo(self.panel, QPoint()).x())
        self.panel.hide()

    def test_fit_base_size_collapses_every_section(self) -> None:
        """A `FitContent` host measures the panel with every section collapsed and the ring at its smallest."""
        self.panel.set_fit_space(Orientation.SIDE, QSize(320, 1000))
        base = self.panel.fit_base_size(Orientation.SIDE)
        self.assertEqual(self._collapsed(), ['Wheel', 'Sliders', 'Recent', 'Saved'])
        self.panel.set_fit_space(Orientation.SIDE, QSize(320, 1000))
        self.assertEqual(self.panel.fit_base_size(Orientation.SIDE), base)

    def test_minimum_size_does_not_depend_on_history(self) -> None:
        """Outside a `DockPanel`, the minimum size is the smallest plan's for the orientation, whatever sizes the
        panel had before."""
        sizes = (QSize(1400, 300), QSize(300, 1000), QSize(300, 600), QSize(240, 300), QSize(700, 200))
        for orientation in (Qt.Orientation.Vertical, Qt.Orientation.Horizontal):
            self.panel.set_orientation(orientation)
            expected = self.panel.minimumSizeHint()
            for size in sizes:
                with self.subTest(orientation=orientation, size=size):
                    self.panel.resize(size)
                    self.panel.set_orientation(orientation)
                    self.assertEqual(self.panel.minimumSizeHint(), expected)

    def test_minimum_size_follows_the_font(self) -> None:
        """Changing the font measures the smallest plans again. A strip's stacks the header's fields, so its height
        follows the font."""
        self.panel.set_orientation(Qt.Orientation.Horizontal)
        before = self.panel.minimumSizeHint()
        font = self.panel.font()
        font.setPointSize(font.pointSize() * 2)
        self.panel.setFont(font)
        self.assertGreater(self.panel.minimumSizeHint().height(), before.height())

    def test_shrinking_floating_dock_keeps_its_size(self) -> None:
        """A floating dock shrinking from a tall size keeps the size it was given."""
        window = QMainWindow()
        window.setCentralWidget(QLabel('central'))
        dock = QDockWidget('color', window)
        dock.setWidget(self.panel)
        window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        window.resize(1600, 1000)
        window.show()
        dock.setFloating(True)
        self.panel.set_orientation(Qt.Orientation.Vertical)
        dock.resize(456, 1200)
        self.assertEqual(self._collapsed(), [])
        dock.resize(456, 400)
        self.assertEqual(dock.height(), 400)
        window.close()

    def test_scroll_area_uses_visible_size(self) -> None:
        """In a scroll area the panel plans for the visible area, so nothing scrolls."""
        for orientation, size in ((Qt.Orientation.Vertical, QSize(680, 420)), (Qt.Orientation.Horizontal,
                                                                                QSize(700, 260))):
            with self.subTest(orientation=orientation, size=size):
                panel = ColorControlPanel(self.app_config, self.cache, self.key_config)
                area = QScrollArea()
                area.setWidgetResizable(True)
                area.setWidget(panel)
                area.show()
                try:
                    panel.set_orientation(orientation)
                    area.resize(size)
                    self.assertEqual(area.verticalScrollBar().maximum(), 0)
                    self.assertEqual(area.horizontalScrollBar().maximum(), 0)
                    self.assertGreaterEqual(panel.width(), area.viewport().width())
                finally:
                    area.hide()

    def test_overflow_content_is_empty(self) -> None:
        """No control is optional, so the More popover never gets any from the panel."""
        overflow = self.panel.overflow_content()
        self.assertEqual(overflow.findChildren(QWidget), [])
        self.assertIsInstance(self.panel, FitContent)

    def test_screen_pick_sets_and_records_foreground(self) -> None:
        """A picked screen color becomes the foreground and a recent color."""
        self.panel.parts.header.screen_color_picked.emit(QColor('#ff445566'))
        self.assertEqual(self.cache.get(Cache.LAST_BRUSH_COLOR), '#ff445566')
        self.assertEqual(self.cache.get(Cache.RECENT_COLORS)[0], '#ff445566')


TABS_SPACE = QSize(300, 340)
SECTIONS_SPACE = QSize(300, 700)
# A side Color dock with room for Wheel and Sliders but not a full-size ring, narrow enough for 16 recent colors to
# wrap, and a strip Color dock:
STANDALONE_SIZE = QSize(300, 620)
STANDALONE_STRIP_SIZE = QSize(900, 260)
# Strip Color docks taller than wide, where growing the ring to fit can repack the sections into more columns:
TALL_STRIP_SIZES = (QSize(460, 600), QSize(500, 540), QSize(440, 560))
# A standalone panel in its own window, which first plans as a strip:
STANDALONE_WINDOW_SIZE = QSize(210, 520)
# A side dock's widths before and after a resize that a plan applies, in a window this high:
RESIZED_DOCK_WIDTHS = (320, 240)
RESIZED_WINDOW_HEIGHT = 900
# Window room for what isn't the dock:
DOCK_WINDOW_MARGIN = 300
SETTLE_PASSES = 4


class ColorControlPanelTabsTest(IntraPaintTestCase):
    """Tests the tabs a `standalone` panel shows in a small side panel."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.RECENT_COLORS, ['#ff112233', '#ff445566'])
        self.app_config.set(AppConfig.SAVED_COLORS, ['#ffaabbcc'])
        self.panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)

    def _shown_pages(self) -> list[str]:
        wheel, sliders, _, saved = self.panel.sections
        return [page.title for page in (wheel, sliders, saved) if not page.isHidden()]

    def test_only_the_dock_panel_has_tabs(self) -> None:
        """A panel built without `standalone`, the Color picker tool's, keeps its sections in a small space."""
        panel = ColorControlPanel(self.app_config, self.cache, self.key_config)
        panel.set_fit_space(Orientation.SIDE, TABS_SPACE)
        self.assertIsNone(panel.tab_bar)
        self.assertFalse(panel.tabs_shown)

    def test_small_side_panel_shows_one_page_and_recent(self) -> None:
        """Without room for both Wheel and Sliders, the panel shows the selected tab's page with Recent below it, and
        no section headers."""
        self.panel.set_fit_space(Orientation.SIDE, TABS_SPACE)
        tab_bar = self.panel.tab_bar
        assert tab_bar is not None
        self.assertTrue(self.panel.tabs_shown)
        self.assertFalse(tab_bar.isHidden())
        self.assertEqual([tab_bar.tabText(i) for i in range(tab_bar.count())], ['Wheel', 'Sliders', 'Saved'])
        self.assertEqual(self._shown_pages(), ['Wheel'])
        recent = self.panel.sections[2]
        self.assertFalse(recent.isHidden())
        self.assertFalse(recent.body.isHidden())
        for section in self.panel.sections:
            with self.subTest(section=section.title):
                self.assertFalse(section.is_header_visible())

    def test_saved_section_holds_save_and_remove(self) -> None:
        """Save and Remove sit in the Saved section's body, below the swatches, with tabs or sections."""
        saved = self.panel.sections[3]
        saved_panel = self.panel.parts.saved_colors_panel
        for space in (TABS_SPACE, SECTIONS_SPACE):
            self.panel.set_fit_space(Orientation.SIDE, space)
            for button in (saved_panel.save_button, saved_panel.remove_button):
                with self.subTest(tabs=self.panel.tabs_shown, button=button.text()):
                    self.assertTrue(saved.body.isAncestorOf(button))
                    self.assertFalse(button.isHidden())
                    self.assertGreaterEqual(button.mapTo(saved.body, QPoint()).y(),
                                            saved_panel.mapTo(saved.body, QPoint()).y() + saved_panel.height())

    def test_roomy_side_panel_shows_sections(self) -> None:
        """With room for Wheel and Sliders, the panel shows every section with its header, and no tabs."""
        self.panel.set_fit_space(Orientation.SIDE, TABS_SPACE)
        self.panel.set_fit_space(Orientation.SIDE, SECTIONS_SPACE)
        tab_bar = self.panel.tab_bar
        assert tab_bar is not None
        self.assertFalse(self.panel.tabs_shown)
        self.assertTrue(tab_bar.isHidden())
        for section in self.panel.sections:
            with self.subTest(section=section.title):
                self.assertTrue(section.is_header_visible())
                self.assertFalse(section.isHidden())
                self.assertFalse(section.is_collapsed())

    def test_strip_never_shows_tabs(self) -> None:
        """A strip packs sections into columns, whatever its size."""
        for space in (QSize(500, 200), QSize(900, 240)):
            with self.subTest(space=space):
                self.panel.set_fit_space(Orientation.STRIP, space)
                self.assertFalse(self.panel.tabs_shown)

    def test_switching_tabs_keeps_the_content_in_its_space(self) -> None:
        """Every page has the largest page's minimum size, so the planned content fits its space on every tab."""
        tab_bar = self.panel.tab_bar
        assert tab_bar is not None
        self.panel.set_fit_space(Orientation.SIDE, TABS_SPACE)
        self.panel.resize(TABS_SPACE)
        sizes = []
        for index, title in enumerate(('Wheel', 'Sliders', 'Saved')):
            with self.subTest(tab=title):
                tab_bar.setCurrentIndex(index)
                self.assertEqual(self._shown_pages(), [title])
                need = self.panel.layout().minimumSize()
                self.assertFalse(_overflows(need, TABS_SPACE))
                sizes.append(need)
        self.assertEqual(len(set((size.width(), size.height()) for size in sizes)), 1)

    def test_selected_tab_is_remembered(self) -> None:
        """The selected tab is saved in `Cache.COLOR_PANEL_TAB`, and a new panel opens on it."""
        tab_bar = self.panel.tab_bar
        assert tab_bar is not None
        tab_bar.setCurrentIndex(2)
        self.assertEqual(self.cache.get(Cache.COLOR_PANEL_TAB), 'saved')
        panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)
        panel.set_fit_space(Orientation.SIDE, TABS_SPACE)
        assert panel.tab_bar is not None
        self.assertEqual(panel.tab_bar.currentIndex(), 2)

    def test_tabs_do_not_change_the_minimum_size(self) -> None:
        """The smallest plan collapses every section, so tabs leave the panel's minimum size as it was, apart from
        the standalone panel's inset."""
        plain = ColorControlPanel(self.app_config, self.cache, self.key_config)
        inset = _inset(self.panel)
        for orientation in (Qt.Orientation.Vertical, Qt.Orientation.Horizontal):
            with self.subTest(orientation=orientation):
                plain.set_orientation(orientation)
                self.panel.set_orientation(orientation)
                self.assertEqual(self.panel.minimumSizeHint(), plain.minimumSizeHint() + inset)
                self.assertEqual(self.panel.fit_base_size(Orientation.SIDE),
                                 plain.fit_base_size(Orientation.SIDE) + inset)

    def test_tabs_show_icons(self) -> None:
        """Every tab has an icon. Tabs show their titles where they fit, and their icons alone with the titles as
        tooltips where they don't."""
        tab_bar = self.panel.tab_bar
        assert tab_bar is not None
        titles = ['Wheel', 'Sliders', 'Saved']
        forms = set()
        for width in range(TABS_SPACE.width(), 150, -10):
            self.panel.set_fit_space(Orientation.SIDE, QSize(width, TABS_SPACE.height()))
            if not self.panel.tabs_shown:
                break
            for index, title in enumerate(titles):
                with self.subTest(width=width, tab=title):
                    self.assertFalse(tab_bar.tabIcon(index).isNull())
                    text, tooltip = tab_bar.tabText(index), tab_bar.tabToolTip(index)
                    self.assertIn((text, tooltip), ((title, ''), ('', title)))
                    forms.add(text == '')
        self.assertEqual(forms, {False, True})


def _inset(panel: QWidget) -> QSize:
    """Returns the width and height a panel's layout margins take."""
    margins = panel.layout().contentsMargins()
    return QSize(margins.left() + margins.right(), margins.top() + margins.bottom())


class StandaloneColorPanelTest(IntraPaintTestCase):
    """Tests the Color dock's panel, which plans for its own size in a dock with no `DockPanel` around it."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.RECENT_COLORS, [QColor.fromHsv(hue, 200, 200).name(QColor.NameFormat.HexArgb)
                                          for hue in range(0, 320, 20)])
        self.window = QMainWindow()
        self.window.setCentralWidget(QWidget())
        self.dock = QDockWidget('Color', self.window)
        self.panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)
        self.dock.setWidget(self.panel)
        self.window.show()

    def tearDown(self) -> None:
        self.window.close()
        super().tearDown()

    @staticmethod
    def _settle() -> None:
        """Applies pending dock sizes, then the layout requests they and the panel's content post.

        `QMainWindow` applies sizes from `resizeDocks` on a zero-length timer that no posted event delivers, so this
        processes events once. A zero-length timer is due at once, so no wall-clock time decides what runs.
        """
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        for _ in range(SETTLE_PASSES):
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)

    def _place(self, size: QSize, orientation: Qt.Orientation = Qt.Orientation.Vertical) -> None:
        """Docks the panel at the right as a side panel `size.width()` wide, or at the bottom as a strip
        `size.height()` high, in a window as high or as wide as the other side of `size`."""
        side = orientation == Qt.Orientation.Vertical
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea if side else Qt.DockWidgetArea.BottomDockWidgetArea,
                                  self.dock)
        self.window.resize(QSize(size.width() + DOCK_WINDOW_MARGIN, size.height()) if side
                           else QSize(size.width(), size.height() + DOCK_WINDOW_MARGIN))
        self.window.resizeDocks([self.dock], [size.width() if side else size.height()], orientation)
        self.panel.set_orientation(orientation)
        self._settle()

    def _assert_nothing_overlaps(self, panel: Optional[ColorControlPanel] = None) -> None:
        """Asserts that the header and shown sections sit inside the panel, `self.panel` by default, without
        overlapping, the ring sits inside the Wheel section, and the recent colors get every row they wrap to."""
        panel = self.panel if panel is None else panel
        bounds = QRect(QPoint(), panel.size())
        parts: list[QWidget] = [panel.parts.header, *[section for section in panel.sections if section.isVisible()]]
        rects = [QRect(part.mapTo(panel, QPoint()), part.size()) for part in parts]
        for index, rect in enumerate(rects):
            self.assertTrue(bounds.contains(rect), f'{parts[index]} at {rect} outside {bounds}')
            for other in rects[index + 1:]:
                self.assertFalse(rect.intersects(other), f'{rect} overlaps {other}')
        ring = panel.parts.ring_square
        wheel = panel.sections[0]
        self.assertTrue(QRect(wheel.mapTo(panel, QPoint()), wheel.size()).contains(
            QRect(ring.mapTo(panel, QPoint()), ring.size())))
        grid = panel.parts.recent_colors_row.grid
        self.assertGreaterEqual(grid.height(), grid.heightForWidth(grid.width()))

    def test_panel_keeps_off_the_dock_edges(self) -> None:
        """The standalone panel has a `DockPanel`'s inset on every side, and the Tools panel's copy, which its
        `DockPanel` insets, has none."""
        tool_panel = ToolPanel(self.app_config, self.cache, self.key_config)
        margin = tool_panel.layout().contentsMargins().left()
        self.assertGreater(margin, 0)
        margins = self.panel.layout().contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()), (margin,) * 4)
        self.assertEqual(_inset(ColorControlPanel(self.app_config, self.cache, self.key_config)), QSize(0, 0))

    def test_wrapped_recent_colors_keep_the_wheel_clear(self) -> None:
        """Recent colors that wrap to a second row get its height, so the ring grows only into room that is left."""
        self._place(STANDALONE_SIZE)
        grid = self.panel.parts.recent_colors_row.grid
        self.assertGreater(grid.heightForWidth(grid.width()), grid.minimumSizeHint().height())
        self.assertFalse(self.panel.sections[0].is_collapsed())
        self.assertFalse(self.panel.sections[1].is_collapsed())
        self._assert_nothing_overlaps()

    def test_tall_strip_ring_stays_in_its_column(self) -> None:
        """In a strip taller than wide, the ring grows only as far as the sections' columns, as the plan packed them,
        still fit. A larger ring can move a section to another column, and the ring keeps out of that column.

        The panel is a window of its own, since a bottom dock in the test window can't be made this tall.
        """
        panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)
        panel.show()
        for size in TALL_STRIP_SIZES:
            with self.subTest(size=size):
                panel.resize(size)
                panel.set_orientation(Qt.Orientation.Horizontal)
                self._settle()
                self.assertEqual(panel.size(), size)
                self.assertEqual(panel.orientation, Orientation.STRIP)
                self.assertFalse(panel.sections[0].is_collapsed())
                self._assert_nothing_overlaps(panel)

    def test_picking_message_wraps_and_makes_room(self) -> None:
        """The screen picking message wraps to the header's width, so a strip's header column keeps its width, and the
        panel plans again to make room for it."""
        for size, orientation in ((STANDALONE_SIZE, Qt.Orientation.Vertical),
                                  (STANDALONE_STRIP_SIZE, Qt.Orientation.Horizontal)):
            with self.subTest(orientation=orientation):
                self._place(size, orientation)
                header = self.panel.parts.header
                width = header.width()
                header.color_previewed.emit(QPoint(1234, 567), QColor('#000000'))
                self._settle()
                label = header.picking_label
                self.assertFalse(label.isHidden())
                self.assertEqual(header.width(), width)
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
                self._assert_nothing_overlaps()
                header.stopped_color_picking.emit()
                self._settle()

    def test_resize_during_a_plan_plans_again(self) -> None:
        """A plan's trial arrangements can apply a pending dock resize, and the panel then plans for its new size."""
        self._place(QSize(RESIZED_DOCK_WIDTHS[0], RESIZED_WINDOW_HEIGHT))
        self.window.resizeDocks([self.dock], [RESIZED_DOCK_WIDTHS[1]], Qt.Orientation.Horizontal)
        self.panel.set_orientation(Qt.Orientation.Vertical)
        self._settle()
        planner = self.panel._planner  # pylint: disable=protected-access
        assert planner is not None
        self.assertEqual(planner.available, self.panel.size())
        self._assert_nothing_overlaps()

    def test_first_side_plan_in_its_own_window(self) -> None:
        """A panel first planned as a strip, then arranged as a side panel, gives each section its full height.

        Rearranging takes the sections out of their layout and adds them again, which leaves stale cached sizes unless
        the old layout items are deleted."""
        panel = ColorControlPanel(self.app_config, self.cache, self.key_config, standalone=True)
        self.panel = panel
        panel.resize(STANDALONE_WINDOW_SIZE)
        panel.show()
        panel.set_orientation(Qt.Orientation.Vertical)
        self._settle()
        self._assert_nothing_overlaps()
        panel.close()


class ColorDialogTest(IntraPaintTestCase):
    """Tests ColorDialog's comparison, without opening it."""

    def setUp(self) -> None:
        super().setUp()
        self.app_config.set(AppConfig.SAVED_COLORS, [])
        self.dialog = ColorDialog(self.app_config, self.cache)
        self.dialog.selected_color = QColor('#336699')
        self.dialog.comparison.set_original(QColor('#336699'))
        self.comparison = self.dialog.comparison

    def _click(self, point: QPoint) -> None:
        QtTest.QTest.mouseClick(self.comparison, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)

    def test_header_holds_comparison(self) -> None:
        """The comparison sits in the picker's header."""
        self.assertIs(self.dialog.color_picker.header.findChild(ColorComparison), self.comparison)

    def test_clicking_original_reverts(self) -> None:
        """Clicking the starting color goes back to it; clicking the new color does nothing."""
        self.dialog.selected_color = QColor('#ff0000')
        new_half = QPoint(self.comparison.width() * 3 // 4, self.comparison.height() // 2)
        self._click(new_half)
        self.assertEqual(self.dialog.selected_color, QColor('#ff0000'))
        self._click(self.comparison.original_bounds().center())
        self.assertEqual(self.dialog.selected_color, QColor('#336699'))

    def test_comparison_shows_both_colors(self) -> None:
        """The comparison draws the starting color on the left and the new color on the right."""
        self.dialog.selected_color = QColor('#ff0000')
        image = self.comparison.grab().toImage()
        original_center = self.comparison.original_bounds().center()
        self.assertEqual(image.pixelColor(original_center).rgb(), QColor('#336699').rgb())
        new_center = QPoint(self.comparison.width() * 3 // 4, self.comparison.height() // 2)
        self.assertEqual(image.pixelColor(new_center).rgb(), QColor('#ff0000').rgb())
