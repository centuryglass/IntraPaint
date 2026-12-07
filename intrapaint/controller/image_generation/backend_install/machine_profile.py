"""Detects the operating system, CPU architecture and GPUs that decide which backend installs this computer can run.

The profile only identifies the GPU vendor. comfy-cli picks the PyTorch build for the driver version itself, so nothing
here parses driver versions to choose a build. `detect_machine_profile` blocks on subprocesses, so callers run it in an
`AsyncTask`. Each probe is a module function over injected command output or file text, and no probe raises: a missing
binary, a failed or slow command, or output it can't parse yields no GPU from that probe.
"""
import json
import logging
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, NamedTuple, Optional, Sequence

logger = logging.getLogger(__name__)

PROBE_TIMEOUT_SECONDS = 10.0

ARCH_X86_64 = 'x86_64'
ARCH_AARCH64 = 'aarch64'
_ARCH_ALIASES = {
    'amd64': ARCH_X86_64,
    'x86_64': ARCH_X86_64,
    'x64': ARCH_X86_64,
    'arm64': ARCH_AARCH64,
    'aarch64': ARCH_AARCH64,
}

# PCI vendor ID that `/sys/class/drm/card<N>/device/vendor` holds for an AMD GPU:
AMD_PCI_VENDOR_ID = '0x1002'
DRM_CLASS_DIR = Path('/sys/class/drm')
_DRM_CARD_PATTERN = re.compile(r'^card\d+$')
_DRIVER_VERSION_PATTERN = re.compile(r'^\d+(\.\d+)*$')
_ROCMINFO_NAME_PATTERN = re.compile(r'^\s*Name:\s*(.*?)\s*$')
_ROCMINFO_MARKETING_NAME_PATTERN = re.compile(r'^\s*Marketing Name:\s*(.*?)\s*$')

NVIDIA_SMI_ARGS = ('--query-gpu=name,driver_version', '--format=csv,noheader')
WINDOWS_VIDEO_CONTROLLER_ARGS = ('-NoProfile', '-Command',
                                 'Get-CimInstance Win32_VideoController | '
                                 'Select-Object Name,AdapterCompatibility,DriverVersion | ConvertTo-Json')
ROSETTA_SYSCTL_ARGS = ('-n', 'sysctl.proc_translated')


class OperatingSystem(Enum):
    """An operating system IntraPaint recognizes."""
    WINDOWS = 'windows'
    LINUX = 'linux'
    MACOS = 'macos'


_SYSTEM_NAMES = {
    'Windows': OperatingSystem.WINDOWS,
    'Linux': OperatingSystem.LINUX,
    'Darwin': OperatingSystem.MACOS,
}


class Platform(Enum):
    """An `<os>-<arch>` pair that installers can target, and a build key in the install manifest."""
    WINDOWS_X86_64 = 'windows-x86_64'
    LINUX_X86_64 = 'linux-x86_64'
    LINUX_AARCH64 = 'linux-aarch64'
    MACOS_AARCH64 = 'macos-aarch64'


class GpuVendor(Enum):
    """A GPU vendor that changes which PyTorch build an install uses."""
    NVIDIA = 'nvidia'
    AMD = 'amd'
    APPLE = 'apple'


@dataclass(frozen=True)
class GpuInfo:
    """One detected GPU. `name` is None when the probe that found it can't name it."""
    vendor: GpuVendor
    name: Optional[str]
    driver_version: Optional[str]


@dataclass(frozen=True)
class MachineProfile:
    """The facts about this computer that installers choose from.

    `os` is None for an operating system IntraPaint doesn't recognize. `arch` is normalized by `normalize_arch`.
    """
    os: Optional[OperatingSystem]
    arch: str
    gpus: tuple[GpuInfo, ...]

    @property
    def platform(self) -> Optional[Platform]:
        """Returns the install target this computer is, or None for any other OS or architecture."""
        if self.os is None:
            return None
        try:
            return Platform(f'{self.os.value}-{self.arch}')
        except ValueError:
            return None

    def has_gpu(self, vendor: GpuVendor) -> bool:
        """Returns whether any detected GPU is from `vendor`."""
        return any(gpu.vendor == vendor for gpu in self.gpus)


class CommandResult(NamedTuple):
    """What a `CommandRunner` returns: the exit status and standard output."""
    returncode: int
    stdout: str


