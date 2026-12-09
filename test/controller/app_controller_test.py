import gc
import sys
import weakref
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import patch, MagicMock

from PySide6.QtCore import QEvent, QPoint, QSize, QTimer
from PySide6.QtGui import QAction, QColor, QImage, QTransform
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget
from shiboken6 import delete, isValid

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.app_controller import AppController
from intrapaint.controller.image_io import UNTITLED_FILE_NAME
from intrapaint.ui.modal.modal_utils import UNSAVED_DISCARD, UNSAVED_CANCEL
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.ui.modal.settings_modal import SettingsModal
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING, APP_STATE_NO_IMAGE
from intrapaint.util.arg_parser import build_arg_parser
from intrapaint.util.visual.display_size import get_screen_size
from test.base_test_case import IntraPaintTestCase, delete_widgets_created_since

app = QApplication.instance() or QApplication(sys.argv)

UNSAVED_CHOICE = 'intrapaint.controller.image_io.request_unsaved_changes_choice'


class _GcStateRecorder(QWidget):
    """Records whether cyclic garbage collection was enabled each time the widget receives a style change."""

    def __init__(self) -> None:
        super().__init__()
        self.gc_enabled_states: list[bool] = []

    def event(self, event: QEvent) -> bool:
        """Records the garbage collector state on style changes."""
        if event.type() == QEvent.Type.StyleChange:
            self.gc_enabled_states.append(gc.isenabled())
        return super().event(event)


class _WidgetCycle:
    """Holds a Python-owned widget in a reference cycle, so only cyclic garbage collection can free it."""

    def __init__(self) -> None:
        self.widget = QWidget()
        self.cycle = self


@contextmanager
def _collection_frees_garbage() -> Iterator[None]:
    """Turns off gc.DEBUG_SAVEALL (see test/qt_cycles.py), so a collection in the block frees the cycles it finds."""
    debug_flags = gc.get_debug()
    gc.set_debug(debug_flags & ~gc.DEBUG_SAVEALL)
    try:
        yield
    finally:
        gc.set_debug(debug_flags)


def _unreachable_widget_cycle() -> weakref.ref:
    """Creates an unreachable _WidgetCycle and returns a weak reference to it."""
    return weakref.ref(_WidgetCycle())


