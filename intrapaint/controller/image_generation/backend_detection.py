"""Finds Stable Diffusion backends on this computer, checks a saved one, and saves the one the user picks.

Both searches wrap `sd_backend_client`'s detection, which gathers evidence without wording or ranking it. This module
turns that evidence into `FoundBackend`s, running servers first, and into saved entries. The functions that read the
disk or network block, so the backend window runs them in a task.
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from sd_backend_client import BackendKind, DetectedInstall, DetectedServer, DetectionResult, Finding, FindingCode, \
    InstallOwner, SDBackendError, connect_to_backend, detect
from sd_backend_client.api.shared_data.backend import Backend
from sd_backend_client.discovery.backend_detector import inspect_own_install, link_servers, probe_server, \
    scan_candidate_roots, scan_stability_matrix
from sd_backend_client.discovery.detected_backend import DEFAULT_COMFYUI_URL, DEFAULT_WEBUI_URL

from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import DEFAULT_PORTS, KIND_COMFYUI, KIND_WEBUI, LOCAL_DEFAULT_ID_PREFIX, \
    SavedBackend, find_by_url, is_local_default_url, load_backends, local_default_entry, save_backend
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_OWNER_KEY, INSTALL_PATH_KEY, InstallOwner as SavedInstallOwner, install_dict

# How long each server probe waits for an answer:
PROBE_TIMEOUT_SECONDS = 3.0
# The host a found install that isn't running is saved with. A launched ComfyUI listens here:
LOCAL_HOST = '127.0.0.1'
PORT_ARG = '--port'
# The folders a venv keeps its interpreter in, on POSIX and Windows:
ENVIRONMENT_SCRIPT_FOLDERS = ('bin', 'Scripts')

_KINDS = {BackendKind.COMFYUI: KIND_COMFYUI, BackendKind.WEBUI: KIND_WEBUI}


def _connect(url: str) -> Backend:
    return connect_to_backend(url, request_timeout=PROBE_TIMEOUT_SECONDS)


@dataclass
class FoundBackend:
    """A backend detection found: an install, a running server, or an install with its running server.

    `url` is the running server's URL, or the local URL the install serves at once started.
    """
    kind: str
    url: str
    install: Optional[DetectedInstall] = None
    server: Optional[DetectedServer] = None

    @property
    def is_running(self) -> bool:
        """Whether a server answered at `url`."""
        return self.server is not None

    @property
    def owner(self) -> InstallOwner:
        """The app that manages the install, or `InstallOwner.NONE` for a server with no known install."""
        return InstallOwner.NONE if self.install is None else self.install.owner

    @property
    def is_launchable(self) -> bool:
        """Whether IntraPaint can start the install: ComfyUI the user set up, with a launch command."""
        return self.install is not None and self.install.launch_command is not None \
            and self.owner == InstallOwner.NONE and self.kind == KIND_COMFYUI

    @property
    def findings(self) -> list[Finding]:
        """The install's findings, then the server's."""
        return [*(self.install.findings if self.install is not None else []),
                *(self.server.findings if self.server is not None else [])]


@dataclass
class CheckResult:
    """What checking one saved backend found. `reached` is whether a server answered at its URL.

    `checkpoint_count` is how many checkpoints the server lists, or None if it didn't answer or couldn't list them.
    """
    reached: bool
    findings: list[Finding] = field(default_factory=list)
    install: Optional[DetectedInstall] = None
    checkpoint_count: Optional[int] = None


def _arg_port(args: Optional[Sequence[str]]) -> Optional[int]:
    """Returns the `--port` value in a command line, if any."""
    args = list(args or [])
    for index, arg in enumerate(args):
        value = args[index + 1] if arg == PORT_ARG and index + 1 < len(args) else \
            arg[len(PORT_ARG) + 1:] if arg.startswith(f'{PORT_ARG}=') else None
        if value is not None:
            return int(value) if value.isdigit() else None
    return None


def install_url(install: DetectedInstall) -> str:
    """Returns the local URL an install serves at once started, from its `--port` or its kind's default port."""
    kind = _KINDS[install.kind]
    args = install.launch_command if kind == KIND_COMFYUI else install.launch_args
    port = _arg_port(args) or DEFAULT_PORTS[kind]
    return f'http://{LOCAL_HOST}:{port}'


