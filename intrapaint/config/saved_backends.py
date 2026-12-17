"""Stable Diffusion servers IntraPaint remembers in `Cache.BACKENDS`, and the server a generator connects to.

A local server at its kind's default port is never saved by URL alone: several installs can share that port, so each
session finds whichever one answers there by probing. Every other URL is saved as its own `SavedBackend`, and so is
an install on this computer, whatever its URL, since its folder tells it apart. A saved install at the default port
stands for that local default server in the backend list (`local_default_entry`).

Every name in `LOCAL_HOSTS` names this computer, so URLs that differ only in which one they use name the same server.
"""
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional, TYPE_CHECKING
from urllib.parse import urlsplit

from PySide6.QtWidgets import QApplication

from intrapaint.config.generated_keys import CacheKeys

if TYPE_CHECKING:
    from intrapaint.config.cache import Cache

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'config.saved_backends'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


DEFAULT_NAME_FORMAT = _tr('{kind} on {host}')

KIND_COMFYUI = 'comfyui'
KIND_WEBUI = 'webui'
KIND_LABELS = {KIND_COMFYUI: 'ComfyUI', KIND_WEBUI: 'WebUI'}
DEFAULT_PORTS = {KIND_COMFYUI: 8188, KIND_WEBUI: 7860}
DEFAULT_URLS = {kind: f'http://localhost:{port}' for kind, port in DEFAULT_PORTS.items()}
LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1')

# `Cache.ACTIVE_BACKEND` holds this prefix and a kind when the active backend is that kind's unsaved local default:
LOCAL_DEFAULT_ID_PREFIX = 'local:'

_ID_KEY = 'id'
_NAME_KEY = 'name'
_KIND_KEY = 'kind'
_URL_KEY = 'url'
_INSTALL_KEY = 'install'
_KNOWN_KEYS = (_ID_KEY, _NAME_KEY, _KIND_KEY, _URL_KEY, _INSTALL_KEY)


def _split_url(url: str) -> tuple[str, str, Optional[int]]:
    """Returns a URL's lowercase scheme and host and its explicit port, reading a URL with no scheme as http."""
    url = url.strip()
    if '://' not in url:
        url = f'http://{url}'
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    return parts.scheme.lower(), (parts.hostname or '').lower(), port


def normalize_url(url: str) -> str:
    """Returns a URL in the form two URLs naming the same server share: no trailing slash, lowercase scheme and
    host, and `localhost` for every local host name."""
    url = url.strip().rstrip('/')
    if '://' not in url:
        url = f'http://{url}'
    parts = urlsplit(url)
    netloc = parts.netloc.lower()
    if (parts.hostname or '').lower() in LOCAL_HOSTS:
        try:
            port = parts.port
        except ValueError:
            port = None
        netloc = 'localhost' if port is None else f'localhost:{port}'
    return parts._replace(scheme=parts.scheme.lower(), netloc=netloc).geturl()


def is_local_default_url(kind: str, url: str) -> bool:
    """Returns whether a URL names this computer at the kind's default port, which is never saved."""
    _, host, port = _split_url(url)
    return host in LOCAL_HOSTS and port == DEFAULT_PORTS.get(kind)


def default_name(kind: str, url: str) -> str:
    """Returns a new entry's name, from its kind and host, with the port only when it isn't the kind's default."""
    _, host, port = _split_url(url)
    if port is not None and port != DEFAULT_PORTS.get(kind):
        host = f'{host}:{port}'
    return DEFAULT_NAME_FORMAT.format(kind=KIND_LABELS.get(kind, kind), host=host)


@dataclass
class SavedBackend:
    """One remembered Stable Diffusion server.

    `install` describes an install IntraPaint can launch, with the keys `managed_comfyui` names, or is None. `extra`
    holds stored fields this version doesn't know, so saving the entry keeps them.
    """
    id: str
    name: str
    kind: str
    url: str
    install: Optional[dict[str, Any]] = None
    extra: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def create(kind: str, url: str) -> 'SavedBackend':
        """Returns a new entry for a URL, with a fresh id and a name from `default_name`."""
        return SavedBackend(str(uuid.uuid4()), default_name(kind, url), kind, url.strip())

    @staticmethod
    def from_json(data: Any) -> Optional['SavedBackend']:
        """Returns the entry a stored value describes, or None with a logged warning if it is malformed."""
        if not isinstance(data, dict):
            logger.warning(f'Dropping saved backend that is not an object: {data!r}')
            return None
        values = [data.get(key) for key in (_ID_KEY, _NAME_KEY, _KIND_KEY, _URL_KEY)]
        install = data.get(_INSTALL_KEY)
        if not all(isinstance(value, str) and value for value in values) or data.get(_KIND_KEY) not in KIND_LABELS \
                or (install is not None and not isinstance(install, dict)):
            logger.warning(f'Dropping malformed saved backend: {data!r}')
            return None
        backend_id, name, kind, url = values
        extra = {key: value for key, value in data.items() if key not in _KNOWN_KEYS}
        return SavedBackend(backend_id, name, kind, url, install, extra)

    def to_json(self) -> dict[str, Any]:
        """Returns the stored form of this entry, which `from_json` reads back."""
        data = dict(self.extra)
        data.update({_ID_KEY: self.id, _NAME_KEY: self.name, _KIND_KEY: self.kind, _URL_KEY: self.url})
        if self.install is not None:
            data[_INSTALL_KEY] = self.install
        return data