CommandRunner = Callable[[Sequence[str], float], CommandResult]
"""Runs an argument list with a timeout in seconds. May raise `OSError` or `subprocess.SubprocessError`."""


def run_command(args: Sequence[str], timeout: float) -> CommandResult:
    """Runs a command with no input and returns its exit status and standard output. The default `CommandRunner`."""
    # Keeps a console window from flashing up when the windowed bundle runs a probe on Windows:
    creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    result = subprocess.run(list(args), stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace',
                            timeout=timeout, check=False, creationflags=creation_flags)
    return CommandResult(result.returncode, result.stdout)


def read_text(path: Path) -> str:
    """Returns a file's text. The default `read_file` for `detect_machine_profile`."""
    return path.read_text(encoding='utf-8', errors='replace')


def drm_vendor_files(drm_dir: Path = DRM_CLASS_DIR) -> list[Path]:
    """Returns the PCI vendor file of each DRM card, skipping its connectors (`card0-DP-1`)."""
    try:
        return sorted(entry / 'device' / 'vendor' for entry in drm_dir.iterdir()
                      if _DRM_CARD_PATTERN.match(entry.name))
    except OSError:
        return []


def normalize_arch(machine: str) -> str:
    """Returns `x86_64` or `aarch64` for the names `platform.machine` gives them, or any other name lowercased."""
    lowered = machine.strip().lower()
    return _ARCH_ALIASES.get(lowered, lowered)


def resolve_binary(name: str, which: Callable[[str], Optional[str]] = shutil.which,
                   cwd: Callable[[], Path] = Path.cwd) -> Optional[str]:
    """Returns the absolute path of a probe binary on the search path, or None if it is missing or in the working
    directory.

    Windows searches the working directory before `PATH`, so a binary planted there would run in place of the real
    one. A match there counts as no match.
    """
    try:
        match = which(name)
        if match is None:
            return None
        match_path = Path(match)
        if not match_path.is_absolute():
            logger.debug('Skipping %s: it resolved to the working directory (%s)', name, match)
            return None
        if os.path.normcase(str(match_path.parent.resolve())) == os.path.normcase(str(cwd().resolve())):
            logger.debug('Skipping %s: it resolved to the working directory (%s)', name, match)
            return None
        return str(match_path)
    except (OSError, ValueError) as err:
        logger.debug('Could not resolve %s: %s', name, err)
        return None


def probe_output(name: str, args: Sequence[str], run: CommandRunner,
                 which: Callable[[str], Optional[str]] = shutil.which,
                 cwd: Callable[[], Path] = Path.cwd) -> Optional[str]:
    """Runs a probe binary by absolute path and returns its standard output, or None if it is missing or fails."""
    binary = resolve_binary(name, which, cwd)
    if binary is None:
        logger.debug('Probe %s not found', name)
        return None
    try:
        result = run([binary, *args], PROBE_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError, UnicodeError) as err:
        logger.debug('Probe %s failed: %s', name, err)
        return None
    if result.returncode != 0:
        logger.debug('Probe %s exited with status %d', name, result.returncode)
        return None
    return result.stdout


def parse_nvidia_smi(output: str) -> list[GpuInfo]:
    """Returns the GPUs in `nvidia-smi --query-gpu=name,driver_version --format=csv,noheader` output.

    A line that isn't a name and a dotted driver version is skipped.
    """
    gpus = []
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.rsplit(',', 1)]
        if len(parts) != 2 or not parts[0] or not _DRIVER_VERSION_PATTERN.match(parts[1]):
            logger.debug('Skipping unparseable nvidia-smi line: %r', line)
            continue
        gpus.append(GpuInfo(GpuVendor.NVIDIA, parts[0], parts[1]))
    return gpus


def parse_rocminfo(output: str) -> list[GpuInfo]:
    """Returns the GPU agents in `rocminfo` output: each agent whose `Name` is a `gfx` target, named by its
    `Marketing Name`."""
    agents: list[tuple[str, Optional[str]]] = []
    for line in output.splitlines():
        marketing_match = _ROCMINFO_MARKETING_NAME_PATTERN.match(line)
        if marketing_match is not None:
            if agents and agents[-1][1] is None:
                agents[-1] = (agents[-1][0], marketing_match.group(1) or None)
            continue
        name_match = _ROCMINFO_NAME_PATTERN.match(line)
        if name_match is not None:
            agents.append((name_match.group(1), None))
    return [GpuInfo(GpuVendor.AMD, marketing_name, None) for name, marketing_name in agents
            if name.startswith('gfx')]