def _server_kind(server: DetectedServer) -> Optional[str]:
    """Returns a server's kind, or for one that answered as neither, the kind whose default URL it is at."""
    if server.kind is not None:
        return _KINDS[server.kind]
    return {DEFAULT_COMFYUI_URL: KIND_COMFYUI, DEFAULT_WEBUI_URL: KIND_WEBUI}.get(server.url)


def found_backends(installs: Sequence[DetectedInstall], servers: Sequence[DetectedServer]) -> list[FoundBackend]:
    """Returns detection results as `FoundBackend`s, running ones first.

    Each install becomes one, with its linked server if it has one. A server linked to no install becomes one if its
    kind is known, or guessed from a default URL.
    """
    found = [FoundBackend(_KINDS[install.kind], install.server.url if install.server else install_url(install),
                          install, install.server) for install in installs]
    for server in servers:
        kind = _server_kind(server)
        if kind is not None:
            found.append(FoundBackend(kind, server.url, server=server))
    return sorted(found, key=lambda backend: not backend.is_running)


def probe_local_servers() -> list[FoundBackend]:
    """Returns the servers answering at the default local URLs. Blocks for the network probes."""
    servers = [probe_server(url, _connect) for url in (DEFAULT_COMFYUI_URL, DEFAULT_WEBUI_URL)]
    return found_backends([], [server for server in servers if server is not None])


def detect_local() -> DetectionResult:
    """Returns every install and server detection finds on this computer. Blocks for the disk scan and probes."""
    return detect(connect=_connect)


def find_local_backends() -> list[FoundBackend]:
    """Returns every install and server detection finds on this computer, as `FoundBackend`s. Blocks for the disk
    scan and probes."""
    result = detect_local()
    return found_backends(result.installs, result.servers)


def find_in_folder(folder: str) -> list[FoundBackend]:
    """Returns the installs in a folder the user chose, or in its subfolders, with any of their servers that answer.

    Blocks for the disk scan and probes.
    """
    installs, libraries = scan_candidate_roots([Path(folder)], sys.platform)
    for library in libraries:
        installs.extend(scan_stability_matrix(library, sys.platform))
    urls = sorted({install_url(install) for install in installs})
    servers = [server for server in (probe_server(url, _connect) for url in urls) if server is not None]
    result = link_servers(installs, servers)
    return found_backends(result.installs, [])


def _checkpoint_count(url: str) -> Optional[int]:
    """Returns how many checkpoints the server at `url` lists, or None if it can't list them."""
    try:
        return len(_connect(url).list_checkpoints())
    except SDBackendError:
        return None


def check_backend(url: str, install_path: Optional[str], has_model_folders: bool = False,
                  environments: Sequence[str] = ()) -> CheckResult:
    """Probes a saved backend's URL, counts its checkpoints and inspects its install folder, if it has one. Blocks
    for all three.

    `environments` are Python environment folders searched for the install's interpreter after the ones inside its
    folder (`entry_environments`). A missing install folder is reported as `ENTRY_POINT_MISSING`. The install's
    `NO_MODELS` finding is dropped once the server reports a checkpoint count, and when `has_model_folders` says the
    backend also reads model folders that detection doesn't search.
    """
    server = probe_server(url, _connect)
    result = CheckResult(server is not None, [] if server is None else list(server.findings))
    if server is not None and not {finding.code for finding in server.findings} & {FindingCode.AUTH_REQUIRED,
                                                                                    FindingCode.API_DISABLED}:
        result.checkpoint_count = _checkpoint_count(url)
    if install_path is not None:
        install = inspect_own_install(Path(install_path), sys.platform,
                                      [Path(environment) for environment in environments])
        if install is None:
            result.findings.insert(0, Finding(FindingCode.ENTRY_POINT_MISSING, {'path': install_path}))
        else:
            result.install = install
            ignore_no_models = has_model_folders or result.checkpoint_count is not None
            result.findings[0:0] = [finding for finding in install.findings
                                    if not (ignore_no_models and finding.code == FindingCode.NO_MODELS)]
    return result


