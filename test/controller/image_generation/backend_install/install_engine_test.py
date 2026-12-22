"""Tests accelerator defaults, engine offers and free-space measurement shared by every install engine."""
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Callable, Optional

from intrapaint.controller.image_generation.backend_install.install_engine import COMFY_CLI_ENGINE_ID, Accelerator, \
    InstallEngine, InstalledBackend, InstallPlan, InstallProgress, default_accelerator, measure_free_bytes, \
    nearest_existing_ancestor, offered_engines
from intrapaint.controller.image_generation.backend_install.install_manifest import load_install_manifest
from intrapaint.controller.image_generation.backend_install.machine_profile import GpuInfo, GpuVendor, \
    MachineProfile, OperatingSystem
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_install_engine import NVIDIA_PROFILE, FakeInstallEngine

NVIDIA = GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GeForce RTX 4090', '560.35.03')
AMD = GpuInfo(GpuVendor.AMD, None, None)
APPLE = GpuInfo(GpuVendor.APPLE, None, None)


class _FakeEngine(InstallEngine):
    """An engine supported on one OS, for testing offer order."""

    def __init__(self, engine_id: str, supported_os: OperatingSystem) -> None:
        self._engine_id = engine_id
        self._supported_os = supported_os

    @property
    def engine_id(self) -> str:
        return self._engine_id

    def is_supported(self, profile: MachineProfile) -> bool:
        return profile.os == self._supported_os

    def plan(self, profile: MachineProfile, target_dir: Path,
             accelerator: Optional[Accelerator] = None) -> InstallPlan:
        raise NotImplementedError

    def run(self, plan: InstallPlan, progress: Callable[[InstallProgress], None],
            is_cancelled: Callable[[], bool]) -> InstalledBackend:
        raise NotImplementedError


def _profile(os: OperatingSystem, *gpus: GpuInfo) -> MachineProfile:
    return MachineProfile(os, 'x86_64', gpus)


class InstallEngineTest(IntraPaintTestCase):
    """Covers the module functions every engine relies on."""

    def test_default_accelerator_order(self) -> None:
        """NVIDIA beats AMD beats Apple, and no GPU means the CPU."""
        self.assertEqual(default_accelerator(_profile(OperatingSystem.LINUX, AMD, NVIDIA)), Accelerator.NVIDIA)
        self.assertEqual(default_accelerator(_profile(OperatingSystem.LINUX, AMD)), Accelerator.AMD)
        self.assertEqual(default_accelerator(_profile(OperatingSystem.MACOS, APPLE)), Accelerator.APPLE_SILICON)
        self.assertEqual(default_accelerator(_profile(OperatingSystem.LINUX)), Accelerator.CPU)

    def test_offered_engines_puts_comfy_cli_first(self) -> None:
        """The comfy-cli engine comes first wherever supported, the rest keep their order, and unsupported engines
        are left out."""
        portable = _FakeEngine('windows-portable', OperatingSystem.WINDOWS)
        other = _FakeEngine('other', OperatingSystem.WINDOWS)
        comfy_cli = _FakeEngine(COMFY_CLI_ENGINE_ID, OperatingSystem.WINDOWS)
        linux_only = _FakeEngine('linux-only', OperatingSystem.LINUX)
        engines = [portable, linux_only, other, comfy_cli]
        self.assertEqual(offered_engines(engines, _profile(OperatingSystem.WINDOWS)), [comfy_cli, portable, other])
        self.assertEqual(offered_engines(engines, _profile(OperatingSystem.LINUX)), [linux_only])
        self.assertEqual(offered_engines(engines, _profile(OperatingSystem.MACOS)), [])

    def test_plan_counts_starter_model(self) -> None:
        """A starter model adds its size to the totals, and a drive with room for the install alone isn't enough."""
        model = load_install_manifest().models[0]
        size = model.file.size
        for spare, enough in ((size - 1, False), (size, True)):
            with self.subTest(spare=spare):
                engine = FakeInstallEngine(free_bytes=1000 + spare, disk_bytes=1000, download_bytes=500)
                plan = engine.plan(NVIDIA_PROFILE, Path('/installs/comfyui'))
                self.assertEqual((plan.total_download_bytes, plan.total_disk_bytes), (500, 1000))
                self.assertTrue(plan.has_enough_disk)
                plan = replace(plan, starter_model=model)
                self.assertEqual((plan.total_download_bytes, plan.total_disk_bytes), (500 + size, 1000 + size))
                self.assertEqual((plan.download_bytes, plan.disk_bytes), (500, 1000))
                self.assertEqual(plan.has_enough_disk, enough)

    def test_free_space_measured_at_nearest_existing_ancestor(self) -> None:
        """A target that doesn't exist yet is measured at its closest existing ancestor."""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / 'not' / 'yet' / 'IntraPaint-ComfyUI'
            self.assertEqual(nearest_existing_ancestor(target), root)
            self.assertEqual(nearest_existing_ancestor(root), root)
            measured: list[Path] = []

            def disk_free(path: Path) -> int:
                measured.append(path)
                return 1234

            self.assertEqual(measure_free_bytes(target, disk_free), 1234)
            self.assertEqual(measured, [root])
