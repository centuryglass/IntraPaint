"""Builds the detection results `backend_detection` and the backend window read, without a disk scan or network."""
from pathlib import Path
from typing import Optional

from sd_backend_client import BackendKind, DetectedInstall, DetectedServer, Finding, FindingCode, InstallOwner

from intrapaint.controller.image_generation.backend_detection import FoundBackend, found_backends


def comfyui_install(path: str = '/home/user/ComfyUI', owner: InstallOwner = InstallOwner.NONE,
                    launch_command: Optional[list[str]] = None,
                    findings: Optional[list[Finding]] = None) -> DetectedInstall:
    """Returns a found ComfyUI install, launchable when it is the user's and `launch_command` isn't given."""
    if launch_command is None and owner == InstallOwner.NONE:
        launch_command = [f'{path}/venv/bin/python', f'{path}/main.py']
    return DetectedInstall(BackendKind.COMFYUI, owner, Path(path), Path(path) / 'main.py',
                           interpreter=Path(path) / 'venv/bin/python', launch_command=launch_command,
                           findings=list(findings or []))


def forge_install(path: str = '/home/user/stable-diffusion-webui-forge',
                  launch_args: Optional[list[str]] = None) -> DetectedInstall:
    """Returns a found Forge install, with `API_DISABLED` unless its arguments include `--api`."""
    args = [] if launch_args is None else launch_args
    findings = [] if '--api' in args else [Finding(FindingCode.API_DISABLED, {'arguments': ' '.join(args)})]
    return DetectedInstall(BackendKind.WEBUI, InstallOwner.NONE, Path(path), Path(path) / 'launch.py',
                           webui_variant='forge', launch_args=args, findings=findings)


def server(url: str, kind: Optional[BackendKind] = BackendKind.COMFYUI) -> DetectedServer:
    """Returns a server that answered at `url`."""
    return DetectedServer(url, kind)


def found(*installs: DetectedInstall, servers: tuple[DetectedServer, ...] = ()) -> list[FoundBackend]:
    """Returns installs and unlinked servers as the window lists them."""
    return found_backends(list(installs), list(servers))