def entry_install_path(entry: SavedBackend) -> Optional[str]:
    """Returns the install folder a saved entry records, if any."""
    path = None if entry.install is None else entry.install.get(INSTALL_PATH_KEY)
    return path if isinstance(path, str) and path else None


def entry_environments(entry: SavedBackend) -> list[str]:
    """Returns the Python environment folder of the interpreter a saved entry's launch command starts, if it names one.

    IntraPaint's installer keeps that environment beside the ComfyUI checkout (`ComfyCliLayout`), where inspecting the
    install folder alone doesn't find it.
    """
    command = None if entry.install is None else entry.install.get(INSTALL_LAUNCH_COMMAND_KEY)
    if not isinstance(command, list) or len(command) == 0 or not isinstance(command[0], str):
        return []
    interpreter = Path(command[0])
    if not interpreter.is_absolute() or interpreter.parent.name not in ENVIRONMENT_SCRIPT_FOLDERS:
        return []
    return [str(interpreter.parent.parent)]


def _same_path(first: str, second: str) -> bool:
    try:
        return Path(first).resolve() == Path(second).resolve()
    except OSError:
        return first == second


def save_server(cache: Cache, kind: str, url: str) -> str:
    """Saves an entry for a server by URL, unless one is saved, and returns its row key.

    At its kind's local default URL nothing is saved, and the key is that of the row the list shows for it: the
    `local_default_entry`'s, or else the local default row's.
    """
    backends = load_backends(cache)
    if is_local_default_url(kind, url):
        local_entry = local_default_entry(backends, kind)
        return f'{LOCAL_DEFAULT_ID_PREFIX}{kind}' if local_entry is None else local_entry.id
    entry = find_by_url(backends, kind, url)
    if entry is None:
        entry = SavedBackend.create(kind, url)
        save_backend(cache, entry)
    return entry.id


def save_found(cache: Cache, found: FoundBackend, name: str) -> str:
    """Saves the entry for a backend the user chose from detection, unless one is saved, and returns its row key.

    - An install with a saved entry for its folder reuses that entry, running or not.
    - A running server is saved by URL, with `save_server`, which reuses an entry with the same URL.
    - An install that isn't running is saved with its local URL and an `install` dict holding its path and owner.
      A launchable one's dict also holds its launch command and port, so using the entry starts it.
    """
    if found.install is None:
        return save_server(cache, found.kind, found.url)
    path = str(found.install.path)
    entry = next((backend for backend in load_backends(cache) if backend.kind == found.kind
                  and (saved_path := entry_install_path(backend)) is not None and _same_path(saved_path, path)), None)
    if entry is not None:
        return entry.id
    if found.is_running:
        return save_server(cache, found.kind, found.url)
    if found.is_launchable:
        assert found.install.launch_command is not None
        port = _arg_port(found.install.launch_command) or DEFAULT_PORTS[KIND_COMFYUI]
        install = install_dict(path, found.install.launch_command, port, SavedInstallOwner.USER)
    else:
        owner = SavedInstallOwner.USER.value if found.owner == InstallOwner.NONE else found.owner.value
        install = {INSTALL_PATH_KEY: path, INSTALL_OWNER_KEY: owner}
    entry = SavedBackend.create(found.kind, found.url)
    entry.name = name
    entry.install = install
    save_backend(cache, entry)
    return entry.id
