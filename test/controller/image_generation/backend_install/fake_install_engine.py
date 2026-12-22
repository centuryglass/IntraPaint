"""A fake `InstallEngine` for tests of code that plans and runs installs, with no download, process or disk check."""
import threading
from pathlib import Path
from typing import Callable, Mapping, Optional

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstallCancelledError, \
    InstallEngine, InstalledBackend, InstallError, InstallPlan, InstallProgress, InstallStep, InstallStepId, \
    default_accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import BaseRequirements, \
    ModelBase
from intrapaint.controller.image_generation.backend_install.machine_profile import GpuInfo, GpuVendor, \
    MachineProfile, OperatingSystem, Platform
from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason, FitVerdict

FAKE_ENGINE_ID = 'fake'
GB = 1000 ** 3

NVIDIA_PROFILE = MachineProfile(OperatingSystem.LINUX, 'x86_64', (GpuInfo(GpuVendor.NVIDIA, 'RTX 3070', '566'),))
"""A Linux computer with an NVIDIA GPU, which the fake engine supports."""
UNSUPPORTED_PROFILE = MachineProfile(None, 'riscv64', ())
FAKE_REQUIREMENTS = BaseRequirements(min_reported_ram_gib=7, fast_reported_vram_gib=3.5)


def fake_fit(level: FitLevel, *reasons: FitReason) -> dict[ModelBase, FitVerdict]:
    """Returns the same verdict for every model base, against `FAKE_REQUIREMENTS`."""
    return {base: FitVerdict(level, reasons, FAKE_REQUIREMENTS) for base in ModelBase}


class FakeInstallEngine(InstallEngine):
    """Plans installs of four steps with set sizes and verdicts, and runs them by reporting `reports`.

    Plans carry `fit` as their verdicts, `FitLevel.FINE` for every base unless a test sets it.

    `run` reports each of `reports`, checking `is_cancelled` before each, then raises `error` if set, or returns an
    install under the plan's target. `block_until_cancelled` makes `run` wait for a cancel after its reports.
    """

    def __init__(self, free_bytes: int = 100 * GB, disk_bytes: int = 10 * GB, download_bytes: int = 5 * GB) -> None:
        self.free_bytes = free_bytes
        self.disk_bytes = disk_bytes
        self.download_bytes = download_bytes
        self.fit: Mapping[ModelBase, FitVerdict] = fake_fit(FitLevel.FINE)
        self.plans: list[tuple[Path, Optional[Accelerator]]] = []
        self.runs: list[InstallPlan] = []
        self.run_threads: list[threading.Thread] = []
        self.reports: list[InstallProgress] = [InstallProgress(InstallStepId.DOWNLOAD_UV, 0.5, None),
                                               InstallProgress(InstallStepId.INSTALL_COMFYUI, None, 'Resolved torch')]
        # A factory, so a raised error's traceback doesn't keep a finished task alive through the engine:
        self.error: Optional[Callable[[], InstallError]] = None
        self.block_until_cancelled = False
        self.running = threading.Event()

    @property
    def engine_id(self) -> str:
        return FAKE_ENGINE_ID

    def is_supported(self, profile: MachineProfile) -> bool:
        return profile.platform == Platform.LINUX_X86_64

    def plan(self, profile: MachineProfile, target_dir: Path,
             accelerator: Optional[Accelerator] = None) -> InstallPlan:
        if not self.is_supported(profile):
            raise ValueError('Unsupported profile')
        self.plans.append((target_dir, accelerator))
        steps = tuple(InstallStep(step, None) for step in InstallStepId)
        return InstallPlan(FAKE_ENGINE_ID, Platform.LINUX_X86_64, target_dir,
                           default_accelerator(profile) if accelerator is None else accelerator, steps,
                           self.download_bytes, self.disk_bytes, self.free_bytes, self.fit)

    def run(self, plan: InstallPlan, progress: Callable[[InstallProgress], None],
            is_cancelled: Callable[[], bool]) -> InstalledBackend:
        self.runs.append(plan)
        self.run_threads.append(threading.current_thread())
        self.running.set()
        for report in self.reports:
            if is_cancelled():
                raise InstallCancelledError(report.step)
            progress(report)
        while self.block_until_cancelled and not is_cancelled():
            threading.Event().wait(0.001)
        if is_cancelled():
            raise InstallCancelledError(InstallStepId.INSTALL_COMFYUI)
        if self.error is not None:
            raise self.error()
        return InstalledBackend(plan.target_dir / 'ComfyUI', ('python', str(plan.target_dir / 'ComfyUI' / 'main.py')))
