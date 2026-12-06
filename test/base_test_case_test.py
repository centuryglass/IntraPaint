"""Tests the shared test infrastructure in test/base_test_case.py."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from typing import Callable
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
import shiboken6

from intrapaint.config.application_config import AppConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.undo_stack import UndoStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_INIT, APP_STATE_LOADING
from intrapaint.app_context import current_context
from test.base_test_case import (IntraPaintTestCase, PROJECT_ROOT, assert_image_matches_golden, assert_images_equal,
                                 assert_json_matches_snapshot, install_test_context, press_key,
                                 stored_service_instances, tested_image_path)

IMAGE_SIZE = QSize(8, 4)


def _solid_image(color: QColor | Qt.GlobalColor,
                 image_format: QImage.Format = QImage.Format.Format_ARGB32_Premultiplied) -> QImage:
    image = QImage(IMAGE_SIZE, image_format)
    image.fill(color)
    return image


class GoldenImageTest(unittest.TestCase):
    """Tests assert_image_matches_golden."""

    def setUp(self) -> None:
        temp_dir = tempfile.mkdtemp(prefix='intrapaint-golden-test-')
        self.addCleanup(shutil.rmtree, temp_dir)
        self.golden_path = os.path.join(temp_dir, 'golden.png')
        self.tested_path = tested_image_path(self.golden_path)

    def test_tested_image_path(self) -> None:
        """The tested image goes next to the golden, named after it."""
        self.assertEqual(tested_image_path('a/b/golden.png'), 'a/b/golden_tested.png')

    def test_match_ignores_format(self) -> None:
        """Images with the same pixels match whatever their format."""
        _solid_image(Qt.GlobalColor.red, QImage.Format.Format_ARGB32).save(self.golden_path)
        assert_image_matches_golden(_solid_image(Qt.GlobalColor.red), self.golden_path)
        self.assertFalse(os.path.exists(self.tested_path))

    def test_mismatch_writes_tested_image(self) -> None:
        """A mismatch fails with a description of the difference, and saves the tested image."""
        _solid_image(Qt.GlobalColor.red).save(self.golden_path)
        actual = _solid_image(Qt.GlobalColor.red)
        actual.setPixelColor(1, 1, QColor(255, 0, 10))
        with self.assertRaisesRegex(AssertionError, r'1 of 32 pixels differ, by up to 10'):
            assert_image_matches_golden(actual, self.golden_path)
        self.assertEqual(QImage(self.tested_path).convertToFormat(actual.format()), actual)

    def test_size_mismatch(self) -> None:
        """A size mismatch is reported as one."""
        QImage(QSize(4, 4), QImage.Format.Format_ARGB32).save(self.golden_path)
        with self.assertRaisesRegex(AssertionError, r'size 8x4 != expected 4x4'):
            assert_image_matches_golden(_solid_image(Qt.GlobalColor.red), self.golden_path)

    def test_missing_golden_writes_tested_image(self) -> None:
        """A missing golden fails, saving the tested image so it can become the golden."""
        with self.assertRaisesRegex(AssertionError, 'missing or unreadable'):
            assert_image_matches_golden(_solid_image(Qt.GlobalColor.blue), self.golden_path)
        self.assertTrue(os.path.isfile(self.tested_path))

    def test_match_removes_stale_tested_image(self) -> None:
        """Passing removes a tested image left by an earlier failure."""
        _solid_image(Qt.GlobalColor.green).save(self.golden_path)
        _solid_image(Qt.GlobalColor.red).save(self.tested_path)
        assert_image_matches_golden(_solid_image(Qt.GlobalColor.green), self.golden_path)
        self.assertFalse(os.path.exists(self.tested_path))

    def test_message_includes_context(self) -> None:
        """Extra context passed as msg leads the failure message."""
        _solid_image(Qt.GlobalColor.red).save(self.golden_path)
        with self.assertRaisesRegex(AssertionError, r'^after undo: image does not match'):
            assert_image_matches_golden(_solid_image(Qt.GlobalColor.blue), self.golden_path, 'after undo')


class JsonSnapshotTest(unittest.TestCase):
    """Tests assert_json_matches_snapshot."""

    def setUp(self) -> None:
        temp_dir = tempfile.mkdtemp(prefix='intrapaint-snapshot-test-')
        self.addCleanup(shutil.rmtree, temp_dir)
        self.snapshot_path = os.path.join(temp_dir, 'snapshot.json')
        self.tested_path = os.path.join(temp_dir, 'snapshot_tested.json')

    def _write_snapshot(self, data: object, path: str = '') -> None:
        with open(path or self.snapshot_path, 'w', encoding='utf-8') as snapshot_file:
            snapshot_file.write(json.dumps(data, indent=2, sort_keys=True) + '\n')

    def test_match_ignores_key_order(self) -> None:
        """Data matches a snapshot written in the committed format, whatever its key order."""
        self._write_snapshot({'a': 1, 'b': [1, 2]})
        assert_json_matches_snapshot({'b': [1, 2], 'a': 1}, self.snapshot_path)
        self.assertFalse(os.path.exists(self.tested_path))

    def test_mismatch_writes_tested_data(self) -> None:
        """A mismatch fails with a diff, and saves the tested data next to the snapshot."""
        self._write_snapshot({'steps': 20})
        with self.assertRaisesRegex(AssertionError, r'(?s)-  "steps": 20.*\+  "steps": 30'):
            assert_json_matches_snapshot({'steps': 30}, self.snapshot_path)
        with open(self.tested_path, encoding='utf-8') as tested_file:
            self.assertEqual(json.load(tested_file), {'steps': 30})

    def test_missing_snapshot_writes_tested_data(self) -> None:
        """A missing snapshot fails, saving the tested data so it can become the snapshot."""
        with self.assertRaisesRegex(AssertionError, 'is missing'):
            assert_json_matches_snapshot([1], self.snapshot_path)
        self.assertTrue(os.path.isfile(self.tested_path))

    def test_match_removes_stale_tested_data(self) -> None:
        """Passing removes tested data left by an earlier failure."""
        self._write_snapshot([1])
        self._write_snapshot([2], self.tested_path)
        assert_json_matches_snapshot([1], self.snapshot_path)
        self.assertFalse(os.path.exists(self.tested_path))


class ImagesEqualTest(unittest.TestCase):
    """Tests assert_images_equal."""

    def test_match_ignores_format(self) -> None:
        """Images with the same pixels are equal whatever their format."""
        assert_images_equal(_solid_image(Qt.GlobalColor.red), _solid_image(Qt.GlobalColor.red,
                                                                           QImage.Format.Format_ARGB32))

    def test_mismatch_saves_both_images(self) -> None:
        """A mismatch fails, saving both images outside the working tree."""
        actual = _solid_image(Qt.GlobalColor.red)
        expected = _solid_image(Qt.GlobalColor.blue)
        with self.assertRaisesRegex(AssertionError, r'32 of 32 pixels differ') as context:
            assert_images_equal(actual, expected)
        message = str(context.exception)
        for name, image in (('actual.png', actual), ('expected.png', expected)):
            path = message[:message.index(name) + len(name)].split()[-1]
            self.assertFalse(path.startswith(PROJECT_ROOT))
            self.assertEqual(QImage(path).convertToFormat(image.format()), image)
        shutil.rmtree(os.path.dirname(path))


class IntraPaintTestCaseTest(unittest.TestCase):
    """Tests that IntraPaintTestCase resets shared state around each test."""

    def test_state_reset_before_and_after(self) -> None:
        """Config values and undo history changed outside a test, or inside one, don't outlive it."""
        default_max_undo = current_context().app_config.get(AppConfig.MAX_UNDO)
        observed: dict[str, object] = {}

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Records the state the test starts in, then changes it."""
                observed['max_undo'] = self.app_config.get(AppConfig.MAX_UNDO)
                observed['undo_count'] = self.undo_stack.undo_count()
                observed['cwd'] = os.getcwd()
                self.app_config.set(AppConfig.MAX_UNDO, default_max_undo + 2)
                self.undo_stack.commit_action(lambda: None, lambda: None, 'test.inside')

        current_context().app_config.set(AppConfig.MAX_UNDO, default_max_undo + 1)
        current_context().service(UndoStack).commit_action(lambda: None, lambda: None, 'test.outside')
        result = unittest.TestResult()
        _Case('test_body').run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, {'max_undo': default_max_undo, 'undo_count': 0, 'cwd': PROJECT_ROOT})
        self.assertEqual(current_context().app_config.get(AppConfig.MAX_UNDO), default_max_undo)
        self.assertEqual(current_context().service(UndoStack).undo_count(), 0)

    def test_hotkeys_reset_before_and_after(self) -> None:
        """Hotkey bindings and modifier connections made outside a test, or inside one, don't outlive it, and a
        replaced filter no longer sees key presses."""
        widget = QWidget()
        observed: dict[str, int] = {}
        filters: dict[str, HotkeyFilter] = {}

        def _press_key_and_change_modifiers() -> None:
            press_key(current_context().service(HotkeyFilter), widget, Qt.Key.Key_F12)
            for hotkey_filter in filters.values():
                hotkey_filter.modifiers_changed.emit(Qt.KeyboardModifier.ShiftModifier)

        outside_hotkey = MagicMock(return_value=True)
        outside_listener = MagicMock()
        inside_hotkey = MagicMock(return_value=True)
        inside_listener = MagicMock()

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Checks that earlier bindings are gone, then adds its own."""
                _press_key_and_change_modifiers()
                observed['outside_hotkey'] = outside_hotkey.call_count
                observed['outside_listener'] = outside_listener.call_count
                hotkey_filter = self.hotkey_filter
                filters['inside'] = hotkey_filter
                hotkey_filter.register_keybinding('test.inside', inside_hotkey, QKeySequence(Qt.Key.Key_F12))
                hotkey_filter.modifiers_changed.connect(inside_listener)
                hotkey_filter.set_default_focus(widget)

        filters['outside'] = current_context().service(HotkeyFilter)
        filters['outside'].register_keybinding('test.outside', outside_hotkey, QKeySequence(Qt.Key.Key_F12))
        filters['outside'].modifiers_changed.connect(outside_listener)
        result = unittest.TestResult()
        _Case('test_body').run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, {'outside_hotkey': 0, 'outside_listener': 0})
        _press_key_and_change_modifiers()
        inside_hotkey.assert_not_called()
        inside_listener.assert_not_called()
        self.assertIsNone(filters['inside'].default_focus())
        filters.clear()
        del widget  # Empties the cell that _Case and _press_key_and_change_modifiers share.

    def test_state_signals_reset_before_and_after(self) -> None:
        """Undo count and app state connections made outside a test, or inside one, don't outlive it, and each test
        starts in the initial app state."""
        observed: dict[str, object] = {}
        outside_listener = MagicMock()
        inside_listener = MagicMock()

        def _change_undo_count_and_state(new_state: str) -> None:
            current_context().service(UndoStack).commit_action(lambda: None, lambda: None, 'test.signals')
            current_context().service(UndoStack).undo()
            current_context().service(AppStateTracker).set_app_state(new_state)

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Checks that earlier connections are gone, then adds its own."""
                observed['state'] = self.app_state.app_state()
                _change_undo_count_and_state(APP_STATE_LOADING)
                observed['outside_listener'] = outside_listener.call_count
                for signal in (self.undo_stack.undo_count_changed, self.undo_stack.redo_count_changed,
                               self.app_state.signal()):
                    signal.connect(inside_listener)

        undo_stack = current_context().service(UndoStack)
        for signal in (undo_stack.undo_count_changed, undo_stack.redo_count_changed,
                       current_context().service(AppStateTracker).signal()):
            signal.connect(outside_listener)
        current_context().service(AppStateTracker).set_app_state(APP_STATE_EDITING)
        outside_listener.reset_mock()
        result = unittest.TestResult()
        _Case('test_body').run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, {'state': APP_STATE_INIT, 'outside_listener': 0})
        self.assertEqual(current_context().service(AppStateTracker).app_state(), APP_STATE_INIT)
        _change_undo_count_and_state(APP_STATE_EDITING)
        inside_listener.assert_not_called()

    def test_each_test_gets_fresh_services(self) -> None:
        """A test's configs and global services are new instances, which none from outside it is."""
        getters: dict[str, Callable[[], object]] = {
            'app_config': lambda: current_context().app_config,
            'cache': lambda: current_context().cache,
            'key_config': lambda: current_context().key_config,
            'a1111_config': lambda: current_context().a1111_config,
            'UndoStack': lambda: current_context().service(UndoStack),
            'AppStateTracker': lambda: current_context().service(AppStateTracker),
            'HotkeyFilter': lambda: current_context().service(HotkeyFilter)
        }
        outside = {name: getter() for name, getter in getters.items()}
        inside: dict[str, object] = {}

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Records the test's config and service instances."""
                inside.update({name: getter() for name, getter in getters.items()})

        result = unittest.TestResult()
        _Case('test_body').run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        after = {name: getter() for name, getter in getters.items()}
        for name in getters:
            with self.subTest(service=name):
                self.assertIsNot(inside[name], outside[name])
                self.assertIsNot(after[name], inside[name])
                self.assertIsNot(after[name], outside[name])
        outside.clear()
        inside.clear()

    def test_test_context_loads_fresh_fixture_copies(self) -> None:
        """A config change saved in one test context doesn't reach the next one's file."""
        default_max_undo = current_context().app_config.get(AppConfig.MAX_UNDO)
        current_context().app_config.set(AppConfig.MAX_UNDO, default_max_undo + 1)
        current_context().app_config._write_to_json()  # pylint: disable=protected-access
        install_test_context()
        self.assertEqual(current_context().app_config.get(AppConfig.MAX_UNDO), default_max_undo)

    def test_no_stored_service_instances(self) -> None:
        """No module-level or class-level attribute under `intrapaint/` holds a config or global service instance.

        Such an attribute keeps the instance from the context installed when it was set, after `IntraPaintTestCase`
        installs the next test's context."""
        self.assertEqual(stored_service_instances(), [],
                         'Pass configs and services as arguments instead of storing them')

    def test_stored_config_and_service_instances_found(self) -> None:
        """`stored_service_instances` reports a config or service held by a module-level or class-level attribute."""
        module = sys.modules['intrapaint.app_context']
        with patch.object(module, 'stored_config', current_context().cache, create=True), \
                patch.object(module.AppContext, 'stored_service', current_context().service(UndoStack), create=True):
            self.assertEqual(stored_service_instances(), ['intrapaint.app_context.AppContext.stored_service',
                                                          'intrapaint.app_context.stored_config'])

    def test_app_state_widget_connections_dropped(self) -> None:
        """A widget registered through set_enabled_states is disconnected when the next context is installed, so later
        state changes don't toggle it."""
        widget = QWidget()
        self.addCleanup(widget.deleteLater)
        old_tracker = current_context().service(AppStateTracker)
        current_context().service(AppStateTracker).set_enabled_states(widget, [APP_STATE_EDITING])
        self.assertFalse(widget.isEnabled())
        install_test_context()
        widget.setEnabled(False)
        current_context().service(AppStateTracker).set_app_state(APP_STATE_EDITING)
        old_tracker.set_app_state(APP_STATE_EDITING)
        self.assertFalse(widget.isEnabled())
        del old_tracker

    def test_widgets_created_in_test_are_deleted(self) -> None:
        """Parentless widgets a test creates are deleted after it, including one that Python can't collect, while
        widgets created before it are kept."""
        widgets: dict[str, QWidget] = {}

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Creates a plain widget and one kept alive by a closure connected to its child's signal."""
                widgets['plain'] = QWidget()
                cycle = QWidget()
                button = QPushButton(cycle)
                button.clicked.connect(lambda: cycle.setWindowTitle('clicked'))
                widgets['cycle'] = cycle
                widgets['child'] = button

        widgets['outside'] = QWidget()
        result = unittest.TestResult()
        _Case('test_body').run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual({name: shiboken6.isValid(widget) for name, widget in widgets.items()},
                         {'outside': True, 'plain': False, 'cycle': False, 'child': False})
        widgets.clear()  # The test's local classes hold this dict, and stay in a cycle until the next collection.


if __name__ == '__main__':
    unittest.main()
