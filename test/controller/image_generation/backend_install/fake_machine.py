"""A fake computer for machine profile detection: canned command output and files, with no real command run."""
from pathlib import Path
from typing import Optional, Sequence, Union

from intrapaint.controller.image_generation.backend_install.machine_profile import CommandResult, MachineProfile, \
    detect_machine_profile

BIN_DIR = Path('/usr/bin').absolute()
WORK_DIR = Path('/home/user/work').absolute()

NVIDIA_ONE = 'NVIDIA GeForce RTX 4090, 560.35.03\n'
NVIDIA_TWO = 'NVIDIA GeForce RTX 3060, 551.86\nNVIDIA RTX A4000, 551.86\n'
NVIDIA_MALFORMED = 'NVIDIA-SMI has failed because it could not communicate with the NVIDIA driver.\n'

ROCMINFO = """\
*******
Agent 1
*******
  Name:                    AMD Ryzen 9 7950X 16-Core Processor
  Uuid:                    CPU-XX
  Marketing Name:          AMD Ryzen 9 7950X 16-Core Processor
  Vendor Name:             CPU
*******
Agent 2
*******
  Name:                    gfx1100
  Uuid:                    GPU-1234
  Marketing Name:          Radeon RX 7900 XTX
  Vendor Name:             AMD
  ISA Info:
    ISA 1
      Name:                    amdgcn-amd-amdhsa--gfx1100
"""

WINDOWS_ONE_AMD = ('{"Name": "AMD Radeon RX 6800", "AdapterCompatibility": "Advanced Micro Devices, Inc.", '
                   '"DriverVersion": "31.0.24027.1012"}')
WINDOWS_LIST = ('[{"Name": "Intel(R) UHD Graphics 770", "AdapterCompatibility": "Intel Corporation", '
                '"DriverVersion": "31.0.101.4502"}, '
                '{"Name": "AMD Radeon RX 7600", "AdapterCompatibility": "Advanced Micro Devices, Inc.", '
                '"DriverVersion": "31.0.24033.1003"}, '
                '{"Name": "NVIDIA GeForce RTX 4070", "AdapterCompatibility": "NVIDIA", '
                '"DriverVersion": "32.0.15.6094"}]')

CommandOutput = Union[str, CommandResult, Exception]


class FakeMachine:
    """Answers `detect_machine_profile`'s injected calls from canned outputs, keyed by binary name."""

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
        return str(BIN_DIR / name) if name in self.outputs else None

    def run(self, args: Sequence[str], timeout: float) -> CommandResult:
        """Return or raise the canned output for the binary."""
        del timeout
        self.commands.append(list(args))
        output = self.outputs[Path(args[0]).name]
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
                                      vendor_files=lambda: sorted(self.files))


def vendor_file(card: int) -> Path:
    return Path(f'/sys/class/drm/card{card}/device/vendor')
