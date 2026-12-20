"""A fake computer for machine profile detection: canned command output and files, with no real command run."""
from pathlib import Path
from typing import Optional, Sequence, Union

from intrapaint.controller.image_generation.backend_install.machine_profile import CommandResult, MachineProfile, \
    detect_machine_profile

BIN_DIR = Path('/usr/bin').absolute()
WORK_DIR = Path('/home/user/work').absolute()

GIB = 1024 ** 3

NVIDIA_ONE = 'NVIDIA GeForce RTX 4090, 560.35.03, 24564\n'
NVIDIA_TWO = 'NVIDIA GeForce RTX 3060, 551.86, 12288\nNVIDIA RTX A4000, 551.86, 16376\n'
NVIDIA_MALFORMED = 'NVIDIA-SMI has failed because it could not communicate with the NVIDIA driver.\n'

# Trimmed from a real `rocminfo` run on a Ryzen 7 3800X with a Radeon RX 6700 XT:
ROCMINFO = """\
ROCk module is loaded
=====================
HSA System Attributes
=====================
Runtime Version:         1.1
==========
HSA Agents
==========
*******
Agent 1
*******
  Name:                    AMD Ryzen 7 3800X 8-Core Processor
  Uuid:                    CPU-XX
  Marketing Name:          AMD Ryzen 7 3800X 8-Core Processor
  Vendor Name:             CPU
  Device Type:             CPU
  Cache Info:
    L1:                      32768(0x8000) KB
  Pool Info:
    Pool 1
      Segment:                 GLOBAL; FLAGS: FINE GRAINED
      Size:                    65756412(0x3eb5cfc) KB
      Allocatable:             TRUE
  ISA Info:
*******
Agent 2
*******
  Name:                    gfx1031
  Uuid:                    GPU-XX
  Marketing Name:          AMD Radeon RX 6700 XT
  Vendor Name:             AMD
  Queue Min Size:          64(0x40)
  Device Type:             GPU
  Cache Info:
    L1:                      16(0x10) KB
    L2:                      3072(0xc00) KB
  Pool Info:
    Pool 1
      Segment:                 GLOBAL; FLAGS: COARSE GRAINED
      Size:                    12566528(0xbfc000) KB
      Allocatable:             TRUE
    Pool 2
      Segment:                 GLOBAL; FLAGS: EXTENDED FINE GRAINED
      Size:                    12566528(0xbfc000) KB
      Allocatable:             TRUE
    Pool 3
      Segment:                 GROUP
      Size:                    64(0x40) KB
      Allocatable:             FALSE
  ISA Info:
    ISA 1
      Name:                    amdgcn-amd-amdhsa--gfx1031
"""
ROCMINFO_VRAM = 12566528 * 1024

MEMINFO = 'MemTotal:       65756412 kB\nMemFree:        12345678 kB\nMemAvailable:   40000000 kB\n'
MEMINFO_BYTES = 65756412 * 1024

_AMD_6800 = ('{"Name": "AMD Radeon RX 6800", "AdapterCompatibility": "Advanced Micro Devices, Inc.", '
             '"DriverVersion": "31.0.24027.1012"}')
_INTEL_770 = ('{"Name": "Intel(R) UHD Graphics 770", "AdapterCompatibility": "Intel Corporation", '
              '"DriverVersion": "31.0.101.4502"}')
_AMD_7600 = ('{"Name": "AMD Radeon RX 7600", "AdapterCompatibility": "Advanced Micro Devices, Inc.", '
             '"DriverVersion": "31.0.24033.1003"}')
_NVIDIA_4070 = ('{"Name": "NVIDIA GeForce RTX 4070", "AdapterCompatibility": "NVIDIA", '
                '"DriverVersion": "32.0.15.6094"}')
# One AMD adapter, as `WINDOWS_HARDWARE_ARGS` prints it:
WINDOWS_ONE_AMD = ('{"controllers": [' + _AMD_6800 + '], '
                   '"adapters": [{"DriverDesc": "AMD Radeon RX 6800", "HardwareInformation.qwMemorySize": 17163091968}], '
                   '"ram": 34359738368}')
# Intel, AMD and NVIDIA adapters, with the 7600's VRAM. The Intel adapter's registry key has no memory size:
WINDOWS_LIST = ('{"controllers": [' + ', '.join((_INTEL_770, _AMD_7600, _NVIDIA_4070)) + '], '
                '"adapters": [{"DriverDesc": "Intel(R) UHD Graphics 770", "HardwareInformation.qwMemorySize": null}, '
                '{"DriverDesc": "AMD Radeon RX 7600", "HardwareInformation.qwMemorySize": 8573157376}, '
                '{"DriverDesc": "NVIDIA GeForce RTX 4070", "HardwareInformation.qwMemorySize": 12878610432}], '
                '"ram": 68719476736}')

CommandOutput = Union[str, CommandResult, Exception]


class FakeMachine:
    """Answers `detect_machine_profile`'s injected calls from canned outputs and files.

    An output is keyed by binary name, or by binary name and last argument (`'sysctl hw.memsize'`), which wins when
    both match. Files named `vendor` are the DRM vendor files.
    """

    def __init__(self, system: str, machine: str, outputs: Optional[dict[str, CommandOutput]] = None,
                 files: Optional[dict[Path, str]] = None, cwd_binaries: Sequence[str] = ()) -> None:
        self.system = system
        self.machine = machine
        self.outputs = outputs or {}
        self.files = files or {}
        self.cwd_binaries = set(cwd_binaries)
        self.commands: list[list[str]] = []

    def which(self, name: str) -> Optional[str]:
        """Find canned binaries in `BIN_DIR`, or in `WORK_DIR` for those in `cwd_binaries`."""
        if name in self.cwd_binaries:
            return str(WORK_DIR / name)
        known = name in self.outputs or any(key.startswith(f'{name} ') for key in self.outputs)
        return str(BIN_DIR / name) if known else None

    def run(self, args: Sequence[str], timeout: float) -> CommandResult:
        """Return or raise the canned output for the binary."""
        del timeout
        self.commands.append(list(args))
        name = Path(args[0]).name
        output = self.outputs.get(f'{name} {args[-1]}', self.outputs.get(name))
        if output is None:
            raise FileNotFoundError(name)
        if isinstance(output, Exception):
            raise output
        if isinstance(output, CommandResult):
            return output
        return CommandResult(0, output)

    def read_file(self, path: Path) -> str:
        """Return canned file text, or raise like a missing file."""
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def detect(self) -> MachineProfile:
        """Run detection against this fake."""
        return detect_machine_profile(run=self.run, read_file=self.read_file, system=lambda: self.system,
                                      machine=lambda: self.machine, which=self.which, cwd=lambda: WORK_DIR,
                                      vendor_files=lambda: sorted(path for path in self.files
                                                                 if path.name == 'vendor'))


def vendor_file(card: int) -> Path:
    return Path(f'/sys/class/drm/card{card}/device/vendor')


def vram_file(card: int) -> Path:
    return Path(f'/sys/class/drm/card{card}/device/mem_info_vram_total')
