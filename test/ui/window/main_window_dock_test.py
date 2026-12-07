"""Tests MainWindow's docks: the procedural layout (`test.ui.window.procedural_layout`), docks without content, keys,
saved layouts, the image selector, and the orientation and size each dock reports to its panel."""
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel, QTabBar

from intrapaint.config.cache import Cache
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.layout.dock_panel import DockPanel, PanelLayout
from intrapaint.ui.layout.panel_fit import REQUIRED, Orientation
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow, DEFAULT_SIDE_DOCK_WIDTH, DOCK_STATE_VERSION
from intrapaint.ui.window.panel_dock import PanelDock
from test.base_test_case import IntraPaintTestCase
from test.ui.window.procedural_layout import use_procedural_layout

app = QApplication.instance() or QApplication(sys.argv)

LANDSCAPE_SCREEN = QSize(4000, 3000)
PORTRAIT_SCREEN = QSize(3000, 4000)
Area = Qt.DockWidgetArea


class _OrientedContent(QLabel):
    """Content with an unmigrated panel's `set_orientation`, recording each call."""

    def __init__(self) -> None:
        super().__init__('content')
        self.orientations: list[Qt.Orientation] = []

    def set_orientation(self, orientation: Qt.Orientation) -> None:
        """Records the orientation."""
        self.orientations.append(orientation)


class _SamplePanel(DockPanel):
    """A migrated panel with one control."""

    def build(self, ui: PanelLayout) -> None:
        ui.section('Sample').add(QLabel('control'), REQUIRED)