class TestAppController(IntraPaintTestCase):

    def setUp(self):
        super().setUp()
        self.mock_screen = MagicMock()
        args = ['--window_size', '800x600', '--mode', 'mock']
        self.args = build_arg_parser(include_edit_params=False).parse_args(args)
        self.args.mode = 'mock'
        self.args.server_url = ''
        self.args.fast_ngrok_connection = False
        self.controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.undo_stack, self.app_state, self.hotkey_filter)

    def test_text_field_tracker_is_deleted_with_the_window(self):
        """The text field tracker's focus and clipboard connections end when the window is deleted."""
        tracker = self.controller._edit_menu.active_text_field_tracker
        delete(self.controller._window)
        self.assertFalse(isValid(tracker))

    def test_alt_window_bounds_fit_screen(self):
        """A window whose size hint exceeds the screen opens at the screen size, not its hint."""

        class _HugeWidget(QWidget):
            def sizeHint(self) -> QSize:
                return QSize(20000, 20000)

            def minimumSizeHint(self) -> QSize:
                return QSize(100, 100)

        window = _HugeWidget()
        self.controller._set_alt_window_centered_bounds(window)
        screen_size = get_screen_size(self.controller._window)
        self.assertEqual(window.width(), screen_size.width())
        self.assertEqual(window.height(), screen_size.height())

    def test_settings_window_opens_at_size_hint(self):
        """The settings window opens at its size hint, centered on the main window, whatever the main window's size."""
        main_window = self.controller._window
        main_window.setGeometry(0, 0, 600, 3000)
        modal = self.controller._settings.modal
        self.controller._settings._place_window(modal)
        screen_size = get_screen_size(main_window)
        expected = modal.sizeHint().boundedTo(screen_size).expandedTo(modal.minimumSizeHint())
        self.assertEqual(modal.size(), expected)
        self.assertEqual(modal.geometry().center(), main_window.geometry().center())

    def test_init(self):
        self.assertIsInstance(self.controller, AppController)
        self.assertIsInstance(self.controller._window, MainWindow)
        self.assertIsInstance(self.controller._settings.modal, SettingsModal)
        self.assertIsInstance(self.controller._generators.generator, TestGenerator)
        self.assertTrue(self.controller._image_io.metadata.is_empty)

    def test_app_state_follows_image_layers(self):
        """Removing the image's last layer leaves no image to edit, and adding one moves back to editing."""
        image_stack = self.controller._image_stack
        image_stack.load_image(QImage(QSize(8, 8), QImage.Format.Format_ARGB32_Premultiplied))
        self.assertEqual(APP_STATE_EDITING, self.app_state.app_state())
        image_stack.remove_layer(image_stack.layer_stack.child_layers[0])
        self.assertEqual(APP_STATE_NO_IMAGE, self.app_state.app_state())
        image_stack.create_layer()
        self.assertEqual(APP_STATE_EDITING, self.app_state.app_state())

    def test_context_pins_follow_generator(self):
        """Unloading the generator clears context pins and hides their menu action, and loading one restores it."""
        controller = self.controller
        generator = controller._generators.generator
        clear_pins_action = controller._select_menu.get_action_for_method(
            controller._select_menu.clear_context_pins)
        self.assertTrue(self.cache.get(Cache.IMAGE_GENERATION_AVAILABLE))
        self.assertTrue(clear_pins_action.isVisible())
        controller._image_stack.context_pins.set_points([QPoint(4, 4)], False)

        controller._generators.load_image_generator(controller._generators.generators.null)
        self.assertFalse(self.cache.get(Cache.IMAGE_GENERATION_AVAILABLE))
        self.assertEqual(controller._image_stack.context_pins.points, [])
        self.assertFalse(clear_pins_action.isVisible())
        controller._image_stack.context_pins.set_points([QPoint(4, 4)], False)
        controller._select_menu.clear_context_pins()
        self.assertEqual(controller._image_stack.context_pins.points, [QPoint(4, 4)])

        controller._generators.load_image_generator(generator)
        self.assertTrue(self.cache.get(Cache.IMAGE_GENERATION_AVAILABLE))
        self.assertTrue(clear_pins_action.isVisible())

    @patch('intrapaint.ui.theme.qdarktheme')
    @patch('intrapaint.ui.theme.qt_material')
    def test_fix_styles_qdarktheme(self, MockQtMaterial, MockQDarkTheme):
        self.replace_services()  # Drops setUp's controller's connections, so the config changes below don't reach it.
        initial_theme = self.app_config.get('theme')
        initial_font_size = self.app_config.get('font_point_size')
        self.app_config.add_option('theme', 'qdarktheme_dark')
        self.app_config.set('theme', 'qdarktheme_dark')
        self.app_config.set('font_point_size', QApplication.instance().font().pointSize() + 10)
        self.assertNotEqual(self.app_config.get('font_point_size'), QApplication.instance().font().pointSize())
        try:
            self.controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                            self.undo_stack, self.app_state, self.hotkey_filter)
            self.assertTrue(MockQDarkTheme.setup_theme.called)
            self.assertFalse(MockQtMaterial.apply_stylesheet.called)
            self.assertEqual(self.app_config.get('font_point_size'), QApplication.instance().font().pointSize())
        finally:
            # The controller applies config changes to the application, so this restores its theme and font.
            self.app_config.set('theme', initial_theme)
            self.app_config.set('font_point_size', initial_font_size)

    @patch('intrapaint.ui.theme.qdarktheme')
    @patch('intrapaint.ui.theme.qt_material')
    def test_fix_styles_qt_material(self, MockQtMaterial, MockQDarkTheme):
        self.replace_services()  # Drops setUp's controller's connections, so the config changes below don't reach it.
        initial_theme = self.app_config.get('theme')
        initial_font_size = self.app_config.get('font_point_size')
        self.app_config.add_option('theme', 'qt_material_dark')
        self.app_config.set('theme', 'qt_material_dark')
        self.app_config.set('font_point_size', QApplication.instance().font().pointSize() + 10)
        self.assertNotEqual(self.app_config.get('font_point_size'), QApplication.instance().font().pointSize())
        try:
            self.controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                            self.undo_stack, self.app_state, self.hotkey_filter)
            self.assertFalse(MockQDarkTheme.setup_theme.called)
            self.assertTrue(MockQtMaterial.apply_stylesheet.called)
            self.assertEqual(self.app_config.get('font_point_size'), QApplication.instance().font().pointSize())
        finally:
            # The controller applies config changes to the application, so this restores its theme and font.
            self.app_config.set('theme', initial_theme)
            self.app_config.set('font_point_size', initial_font_size)

    def test_style_change_pauses_garbage_collection(self):
        """QApplication.setStyle runs after a collection, with collection paused (see gc_paused)."""
        initial_style = self.app_config.get(AppConfig.STYLE)
        new_style = next(key for key in QStyleFactory.keys() if key.lower() != initial_style.lower())
        recorder = _GcStateRecorder()
        garbage = _unreachable_widget_cycle()
        try:
            with _collection_frees_garbage():
                self.app_config.set(AppConfig.STYLE, new_style, add_missing_options=True)
        finally:
            self.app_config.set(AppConfig.STYLE, initial_style)
        self.assertIsNone(garbage())
        self.assertNotEqual(recorder.gc_enabled_states, [])
        self.assertNotIn(True, recorder.gc_enabled_states)
        self.assertTrue(gc.isenabled())

    @patch('intrapaint.ui.theme.qdarktheme')
    def test_theme_change_pauses_garbage_collection(self, mock_qdarktheme):
        """Theme stylesheets are applied after a collection, with collection paused (see gc_paused)."""
        mock_qdarktheme.setup_theme.side_effect = lambda *_args: app.setStyleSheet('QWidget { margin: 1px; }')
        initial_theme = self.app_config.get(AppConfig.THEME)
        recorder = _GcStateRecorder()
        garbage = _unreachable_widget_cycle()
        try:
            with _collection_frees_garbage():
                self.app_config.set(AppConfig.THEME, 'qdarktheme_dark', add_missing_options=True)
            gc_enabled_states = list(recorder.gc_enabled_states)
        finally:
            self.app_config.set(AppConfig.THEME, initial_theme)
        mock_qdarktheme.setup_theme.assert_called_once()
        self.assertIsNone(garbage())
        self.assertNotEqual(gc_enabled_states, [])
        self.assertNotIn(True, gc_enabled_states)
        self.assertTrue(gc.isenabled())

    # TODO: Fix issues with MenuBuilder mocking that are breaking this test case.
    def test_start_app(self):
        self.controller = AppController(self.args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.undo_stack, self.app_state, self.hotkey_filter)
        timer = QTimer()
        timer.setInterval(1000)
        timer.setSingleShot(True)

        def _on_timeout():
            window = self.controller.menu_window
            self.assertIsInstance(window, MainWindow)
            self.assertTrue(window.isVisible())
            self.controller._file_menu.quit(skip_confirmation=True)
        timer.timeout.connect(_on_timeout)
        timer.start()
        self.controller.start_app()
        self.assertFalse(self.controller.menu_window.isVisible())

    def _make_modified(self) -> None:
        self.undo_stack.commit_action(lambda: None, lambda: None, 'test.edit')

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_DISCARD)
    def test_quit_modified_asks_once(self, mock_choice, mock_exit):
        self._make_modified()
        self.controller._file_menu.quit()
        mock_choice.assert_called_once()
        mock_exit.assert_called_once()
        mock_choice.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_DISCARD)
    def test_quit_clean_does_not_ask(self, mock_choice, mock_exit):
        self.undo_stack.clear()
        self.controller._file_menu.quit()
        mock_choice.assert_not_called()
        mock_exit.assert_called_once()

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_CANCEL)
    def test_quit_cancelled_keeps_window_open(self, mock_choice, mock_exit):
        self._make_modified()
        self.controller._window.show()
        self.controller._file_menu.quit()
        mock_choice.assert_called_once()
        mock_exit.assert_not_called()
        self.assertTrue(self.controller._window.isVisible())
        mock_choice.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_DISCARD)
    def test_quit_skip_confirmation_does_not_ask(self, mock_choice, mock_exit):
        self._make_modified()
        self.controller._file_menu.quit(skip_confirmation=True)
        mock_choice.assert_not_called()
        mock_exit.assert_called_once()

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_DISCARD)
    def test_window_close_modified_asks_once(self, mock_choice, mock_exit):
        self._make_modified()
        self.controller._window.close()
        mock_choice.assert_called_once()
        mock_exit.assert_called_once()
        mock_choice.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).

    @patch('intrapaint.ui.window.main_window.QApplication.exit')
    @patch(UNSAVED_CHOICE, return_value=UNSAVED_CANCEL)
    def test_window_close_cancelled_keeps_window_open(self, mock_choice, mock_exit):
        self._make_modified()
        self.controller._window.show()
        self.assertFalse(self.controller._window.close())
        mock_choice.assert_called_once()
        mock_exit.assert_not_called()
        self.assertTrue(self.controller._window.isVisible())
        mock_choice.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).

    def test_window_title_shows_file_and_modified_state(self):
        """The title names the open file, or Untitled, and marks unsaved changes."""
        window = self.controller._window
        self.cache.set(Cache.LAST_FILE_PATH, '')
        self.undo_stack.clear()
        self.assertEqual(window.windowFilePath(), UNTITLED_FILE_NAME)
        self.assertFalse(window.isWindowModified())
        self._make_modified()
        self.assertTrue(window.isWindowModified())
        self.cache.set(Cache.LAST_FILE_PATH, '/images/portrait.ora')
        self.assertEqual(window.windowFilePath(), '/images/portrait.ora')
        self.undo_stack.undo()
        self.assertFalse(window.isWindowModified())

    @patch(UNSAVED_CHOICE, return_value=UNSAVED_CANCEL)
    @patch('intrapaint.controller.menus.file_menu.NewImageModal')
    def test_new_image_asks_only_when_modified(self, mock_modal, mock_choice):
        """New Image replaces a clean document without asking, and a cancelled prompt keeps a modified one."""
        mock_modal.return_value.show_image_modal.return_value = QSize(32, 24)
        self.undo_stack.clear()
        self.controller._file_menu.new_image()
        mock_choice.assert_not_called()
        self.assertEqual(self.controller._image_stack.size, QSize(32, 24))
        mock_modal.return_value.show_image_modal.return_value = QSize(40, 40)
        self._make_modified()
        self.controller._file_menu.new_image()
        mock_choice.assert_called_once()
        self.assertEqual(self.controller._image_stack.size, QSize(32, 24))
        # Their recorded calls hold the window (test/qt_cycles.py):
        mock_choice.reset_mock()
        mock_modal.reset_mock()


