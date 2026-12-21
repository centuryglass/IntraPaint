"""Tests which computers are offered a comfy-cli install, and what its plans hold, over a matrix of detected profiles."""
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from unittest.mock import patch

from intrapaint.controller.image_generation.backend_install.comfy_cli_engine import ComfyCliEngine
from intrapaint.controller.image_generation.backend_install.install_engine import COMFY_CLI_ENGINE_ID, Accelerator, \
    InstallPlan, InstallStepId, offered_engines
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest, ModelBase, \
    load_install_manifest
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile, Platform
from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason, assess_bases, \
    figures_from_profile
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_machine import NVIDIA_ONE, ROCMINFO, WINDOWS_ONE_AMD, \
    CommandOutput, FakeMachine

TARGET_DIR = Path('/nonexistent-intrapaint-test-root/IntraPaint/ComfyUI-install').absolute()
PLENTY_OF_SPACE = 10 ** 13
STEP_ORDER = [InstallStepId.DOWNLOAD_UV, InstallStepId.INSTALL_PYTHON, InstallStepId.INSTALL_COMFY_CLI,
              InstallStepId.INSTALL_COMFYUI]


@dataclass
class _Case:
    """One computer in the matrix and what a comfy-cli install there should look like."""
    name: str
    system: str
    machine: str
    outputs: dict[str, CommandOutput] = field(default_factory=dict)
    bundled: bool = False
    platform: Optional[Platform] = None
    """The uv build a plan uses, or None when no engine should be offered."""
    accelerator: Accelerator = Accelerator.CPU
    low_disk: bool = False
    """Whether the target's drive has one byte less than the default accelerator's estimate."""


CASES = [
    _Case('Windows bundle + NVIDIA', 'Windows', 'AMD64', {'nvidia-smi': NVIDIA_ONE}, bundled=True,
          platform=Platform.WINDOWS_X86_64, accelerator=Accelerator.NVIDIA),
    _Case('Windows from source + AMD', 'Windows', 'AMD64', {'powershell': WINDOWS_ONE_AMD},
          platform=Platform.WINDOWS_X86_64, accelerator=Accelerator.AMD),
    _Case('Linux + NVIDIA', 'Linux', 'x86_64', {'nvidia-smi': NVIDIA_ONE}, platform=Platform.LINUX_X86_64,
          accelerator=Accelerator.NVIDIA),
    _Case('Linux + AMD', 'Linux', 'x86_64', {'rocminfo': ROCMINFO}, platform=Platform.LINUX_X86_64,
          accelerator=Accelerator.AMD),
    _Case('Linux bundle, no GPU', 'Linux', 'x86_64', bundled=True, platform=Platform.LINUX_X86_64),
    _Case('Linux aarch64', 'Linux', 'aarch64', platform=Platform.LINUX_AARCH64),
    _Case('macOS arm64', 'Darwin', 'arm64', platform=Platform.MACOS_AARCH64, accelerator=Accelerator.APPLE_SILICON),
    _Case('macOS x86_64 under Rosetta', 'Darwin', 'x86_64', {'sysctl': '1\n'}, bundled=True,
          platform=Platform.MACOS_AARCH64, accelerator=Accelerator.APPLE_SILICON),
    _Case('Native Intel Mac', 'Darwin', 'x86_64', {'sysctl': '0\n'}),
    _Case('Windows arm64', 'Windows', 'ARM64'),
    _Case('Low disk', 'Linux', 'x86_64', {'nvidia-smi': NVIDIA_ONE}, platform=Platform.LINUX_X86_64,
          accelerator=Accelerator.NVIDIA, low_disk=True),
]


def _detect(case: _Case, bundled: bool) -> MachineProfile:
    fake = FakeMachine(case.system, case.machine, case.outputs)
    if bundled:
        with patch.object(sys, 'frozen', True, create=True):
            return fake.detect()
    return fake.detect()


