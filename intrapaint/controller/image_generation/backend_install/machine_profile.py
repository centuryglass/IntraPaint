"""Detects the OS, CPU architecture, GPUs and memory that decide which backend installs this computer can run.

The profile identifies each GPU's vendor but never chooses a PyTorch build: comfy-cli picks the build for the driver
version itself. Memory figures are totals in bytes, never free memory.

`detect_machine_profile` blocks on subprocesses, so callers run it in an `AsyncTask`. Each probe is a module function
over injected command output or file text, and no probe raises: a missing binary, a failed or slow command, or output
it can't parse yields no GPU from that probe, or None for a memory figure.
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
_ROCMINFO_AGENT_PATTERN = re.compile(r'^Agent \d+\s*$')
_ROCMINFO_SEGMENT_PATTERN = re.compile(r'^\s*Segment:\s*(.*?)\s*$')
_ROCMINFO_SIZE_PATTERN = re.compile(r'^\s*Size:\s*(\d+)\(0x[0-9a-fA-F]+\)\s*KB\s*$')
_MEMINFO_TOTAL_PATTERN = re.compile(r'^MemTotal:\s*(\d+)\s*kB\s*$')

KIB = 1024
MIB = 1024 * KIB

MEMINFO_PATH = Path('/proc/meminfo')
# Beside each DRM card's `vendor` file, amdgpu writes the card's dedicated VRAM in bytes:
DRM_VRAM_TOTAL_FILE = 'mem_info_vram_total'

NVIDIA_SMI_ARGS = ('--query-gpu=name,driver_version,memory.total', '--format=csv,noheader,nounits')
# `AdapterRAM` is 32-bit and caps at 4 GB, so VRAM comes from each display adapter's registry key. The
# command prints one JSON object, with `controllers` and `adapters` always lists:
WINDOWS_DISPLAY_CLASS_KEY = r'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
WINDOWS_QW_MEMORY_SIZE = 'HardwareInformation.qwMemorySize'
WINDOWS_HARDWARE_ARGS = ('-NoProfile', '-Command',
                         '$c = @(Get-CimInstance Win32_VideoController | '
                         'Select-Object Name,AdapterCompatibility,DriverVersion); '
                         f"$a = @(Get-ItemProperty '{WINDOWS_DISPLAY_CLASS_KEY}\\0*' -ErrorAction SilentlyContinue | "
                         f"Select-Object DriverDesc,'{WINDOWS_QW_MEMORY_SIZE}'); "
                         '$m = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory; '
                         '@{controllers=$c; adapters=$a; ram=$m} | ConvertTo-Json -Depth 3 -Compress')
ROSETTA_SYSCTL_ARGS = ('-n', 'sysctl.proc_translated')
MACOS_MEMSIZE_SYSCTL_ARGS = ('-n', 'hw.memsize')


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
    """One detected GPU. `name` is None when the probe that found it can't name it.

    `vram_bytes` is the GPU's dedicated memory, or None when unknown. A `shared_memory` GPU uses system RAM, and its
    `vram_bytes` is None.
    """
    vendor: GpuVendor
    name: Optional[str]
    driver_version: Optional[str]
    vram_bytes: Optional[int] = None
    shared_memory: bool = False


@dataclass(frozen=True)
class MachineProfile:
    """The facts about this computer that installers choose from.

    `os` is None for an operating system IntraPaint doesn't recognize. `arch` is normalized by `normalize_arch`.
    `ram_bytes` is the total system RAM, or None when unknown.
    """
    os: Optional[OperatingSystem]
    arch: str
    gpus: tuple[GpuInfo, ...]
    ram_bytes: Optional[int] = None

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
    """Returns the GPUs in the output of `nvidia-smi` run with `NVIDIA_SMI_ARGS`: a name, driver version and total
    memory in MiB per line.

    A line that isn't a name, a dotted driver version and a memory field is skipped. A memory field that isn't a
    number, such as `[N/A]`, keeps the GPU with unknown VRAM.
    """
    gpus = []
    for line in output.splitlines():
        if not line.strip():
            continue
        # A GPU name can contain a comma, so split from the right:
        parts = [part.strip() for part in line.rsplit(',', 2)]
        if len(parts) != 3 or not parts[0] or not _DRIVER_VERSION_PATTERN.match(parts[1]):
            logger.debug('Skipping unparseable nvidia-smi line: %r', line)
            continue
        vram_bytes = int(parts[2]) * MIB if parts[2].isdigit() else None
        gpus.append(GpuInfo(GpuVendor.NVIDIA, parts[0], parts[1], vram_bytes))
    return gpus


def parse_rocminfo(output: str) -> list[GpuInfo]:
    """Returns the GPU agents in `rocminfo` output: each `Agent <n>` section whose `Name` is a `gfx` target, named by
    its `Marketing Name`, with the size of its first `GLOBAL` memory pool as its VRAM."""
    gpus = []
    for agent_lines in _rocminfo_agents(output):
        name = _first_group(_ROCMINFO_NAME_PATTERN, agent_lines)
        if name is None or not name.startswith('gfx'):
            continue
        marketing_name = _first_group(_ROCMINFO_MARKETING_NAME_PATTERN, agent_lines)
        gpus.append(GpuInfo(GpuVendor.AMD, marketing_name or None, None, _rocminfo_global_pool_bytes(agent_lines)))
    return gpus


def parse_byte_count(text: str) -> Optional[int]:
    """Returns the positive integer a file or command printed alone, or None for anything else."""
    stripped = text.strip()
    return int(stripped) if stripped.isdigit() and int(stripped) > 0 else None


def parse_meminfo_total(meminfo: str) -> Optional[int]:
    """Returns the `MemTotal` of `/proc/meminfo` text in bytes, or None without one."""
    for line in meminfo.splitlines():
        match = _MEMINFO_TOTAL_PATTERN.match(line)
        if match is not None:
            return int(match.group(1)) * KIB
    return None


def parse_windows_video_controllers(output: str) -> list[GpuInfo]:
    """Returns the AMD GPUs in the JSON that PowerShell prints for `WINDOWS_HARDWARE_ARGS`.

    Each AMD controller's VRAM is the `WINDOWS_QW_MEMORY_SIZE` of the adapter whose `DriverDesc` is its name, or None
    without one.
    """
    data = _parse_windows_hardware(output)
    adapter_memory: dict[str, int] = {}
    for adapter in _json_list(data.get('adapters')):
        if not isinstance(adapter, dict):
            continue
        description = adapter.get('DriverDesc')
        memory = adapter.get(WINDOWS_QW_MEMORY_SIZE)
        if isinstance(description, str) and isinstance(memory, int) and not isinstance(memory, bool) and memory > 0:
            adapter_memory.setdefault(description.strip(), memory)
    gpus = []
    for controller in _json_list(data.get('controllers')):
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
                            driver_version.strip() if isinstance(driver_version, str) else None,
                            adapter_memory.get(name) if name else None))
    return gpus


def parse_windows_ram(output: str) -> Optional[int]:
    """Returns the total RAM in bytes from the JSON that PowerShell prints for `WINDOWS_HARDWARE_ARGS`, or None."""
    ram = _parse_windows_hardware(output).get('ram')
    return ram if isinstance(ram, int) and not isinstance(ram, bool) and ram > 0 else None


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

    def text_of(path: Path) -> Optional[str]:
        try:
            return read_file(path)
        except (OSError, UnicodeError) as err:
            logger.debug('Could not read %s: %s', path, err)
            return None

    gpus: list[GpuInfo] = []
    ram_bytes: Optional[int] = None
    if operating_system in (OperatingSystem.WINDOWS, OperatingSystem.LINUX):
        nvidia_output = output_of('nvidia-smi', NVIDIA_SMI_ARGS)
        if nvidia_output is not None:
            gpus.extend(parse_nvidia_smi(nvidia_output))
    if operating_system == OperatingSystem.LINUX:
        rocminfo_output = output_of('rocminfo', ())
        amd_gpus = parse_rocminfo(rocminfo_output) if rocminfo_output is not None else []
        if not amd_gpus:
            amd_gpus = _drm_amd_gpus(vendor_files(), text_of)
        gpus.extend(amd_gpus)
        meminfo = text_of(MEMINFO_PATH)
        ram_bytes = parse_meminfo_total(meminfo) if meminfo is not None else None
    elif operating_system == OperatingSystem.WINDOWS:
        hardware_output = output_of('powershell', WINDOWS_HARDWARE_ARGS)
        if hardware_output is not None:
            gpus.extend(parse_windows_video_controllers(hardware_output))
            ram_bytes = parse_windows_ram(hardware_output)
    elif operating_system == OperatingSystem.MACOS:
        memsize_output = output_of('sysctl', MACOS_MEMSIZE_SYSCTL_ARGS)
        ram_bytes = parse_byte_count(memsize_output) if memsize_output is not None else None
        if arch == ARCH_AARCH64:
            gpus.append(GpuInfo(GpuVendor.APPLE, None, None, shared_memory=True))
    return MachineProfile(operating_system, arch, tuple(gpus), ram_bytes)


def _drm_amd_gpus(vendor_paths: Iterable[Path], text_of: Callable[[Path], Optional[str]]) -> list[GpuInfo]:
    """Returns an unnamed AMD GPU for each DRM card whose PCI vendor file holds `AMD_PCI_VENDOR_ID`, with the VRAM its
    `DRM_VRAM_TOTAL_FILE` gives."""
    gpus = []
    for vendor_path in vendor_paths:
        vendor_text = text_of(vendor_path)
        if vendor_text is None or vendor_text.strip().lower() != AMD_PCI_VENDOR_ID:
            continue
        vram_text = text_of(vendor_path.parent / DRM_VRAM_TOTAL_FILE)
        gpus.append(GpuInfo(GpuVendor.AMD, None, None, parse_byte_count(vram_text) if vram_text is not None else None))
    return gpus


def _rocminfo_agents(output: str) -> list[list[str]]:
    """Splits `rocminfo` output into the lines of each `Agent <n>` section."""
    agents: list[list[str]] = []
    for line in output.splitlines():
        if _ROCMINFO_AGENT_PATTERN.match(line):
            agents.append([])
        elif agents:
            agents[-1].append(line)
    return agents


def _first_group(pattern: re.Pattern[str], lines: Iterable[str]) -> Optional[str]:
    for line in lines:
        match = pattern.match(line)
        if match is not None:
            return match.group(1)
    return None


def _rocminfo_global_pool_bytes(agent_lines: Iterable[str]) -> Optional[int]:
    """Returns the size of an agent's first `GLOBAL` pool in bytes, from the `Size` line that follows its `Segment`
    line."""
    in_global_pool = False
    for line in agent_lines:
        segment_match = _ROCMINFO_SEGMENT_PATTERN.match(line)
        if segment_match is not None:
            in_global_pool = segment_match.group(1).startswith('GLOBAL')
            continue
        size_match = _ROCMINFO_SIZE_PATTERN.match(line)
        if size_match is not None and in_global_pool:
            size = int(size_match.group(1)) * KIB
            return size if size > 0 else None
    return None


def _parse_windows_hardware(output: str) -> dict[str, Any]:
    try:
        data: Any = json.loads(output)
    except ValueError:
        logger.debug('Unparseable Windows hardware output: %r', output)
        return {}
    return data if isinstance(data, dict) else {}


def _json_list(value: Any) -> list[Any]:
    """Returns a JSON list as-is, a lone object as a one-item list, and anything else as an empty list.

    Windows PowerShell 5.1 can print an array property as `{"value": [...], "Count": n}`, which unwraps to the list.
    """
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and isinstance(value.get('value'), list) and 'Count' in value:
        return value['value']
    return [value] if isinstance(value, dict) else []
