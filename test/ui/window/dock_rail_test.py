"""Tests the icon rails: dock buttons that toggle docks and follow them between edges, the Generate button, and the
recent tools that fill only the space the rail has left."""
import sys
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel
from shiboken6 import delete

from intrapaint.config.application_config import AppConfig
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.tool_controller import ToolController
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.ink_style import PRIMARY_BUTTON_PROPERTY, caution_color
from intrapaint.ui.widget.key_hint_label import KeyHintLabel
from intrapaint.ui.widget.tool_button import ToolButton
from intrapaint.ui.window.dock_placement import DockEdge
from intrapaint.ui.window.dock_rail import RULE_SPACE, DockRail
from intrapaint.ui.window.rail_drag import RailDrop, RailReorder
from intrapaint.ui.window.rail_style import RAIL_SPACING, SIDE_RAIL_WIDTH
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import APP_STATE_EDITING
from test.base_test_case import IntraPaintTestCase
from test.ui.window.procedural_layout import use_procedural_layout

app = QApplication.instance() or QApplication(sys.argv)

LARGE_SCREEN = QSize(4000, 4000)
Area = Qt.DockWidgetArea


class DockRailTest(IntraPaintTestCase):
    """Builds a MainWindow with filled docks and a real tool controller, without AppController."""

    def setUp(self) -> None:
        super().setUp()
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: LARGE_SCREEN)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        size = QSize(64, 64)
        image_stack = ImageStack(size, size, size, size, self.undo_stack, self.app_config, self.cache)
        self.window = MainWindow(image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.window.dock(DockID.TOOLS).set_content(QLabel('tools'))
        self.window.dock(DockID.GENERATION).set_content(QLabel('generation'))
        self.tool_controller = ToolController(image_stack, self.window.image_panel.image_viewer, self.app_config,
                                              self.cache,
                                              self.key_config, use_hotkeys=False)
        self.window.set_tool_controller(self.tool_controller)
        self.window.resize(1280, 720)
        self.window.show()
        self.window.layout().activate()
        self.right_rail = self.window.rails.rail(Area.RightDockWidgetArea)

    def tearDown(self) -> None:
        if self.window is not None:
            self.window.hide()
        super().tearDown()

    def _button(self, dock):
        return next(button for button in self.right_rail.buttons if button.dock is dock)

    def _fill_lower_docks(self) -> None:
        for dock in self.window.lower_docks:
            dock.set_content(QLabel(dock.windowTitle()))
        self.window.layout().activate()

    def _start(self, widget, side: bool = True) -> int:
        """Returns where a widget starts along a rail, in window coordinates."""
        position = widget.mapTo(self.window, QPoint(0, 0))
        return position.y() if side else position.x()

    def _end(self, widget, side: bool = True) -> int:
        return self._start(widget, side) + (widget.height() if side else widget.width())

    def test_deleting_the_open_window_raises_nothing(self) -> None:
        """Deleting the window while it shows its docks raises nothing from the slots the docks report changes to."""
        errors: list[BaseException] = []
        # PySide reports an exception raised in a slot through sys.excepthook rather than raising it.
        with patch.object(sys, 'excepthook', lambda _type, value, _tb: errors.append(value)):
            delete(self.window)
        self.window = None
        self.assertEqual([], errors)

    def test_buttons_line_up_with_their_groups(self) -> None:
        """Each tab group's buttons start where its open dock starts, with a rule before the second group."""
        self._fill_lower_docks()
        window = self.window
        groups = self.right_rail.groups
        self.assertEqual([[button.dock for button in group] for group in groups],
                         [window.upper_docks, window.lower_docks])
        first_start = self._start(groups[0][0])
        self.assertGreaterEqual(first_start, window.dock(DockID.TOOLS).y())
        self.assertLess(first_start, window.dock(DockID.TOOLS).y() + RULE_SPACE)
        self.assertEqual(self._start(groups[1][0]), window.dock(DockID.LAYERS).y())
        self.assertEqual(len(self.right_rail.rules), 1)
        rule = self.right_rail.rules[0]
        self.assertLess(self._end(rule), window.dock(DockID.LAYERS).y())
        self.assertGreater(self._start(rule), window.dock(DockID.LAYERS).y() - RULE_SPACE)

    def test_buttons_follow_a_moved_split(self) -> None:
        """Resizing the split between two groups moves the second group's buttons with it."""
        self._fill_lower_docks()
        window = self.window
        layers_button = self.right_rail.groups[1][0]
        for height in (200, 400):
            window.resizeDocks([window.dock(DockID.TOOLS)], [height], Qt.Orientation.Vertical)
            window.layout().activate()
            self.assertEqual(self._start(layers_button), window.dock(DockID.LAYERS).y(), height)

    def test_groups_split_side_by_side_line_up_in_a_strip_rail(self) -> None:
        """In the bottom area, a dock split to the right of another has its button start at its left edge."""
        self._fill_lower_docks()
        window = self.window
        bottom = Area.BottomDockWidgetArea
        window.addDockWidget(bottom, window.dock(DockID.LAYERS), Qt.Orientation.Horizontal)
        window.addDockWidget(bottom, window.dock(DockID.TOOLS), Qt.Orientation.Horizontal)
        window.resizeDocks([window.dock(DockID.LAYERS), window.dock(DockID.TOOLS)], [600, 600], Qt.Orientation.Horizontal)
        window.rails.sync()
        window.layout().activate()
        groups = window.rails.rail(bottom).groups
        self.assertEqual([[button.dock for button in group] for group in groups],
                         [[window.dock(DockID.LAYERS)], [window.dock(DockID.TOOLS)]])
        self.assertGreater(window.dock(DockID.TOOLS).x(), self._end(groups[0][0], side=False))
        self.assertEqual(self._start(groups[1][0], side=False), window.dock(DockID.TOOLS).x())

    def test_a_group_near_the_rail_end_ends_there(self) -> None:
        """A dock too narrow for its button at the end of a strip rail has its button end at the rail's end."""
        self._fill_lower_docks()
        window = self.window
        bottom = Area.BottomDockWidgetArea
        window.addDockWidget(bottom, window.dock(DockID.LAYERS), Qt.Orientation.Horizontal)
        window.addDockWidget(bottom, window.dock(DockID.TOOLS), Qt.Orientation.Horizontal)
        window.resizeDocks([window.dock(DockID.LAYERS), window.dock(DockID.TOOLS)], [1000, 20], Qt.Orientation.Horizontal)
        window.rails.sync()
        window.layout().activate()
        rail = window.rails.rail(bottom)
        layers_button, tools_button = rail.buttons[0], rail.buttons[1]
        self.assertGreater(self._start(tools_button, side=False), self._end(layers_button, side=False) + RULE_SPACE)
        self.assertLess(self._start(tools_button, side=False), window.dock(DockID.TOOLS).x())
        self.assertLessEqual(self._end(tools_button, side=False), self._end(rail, side=False))

    def test_a_closed_group_follows_the_group_before_it(self) -> None:
        """A group with no open dock packs in after the previous group, keeping its buttons."""
        self._fill_lower_docks()
        self.window.dock(DockID.LAYERS).hide()
        self.window.layout().activate()
        groups = self.right_rail.groups
        self.assertEqual(len(groups), 2)
        last_upper = [button for button in groups[0] if not button.isHidden()][-1]
        self.assertEqual(self._start(groups[1][0]), self._end(last_upper) + RULE_SPACE)

    def test_groups_that_dont_fit_their_docks_pack_without_overlap(self) -> None:
        """When the upper group's dock is shorter than its buttons, the next group's buttons come after them."""
        self._fill_lower_docks()
        window = self.window
        window.resizeDocks([window.dock(DockID.TOOLS)], [40], Qt.Orientation.Vertical)
        window.layout().activate()
        buttons = [button for button in self.right_rail.buttons if not button.isHidden()]
        for earlier, later in zip(buttons, buttons[1:]):
            self.assertLessEqual(self._end(earlier), self._start(later))

    def test_recent_tools_stop_before_the_next_group(self) -> None:
        """The recent tools follow the Tools group's buttons and end before the next group's rule."""
        self._fill_lower_docks()
        window = self.window
        strip = window.rails.recent_tools
        assert strip is not None
        upper = [button for button in self.right_rail.groups[0] if not button.isHidden()]
        self.assertEqual(self._start(strip), self._end(upper[-1]) + RAIL_SPACING)
        self.assertLessEqual(self._end(strip), self._start(self.right_rail.rules[0]))

    def test_side_rail_is_narrow_with_a_button_per_dock_with_content(self) -> None:
        """The right rail shows the Tools and Image Generation buttons, not ControlNet's, at the side rail width."""
        self.assertTrue(self.right_rail.isVisible())
        shown = [button.dock for button in self.right_rail.buttons if not button.isHidden()]
        self.assertEqual(shown, [self.window.dock(DockID.TOOLS), self.window.dock(DockID.GENERATION)])
        for button in self.right_rail.buttons:
            if not button.isHidden():
                self.assertEqual(button.width(), SIDE_RAIL_WIDTH)

    def test_side_rail_keycaps_shorten_to_fit(self) -> None:
        """A side rail button shows its dock's binding as keycaps, compact if the full form is too wide, and none if
        even the shortest compact keycap is too wide."""
        dock = self.window.dock(DockID.TOOLS)
        button = self._button(dock)
        key = dock.shortcut_config_key
        assert key is not None
        # pylint: disable=protected-access
        self.key_config.set(key, ['F5'])
        self.assertEqual(button._key_labels(False), ['F5'])
        self.key_config.set(key, ['Shift+K'])
        self.assertEqual(button._key_labels(False), ['⇧K'])
        self.key_config.set(key, ['Ctrl+Alt+Shift+PgDown'])
        self.assertEqual(button._key_labels(False), [])
        self.assertLessEqual(button._keycap_size(False).width(), SIDE_RAIL_WIDTH)

    def test_clicking_the_active_button_hides_its_dock_and_clicking_again_shows_it(self) -> None:
        """A button hides its dock while the dock is showing, and shows and raises it otherwise."""
        tools = self.window.dock(DockID.TOOLS)
        button = self._button(tools)
        self.assertTrue(tools.is_showing)
        self.assertTrue(button.isChecked())
        button.click()
        self.assertFalse(tools.is_showing)
        self.assertFalse(button.isChecked())
        button.click()
        self.assertTrue(tools.is_showing)
        self.assertTrue(button.isChecked())

    def test_clicking_a_button_raises_a_dock_behind_a_tab(self) -> None:
        """A dock hidden behind another tab comes to the front when its button is clicked."""
        generation = self.window.dock(DockID.GENERATION)
        self.assertFalse(generation.is_showing)
        self._button(generation).click()
        self.assertTrue(generation.is_showing)
        self.assertFalse(self.window.dock(DockID.TOOLS).is_showing)

    def test_button_follows_its_dock_to_another_area(self) -> None:
        """Moving a dock to another window edge moves its button to that edge's rail, as an icon and name strip."""
        tools = self.window.dock(DockID.TOOLS)
        self.window.addDockWidget(Area.BottomDockWidgetArea, tools)
        tools.show()
        bottom_rail = self.window.rails.rail(Area.BottomDockWidgetArea)
        self.assertIn(tools, [button.dock for button in bottom_rail.buttons])
        self.assertNotIn(tools, [button.dock for button in self.right_rail.buttons])
        self.assertFalse(bottom_rail.is_side)
        self.assertTrue(bottom_rail.isVisible())

    def test_generate_button_shows_while_generation_dock_is_not_showing(self) -> None:
        """Generate is primary styled, names its key in the tooltip, and emits the window's generate signal."""
        generate = self.window.rails.generate_button
        self.assertTrue(generate.property(PRIMARY_BUTTON_PROPERTY))
        self.assertEqual(self.key_config.get(KeyConfig.GENERATE_SHORTCUT), ['F4'])
        self.assertIn('<img', generate.toolTip(), 'the tooltip shows the key as a keycap')
        self.assertFalse(self.window.dock(DockID.GENERATION).is_showing)
        self.assertFalse(generate.isHidden())
        self.app_state.set_app_state(APP_STATE_EDITING)
        emitted = []
        self.window.generate_signal.connect(lambda: emitted.append(True))
        generate.click()
        self.assertEqual(emitted, [True])
        self._button(self.window.dock(DockID.GENERATION)).click()
        self.assertTrue(generate.isHidden())

    def test_recent_tools_fill_only_the_space_left_over(self) -> None:
        """The recent tools shown follow the rail's height up to the configured count, and never change the window's
        minimum size."""
        strip = self.window.rails.recent_tools
        assert strip is not None
        self.app_config.set(AppConfig.TOOLBAR_TOOL_BUTTON_COUNT, 6)
        self.window.layout().activate()
        self.assertEqual(len(strip.shown_tools), 6)
        minimum_with_six = self.window.minimumSizeHint()
        self.app_config.set(AppConfig.TOOLBAR_TOOL_BUTTON_COUNT, 1)
        self.window.layout().activate()
        self.assertEqual(len(strip.shown_tools), 1)
        self.assertEqual(self.window.minimumSizeHint(), minimum_with_six)
        self.app_config.set(AppConfig.TOOLBAR_TOOL_BUTTON_COUNT, 99)
        self.window.layout().activate()
        self.assertEqual(self.window.minimumSizeHint(), minimum_with_six)
        self.window.resize(1280, 560)
        self.window.layout().activate()
        fit = len(strip.shown_tools)
        self.window.resize(1280, 900)
        self.window.layout().activate()
        self.assertGreater(len(strip.shown_tools), fit)

    def test_recent_tool_buttons_hide_their_key_hints(self) -> None:
        """The 32 px recent tool buttons show no key hint, which would cover the icon."""
        strip = self.window.rails.recent_tools
        assert strip is not None
        for button in strip.findChildren(ToolButton):
            self.assertTrue(button.isHidden() or button.width() == SIDE_RAIL_WIDTH)
            self.assertTrue(button.findChild(KeyHintLabel).isHidden())

    def test_rails_hide_while_the_image_selector_is_showing(self) -> None:
        """Every rail hides with the docks, and comes back with them."""
        self.window.set_image_selector_visible(True)
        self.assertTrue(self.right_rail.isHidden())
        self.window.set_image_selector_visible(False)
        self.assertTrue(self.right_rail.isVisible())


    def test_badge_shows_only_while_the_dock_is_hidden(self) -> None:
        """A dock's badge text appears on its button while the dock is behind another in its group, and the tooltip
        names it."""
        dock = self.window.dock(DockID.GENERATION)
        button = self._button(dock)
        dock.open_in_group()
        dock.set_badge('2', 'ControlNet: 2 units on')
        self.assertEqual(button.badge_text, '')
        self.assertNotIn('2 units on', button.toolTip())
        self.window.dock(DockID.TOOLS).open_in_group()
        self.assertEqual(button.badge_text, '2')
        self.assertIn('ControlNet: 2 units on', button.toolTip())
        dock.open_in_group()
        self.assertEqual(button.badge_text, '')
        self.assertNotIn('2 units on', button.toolTip())
        self.window.dock(DockID.TOOLS).open_in_group()
        dock.set_badge('')
        self.assertEqual(button.badge_text, '')
        self.assertNotIn('2 units on', button.toolTip())

    def test_caution_badge_takes_the_caution_color(self) -> None:
        """A caution badge draws its pill in the caution color, and an ordinary badge doesn't."""
        dock = self.window.dock(DockID.GENERATION)
        button = self._button(dock)
        self.window.dock(DockID.TOOLS).open_in_group()
        caution = caution_color()
        assert caution is not None

        def _has_caution_pixel() -> bool:
            image = button.grab().toImage()
            return any(image.pixelColor(x, y).rgb() == caution.rgb()
                       for x in range(image.width()) for y in range(image.height()))

        dock.set_badge('1', 'ControlNet: 1 unit on')
        self.assertFalse(_has_caution_pixel())
        dock.set_badge('!', 'ControlNet: 1 of 1 enabled units skipped.', caution=True)
        self.assertTrue(dock.badge_caution)
        self.assertTrue(_has_caution_pixel())
        self.assertIn('skipped', button.toolTip())

    def _crowded_rail(self, edge: DockEdge) -> DockRail:
        """Fills every dock and moves them all to one edge, so its rail holds every button in one group."""
        self._fill_lower_docks()
        self.window.move_all_docks_to_edge(edge)
        self.window.layout().activate()
        return self.window.rails.rail(edge.value)

    def _set_rail_length(self, rail: DockRail, length: int) -> None:
        """Gives the rail's content a length directly, below what the window's layout would allow."""
        content = rail.content
        if rail.is_side:
            content.resize(content.width(), length)
        else:
            content.resize(length, content.height())

    def _shown_items(self, rail: DockRail) -> list:
        items = [button for button in rail.buttons if not button.isHidden()]
        for item in (rail.overflow_button, rail.generate_button):
            if item is not None and not item.isHidden():
                items.append(item)
        return items

    def _assert_fits(self, rail: DockRail, length: int) -> None:
        """Asserts the rail's shown items don't overlap and lie within its length, the open docks' buttons and
        Generate are shown, and every dock with content is either on the rail or in the overflow menu."""
        side = rail.is_side
        spans = sorted((item.y(), item.y() + item.height()) if side else (item.x(), item.x() + item.width())
                       for item in self._shown_items(rail))
        for (_start, end), (start, _end) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)
        self.assertGreaterEqual(spans[0][0], 0)
        self.assertLessEqual(spans[-1][1], length)
        overflowed = [dock for group in rail.overflow_button.groups for dock in group]
        self.assertEqual(rail.overflow_button.isHidden(), len(overflowed) == 0)
        for button in rail.buttons:
            if not button.dock.is_available:
                continue
            self.assertNotEqual(button.isHidden(), button.dock not in overflowed, button.dock.windowTitle())
            if button.is_open:
                self.assertFalse(button.isHidden(), button.dock.windowTitle())
        generate = rail.generate_button
        if generate is not None and not self.window.dock(DockID.GENERATION).is_showing:
            self.assertFalse(generate.isHidden())

    def _assert_shrinks_then_overflows(self, edge: DockEdge) -> None:
        """Shortening the rail steps it from full size to compact to overflowing, fitting at every length."""
        rail = self._crowded_rail(edge)
        full_length = rail.content.sizeHint().height() if rail.is_side else rail.content.sizeHint().width()
        minimum = rail.content.minimumSizeHint()
        min_length = minimum.height() if rail.is_side else minimum.width()
        forms = []
        for length in range(full_length + 40, min_length - 1, -4):
            with self.subTest(length=length):
                self._set_rail_length(rail, length)
                self._assert_fits(rail, length)
                shown = [button for button in rail.buttons if not button.isHidden()]
                form = 'overflow' if not rail.overflow_button.isHidden() \
                    else 'compact' if all(button.compact for button in shown) else 'full'
                if len(forms) == 0 or forms[-1] != form:
                    forms.append(form)
        self.assertEqual(forms, ['full', 'compact', 'overflow'])

    def test_strip_rail_shrinks_then_overflows(self) -> None:
        """A crowded strip rail drops names, then hides the buttons that don't fit behind its overflow button."""
        self._assert_shrinks_then_overflows(DockEdge.TOP)

    def test_side_rail_shrinks_then_overflows(self) -> None:
        """A crowded side rail drops keycaps, then hides the buttons that don't fit behind its overflow button."""
        self._assert_shrinks_then_overflows(DockEdge.RIGHT)

    def test_rail_minimum_doesnt_grow_with_closed_docks(self) -> None:
        """Adding closed docks to a rail leaves its minimum length as it was."""
        edges = (DockEdge.TOP, DockEdge.RIGHT)
        few = {}
        for edge in edges:
            self.window.move_all_docks_to_edge(edge)
            self.window.layout().activate()
            few[edge] = self.window.rails.rail(edge.value).content.minimumSizeHint()
        for edge in edges:
            with self.subTest(edge=edge):
                rail = self._crowded_rail(edge)
                self.assertGreater(len(rail.buttons), 2)
                self.assertEqual(rail.content.minimumSizeHint(), few[edge])

    def test_overflow_menu_lists_and_opens_hidden_docks(self) -> None:
        """At its minimum length, a rail lists each hidden dock in the overflow menu, and choosing one opens it."""
        rail = self._crowded_rail(DockEdge.TOP)
        self._set_rail_length(rail, rail.content.minimumSizeHint().width())
        hidden = [button.dock for button in rail.buttons if button.isHidden() and button.dock.is_available]
        self.assertGreater(len(hidden), 0)
        menu = rail.overflow_button.build_menu()
        actions = [action for action in menu.actions() if not action.isSeparator()]
        self.assertEqual([action.text() for action in actions], [dock.windowTitle() for dock in hidden])
        self.assertFalse(any(action.isChecked() for action in actions))
        actions[0].trigger()
        self.assertTrue(hidden[0].is_showing)
        self.assertFalse(self._button_in(rail, hidden[0]).isHidden())
        menu.deleteLater()

    @staticmethod
    def _button_in(rail: DockRail, dock):
        return next(button for button in rail.buttons if button.dock is dock)

    def test_overflow_button_shows_a_hidden_caution_badge(self) -> None:
        """A caution badge on a hidden dock draws on the overflow button, and its tooltip names it."""
        rail = self._crowded_rail(DockEdge.TOP)
        dock = self.window.dock(DockID.GENERATION)
        self.assertFalse(dock.is_showing)
        self._set_rail_length(rail, rail.content.minimumSizeHint().width())
        self.assertTrue(self._button_in(rail, dock).isHidden())
        caution = caution_color()
        assert caution is not None
        overflow = rail.overflow_button

        def _has_caution_pixel() -> bool:
            image = overflow.grab().toImage()
            return any(image.pixelColor(x, y).rgb() == caution.rgb()
                       for x in range(image.width()) for y in range(image.height()))

        self.assertFalse(_has_caution_pixel())
        dock.set_badge('!', 'ControlNet: 1 of 1 enabled units skipped.', caution=True)
        self.assertFalse(overflow.isHidden())
        self.assertTrue(_has_caution_pixel())
        self.assertIn('skipped', overflow.toolTip())

    def test_drops_measure_only_the_buttons_on_the_rail(self) -> None:
        """Along an overflowing rail, every drop targets a dock whose button is on the rail."""
        rail = self._crowded_rail(DockEdge.TOP)
        self._set_rail_length(rail, rail.content.minimumSizeHint().width() + 60)
        shown = {button.dock for button in rail.buttons if not button.isHidden()}
        self.assertFalse(rail.overflow_button.isHidden())
        dragged = next(iter(shown))
        content = rail.content
        for along in range(0, content.width(), 3):
            global_pos = content.mapToGlobal(QPoint(along, content.height() // 2))
            drop = self.window.rail_drag.drop_in(rail, dragged, global_pos)
            if isinstance(drop, RailDrop):
                self.assertIn(drop.target, shown)
            elif isinstance(drop, RailReorder) and drop.before is not None:
                self.assertIn(drop.before, shown)