def parse_backends(stored: Any) -> list[SavedBackend]:
    """Returns the well-formed entries in a stored list, dropping the rest with a logged warning."""
    if not isinstance(stored, list):
        return []
    return [backend for backend in (SavedBackend.from_json(item) for item in stored) if backend is not None]


def load_backends(cache: 'Cache') -> list[SavedBackend]:
    """Returns the saved entries, in their stored order."""
    return parse_backends(cache.get(CacheKeys.BACKENDS))


def save_backend(cache: 'Cache', backend: SavedBackend) -> None:
    """Adds an entry to the end of the saved list, or replaces the one with its id."""
    backends = load_backends(cache)
    for i, saved in enumerate(backends):
        if saved.id == backend.id:
            backends[i] = backend
            break
    else:
        backends.append(backend)
    cache.set(CacheKeys.BACKENDS, [saved.to_json() for saved in backends])


def remove_backend(cache: 'Cache', backend_id: str) -> None:
    """Removes the entry with an id from the saved list, if there is one."""
    backends = load_backends(cache)
    remaining = [saved for saved in backends if saved.id != backend_id]
    if len(remaining) != len(backends):
        cache.set(CacheKeys.BACKENDS, [saved.to_json() for saved in remaining])


def find_by_url(backends: list[SavedBackend], kind: str, url: str) -> Optional[SavedBackend]:
    """Returns the first entry of a kind whose URL names the same server as `url`, if any."""
    url = normalize_url(url)
    return next((backend for backend in backends if backend.kind == kind and normalize_url(backend.url) == url), None)


def local_default_entry(backends: list[SavedBackend], kind: str) -> Optional[SavedBackend]:
    """Returns the first entry of a kind at its local default URL, if any, which the backend list shows in place of
    that kind's local default row."""
    return next((backend for backend in backends
                 if backend.kind == kind and is_local_default_url(kind, backend.url)), None)


@dataclass(frozen=True)
class BackendTarget:
    """The server a Stable Diffusion generator connects to.

    `entry` is the saved entry it came from, or None for the kind's local default server or a `--server_url` URL with
    no entry. A `session_only` target never becomes the active backend.
    """
    kind: str
    url: str
    entry: Optional[SavedBackend] = None
    session_only: bool = False

    @staticmethod
    def local_default(kind: str) -> 'BackendTarget':
        """Returns the target for a kind's local server at its default port."""
        return BackendTarget(kind, DEFAULT_URLS[kind])

    @staticmethod
    def for_entry(entry: SavedBackend) -> 'BackendTarget':
        """Returns the target for a saved entry."""
        return BackendTarget(entry.kind, entry.url, entry)

    @staticmethod
    def for_url(kind: str, url: str, backends: list[SavedBackend]) -> 'BackendTarget':
        """Returns the `session_only` target for a `--server_url` URL, with the saved entry that matches it, if any."""
        entry = find_by_url(backends, kind, url)
        return BackendTarget(kind, url.strip() if entry is None else entry.url, entry, True)

    @property
    def active_id(self) -> str:
        """Returns the `Cache.ACTIVE_BACKEND` value that loading this target sets, or '' if it sets none."""
        if self.session_only:
            return ''
        if self.entry is not None:
            return self.entry.id
        return f'{LOCAL_DEFAULT_ID_PREFIX}{self.kind}'


def target_for_active_id(active_id: str, backends: list[SavedBackend]) -> Optional[BackendTarget]:
    """Returns the target a `Cache.ACTIVE_BACKEND` value names, or None if it names nothing that exists."""
    if active_id.startswith(LOCAL_DEFAULT_ID_PREFIX):
        kind = active_id[len(LOCAL_DEFAULT_ID_PREFIX):]
        return BackendTarget.local_default(kind) if kind in DEFAULT_URLS else None
    entry = next((backend for backend in backends if backend.id == active_id), None)
    return None if entry is None else BackendTarget.for_entry(entry)


def migrate_server_urls(json_data: dict[str, Any], url_keys: dict[str, str]) -> None:
    """Moves URLs stored under `url_keys` (key to kind) in a raw saved cache dict into its saved backend list.

    Each key is removed. A URL becomes an entry unless it is empty, a local default URL, or already saved.
    """
    backends = parse_backends(json_data.get(CacheKeys.BACKENDS))
    added = False
    for key, kind in url_keys.items():
        url = json_data.pop(key, None)
        if not isinstance(url, str) or not url.strip() or is_local_default_url(kind, url) \
                or find_by_url(backends, kind, url) is not None:
            continue
        backends.append(SavedBackend.create(kind, url))
        added = True
    if added:
        json_data[CacheKeys.BACKENDS] = [backend.to_json() for backend in backends]


def remove_install_key(json_data: dict[str, Any], key: str) -> None:
    """Deletes `key` from the `install` dict of each entry in a raw saved cache dict's saved backend list.

    Works on the raw list, so entries `parse_backends` would drop are kept as they are.
    """
    stored = json_data.get(CacheKeys.BACKENDS)
    if not isinstance(stored, list):
        return
    for entry in stored:
        install = entry.get(_INSTALL_KEY) if isinstance(entry, dict) else None
        if isinstance(install, dict):
            install.pop(key, None)
