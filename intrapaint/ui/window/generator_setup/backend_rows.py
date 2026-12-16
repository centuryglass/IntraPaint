"""The backend window's list rows: saved backends, unsaved local default servers and "Other" generators, by key.

`GeneratorSetupWindow` builds its `ListRow`s from `Cache.BACKENDS` with `list_rows` on each rebuild, so a row holds no
state of its own. What the window knows about a row's server is in `backend_row_state`.
"""
from dataclasses import dataclass
from typing import Callable, Container, Optional

from PySide6.QtWidgets import QApplication

from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_LABELS, KIND_WEBUI, \
    LOCAL_DEFAULT_ID_PREFIX, SavedBackend, is_local_default_url, local_default_entry
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_PENDING_KEY
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.image_generator import ImageGenerator

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_rows'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LOCAL_DEFAULT_NAME = _tr('{kind} on this computer')


def row_key_for_target(target: BackendTarget) -> str:
    """Returns the key of the list row a Stable Diffusion server belongs to, or '' if it has none, such as a
    `--server_url` URL with no saved entry."""
    if target.entry is not None:
        return target.entry.id
    if is_local_default_url(target.kind, target.url):
        return f'{LOCAL_DEFAULT_ID_PREFIX}{target.kind}'
    return ''


def shown_row_key(key: str, backends: list[SavedBackend]) -> str:
    """Returns the key of the row the list shows for a row key: a local default row's `local_default_entry`, if it has
    one, or else the key itself. The list hides a local default row that has one."""
    if not key.startswith(LOCAL_DEFAULT_ID_PREFIX):
        return key
    entry = local_default_entry(backends, key[len(LOCAL_DEFAULT_ID_PREFIX):])
    return key if entry is None else entry.id


def display_address(url: str) -> str:
    """Returns a URL without its scheme, as the list shows it."""
    return url.split('://', 1)[-1].rstrip('/')


@dataclass
class ListRow:
    """One list entry. A Stable Diffusion row has a kind and URL, and `entry` if it is saved. An Other row has a
    generator instead."""
    key: str
    name: str
    kind: str = ''
    url: str = ''
    entry: Optional[SavedBackend] = None
    generator: Optional[ImageGenerator] = None
    badge: str = ''

    @property
    def target(self) -> BackendTarget:
        """Returns the server this row connects to. Only Stable Diffusion rows have one."""
        assert self.kind != ''
        return BackendTarget.for_entry(self.entry) if self.entry is not None else BackendTarget.local_default(self.kind)

    @property
    def is_launchable(self) -> bool:
        """Whether the row's saved install is one IntraPaint can start."""
        install = None if self.entry is None else self.entry.install
        return self.kind == KIND_COMFYUI and install is not None and INSTALL_LAUNCH_COMMAND_KEY in install

    @property
    def is_pending(self) -> bool:
        """Whether the row's saved entry has an install IntraPaint hasn't finished."""
        return self.entry is not None and self.entry.install is not None and INSTALL_PENDING_KEY in self.entry.install


def local_default_rows() -> dict[str, ListRow]:
    """Returns the unsaved row of each kind's local default server, by key."""
    rows = {}
    for kind in (KIND_COMFYUI, KIND_WEBUI):
        target = BackendTarget.local_default(kind)
        key = f'{LOCAL_DEFAULT_ID_PREFIX}{kind}'
        rows[key] = ListRow(key, LOCAL_DEFAULT_NAME.format(kind=KIND_LABELS[kind]), kind, target.url,
                            badge=KIND_LABELS[kind])
    return rows


def list_rows(backends: list[SavedBackend], other_rows: list[ListRow], kept_keys: Container[str],
              status: Callable[[str], Optional[BackendStatus]]) -> dict[str, ListRow]:
    """Returns the rows the list shows, by key, in order: each saved entry, then each kind's local default row, then
    `other_rows`.

    A local default row shows unless a saved entry stands for it (`shown_row_key`), and only while its key is in
    `kept_keys`, such as the in-use and selected rows' keys, or while `status` reports its server answering.
    """
    rows = {entry.id: ListRow(entry.id, entry.name, entry.kind, entry.url, entry, badge=KIND_LABELS[entry.kind])
            for entry in backends}
    for key, row in local_default_rows().items():
        row_status = status(key)
        if shown_row_key(key, backends) == key and (key in kept_keys or (
                row_status is not None and row_status.state != BackendState.UNREACHABLE)):
            rows[key] = row
    rows.update((row.key, row) for row in other_rows)
    return rows