def parse_drm_vendors(vendor_texts: Iterable[str]) -> list[GpuInfo]:
    """Returns one unnamed AMD GPU for each DRM card whose PCI vendor file holds `AMD_PCI_VENDOR_ID`."""
    return [GpuInfo(GpuVendor.AMD, None, None) for text in vendor_texts
            if text.strip().lower() == AMD_PCI_VENDOR_ID]


def parse_windows_video_controllers(output: str) -> list[GpuInfo]:
    """Returns the AMD GPUs in the JSON that `Get-CimInstance Win32_VideoController | ConvertTo-Json` prints.

    PowerShell prints one object for a single adapter and a list for several.
    """
    try:
        data: Any = json.loads(output)
    except ValueError:
        logger.debug('Unparseable Win32_VideoController output: %r', output)
        return []
    controllers = data if isinstance(data, list) else [data]
    gpus = []
    for controller in controllers:
        if not isinstance(controller, dict):
            continue
        name = controller.get('Name')
        vendor = controller.get('AdapterCompatibility')
        driver_version = controller.get('DriverVersion')
        name = name.strip() if isinstance(name, str) else None
        vendor_text = ' '.join(text for text in (vendor, name) if isinstance(text, str))
        if 'Advanced Micro Devices' not in vendor_text and not re.search(r'\b(AMD|Radeon)\b', vendor_text):
            continue
        gpus.append(GpuInfo(GpuVendor.AMD, name or None,
                            driver_version.strip() if isinstance(driver_version, str) else None))
    return gpus


def is_rosetta_translated(output: Optional[str]) -> bool:
    """Returns whether `sysctl -n sysctl.proc_translated` output says this process runs under Rosetta."""
    return output is not None and output.strip() == '1'


def detect_machine_profile(run: CommandRunner = run_command,
                           read_file: Callable[[Path], str] = read_text,
                           system: Callable[[], str] = platform.system,
                           machine: Callable[[], str] = platform.machine,
                           which: Callable[[str], Optional[str]] = shutil.which,
                           cwd: Callable[[], Path] = Path.cwd,
                           vendor_files: Callable[[], list[Path]] = drm_vendor_files) -> MachineProfile:
    """Probes this computer and returns its profile. Blocks on subprocesses for up to `PROBE_TIMEOUT_SECONDS` each.

    Tests inject every parameter, so no real command runs and no real file is read.
    """
    operating_system = _SYSTEM_NAMES.get(system())
    arch = normalize_arch(machine())

    def output_of(name: str, args: Sequence[str]) -> Optional[str]:
        return probe_output(name, args, run, which, cwd)

    if operating_system == OperatingSystem.MACOS and arch == ARCH_X86_64 \
            and is_rosetta_translated(output_of('sysctl', ROSETTA_SYSCTL_ARGS)):
        arch = ARCH_AARCH64

    gpus: list[GpuInfo] = []
    if operating_system in (OperatingSystem.WINDOWS, OperatingSystem.LINUX):
        nvidia_output = output_of('nvidia-smi', NVIDIA_SMI_ARGS)
        if nvidia_output is not None:
            gpus.extend(parse_nvidia_smi(nvidia_output))
    if operating_system == OperatingSystem.LINUX:
        rocminfo_output = output_of('rocminfo', ())
        amd_gpus = parse_rocminfo(rocminfo_output) if rocminfo_output is not None else []
        if not amd_gpus:
            amd_gpus = parse_drm_vendors(_read_vendor_files(vendor_files(), read_file))
        gpus.extend(amd_gpus)
    elif operating_system == OperatingSystem.WINDOWS:
        controller_output = output_of('powershell', WINDOWS_VIDEO_CONTROLLER_ARGS)
        if controller_output is not None:
            gpus.extend(parse_windows_video_controllers(controller_output))
    elif operating_system == OperatingSystem.MACOS and arch == ARCH_AARCH64:
        gpus.append(GpuInfo(GpuVendor.APPLE, None, None))
    return MachineProfile(operating_system, arch, tuple(gpus))


def _read_vendor_files(paths: Iterable[Path], read_file: Callable[[Path], str]) -> list[str]:
    texts = []
    for path in paths:
        try:
            texts.append(read_file(path))
        except (OSError, UnicodeError) as err:
            logger.debug('Could not read %s: %s', path, err)
    return texts
