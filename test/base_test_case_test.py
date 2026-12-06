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
from test.base_test_case import (IntraPaintTestCase, PROJECT_ROOT, assert_image_matches_golden, assert_images_equal,
                                 assert_json_matches_snapshot, create_test_services, press_key,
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
    """Tests that IntraPaintTestCase gives each test fresh configs and services, and closes them afterwards."""

    def test_state_reset_between_tests(self) -> None:
        """Config values and undo history a test changes and saves don't reach the next test."""
        observed: list[dict[str, object]] = []

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Records the state the test starts in, then changes and saves it."""
                observed.append({'max_undo': self.app_config.get(AppConfig.MAX_UNDO),
                                 'undo_count': self.undo_stack.undo_count(), 'cwd': os.getcwd()})
                self.app_config.set(AppConfig.MAX_UNDO, self.app_config.get(AppConfig.MAX_UNDO) + 1)
                self.app_config._write_to_json()  # pylint: disable=protected-access
                self.undo_stack.commit_action(lambda: None, lambda: None, 'test.inside')

        for _ in range(2):
            result = unittest.TestResult()
            _Case('test_body').run(result)
            self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed[0], observed[1])
        self.assertEqual(observed[0]['undo_count'], 0)
        self.assertEqual(observed[0]['cwd'], PROJECT_ROOT)

    def test_hotkeys_dropped_after_test(self) -> None:
        """A test's hotkey bindings and modifier connections don't outlive it, and its closed filter no longer sees
        key presses."""
        widget = QWidget()
        filters: list[HotkeyFilter] = []
        observed: dict[str, int] = {}
        hotkey = MagicMock(return_value=True)
        listener = MagicMock()

        class _Case(IntraPaintTestCase):
            def test_bind(self) -> None:
                """Binds a key and a modifier listener on the test's filter."""
                filters.append(self.hotkey_filter)
                self.hotkey_filter.register_keybinding('test.bound', hotkey, QKeySequence(Qt.Key.Key_F12))
                self.hotkey_filter.modifiers_changed.connect(listener)
                self.hotkey_filter.set_default_focus(widget)

            def test_press(self) -> None:
                """Presses the bound key and changes modifiers, recording whether the earlier bindings ran."""
                press_key(self.hotkey_filter, widget, Qt.Key.Key_F12)
                filters[0].modifiers_changed.emit(Qt.KeyboardModifier.ShiftModifier)
                observed['hotkey'] = hotkey.call_count
                observed['listener'] = listener.call_count

        for name in ('test_bind', 'test_press'):
            result = unittest.TestResult()
            _Case(name).run(result)
            self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, {'hotkey': 0, 'listener': 0})
        self.assertIsNone(filters[0].default_focus())
        filters.clear()
        del widget  # Empties the cell that _Case shares.

    def test_state_signals_dropped_after_test(self) -> None:
        """A test's undo count and app state connections don't outlive it, and each test starts in the initial app
        state."""
        observed: list[str] = []
        services: list[tuple[UndoStack, AppStateTracker]] = []
        listener = MagicMock()

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Records the starting state, then connects to the state signals and changes the state."""
                observed.append(self.app_state.app_state())
                services.append((self.undo_stack, self.app_state))
                for signal in (self.undo_stack.undo_count_changed, self.undo_stack.redo_count_changed,
                               self.app_state.signal()):
                    signal.connect(listener)
                self.app_state.set_app_state(APP_STATE_EDITING)

        for _ in range(2):
            result = unittest.TestResult()
            _Case('test_body').run(result)
            self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, [APP_STATE_INIT, APP_STATE_INIT])
        listener.reset_mock()
        undo_stack, app_state = services[0]
        undo_stack.commit_action(lambda: None, lambda: None, 'test.signals')
        undo_stack.undo()
        app_state.set_app_state(APP_STATE_LOADING)
        listener.assert_not_called()
        services.clear()

    def test_each_test_gets_fresh_services(self) -> None:
        """Each test's configs and services are new instances."""
        names = ('app_config', 'cache', 'key_config', 'a1111_config', 'undo_stack', 'app_state', 'hotkey_filter')
        runs: list[dict[str, object]] = []

        class _Case(IntraPaintTestCase):
            def test_body(self) -> None:
                """Records the test's config and service instances."""
                runs.append({name: getattr(self, name) for name in names})

        for _ in range(2):
            result = unittest.TestResult()
            _Case('test_body').run(result)
            self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        for name in names:
            with self.subTest(service=name):
                self.assertIsNot(runs[0][name], runs[1][name])
        runs.clear()

    def test_test_services_load_fresh_fixture_copies(self) -> None:
        """A config change one `AppServices` saves doesn't reach the next one's file."""
        services = create_test_services()
        default_max_undo = services.app_config.get(AppConfig.MAX_UNDO)
        services.app_config.set(AppConfig.MAX_UNDO, default_max_undo + 1)
        services.app_config._write_to_json()  # pylint: disable=protected-access
        services.close()
        services = create_test_services()
        self.addCleanup(services.close)
        self.assertEqual(services.app_config.get(AppConfig.MAX_UNDO), default_max_undo)

    def test_no_stored_service_instances(self) -> None:
        """No module-level or class-level attribute under `intrapaint/` holds a config or service instance.

        Such an attribute keeps the instance after the `AppServices` that built it is closed."""
        self.assertEqual(stored_service_instances(), [],
                         'Pass configs and services as arguments instead of storing them')

    def test_stored_config_and_service_instances_found(self) -> None:
        """`stored_service_instances` reports a config or service held by a module-level or class-level attribute."""
        services = create_test_services()
        self.addCleanup(services.close)
        module = sys.modules['intrapaint.app_services']
        with patch.object(module, 'stored_config', services.cache, create=True), \
                patch.object(module.AppServices, 'stored_service', services.undo_stack, create=True):
            self.assertEqual(stored_service_instances(), ['intrapaint.app_services.AppServices.stored_service',
                                                          'intrapaint.app_services.stored_config'])

    def test_app_state_widget_connections_dropped(self) -> None:
        """A widget registered through set_enabled_states is disconnected when its `AppServices` closes, so later
        state changes don't toggle it."""
        widget = QWidget()
        self.addCleanup(widget.deleteLater)
        services = create_test_services()
        tracker = services.app_state
        tracker.set_enabled_states(widget, [APP_STATE_EDITING])
        self.assertFalse(widget.isEnabled())
        services.close()
        widget.setEnabled(False)
        tracker.set_app_state(APP_STATE_EDITING)
        self.assertFalse(widget.isEnabled())
        del tracker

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
