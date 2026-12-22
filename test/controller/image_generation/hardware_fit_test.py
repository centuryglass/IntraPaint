"""Tests the verdicts `hardware_fit.assess` gives each model base, and the memory figures it reads from profiles and
ComfyUI system stats."""
from typing import Any, Optional

from sd_backend_client.api.comfyui.comfyui_types import SystemStatResponse

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import BaseRequirements, \
    InstallManifest, ModelBase, load_install_manifest
from intrapaint.controller.image_generation.backend_install.machine_profile import GpuInfo, GpuVendor, \
    MachineProfile, OperatingSystem
from intrapaint.controller.image_generation.hardware_fit import GIB, DeviceKind, FitLevel, FitReason, FitVerdict, \
    MemoryFigures, assess, assess_bases, default_starter_model, figures_from_profile, figures_from_system_stats
from test.base_test_case import IntraPaintTestCase

MIB = 1024 ** 2

# RAM as the OS reports it on machines sold with 4, 8 and 16 GB:
REPORTED_4_GB = int(3.8 * GIB)
REPORTED_8_GB = int(7.6 * GIB)
REPORTED_16_GB = int(15.5 * GIB)

# Verdicts compare equal whatever thresholds they carry:
ANY_REQUIREMENTS = BaseRequirements(min_reported_ram_gib=1, fast_reported_vram_gib=1)
FINE = FitVerdict(FitLevel.FINE, (), ANY_REQUIREMENTS)


def _slow(*reasons: FitReason) -> FitVerdict:
    return FitVerdict(FitLevel.SLOW, reasons, ANY_REQUIREMENTS)


def _not_enough(*reasons: FitReason) -> FitVerdict:
    return FitVerdict(FitLevel.NOT_ENOUGH_MEMORY, reasons, ANY_REQUIREMENTS)


def _linux(ram_bytes: Optional[int], *gpus: GpuInfo) -> MachineProfile:
    return MachineProfile(OperatingSystem.LINUX, 'x86_64', gpus, ram_bytes)


def _mac(ram_bytes: Optional[int]) -> MachineProfile:
    return MachineProfile(OperatingSystem.MACOS, 'aarch64', (GpuInfo(GpuVendor.APPLE, None, None, shared_memory=True),),
                          ram_bytes)


def _nvidia(vram_bytes: Optional[int]) -> GpuInfo:
    return GpuInfo(GpuVendor.NVIDIA, 'NVIDIA GPU', '560', vram_bytes)


def _amd(vram_bytes: Optional[int]) -> GpuInfo:
    return GpuInfo(GpuVendor.AMD, 'AMD GPU', None, vram_bytes)


def _stats(ram_total: int, *devices: tuple[str, int]) -> SystemStatResponse:
    """Returns system stats with the given RAM and `(type, vram_total)` devices."""
    data: dict[str, Any] = {
        'system': {'os': 'posix', 'ram_total': ram_total, 'ram_free': 0, 'comfyui_version': '0.47.3',
                   'python_version': '3.13.18', 'pytorch_version': '2.9.0', 'embedded_python': False, 'argv': []},
        'devices': [{'name': device_type, 'type': device_type, 'index': 0, 'vram_total': vram_total,
                     'vram_free': 0, 'torch_vram_total': 0, 'torch_vram_free': 0}
                    for device_type, vram_total in devices],
    }
    return SystemStatResponse.model_validate(data)