class TestRestorePreviousChoicesAction(IntraPaintTestCase):
    """Tests that the "Reopen last generated options" action tracks whether a batch can be re-opened."""

    IMAGE_SIZE = QSize(64, 64)

    def setUp(self) -> None:
        super().setUp()
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.controller = AppController(args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.undo_stack, self.app_state, self.hotkey_filter)
        self.window = self.controller._window
        self.image_stack = self.controller._image_stack
        self.image_stack.load_image(self._image(QColor(10, 20, 30)))
        self.app_state.set_app_state(APP_STATE_EDITING)

    def _image(self, color: QColor) -> QImage:
        image = QImage(self.IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(color)
        return image

    def _action(self) -> QAction:
        action = self.controller._generation_menu.get_action_for_method(
            self.controller._generation_menu.restore_previous_image_choices)
        self.assertIsNotNone(action)
        return action

    def _complete_a_generation(self) -> None:
        """Shows the selection screen for a generation and delivers every expected image."""
        self.window.show_generated_options()
        selector = self.window._image_selector
        for idx in range(len(selector._option_items) - 1):
            self.window.load_sample_preview(self._image(QColor(idx * 40, 128, 255 - idx * 40)), idx)

    def test_disabled_without_a_stored_batch(self) -> None:
        """Nothing is stored yet, so the action is disabled."""
        self.assertFalse(self._action().isEnabled())

    def test_disabled_while_the_selection_screen_is_showing(self) -> None:
        """There is nothing to re-open while the options are already on screen."""
        self._complete_a_generation()
        self.assertFalse(self._action().isEnabled())

    def test_enabled_once_a_batch_is_stored(self) -> None:
        """Closing the screen after a completed generation makes the action available."""
        self._complete_a_generation()
        self.window.set_image_selector_visible(False)
        self.assertTrue(self._action().isEnabled())

    def test_disabled_again_for_a_new_generation(self) -> None:
        """Starting a new generation takes the old batch off the menu until the new one completes."""
        self._complete_a_generation()
        self.window.set_image_selector_visible(False)
        self.window.show_generated_options()
        self.assertFalse(self._action().isEnabled())

    def test_disabled_when_the_image_no_longer_fits_the_batch(self) -> None:
        """Shrinking the image past the stored batch's generation area takes the action away again."""
        self._complete_a_generation()
        self.window.set_image_selector_visible(False)
        self.assertTrue(self._action().isEnabled())
        self.image_stack.size = QSize(8, 8)
        self.assertFalse(self._action().isEnabled())

    def test_disabled_after_opening_a_same_size_image(self) -> None:
        """Opening another image of the same size takes the previous image's batch off the menu."""
        self._complete_a_generation()
        self.window.set_image_selector_visible(False)
        self.assertTrue(self._action().isEnabled())
        self.image_stack.load_image(self._image(QColor(200, 100, 0)))
        self.assertFalse(self._action().isEnabled())

    def test_disabled_outside_the_editing_state(self) -> None:
        """A stored batch does not make the action available in another application state."""
        self._complete_a_generation()
        self.window.set_image_selector_visible(False)
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.assertFalse(self._action().isEnabled())


class TestLayerGroupTransformMenu(IntraPaintTestCase):
    """Tests the Layers > Transform menu actions on a layer group."""

    def setUp(self) -> None:
        super().setUp()
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        self.controller = AppController(args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                        self.undo_stack, self.app_state, self.hotkey_filter)
        self.image_stack = self.controller._image_stack
        self.group = self.image_stack.create_layer_group('group')
        self.child = self.image_stack.create_layer('child', layer_parent=self.group, layer_index=0)
        self.child.set_size(QSize(40, 20))
        self.image_stack.active_layer = self.group

    def test_mirror_reaches_children_only_once(self) -> None:
        """Mirroring a group mirrors its layers, and a layer added to the group afterwards keeps its transform."""
        self.controller._layer_menu.layer_mirror_horizontal()
        self.assertEqual(self.child.transform.m11(), -1.0)
        added = self.image_stack.create_layer('added', layer_parent=self.group, layer_index=0)
        self.assertEqual(added.transform, QTransform())

    def test_rotate_leaves_layers_moved_out_unchanged(self) -> None:
        """A layer moved out of a group after a menu rotation keeps the rotation."""
        self.controller._layer_menu.layer_rotate_cw()
        rotated = self.child.transform
        self.image_stack.move_layer(self.child, self.image_stack.layer_stack, 0)
        self.assertEqual(self.child.transform, rotated)


class TestAppControllerLifetime(IntraPaintTestCase):
    """Tests that an AppController doesn't outlive its test."""

    def test_freed_after_cleanup_without_a_collection(self) -> None:
        """Once `tearDown`'s cleanup has run, dropping the controller frees it and its image stack without a garbage
        collection, so a pending selection bounds timer can't fire in a later test."""
        # The installed error handler is `sys.excepthook`, which conftest.py only restores after the test:
        self.app_config.set(AppConfig.USE_ERROR_HANDLER, False)
        args = build_arg_parser(include_edit_params=False).parse_args(['--window_size', '800x600', '--mode', 'mock'])
        args.mode = 'mock'
        args.server_url = ''
        args.fast_ngrok_connection = False
        controller = AppController(args, self.app_config, self.cache, self.key_config, self.a1111_config,
                                   self.undo_stack, self.app_state, self.hotkey_filter)
        image_stack = controller._image_stack
        layer = image_stack.create_layer('outside', layer_index=0)
        layer.set_size(QSize(40, 20))
        layer.set_transform(QTransform.fromTranslate(-20, -10))  # Content past the canvas edge starts the timer.
        controller_ref = weakref.ref(controller)
        image_stack_ref = weakref.ref(image_stack)
        del controller, image_stack, layer
        self.replace_services()
        delete_widgets_created_since(self._existing_widgets)
        self.assertIsNone(controller_ref())
        self.assertIsNone(image_stack_ref())
