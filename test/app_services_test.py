"""Tests `AppServices`: what it builds from its config paths, and how it closes."""
import os
import shutil
import tempfile
from unittest.mock import patch

from intrapaint.app_services import AppServices
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.undo_stack import UndoStack
from test.base_test_case import CONFIG_FIXTURES, IntraPaintTestCase, TEST_RESOURCE_DIR


class AppServicesTest(IntraPaintTestCase):
    """Tests `AppServices`."""

    def setUp(self) -> None:
        super().setUp()
        temp_dir = tempfile.mkdtemp(prefix='intrapaint-app-services-test-')
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        self.config_paths: list[str] = []
        for file_name in CONFIG_FIXTURES:
            self.config_paths.append(os.path.join(temp_dir, file_name))
            shutil.copyfile(os.path.join(TEST_RESOURCE_DIR, file_name), self.config_paths[-1])

    def _services(self) -> AppServices:
        """Returns a new `AppServices` whose configs load the test's fixture copies, closed when the test ends."""
        services = AppServices(*self.config_paths)
        self.addCleanup(services.close)
        return services

    def test_configs_load_the_given_paths(self) -> None:
        """Each config loads the path it was given, once per `AppServices`, and closes with it."""
        services = self._services()
        app_config_path, cache_path, key_config_path = self.config_paths
        self.assertEqual(services.app_config.json_path, app_config_path)
        self.assertEqual(services.cache.json_path, cache_path)
        self.assertEqual(services.key_config.json_path, key_config_path)
        self.assertIsNone(services.a1111_config.json_path)
        self.assertIs(services.app_config, services.app_config)
        with patch.object(Cache, 'close') as close:
            services.close()
        close.assert_called_once_with()

    def test_services_receive_the_configs(self) -> None:
        """`UndoStack` and `HotkeyFilter` are constructed with the same instance's `app_config` and `key_config`."""
        services = self._services()
        self.assertIs(services.undo_stack._app_config, services.app_config)  # pylint: disable=protected-access
        self.assertIs(services.hotkey_filter._key_config(), services.key_config)  # pylint: disable=protected-access
        self.assertIs(services.app_state, services.app_state)

    def test_close_closes_newest_first_once(self) -> None:
        """`close` closes each instance it built, newest first, and closing again does nothing."""
        services = self._services()
        _ = services.undo_stack  # Builds app_config first, which the undo stack reads.
        closed: list[str] = []
        with patch.object(AppConfig, 'close', lambda _config: closed.append('app_config')), \
                patch.object(UndoStack, 'close', lambda _stack: closed.append('undo_stack')):
            services.close()
            services.close()
        self.assertEqual(closed, ['undo_stack', 'app_config'])

    def test_closed_instance_refuses_new_members(self) -> None:
        """A closed `AppServices` still returns what it built, but constructs nothing new."""
        services = self._services()
        app_config = services.app_config
        app_state = services.app_state
        services.close()
        self.assertIs(services.app_config, app_config)
        self.assertIs(services.app_state, app_state)
        with self.assertRaises(RuntimeError):
            _ = services.cache
        with self.assertRaises(RuntimeError):
            _ = services.hotkey_filter
