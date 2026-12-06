"""Tests `AppContext`, its configs, the `AppService` accessors, and replacing the installed context."""
import os
import shutil
import tempfile
from typing import Optional
from unittest.mock import patch

from intrapaint import app_context
from intrapaint.app_context import AppContext, AppService, current_context, install_context, installed_context
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.undo_stack import UndoStack
from test.base_test_case import CONFIG_FIXTURES, IntraPaintTestCase, TEST_RESOURCE_DIR

# Each `_RecordingService` close, by the instance's `name`, in the order they happened:
_closed: list[str] = []


class _RecordingService(metaclass=AppService):
    """A service that records when it closes."""

    def __init__(self, name: str = 'default') -> None:
        self.name = name

    def close(self) -> None:
        """Records the close."""
        _closed.append(self.name)


class _DependentService(metaclass=AppService):
    """A service whose construction requests `_RecordingService`."""

    def __init__(self) -> None:
        self.dependency = _RecordingService()

    def close(self) -> None:
        """Records the close."""
        _closed.append('dependent')


class _ContextArgumentService(metaclass=AppService):
    """A service that takes the context's `_RecordingService` through `context_arguments`."""

    def __init__(self, dependency: _RecordingService) -> None:
        self.dependency = dependency

    @classmethod
    def context_arguments(cls, context: AppContext) -> tuple[_RecordingService]:
        """Returns the context's `_RecordingService`."""
        return (context.service(_RecordingService),)


class AppContextTest(IntraPaintTestCase):
    """Tests `AppContext` and the `AppService` metaclass."""

    def setUp(self) -> None:
        super().setUp()
        _closed.clear()
        temp_dir = tempfile.mkdtemp(prefix='intrapaint-app-context-test-')
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        self.config_paths: list[str] = []
        for file_name in CONFIG_FIXTURES:
            self.config_paths.append(os.path.join(temp_dir, file_name))
            shutil.copyfile(os.path.join(TEST_RESOURCE_DIR, file_name), self.config_paths[-1])

    def _context(self, arguments: Optional[dict[type, tuple]] = None) -> AppContext:
        """Returns a new context whose configs load the test's fixture copies."""
        return AppContext(*self.config_paths, arguments)

    def test_accessor_returns_installed_context_instance(self) -> None:
        """Calling a service class returns one instance per context, constructed on first use."""
        context = self._context()
        install_context(context)
        self.assertFalse(context.has_service(_RecordingService))
        service = _RecordingService()
        self.assertTrue(context.has_service(_RecordingService))
        self.assertIs(_RecordingService(), service)
        self.assertIs(context.service(_RecordingService), service)
        install_context(self._context())
        self.assertIsNot(_RecordingService(), service)

    def test_accessor_rejects_arguments(self) -> None:
        """Arguments go through the context, so passing them to the accessor raises."""
        with self.assertRaises(TypeError):
            _RecordingService('other')

    def test_context_passes_constructor_arguments(self) -> None:
        """A context constructs a service with the arguments it was given for that class."""
        install_context(self._context({_RecordingService: ('configured',)}))
        self.assertEqual(_RecordingService().name, 'configured')

    def test_context_arguments_supply_missing_arguments(self) -> None:
        """A class with no arguments entry is constructed with what its `context_arguments` returns, and an entry
        overrides them."""
        install_context(self._context({_RecordingService: ('configured',)}))
        self.assertIs(_ContextArgumentService().dependency, _RecordingService())
        given = _RecordingService.create('given')
        install_context(self._context({_ContextArgumentService: (given,)}))
        self.assertIs(_ContextArgumentService().dependency, given)

    def test_configs_load_the_given_paths(self) -> None:
        """Each config loads the path the context was given for it, once per context, and closes with the context."""
        context = self._context()
        app_config_path, cache_path, key_config_path = self.config_paths
        self.assertEqual(context.app_config.json_path, app_config_path)
        self.assertEqual(context.cache.json_path, cache_path)
        self.assertEqual(context.key_config.json_path, key_config_path)
        self.assertIsNone(context.a1111_config.json_path)
        self.assertIs(context.app_config, context.app_config)
        with patch.object(type(context.cache), 'close') as close:
            context.close()
        close.assert_called_once_with()

    def test_closed_context_refuses_new_configs(self) -> None:
        """A closed context still returns the configs it built, but constructs no new ones."""
        context = self._context()
        app_config = context.app_config
        context.close()
        self.assertIs(context.app_config, app_config)
        with self.assertRaises(RuntimeError):
            _ = context.cache

    def test_services_receive_the_context_configs(self) -> None:
        """`UndoStack` and `HotkeyFilter` are constructed with their context's `app_config` and `key_config`."""
        context = self._context()
        install_context(context)
        self.assertIs(UndoStack()._app_config, context.app_config)  # pylint: disable=protected-access
        self.assertIs(HotkeyFilter()._key_config(), context.key_config)  # pylint: disable=protected-access

    def test_create_makes_an_instance_no_context_owns(self) -> None:
        """`create` constructs a separate instance, which the installed context never returns."""
        separate = _RecordingService.create('separate')
        self.assertEqual(separate.name, 'separate')
        self.assertIsNot(_RecordingService(), separate)
        self.assertIsNot(current_context().service(_RecordingService), separate)

    def test_install_closes_replaced_context_newest_first(self) -> None:
        """Installing a context closes each service of the one it replaces, newest first, and only once."""
        context = self._context()
        install_context(context)
        _DependentService()
        self.assertEqual(_closed, [])
        install_context(self._context())
        self.assertEqual(_closed, ['dependent', 'default'])
        install_context(context)  # A closed context isn't closed again when it's replaced.
        install_context(self._context())
        self.assertEqual(_closed, ['dependent', 'default'])

    def test_closed_context_refuses_new_services(self) -> None:
        """A closed context still returns the services it built, but constructs no new ones."""
        context = self._context()
        service = context.service(_RecordingService)
        context.close()
        self.assertIs(context.service(_RecordingService), service)
        with self.assertRaises(RuntimeError):
            context.service(_DependentService)

    def test_reinstalling_the_same_context_keeps_it_open(self) -> None:
        """Installing the context that is already installed doesn't close it."""
        context = self._context()
        install_context(context)
        service = _RecordingService()
        install_context(context)
        self.assertEqual(_closed, [])
        self.assertIs(_RecordingService(), service)

    def test_accessor_raises_when_none_installed(self) -> None:
        """With no context installed, a service accessor raises."""
        with patch.object(app_context, '_installed', None):
            with self.assertRaises(RuntimeError):
                _RecordingService()
            self.assertIsNone(installed_context())
