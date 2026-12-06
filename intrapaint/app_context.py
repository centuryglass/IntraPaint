"""Holds the application's configs and global services in one replaceable `AppContext`.

The context builds the four configs from the file paths it is given and holds them as `app_config`, `cache`,
`key_config` and `a1111_config`. Code receives the configs it reads as arguments; the config classes have no accessor.

A global service is a class whose metaclass is `AppService` (or `QObjectService` for a `QObject`). Calling the class
with no arguments, as in `UndoStack()`, returns the installed context's instance, which the context constructs on first
use. `intrapaint/startup.py` installs the application's context at startup, and `IntraPaintTestCase` installs a fresh
one for every test, so no config or service state carries from one test to the next. A service accessor called with no
context installed raises.

Installing a context closes the one it replaces: each config, and each service that defines `close()`, drops its
connections and stops its timers there. An object that keeps a config or service instance in an attribute keeps the
closed instance, so a module-level or class-level attribute must never hold one; `test/base_test_case_test.py` checks
for them.
"""
from typing import TYPE_CHECKING, Any, Callable, Mapping, Optional, TypeVar

from PySide6.QtCore import QObject

if TYPE_CHECKING:
    from intrapaint.config.a1111_config import A1111Config
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.config.key_config import KeyConfig

ServiceT = TypeVar('ServiceT')


class AppService(type):
    """Metaclass of a global service: calling the class with no arguments returns the installed context's instance.

    Arguments a service's constructor takes come from the `AppContext` that owns it. `create` constructs a separate
    instance that no context owns.
    """

    def __call__(cls, *args, **kwargs):
        if len(args) > 0 or len(kwargs) > 0:
            raise TypeError(f'{cls.__name__}() takes no arguments and returns the installed AppContext\'s instance. '
                            f'Pass constructor arguments through AppContext, or use {cls.__name__}.create(...) for '
                            'an instance no context owns.')
        return current_context().service(cls)

    def create(cls: type[ServiceT], *args: Any, **kwargs: Any) -> ServiceT:
        """Constructs a new instance that no context owns. The caller closes it, if its class defines `close()`."""
        # The next metaclass's __call__ constructs normally: type's, or PySide's for a QObjectService class.
        return super(AppService, cls).__call__(*args, **kwargs)  # type: ignore[misc]


class QObjectService(AppService, type(QObject)):  # type: ignore[misc]
    """`AppService` for a `QObject` subclass, whose metaclass must also derive from PySide's."""


class AppContext:
    """Owns one instance of each config and global service, constructing each one the first time it is requested.

    Parameters
    ----------
    app_config_path: str
        The file `app_config` loads and saves.
    cache_path: str
        The file `cache` loads and saves.
    key_config_path: str
        The file `key_config` loads and saves.
    arguments: Mapping[type, tuple], optional
        Constructor arguments for service classes. A class with no entry is constructed with the arguments its
        `context_arguments(context)` classmethod returns, if it defines one, and with its defaults otherwise.
    """

    def __init__(self, app_config_path: str, cache_path: str, key_config_path: str,
                 arguments: Optional[Mapping[type, tuple[Any, ...]]] = None) -> None:
        self._config_paths = {'app_config': app_config_path, 'cache': cache_path, 'key_config': key_config_path}
        self._arguments = dict(arguments or {})
        # Configs and services in construction order, which `close` reverses:
        self._instances: dict[object, Any] = {}
        self._closed = False

    @property
    def app_config(self) -> 'AppConfig':
        """The application config, loaded from `app_config_path`."""
        from intrapaint.config.application_config import AppConfig  # pylint: disable=import-outside-toplevel
        return self._instance('app_config', lambda: AppConfig(self._config_paths['app_config']))

    @property
    def cache(self) -> 'Cache':
        """The cached values, loaded from `cache_path`."""
        from intrapaint.config.cache import Cache  # pylint: disable=import-outside-toplevel
        return self._instance('cache', lambda: Cache(self._config_paths['cache']))

    @property
    def key_config(self) -> 'KeyConfig':
        """The keybinding config, loaded from `key_config_path`."""
        from intrapaint.config.key_config import KeyConfig  # pylint: disable=import-outside-toplevel
        return self._instance('key_config', lambda: KeyConfig(self._config_paths['key_config']))

    @property
    def a1111_config(self) -> 'A1111Config':
        """The WebUI generator's settings, which no file holds."""
        from intrapaint.config.a1111_config import A1111Config  # pylint: disable=import-outside-toplevel
        return self._instance('a1111_config', A1111Config)

    def service(self, service_class: type[ServiceT]) -> ServiceT:
        """Returns this context's instance of a service class, constructing it if this context has none yet."""
        assert isinstance(service_class, AppService), f'{service_class.__name__} is not an AppService class'
        return self._instance(service_class, lambda: service_class.create(*self._service_arguments(service_class)))

    def has_service(self, service_class: type) -> bool:
        """Returns whether this context has constructed its instance of a service class."""
        return service_class in self._instances

    def close(self) -> None:
        """Closes every config and service this context constructed, newest first, and refuses to construct more.

        Closing a closed context does nothing.
        """
        if self._closed:
            return
        self._closed = True
        for instance in reversed(list(self._instances.values())):
            close = getattr(instance, 'close', None)
            if close is not None:
                close()

    def _instance(self, key: object, construct: Callable[[], ServiceT]) -> ServiceT:
        if key not in self._instances:
            if self._closed:
                name = key if isinstance(key, str) else getattr(key, '__name__', key)
                raise RuntimeError(f'Requested {name} from a closed AppContext')
            # Construction can request other instances, which then precede this one in `_instances` and close after it.
            self._instances.setdefault(key, construct())
        return self._instances[key]

    def _service_arguments(self, service_class: type) -> tuple[Any, ...]:
        arguments = self._arguments.get(service_class)
        if arguments is None:
            context_arguments = getattr(service_class, 'context_arguments', None)
            arguments = () if context_arguments is None else context_arguments(self)
        return arguments


_installed: Optional[AppContext] = None  # pylint: disable=invalid-name  # Reassigned by install_context.


def install_context(context: AppContext) -> None:
    """Makes `context` the one every service accessor reads from, closing the context it replaces."""
    global _installed  # pylint: disable=global-statement
    previous = _installed
    _installed = context
    if previous is not None and previous is not context:
        previous.close()


def installed_context() -> Optional[AppContext]:
    """Returns the installed context, or None if none has been installed."""
    return _installed


def current_context() -> AppContext:
    """Returns the installed context, raising `RuntimeError` if none is installed."""
    if _installed is None:
        raise RuntimeError('No AppContext is installed. intrapaint/startup.py installs one at startup, and tests '
                           'install one through test.base_test_case.install_test_context.')
    return _installed