# Each computer, the accelerator it installs for, and its verdicts for SD1.5 and SDXL:
CASES: list[tuple[str, MachineProfile, Accelerator, FitVerdict, FitVerdict]] = [
    ('NVIDIA 8 GB', _linux(REPORTED_16_GB, _nvidia(8 * GIB)), Accelerator.NVIDIA, FINE, FINE),
    ('NVIDIA 4 GB', _linux(REPORTED_16_GB, _nvidia(4 * GIB)), Accelerator.NVIDIA, FINE, _slow(FitReason.LOW_VRAM)),
    ('No GPU, 16 GB RAM', _linux(REPORTED_16_GB), Accelerator.CPU, _slow(FitReason.CPU), _slow(FitReason.CPU)),
    ('No GPU, 4 GB RAM', _linux(REPORTED_4_GB), Accelerator.CPU, _not_enough(FitReason.CPU, FitReason.LOW_RAM),
     _not_enough(FitReason.CPU, FitReason.LOW_RAM)),
    ('Apple Silicon 8 GB', _mac(8 * GIB), Accelerator.APPLE_SILICON, FINE,
     _not_enough(FitReason.LOW_VRAM, FitReason.LOW_RAM)),
    ('Apple Silicon 16 GB', _mac(16 * GIB), Accelerator.APPLE_SILICON, FINE, FINE),
    ('AMD APU 512 MB', _linux(REPORTED_16_GB, _amd(512 * MIB)), Accelerator.AMD, _slow(FitReason.INTEGRATED_GPU),
     _slow(FitReason.INTEGRATED_GPU)),
    ('NVIDIA 8 GB, 8 GB RAM', _linux(REPORTED_8_GB, _nvidia(8 * GIB)), Accelerator.NVIDIA, FINE,
     _not_enough(FitReason.LOW_RAM)),
]


