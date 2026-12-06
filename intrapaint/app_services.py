"""Owns the application's configs and app-wide services, and closes them together.

`AppServices` builds the four configs from the file paths it is given, and the undo stack, app state tracker and
hotkey filter from those configs, each on first use. Code receives the configs and services it uses as arguments:
`intrapaint/startup.py` creates the application's `AppServices` and passes its members to `AppController`, and
`IntraPaintTestCase` creates one for every test.

`close` closes everything the instance built. An object that keeps a closed config or service keeps an inert one,
whose connections and timers are gone, so a module-level or class-level attribute must never hold one;
`test/base_test_case_test.py` checks for them.
"""
from typing import TYPE_CHECKING, Any, Callable, TypeVar

if TYPE_CHECKING:
    from intrapaint.config.a1111_config import A1111Config
    from intrapaint.config.application_config import AppConfig
    from intrapaint.config.cache import Cache
    from intrapaint.config.key_config import KeyConfig
    from intrapaint.hotkey_filter import HotkeyFilter
    from intrapaint.undo_stack import UndoStack
    from intrapaint.util.application_state import AppStateTracker

InstanceT = TypeVar('InstanceT')


class AppServices:
    """Owns one instance of each config and app-wide service, constructing each one the first time it is requested.

    The properties import their classes when first read, so creating an `AppServices` imports none of them.

    Parameters
    ----------
    app_config_path: str
        The file `app_config` loads and saves.
    cache_path: str
        The file `cache` loads and saves.
    key_config_path: str
        The file `key_config` loads and saves.
    """

    def __init__(self, app_config_path: str, cache_path: str, key_config_path: str) -> None:
        self._config_paths = {'app_config': app_config_path, 'cache': cache_path, 'key_config': key_config_path}
        # Configs and services in construction order, which `close` reverses:
        self._instances: dict[str, Any] = {}
        self._closed = False

    # pylint: disable=import-outside-toplevel
    @property
    def app_config(self) -> 'AppConfig':
        """The application config, loaded from `app_config_path`."""
        from intrapaint.config.application_config import AppConfig
        return self._instance('app_config', lambda: AppConfig(self._config_paths['app_config']))

    @property
    def cache(self) -> 'Cache':
        """The cached values, loaded from `cache_path`."""
        from intrapaint.config.cache import Cache
        return self._instance('cache', lambda: Cache(self._config_paths['cache']))

    @property
    def key_config(self) -> 'KeyConfig':
        """The keybinding config, loaded from `key_config_path`."""
        from intrapaint.config.key_config import KeyConfig
        return self._instance('key_config', lambda: KeyConfig(self._config_paths['key_config']))

    @property
    def a1111_config(self) -> 'A1111Config':
        """The WebUI generator's settings, which no file holds."""
        from intrapaint.config.a1111_config import A1111Config
        return self._instance('a1111_config', A1111Config)

    @property
    def undo_stack(self) -> 'UndoStack':
        """The document's undo history, limited by `app_config`."""
        from intrapaint.undo_stack import UndoStack
        return self._instance('undo_stack', lambda: UndoStack(self.app_config))

    @property
    def app_state(self) -> 'AppStateTracker':
        """The application state tracker."""
        from intrapaint.util.application_state import AppStateTracker
        return self._instance('app_state', AppStateTracker)

    @property
    def hotkey_filter(self) -> 'HotkeyFilter':
        """The window-level hotkey filter, bound through `key_config`."""
        from intrapaint.hotkey_filter import HotkeyFilter
        return self._instance('hotkey_filter', lambda: HotkeyFilter(self.key_config))
    # pylint: enable=import-outside-toplevel

    def close(self) -> None:
        """Closes every config and service this instance constructed, newest first, and refuses to construct more.

        Closing an `AppServices` that is already closed does nothing.
        """
        if self._closed:
            return
        self._closed = True
        for instance in reversed(list(self._instances.values())):
            close = getattr(instance, 'close', None)
            if close is not None:
                close()

    def _instance(self, name: str, construct: Callable[[], InstanceT]) -> InstanceT:
        if name not in self._instances:
            if self._closed:
                raise RuntimeError(f'Requested {name} from a closed AppServices')
            # Construction can request other instances, which then precede this one in `_instances` and close after it.
            self._instances.setdefault(name, construct())
        return self._instances[name]
