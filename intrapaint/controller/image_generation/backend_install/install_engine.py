"""The interface every backend installer implements, and the plan that says what an install would do before it runs.

`InstallEngine.plan` decides the target, accelerator, steps and sizes without running a command or touching the
network, so the plan page can show them and tests can check them. `InstallEngine.run` carries a plan out. Plans hold
no translated text: the UI maps each `InstallStepId` to its own label.
"""
import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Mapping, Optional

from intrapaint.controller.image_generation.backend_install.machine_profile import GpuVendor, MachineProfile, \
    Platform

if TYPE_CHECKING:
    # `install_manifest` imports this module, and `hardware_fit` imports `install_manifest`:
    from intrapaint.controller.image_generation.backend_install.install_manifest import ModelBase, StarterModel
    from intrapaint.controller.image_generation.hardware_fit import FitVerdict

COMFY_CLI_ENGINE_ID = 'comfy-cli'
"""The `engine_id` of `ComfyCliEngine`, the default engine wherever it is supported."""

DiskFree = Callable[[Path], int]
"""Returns the free bytes on the drive holding an existing path."""


def default_disk_free(path: Path) -> int:
    """Returns the free bytes on the drive holding `path`. The default `DiskFree`."""
    return shutil.disk_usage(path).free


class Accelerator(Enum):
    """The hardware an install builds PyTorch for. Any accelerator can be chosen, whatever was detected."""
    NVIDIA = 'nvidia'
    AMD = 'amd'
    INTEL_ARC = 'intel_arc'
    """Never detected: the user chooses it."""
    APPLE_SILICON = 'apple_silicon'
    CPU = 'cpu'


def default_accelerator(profile: MachineProfile) -> Accelerator:
    """Returns the accelerator a plan uses when none is chosen: NVIDIA, then AMD, then Apple, then the CPU."""
    for vendor, accelerator in ((GpuVendor.NVIDIA, Accelerator.NVIDIA), (GpuVendor.AMD, Accelerator.AMD),
                                (GpuVendor.APPLE, Accelerator.APPLE_SILICON)):
        if profile.has_gpu(vendor):
            return accelerator
    return Accelerator.CPU


class InstallStepId(Enum):
    """One step of an install, in the order `ComfyCliEngine` runs them."""
    DOWNLOAD_UV = 'download_uv'
    INSTALL_PYTHON = 'install_python'
    INSTALL_COMFY_CLI = 'install_comfy_cli'
    INSTALL_COMFYUI = 'install_comfyui'


@dataclass(frozen=True)
class InstallStep:
    """One step of a plan. `download_bytes` is the step's estimated download, or None when it is too small to
    count."""
    id: InstallStepId
    download_bytes: Optional[int]


@dataclass(frozen=True)
class InstallPlan:
    """What an install would do. Byte counts other than `free_bytes` are estimates.

    `download_bytes` and `disk_bytes` are the engine's own, without `starter_model`, which the `total_` properties add.
    """
    engine_id: str
    platform: Platform
    """The platform the plan installs for, the one the profile it was made from describes."""
    target_dir: Path
    accelerator: Accelerator
    steps: tuple[InstallStep, ...]
    download_bytes: int
    disk_bytes: int
    free_bytes: int
    """Free space on the drive that would hold `target_dir`, measured when the plan was made."""
    fit: Mapping['ModelBase', 'FitVerdict']
    """How well the install could run each model base, from `hardware_fit.assess_bases` for `accelerator`."""
    starter_model: Optional['StarterModel'] = None
    """The model to download once the install succeeds, or None. The UI sets it, and engines ignore it."""

    @property
    def total_download_bytes(self) -> int:
        """Returns the download size of the install and its starter model."""
        return self.download_bytes + self._starter_model_bytes

    @property
    def total_disk_bytes(self) -> int:
        """Returns the space the install and its starter model take."""
        return self.disk_bytes + self._starter_model_bytes

    @property
    def has_enough_disk(self) -> bool:
        """Returns whether the target's drive had room for the install and its starter model when the plan was made."""
        return self.free_bytes >= self.total_disk_bytes

    @property
    def _starter_model_bytes(self) -> int:
        return 0 if self.starter_model is None else self.starter_model.file.size


@dataclass(frozen=True)
class InstallProgress:
    """One progress report from `InstallEngine.run`.

    `fraction` is the step's completed fraction, or None when unknown. `line` is a line of the step's output, or None.
    """
    step: InstallStepId
    fraction: Optional[float]
    line: Optional[str]


@dataclass(frozen=True)
class InstalledBackend:
    """What `InstallEngine.run` installed: the folder the backend runs in, and the command that starts it."""
    path: Path
    """The backend's folder, the working directory of `launch_command`."""
    launch_command: tuple[str, ...]
    """The interpreter, the entry point and its arguments, for a saved backend's `install` dict."""


class InstallError(Exception):
    """An install step failed. `step` is the step, and the message says what failed, without translation."""

    def __init__(self, step: InstallStepId, message: str) -> None:
        super().__init__(message)
        self.step = step


class InstallCancelledError(InstallError):
    """`is_cancelled` returned True during `step`. A later run with the same plan resumes the install."""

    def __init__(self, step: InstallStepId) -> None:
        super().__init__(step, f'Install cancelled during {step.value}')


def nearest_existing_ancestor(path: Path) -> Path:
    """Returns `path` if it exists, or else its closest ancestor that does."""
    path = path.absolute()
    while not os.path.exists(path) and path.parent != path:
        path = path.parent
    return path


def measure_free_bytes(target_dir: Path, disk_free: DiskFree) -> int:
    """Returns the free bytes on the drive that would hold `target_dir`, which needn't exist yet."""
    return disk_free(nearest_existing_ancestor(target_dir))


class InstallEngine(ABC):
    """Installs a backend: decides from a machine profile whether it can, plans an install, and runs a plan."""

    @property
    @abstractmethod
    def engine_id(self) -> str:
        """Returns the identifier plans from this engine carry."""

    @abstractmethod
    def is_supported(self, profile: MachineProfile) -> bool:
        """Returns whether this engine can install on a computer with this profile."""

    @abstractmethod
    def plan(self, profile: MachineProfile, target_dir: Path,
             accelerator: Optional[Accelerator] = None) -> InstallPlan:
        """Returns what an install into `target_dir` would do, building for `accelerator`, or for
        `default_accelerator(profile)` when it is None.

        Runs no command and touches no network. Only measures free space. Raises `ValueError` for an unsupported
        profile.
        """

    @abstractmethod
    def run(self, plan: InstallPlan, progress: Callable[[InstallProgress], None],
            is_cancelled: Callable[[], bool]) -> InstalledBackend:
        """Carries out a plan this engine made and returns what it installed, calling `progress` and `is_cancelled` on
        the calling thread.

        Blocks, so callers run it in an `AsyncTask`. Rerunning a plan repairs or skips each step an earlier run
        finished. Raises `InstallError`, or `InstallCancelledError` once `is_cancelled` returns True.
        """


def offered_engines(engines: Iterable[InstallEngine], profile: MachineProfile) -> list[InstallEngine]:
    """Returns the engines that support `profile`, the default first: `COMFY_CLI_ENGINE_ID`, then the rest in the
    given order."""
    supported = [engine for engine in engines if engine.is_supported(profile)]
    return sorted(supported, key=lambda engine: engine.engine_id != COMFY_CLI_ENGINE_ID)