class HardwareFitTest(IntraPaintTestCase):
    """Checks `assess` against the bundled manifest's thresholds, and each figures source."""

    manifest: InstallManifest

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.manifest = load_install_manifest()

    def _assess(self, figures: MemoryFigures, base: ModelBase) -> FitVerdict:
        return assess(figures, self.manifest.model_bases[base])

    def test_verdict_carries_requirements(self) -> None:
        """Each base's verdict holds the thresholds it was judged against."""
        verdicts = assess_bases(MemoryFigures(None, None, DeviceKind.CPU), self.manifest)
        for base, requirements in self.manifest.model_bases.items():
            self.assertEqual(verdicts[base].requirements, requirements)

    def test_verdicts(self) -> None:
        """Each computer gets the expected verdict for each base, and `assess_bases` agrees with `assess`."""
        for name, profile, accelerator, sd15, sdxl in CASES:
            with self.subTest(name):
                figures = figures_from_profile(profile, accelerator)
                self.assertEqual(self._assess(figures, ModelBase.SD15), sd15)
                self.assertEqual(self._assess(figures, ModelBase.SDXL), sdxl)
                self.assertEqual(assess_bases(figures, self.manifest), {ModelBase.SD15: sd15, ModelBase.SDXL: sdxl})

    def test_unknown_memory_is_never_not_enough(self) -> None:
        """With RAM and VRAM unknown, no accelerator or base reads as not enough memory, and a discrete GPU is fine."""
        profiles = (_linux(None), _linux(None, _nvidia(None), _amd(None)), _mac(None))
        for profile in profiles:
            for accelerator in Accelerator:
                figures = figures_from_profile(profile, accelerator)
                for base in ModelBase:
                    with self.subTest(profile=profile, accelerator=accelerator, base=base):
                        self.assertNotEqual(self._assess(figures, base).level, FitLevel.NOT_ENOUGH_MEMORY)
        for device in (DeviceKind.DISCRETE_GPU, DeviceKind.SHARED_MEMORY_GPU):
            with self.subTest(device=device):
                self.assertEqual(self._assess(MemoryFigures(None, None, device), ModelBase.SDXL), FINE)

    def test_ram_boundary(self) -> None:
        """A reported 7.5 GiB, from a machine sold with 8 GB, passes SD1.5's RAM floor, and less than 7 GiB fails."""
        self.assertEqual(self._assess(MemoryFigures(int(7.5 * GIB), 8 * GIB, DeviceKind.DISCRETE_GPU),
                                      ModelBase.SD15), FINE)
        self.assertEqual(self._assess(MemoryFigures(7 * GIB, 8 * GIB, DeviceKind.DISCRETE_GPU), ModelBase.SD15), FINE)
        self.assertEqual(self._assess(MemoryFigures(7 * GIB - 1, 8 * GIB, DeviceKind.DISCRETE_GPU), ModelBase.SD15),
                         _not_enough(FitReason.LOW_RAM))

    def test_vram_boundary(self) -> None:
        """A card reporting slightly under its sold 4 or 8 GB is fine for SD1.5 or SDXL, and one below the floor is
        slow."""
        cases = ((ModelBase.SD15, 4092 * MIB, FINE), (ModelBase.SD15, int(3.5 * GIB), FINE),
                 (ModelBase.SD15, int(3.5 * GIB) - 1, _slow(FitReason.LOW_VRAM)),
                 (ModelBase.SDXL, 8188 * MIB, FINE), (ModelBase.SDXL, int(7.5 * GIB), FINE),
                 (ModelBase.SDXL, int(7.5 * GIB) - 1, _slow(FitReason.LOW_VRAM)),
                 (ModelBase.SDXL, 6 * GIB, _slow(FitReason.LOW_VRAM)))
        for base, vram_bytes, verdict in cases:
            with self.subTest(base=base, vram_bytes=vram_bytes):
                self.assertEqual(self._assess(MemoryFigures(16 * GIB, vram_bytes, DeviceKind.DISCRETE_GPU), base),
                                 verdict)

    def test_default_starter_model(self) -> None:
        """SDXL's model is the default only where its verdict is fine and both memory figures are known, and SD1.5's is
        everywhere else."""
        sd15, sdxl = self.manifest.models
        self.assertEqual((sd15.base, sdxl.base), (ModelBase.SD15, ModelBase.SDXL))
        cases = (('NVIDIA 8 GB', _linux(REPORTED_16_GB, _nvidia(8 * GIB)), Accelerator.NVIDIA, sdxl),
                 ('NVIDIA 4 GB', _linux(REPORTED_16_GB, _nvidia(4 * GIB)), Accelerator.NVIDIA, sd15),
                 ('CPU', _linux(REPORTED_16_GB, _nvidia(8 * GIB)), Accelerator.CPU, sd15),
                 ('Unknown RAM', _linux(None, _nvidia(8 * GIB)), Accelerator.NVIDIA, sd15),
                 ('Unknown VRAM', _linux(REPORTED_16_GB, _nvidia(None)), Accelerator.NVIDIA, sd15),
                 ('4 GB RAM', _linux(REPORTED_4_GB, _nvidia(8 * GIB)), Accelerator.NVIDIA, sd15))
        for name, profile, accelerator, expected in cases:
            for models in ((sd15, sdxl), (sdxl, sd15)):
                with self.subTest(name, first=models[0].id):
                    figures = figures_from_profile(profile, accelerator)
                    self.assertEqual(default_starter_model(models, figures, self.manifest.model_bases), expected)

    def test_default_starter_model_ties(self) -> None:
        """The first of two models with the same base wins, and no models give no default."""
        sd15, sdxl = self.manifest.models
        models = [sd15, sd15.model_copy(update={'id': 'sd15-2'}), sdxl, sdxl.model_copy(update={'id': 'sdxl-2'})]
        fine = MemoryFigures(REPORTED_16_GB, 8 * GIB, DeviceKind.DISCRETE_GPU)
        cpu = MemoryFigures(REPORTED_16_GB, None, DeviceKind.CPU)
        for figures, expected in ((fine, sdxl), (cpu, sd15)):
            with self.subTest(device=figures.device):
                self.assertEqual(default_starter_model(models, figures, self.manifest.model_bases), expected)
                self.assertIsNone(default_starter_model([], figures, self.manifest.model_bases))

    def test_figures_from_profile(self) -> None:
        """Each accelerator reads the matching GPU's VRAM, keeps the profile's RAM, and classifies the device."""
        two_nvidia = _linux(REPORTED_16_GB, _nvidia(None), _nvidia(12 * GIB), _nvidia(8 * GIB), _amd(16 * GIB))
        cases = [
            ('NVIDIA picks the most known VRAM', two_nvidia, Accelerator.NVIDIA,
             MemoryFigures(REPORTED_16_GB, 12 * GIB, DeviceKind.DISCRETE_GPU)),
            ('AMD beside NVIDIA', two_nvidia, Accelerator.AMD,
             MemoryFigures(REPORTED_16_GB, 16 * GIB, DeviceKind.DISCRETE_GPU)),
            ('AMD at 2 GiB is integrated', _linux(REPORTED_16_GB, _amd(2 * GIB)), Accelerator.AMD,
             MemoryFigures(REPORTED_16_GB, 2 * GIB, DeviceKind.INTEGRATED_GPU)),
            ('AMD above 2 GiB is discrete', _linux(REPORTED_16_GB, _amd(2 * GIB + 1)), Accelerator.AMD,
             MemoryFigures(REPORTED_16_GB, 2 * GIB + 1, DeviceKind.DISCRETE_GPU)),
            ('AMD with unknown VRAM', _linux(REPORTED_16_GB, _amd(None)), Accelerator.AMD,
             MemoryFigures(REPORTED_16_GB, None, DeviceKind.DISCRETE_GPU)),
            ('Intel Arc is never detected', two_nvidia, Accelerator.INTEL_ARC,
             MemoryFigures(REPORTED_16_GB, None, DeviceKind.DISCRETE_GPU)),
            ('NVIDIA chosen with no NVIDIA GPU', _linux(REPORTED_16_GB, _amd(16 * GIB)), Accelerator.NVIDIA,
             MemoryFigures(REPORTED_16_GB, None, DeviceKind.DISCRETE_GPU)),
            ('CPU ignores GPUs', two_nvidia, Accelerator.CPU, MemoryFigures(REPORTED_16_GB, None, DeviceKind.CPU)),
            ('Apple Silicon shares 2/3 of RAM', _mac(12 * GIB), Accelerator.APPLE_SILICON,
             MemoryFigures(12 * GIB, 8 * GIB, DeviceKind.SHARED_MEMORY_GPU)),
            ('Apple Silicon chosen with no Apple GPU', _linux(REPORTED_16_GB), Accelerator.APPLE_SILICON,
             MemoryFigures(REPORTED_16_GB, None, DeviceKind.SHARED_MEMORY_GPU)),
        ]
        for name, profile, accelerator, expected in cases:
            with self.subTest(name):
                self.assertEqual(figures_from_profile(profile, accelerator), expected)

    def test_figures_from_system_stats(self) -> None:
        """A `cuda` device is a discrete GPU, `mps` shares 2/3 of RAM, and `cpu` or no device is the CPU."""
        cases = [
            ('cuda', _stats(32 * GIB, ('cuda', 12 * GIB)), MemoryFigures(32 * GIB, 12 * GIB, DeviceKind.DISCRETE_GPU)),
            ('cuda with no VRAM figure', _stats(32 * GIB, ('cuda', 0)),
             MemoryFigures(32 * GIB, None, DeviceKind.DISCRETE_GPU)),
            ('mps', _stats(24 * GIB, ('mps', 24 * GIB)), MemoryFigures(24 * GIB, 16 * GIB, DeviceKind.SHARED_MEMORY_GPU)),
            ('cpu', _stats(16 * GIB, ('cpu', 16 * GIB)), MemoryFigures(16 * GIB, None, DeviceKind.CPU)),
            ('no devices', _stats(16 * GIB), MemoryFigures(16 * GIB, None, DeviceKind.CPU)),
            ('no RAM figure', _stats(0, ('cpu', 0)), MemoryFigures(None, None, DeviceKind.CPU)),
        ]
        for name, stats, expected in cases:
            with self.subTest(name):
                self.assertEqual(figures_from_system_stats(stats), expected)