class ComfyCliEngineTest(IntraPaintTestCase):
    """Checks offers, defaults, overrides, steps and sizes for every case in `CASES`."""

    manifest: InstallManifest

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.manifest = load_install_manifest()

    def _free_bytes(self, case: _Case) -> int:
        return self.manifest.estimates[case.accelerator].disk_bytes - 1 if case.low_disk else PLENTY_OF_SPACE

    def _engine(self, free_bytes: int, measured: Optional[list[Path]] = None) -> ComfyCliEngine:
        def disk_free(path: Path) -> int:
            if measured is not None:
                measured.append(path)
            return free_bytes
        return ComfyCliEngine(self.manifest, disk_free=disk_free)

    def test_profile_matrix(self) -> None:
        """Each case gets the expected offer and, where offered, the expected plan."""
        for case in CASES:
            with self.subTest(case.name):
                profile = _detect(case, case.bundled)
                engine = self._engine(self._free_bytes(case))
                offered = offered_engines([engine], profile)
                if case.platform is None:
                    self.assertEqual(offered, [])
                    with self.assertRaises(ValueError):
                        engine.plan(profile, TARGET_DIR)
                    continue
                self.assertEqual(offered, [engine])
                self.assertEqual(profile.platform, case.platform)
                plan = engine.plan(profile, TARGET_DIR)
                self.assertEqual(plan.engine_id, COMFY_CLI_ENGINE_ID)
                self.assertEqual(plan.platform, case.platform)
                self.assertEqual(plan.target_dir, TARGET_DIR)
                self.assertEqual(plan.accelerator, case.accelerator)
                self._assert_sizes(plan, case.platform)
                self.assertEqual(plan.free_bytes, self._free_bytes(case))
                self.assertEqual(plan.has_enough_disk, not case.low_disk)

    def test_low_disk(self) -> None:
        """The low-disk case's plan reports too little space, and the others report enough."""
        for case in CASES:
            if case.platform is None:
                continue
            with self.subTest(case.name):
                plan = self._engine(self._free_bytes(case)).plan(_detect(case, case.bundled), TARGET_DIR)
                self.assertEqual(plan.has_enough_disk, not case.low_disk)

    def test_overridden_accelerator(self) -> None:
        """Any accelerator can be chosen, whatever was detected, and its estimate is used."""
        for case in CASES:
            if case.platform is None:
                continue
            profile = _detect(case, case.bundled)
            for accelerator in Accelerator:
                with self.subTest(case=case.name, accelerator=accelerator):
                    plan = self._engine(self._free_bytes(case)).plan(profile, TARGET_DIR, accelerator)
                    self.assertEqual(plan.accelerator, accelerator)
                    self._assert_sizes(plan, case.platform)

    def test_fit_follows_accelerator(self) -> None:
        """A plan's verdicts are those for its accelerator, so choosing another one recomputes them."""
        profile = _detect(CASES[0], False)
        engine = self._engine(PLENTY_OF_SPACE)
        for accelerator in Accelerator:
            with self.subTest(accelerator=accelerator):
                plan = engine.plan(profile, TARGET_DIR, accelerator)
                self.assertEqual(plan.fit, assess_bases(figures_from_profile(profile, accelerator), self.manifest))
        self.assertEqual(engine.plan(profile, TARGET_DIR).fit[ModelBase.SD15].level, FitLevel.FINE)
        self.assertEqual(engine.plan(profile, TARGET_DIR, Accelerator.CPU).fit[ModelBase.SD15].reasons,
                         (FitReason.CPU,))

    def test_bundled_and_source_profiles_match(self) -> None:
        """Running from a bundle changes neither the profile nor the plan."""
        for case in CASES:
            with self.subTest(case.name):
                bundled_profile = _detect(case, True)
                source_profile = _detect(case, False)
                self.assertEqual(bundled_profile, source_profile)
                if case.platform is not None:
                    engine = self._engine(self._free_bytes(case))
                    self.assertEqual(engine.plan(bundled_profile, TARGET_DIR), engine.plan(source_profile, TARGET_DIR))

    def test_free_space_measured_at_existing_ancestor(self) -> None:
        """The plan measures free space once, at the target's nearest existing ancestor."""
        measured: list[Path] = []
        profile = _detect(CASES[0], False)
        self._engine(PLENTY_OF_SPACE, measured).plan(profile, TARGET_DIR)
        self.assertEqual(measured, [Path(TARGET_DIR.anchor)])

    def test_layout(self) -> None:
        """The install layout puts each part in its own directory under the target."""
        layout = ComfyCliEngine.layout(TARGET_DIR)
        directories = [layout.uv_dir, layout.python_dir, layout.uv_cache_dir, layout.uv_tool_dir,
                       layout.pip_cache_dir, layout.venv_dir, layout.comfyui_dir]
        self.assertEqual([directory.name for directory in directories],
                         ['uv', 'python', 'uv-cache', 'uv-tools', 'pip-cache', 'venv', 'ComfyUI'])
        for directory in directories:
            self.assertEqual(directory.parent, TARGET_DIR)

    def _assert_sizes(self, plan: InstallPlan, platform: Platform) -> None:
        uv_size = self.manifest.uv.builds[platform].size
        estimate = self.manifest.estimates[plan.accelerator]
        self.assertEqual([step.id for step in plan.steps], STEP_ORDER)
        self.assertEqual([step.download_bytes for step in plan.steps], [uv_size, None, None, estimate.download_bytes])
        self.assertEqual(plan.download_bytes, uv_size + estimate.download_bytes)
        self.assertEqual(plan.disk_bytes, estimate.disk_bytes)