class MainWindowDockTest(IntraPaintTestCase):
    """Builds MainWindows without AppController, on a screen large enough for any window size used."""

    def setUp(self) -> None:
        super().setUp()
        # The lambda captures this holder, not `self`: the patch holds the lambda, and the test holds the patch. The lambda replaces the function outright, since a
        # mock would keep the window it is called with.
        screen = SimpleNamespace(size=LANDSCAPE_SCREEN)
        self._screen = screen
        screen_patch = patch('intrapaint.ui.window.main_window.get_screen_size', new=lambda *_: screen.size)
        screen_patch.start()
        self.addCleanup(screen_patch.stop)
        use_procedural_layout(self)
        test_size = QSize(64, 64)
        self.image_stack = ImageStack(test_size, test_size, test_size, test_size, self.undo_stack, self.app_config,
                                      self.cache)
        self.windows: list[MainWindow] = []
        self.window = self._new_window()

    def tearDown(self) -> None:
        for window in self.windows:
            window.hide()
        super().tearDown()

    def _new_window(self, size: QSize = QSize(1280, 720), fill: bool = True) -> MainWindow:
        window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                            self.key_config)
        self.windows.append(window)
        if fill:
            window.dock(DockID.TOOLS).set_content(QLabel('tools'))
            window.dock(DockID.GENERATION).set_content(QLabel('generation'))
            window.dock(DockID.LAYERS).set_content(QLabel('layers'))
            window.dock(DockID.COLOR).set_content(QLabel('color'))
            window.dock(DockID.NAVIGATION).set_content(QLabel('navigation'))
        window.resize(size)
        window.show()
        window.layout().activate()
        return window

    @staticmethod
    def _group(dock: PanelDock) -> set[str]:
        """Returns the object names of a dock and every dock tabified with it, open or closed."""
        return {dock.objectName(), *(other.objectName() for other in dock.group_mates())}

    @staticmethod
    def _shown_tab_bars(window: MainWindow) -> list[QTabBar]:
        """Returns the window's dock tab bars that take up space."""
        return [tab_bar for tab_bar in window.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
                if not tab_bar.isHidden() and not tab_bar.size().isNull()]

    @staticmethod
    def _open_docks(window: MainWindow) -> set[str]:
        return {dock.objectName() for dock in window.docks if not dock.isHidden()}

    def test_procedural_layout(self) -> None:
        """Every dock starts in the right area. Tools and Layers are the open docks of the upper and lower groups, and
        Tools shows at its default width above Layers, with no tab bar drawn."""
        window = self.window
        for dock in window.docks:
            self.assertEqual(window.dockWidgetArea(dock), Area.RightDockWidgetArea)
        self.assertEqual(self._group(window.dock(DockID.LAYERS)), {dock.objectName() for dock in window.lower_docks})
        self.assertEqual(self._group(window.dock(DockID.TOOLS)), {dock.objectName() for dock in window.upper_docks})
        self.assertEqual(self._open_docks(window), {window.dock(DockID.TOOLS).objectName(), window.dock(DockID.LAYERS).objectName()})
        self.assertTrue(window.dock(DockID.LAYERS).is_showing)
        self.assertTrue(window.dock(DockID.TOOLS).is_showing)
        self.assertLess(window.dock(DockID.TOOLS).geometry().bottom(), window.dock(DockID.LAYERS).geometry().top())
        self.assertGreaterEqual(window.dock(DockID.TOOLS).width(), DEFAULT_SIDE_DOCK_WIDTH)
        self.assertEqual(self._shown_tab_bars(window), [])

    def test_procedural_layout_on_portrait_screen(self) -> None:
        """On a screen taller than wide, the procedural layout uses the bottom area."""
        self._screen.size = PORTRAIT_SCREEN
        window = self._new_window(QSize(1080, 1700))
        for dock in window.docks:
            self.assertEqual(window.dockWidgetArea(dock), Area.BottomDockWidgetArea)

    def test_empty_dock_is_hidden_and_stays_closed_behind_its_group(self) -> None:
        """A dock without content hides with its toggle action. Content arriving while another dock of its group is
        open leaves it closed in that group."""
        controlnet = self.window.dock(DockID.CONTROLNET)
        self.assertTrue(controlnet.isHidden())
        self.assertFalse(controlnet.toggleViewAction().isVisible())
        controlnet.set_open(True)
        controlnet.set_content(QLabel('controlnet'))
        self.assertTrue(controlnet.isHidden())
        self.assertFalse(controlnet.open_when_available)
        self.assertTrue(controlnet.toggleViewAction().isVisible())
        self.assertIn(controlnet.objectName(), self._group(self.window.dock(DockID.TOOLS)))
        self.assertTrue(self.window.dock(DockID.TOOLS).is_showing)

    def test_empty_dock_opens_when_its_group_has_no_open_dock(self) -> None:
        """Content arriving for a dock that should open, in a group with no open dock, opens it."""
        controlnet = self.window.dock(DockID.CONTROLNET)
        self.window.dock(DockID.TOOLS).hide()
        controlnet.set_open(True)
        controlnet.set_content(QLabel('controlnet'))
        self.assertTrue(controlnet.is_showing)

    def test_opening_a_dock_closes_the_rest_of_its_group(self) -> None:
        """Opening a closed dock by key, toggle action or `set_open` takes the place of its group's open dock, at the
        same size, and leaves the other group alone."""
        window = self.window
        tools, generation = window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)
        tools_geometry = tools.geometry()
        openers = {
            'key': lambda dock: dock.toggle_from_key(),
            'toggle action': lambda dock: dock.toggleViewAction().trigger(),
            'set_open': lambda dock: dock.set_open(True)
        }
        for name, open_dock in openers.items():
            with self.subTest(opener=name):
                open_dock(generation)
                window.layout().activate()
                self.assertEqual(self._open_docks(window), {generation.objectName(), window.dock(DockID.LAYERS).objectName()})
                self.assertEqual(generation.geometry(), tools_geometry)
                self.assertEqual(self._shown_tab_bars(window), [])
                open_dock(tools)
                window.layout().activate()
                self.assertEqual(self._open_docks(window), {tools.objectName(), window.dock(DockID.LAYERS).objectName()})

    def test_docking_a_floating_dock_into_its_group_closes_the_rest(self) -> None:
        """A floating dock that docks back into its tab group, as after a mouse drop, is the group's open dock, and
        moves to the front of the group's order once Qt has placed it."""
        window = self.window
        window.dock(DockID.GENERATION).toggle_from_key()
        window.dock(DockID.GENERATION).setFloating(True)
        window.dock(DockID.TOOLS).toggle_from_key()
        self.assertFalse(window.dock(DockID.TOOLS).isHidden())
        deferred = []
        with patch('intrapaint.ui.window.panel_dock.QTimer.singleShot',
                   new=lambda _msec, _context, call: deferred.append(call)):
            window.dock(DockID.GENERATION).setFloating(False)
        self.assertTrue(window.dock(DockID.TOOLS).isHidden())
        self.assertFalse(window.dock(DockID.GENERATION).isHidden())
        self.assertEqual(len(deferred), 1)
        deferred[0]()
        self.assertEqual(window.dock(DockID.GENERATION).group()[:2], [window.dock(DockID.GENERATION), window.dock(DockID.TOOLS)])

    def test_opening_a_dock_moves_it_to_the_front_of_its_group(self) -> None:
        """Opening a closed dock puts it first in its group's order, and leaves the other docks in their order."""
        window = self.window
        window.dock(DockID.NAVIGATION).toggle_from_key()
        self.assertEqual(window.dock(DockID.NAVIGATION).group(),
                         [window.dock(DockID.NAVIGATION), window.dock(DockID.LAYERS), window.dock(DockID.COLOR)])
        window.dock(DockID.LAYERS).set_open(True)
        self.assertEqual(window.dock(DockID.LAYERS).group(),
                         [window.dock(DockID.LAYERS), window.dock(DockID.NAVIGATION), window.dock(DockID.COLOR)])

    def test_closed_dock_stays_closed_across_content_changes(self) -> None:
        """Losing and regaining content keeps a closed dock closed, and an open dock open."""
        generation = self.window.dock(DockID.GENERATION)
        generation.hide()
        generation.set_content(None)
        generation.set_content(QLabel('other generator'))
        self.assertTrue(generation.isHidden())
        generation.open_in_group()
        generation.set_content(None)
        self.assertTrue(generation.isHidden())
        generation.set_content(QLabel('third generator'))
        self.assertFalse(generation.isHidden())

    def test_replaced_content_is_detached(self) -> None:
        """Replacing content takes the old panel out of the dock without deleting it."""
        old_content = self.window.dock(DockID.GENERATION).content
        assert old_content is not None
        new_content = QLabel('new')
        self.window.dock(DockID.GENERATION).set_content(new_content)
        self.assertIsNone(old_content.parentWidget())
        self.assertIs(self.window.dock(DockID.GENERATION).widget(), new_content)
        old_content.deleteLater()

    def test_key_toggles_dock(self) -> None:
        """The dock key opens a closed dock in place of its group's open dock, and closes the dock that is showing."""
        generation = self.window.dock(DockID.GENERATION)
        self.assertFalse(generation.is_showing)
        self.assertTrue(generation.toggle_from_key())
        self.assertTrue(generation.is_showing)
        self.assertTrue(self.window.dock(DockID.TOOLS).isHidden())
        self.assertTrue(generation.toggle_from_key())
        self.assertTrue(generation.isHidden())
        self.assertTrue(generation.toggle_from_key())
        self.assertTrue(generation.is_showing)

    def test_key_does_nothing_without_content(self) -> None:
        """An empty dock leaves its key unused, so the key event can go elsewhere."""
        self.assertFalse(self.window.dock(DockID.CONTROLNET).toggle_from_key())
        self.assertTrue(self.window.dock(DockID.CONTROLNET).isHidden())

    def test_saved_layout_round_trip(self) -> None:
        """A layout saved from one window restores the same areas, groups and dock sizes in another."""
        source = self.window
        source.removeDockWidget(source.dock(DockID.GENERATION))
        source.addDockWidget(Area.LeftDockWidgetArea, source.dock(DockID.GENERATION))
        source.dock(DockID.GENERATION).show()
        source.removeDockWidget(source.dock(DockID.TOOLS))
        source.addDockWidget(Area.BottomDockWidgetArea, source.dock(DockID.TOOLS))
        source.dock(DockID.TOOLS).show()
        source.dock(DockID.CONTROLNET).set_content(QLabel('controlnet'))
        source.layout().activate()
        saved = source.save_dock_state()

        restored = self._new_window()
        restored.dock(DockID.CONTROLNET).set_content(QLabel('controlnet'))
        self.assertTrue(restored.restore_dock_state(saved))
        restored.layout().activate()
        for source_dock, restored_dock in zip(source.docks, restored.docks):
            with self.subTest(dock=source_dock.objectName()):
                self.assertEqual(restored.dockWidgetArea(restored_dock), source.dockWidgetArea(source_dock))
                self.assertEqual(restored_dock.isHidden(), source_dock.isHidden())
                if not source_dock.isHidden():
                    self.assertEqual(restored_dock.geometry(), source_dock.geometry())

    def test_restored_front_tab_survives_late_content(self) -> None:
        """The dock open in its tab group when the layout was saved opens again once a restored window gets content,
        in the order AppController provides it."""
        self.window.dock(DockID.GENERATION).open_in_group()
        saved = self.window.save_dock_state()
        restored = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                              self.key_config)
        self.windows.append(restored)
        restored.restore_dock_state(saved)
        restored.dock(DockID.TOOLS).set_content(QLabel('tools'))
        restored.dock(DockID.GENERATION).set_content(QLabel('generation'))
        restored.resize(1280, 720)
        restored.show()
        restored.layout().activate()
        self.assertTrue(restored.dock(DockID.GENERATION).is_showing)
        self.assertTrue(restored.dock(DockID.TOOLS).isHidden())
        self.assertEqual(self._shown_tab_bars(restored), [])

    def test_restoring_a_group_with_two_open_docks_keeps_its_front_dock(self) -> None:
        """A saved layout with more than one open dock in a group, as older versions saved, restores with only the
        group's front dock open, whether the docks have content yet or not."""
        window = self.window
        with PanelDock.placing_docks():
            window.dock(DockID.GENERATION).show()
            window.dock(DockID.COLOR).show()
        window.dock(DockID.GENERATION).raise_()
        window.dock(DockID.COLOR).raise_()
        saved = window.saveState(DOCK_STATE_VERSION).toBase64().data().decode()
        expected = {window.dock(DockID.GENERATION).objectName(), window.dock(DockID.COLOR).objectName()}

        filled = self._new_window()
        self.assertTrue(filled.restore_dock_state(saved))
        self.assertEqual(self._open_docks(filled), expected)

        late = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                          self.key_config)
        self.windows.append(late)
        late.restore_dock_state(saved)
        for dock in late.docks:
            dock.set_content(QLabel(dock.windowTitle()))
        self.assertEqual(self._open_docks(late), expected)

    def test_invalid_saved_layout_uses_first_run_layout(self) -> None:
        """Garbage text, an empty state and a state with another version restore nothing and keep the default."""
        self.window.removeDockWidget(self.window.dock(DockID.TOOLS))
        self.window.addDockWidget(Area.LeftDockWidgetArea, self.window.dock(DockID.TOOLS))
        wrong_version = self.window.saveState(99).toBase64().data().decode()
        for saved in ('', 'not a saved state', wrong_version):
            with self.subTest(saved=saved[:12]):
                window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                    self.key_config)
                self.windows.append(window)
                self.assertFalse(window.restore_dock_state(saved))
                window.dock(DockID.TOOLS).set_content(QLabel('tools'))
                window.show()
                self.assertEqual(window.dockWidgetArea(window.dock(DockID.TOOLS)), Area.RightDockWidgetArea)
                self.assertFalse(window.dock(DockID.TOOLS).isHidden())

    def test_large_layout_restores_inside_small_window(self) -> None:
        """A layout saved in a 2400x1400 window keeps every dock inside a 1024x600 window, leaving the canvas room."""
        large = self._new_window(QSize(2400, 1400))
        large.removeDockWidget(large.dock(DockID.GENERATION))
        large.addDockWidget(Area.BottomDockWidgetArea, large.dock(DockID.GENERATION))
        large.dock(DockID.GENERATION).show()
        large.resizeDocks([large.dock(DockID.TOOLS)], [1200], Qt.Orientation.Horizontal)
        large.resizeDocks([large.dock(DockID.GENERATION)], [700], Qt.Orientation.Vertical)
        large.layout().activate()
        saved = large.save_dock_state()

        small = self._new_window(QSize(1024, 600))
        self.assertTrue(small.restore_dock_state(saved))
        small.layout().activate()
        window_rect = small.rect()
        for dock in small.docks:
            if dock.is_showing:
                self.assertTrue(window_rect.contains(dock.geometry()), dock.objectName())
        self.assertFalse(small.centralWidget().geometry().isEmpty())

    def test_empty_dock_open_at_exit_reopens_after_restore(self) -> None:
        """A dock that was open but empty when the layout was saved opens once a restored window gives it content."""
        self.window.dock(DockID.TOOLS).hide()
        self.window.dock(DockID.CONTROLNET).set_open(True)
        saved = self.window.save_dock_state()
        self.assertTrue(self.window.dock(DockID.CONTROLNET).isHidden())

        restored = self._new_window()
        restored.restore_dock_state(saved)
        self.assertTrue(restored.dock(DockID.CONTROLNET).isHidden())
        restored.dock(DockID.CONTROLNET).set_content(QLabel('controlnet'))
        self.assertFalse(restored.dock(DockID.CONTROLNET).isHidden())

    def test_image_selector_hides_docks_and_restores_layout(self) -> None:
        """The image selector hides every docked dock, and closing it brings back the layout from before, splits
        included."""
        window = self.window
        generation, layers = window.dock(DockID.GENERATION), window.dock(DockID.LAYERS)
        generation.open_in_group()
        window.layout().activate()
        window.resizeDocks([generation, layers], [150, 450], Qt.Orientation.Vertical)
        window.layout().activate()
        showing_geometry = {dock.objectName(): dock.geometry() for dock in (generation, layers)}
        window.set_image_selector_visible(True)
        for dock in window.docks:
            self.assertTrue(dock.isHidden(), dock.objectName())
        window.set_image_selector_visible(False)
        window.layout().activate()
        self.assertEqual(self._open_docks(window), {generation.objectName(), layers.objectName()})
        self.assertTrue(generation.is_showing)
        self.assertEqual({dock.objectName(): dock.geometry() for dock in (generation, layers)}, showing_geometry)

    def test_image_selector_keeps_floating_docks_open_and_disabled(self) -> None:
        """An open floating dock stays open and in place while the image selector shows, disabled, and is enabled
        again when it closes. It is never hidden, so a Wayland compositor can't re-place its window."""
        window = self.window
        window.show()
        floating = window.dock(DockID.COLOR)
        floating.setFloating(True)
        floating.show()
        floating.move(floating.pos() + QPoint(40, 30))
        geometry = floating.geometry()
        visibility: list[bool] = []
        floating.visibilityChanged.connect(visibility.append)
        window.set_image_selector_visible(True)
        self.assertFalse(floating.isHidden())
        self.assertFalse(floating.isEnabled())
        self.assertTrue(window.dock(DockID.LAYERS).isHidden())
        window.set_image_selector_visible(False)
        self.assertTrue(floating.isFloating())
        self.assertTrue(floating.isEnabled())
        self.assertEqual(floating.geometry(), geometry)
        self.assertEqual(visibility, [])
        self.assertFalse(window.dock(DockID.LAYERS).isHidden())

    def test_closing_image_selector_draws_no_tab_bars(self) -> None:
        """No dock tab bar is drawn after the image selector opens and closes, however many times."""
        window = self.window
        for _ in range(2):
            window.set_image_selector_visible(True)
            window.set_image_selector_visible(False)
            window.layout().activate()
            self.assertEqual(self._shown_tab_bars(window), [])

    def test_failed_restore_keeps_layout(self) -> None:
        """A saved layout of another version is refused, and the open docks stay open."""
        window = self.window
        expected = self._open_docks(window)
        state = window.saveState(DOCK_STATE_VERSION + 1).toBase64().data().decode()
        self.assertFalse(window.restore_dock_state(state))
        self.assertEqual(self._open_docks(window), expected)

    def test_saving_while_selector_shows_saves_previous_layout(self) -> None:
        """Saving while the image selector hides the docks saves the layout from before it opened."""
        before = self.window.save_dock_state()
        self.window.set_image_selector_visible(True)
        self.assertEqual(self.window.save_dock_state(), before)
        self.window.set_image_selector_visible(False)

    def test_reset_layout_brings_back_moved_and_closed_docks(self) -> None:
        """Reset docks a floating dock, returns every dock to the right, and opens only Tools and Layers."""
        window = self.window
        window.dock(DockID.GENERATION).setFloating(True)
        window.dock(DockID.TOOLS).hide()
        window.dock(DockID.LAYERS).hide()
        window.reset_dock_layout()
        for dock in (window.dock(DockID.TOOLS), window.dock(DockID.GENERATION)):
            self.assertFalse(dock.isFloating())
            self.assertEqual(window.dockWidgetArea(dock), Area.RightDockWidgetArea)
        self.assertEqual(self._open_docks(window), {window.dock(DockID.TOOLS).objectName(), window.dock(DockID.LAYERS).objectName()})
        self.assertTrue(window.dock(DockID.TOOLS).is_showing)

    def test_no_tab_bars_after_reset(self) -> None:
        """After moving docks around and resetting, no dock tab bar is drawn."""
        window = self.window
        window.removeDockWidget(window.dock(DockID.GENERATION))
        window.addDockWidget(Area.LeftDockWidgetArea, window.dock(DockID.GENERATION))
        window.dock(DockID.GENERATION).show()
        window.layout().activate()
        window.reset_dock_layout()
        window.reset_dock_layout()
        window.layout().activate()
        self.assertEqual(self._shown_tab_bars(window), [])

    def test_offscreen_floating_dock_moves_on_screen(self) -> None:
        """A restored floating dock that no display shows moves onto the window's display."""
        window = self.window
        window.dock(DockID.GENERATION).setFloating(True)
        window.dock(DockID.GENERATION).setGeometry(QRect(QPoint(-20000, -20000), QSize(300, 200)))
        self.assertFalse(window.screen().availableGeometry().intersects(window.dock(DockID.GENERATION).frameGeometry()))
        saved = window.save_dock_state()
        restored = self._new_window()
        restored.restore_dock_state(saved)
        screen = restored.screen().availableGeometry()
        self.assertTrue(screen.intersects(restored.dock(DockID.GENERATION).frameGeometry()))

    def test_unmigrated_content_gets_orientation_from_area(self) -> None:
        """Content with `set_orientation` gets vertical in a side area and horizontal in a strip area."""
        window = self._new_window(fill=False)
        content = _OrientedContent()
        window.dock(DockID.TOOLS).set_content(content)
        self.assertEqual(content.orientations[-1], Qt.Orientation.Vertical)
        window.removeDockWidget(window.dock(DockID.TOOLS))
        window.addDockWidget(Area.BottomDockWidgetArea, window.dock(DockID.TOOLS))
        window.dock(DockID.TOOLS).show()
        self.assertEqual(content.orientations[-1], Qt.Orientation.Horizontal)
        calls = len(content.orientations)
        window.dock(DockID.TOOLS).resize(window.dock(DockID.TOOLS).width() - 10, window.dock(DockID.TOOLS).height())
        self.assertEqual(len(content.orientations), calls, 'a resize in the same area repeats no orientation')

    def test_dock_panel_gets_orientation_and_the_size_it_fills(self) -> None:
        """A DockPanel gets its dock's orientation, and plans for its own size rather than the dock's."""
        window = self._new_window(fill=False)
        panel = _SamplePanel()
        window.dock(DockID.TOOLS).set_content(panel)
        for area, orientation, extent, axis in ((Area.LeftDockWidgetArea, Orientation.SIDE, 300,
                                                 Qt.Orientation.Horizontal),
                                                (Area.TopDockWidgetArea, Orientation.STRIP, 240,
                                                 Qt.Orientation.Vertical)):
            with self.subTest(orientation=orientation):
                window.removeDockWidget(window.dock(DockID.TOOLS))
                window.addDockWidget(area, window.dock(DockID.TOOLS))
                window.dock(DockID.TOOLS).show()
                window.resizeDocks([window.dock(DockID.TOOLS)], [extent], axis)
                window.layout().activate()
                self.assertEqual(panel.orientation, orientation)
                self.assertEqual(panel.available_size, panel.size() - QSize(2 * panel.inset, 2 * panel.inset))

    def test_close_saves_dock_layout(self) -> None:
        """Closing the window stores the dock layout next to the window geometry."""
        with patch('intrapaint.ui.window.main_window.QApplication.exit'):
            self.window.close_without_confirmation()
        saved = self.cache.get(Cache.SAVED_MAIN_WINDOW_STATE)
        self.assertNotEqual(saved, '')
        restored = self._new_window()
        self.assertTrue(restored.restore_dock_state(saved))
