"""Judges whether a computer can usefully run each model base, from its memory and the install manifest's thresholds.

`assess` is the only place memory is compared with a threshold. Figures come from a machine profile before an install
(`figures_from_profile`), or from a running ComfyUI's system stats (`figures_from_system_stats`), which also cover
remote servers. Every verdict is a warning: memory estimates are uncertain, so unknown memory never gives
`FitLevel.NOT_ENOUGH_MEMORY`. Per-base thresholds live in the manifest's `model_bases`, and the device rules are the
constants below.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping, Optional, Sequence

from sd_backend_client.api.comfyui.comfyui_types import SystemStatResponse

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import BaseRequirements, \
    InstallManifest, ModelBase, StarterModel
from intrapaint.controller.image_generation.backend_install.machine_profile import GpuVendor, MachineProfile

GIB = 1024 ** 3

INTEGRATED_AMD_MAX_VRAM_BYTES = 2 * GIB
"""An AMD GPU reporting at most this much dedicated VRAM is integrated: the figure is an APU's BIOS carve-out."""
# The share of system RAM a shared-memory GPU (Apple Silicon) can use as VRAM, about macOS's default GPU limit:
SHARED_VRAM_NUMERATOR = 2
SHARED_VRAM_DENOMINATOR = 3

# ComfyUI system stats device types:
_SHARED_MEMORY_DEVICE_TYPE = 'mps'
_CPU_DEVICE_TYPE = 'cpu'

_VENDOR_ACCELERATORS = {
    Accelerator.NVIDIA: GpuVendor.NVIDIA,
    Accelerator.AMD: GpuVendor.AMD,
}


class DeviceKind(Enum):
    """The device that would run generation."""
    DISCRETE_GPU = 'discrete_gpu'
    INTEGRATED_GPU = 'integrated_gpu'
    SHARED_MEMORY_GPU = 'shared_memory_gpu'
    """A GPU that uses system RAM as VRAM, like Apple Silicon. `MemoryFigures.vram_bytes` is its usable share."""
    CPU = 'cpu'


@dataclass(frozen=True)
class MemoryFigures:
    """Total memory figures in bytes, each None when unknown.

    `vram_bytes` is the device's dedicated VRAM, or for a `SHARED_MEMORY_GPU` the share of RAM it can use. It is None
    for the CPU.
    """
    ram_bytes: Optional[int]
    vram_bytes: Optional[int]
    device: DeviceKind


class FitLevel(Enum):
    """How well a computer can run a model base, best first."""
    FINE = 'fine'
    SLOW = 'slow'
    NOT_ENOUGH_MEMORY = 'not_enough_memory'


class FitReason(Enum):
    """Why a verdict isn't `FitLevel.FINE`."""
    CPU = 'cpu'
    INTEGRATED_GPU = 'integrated_gpu'
    LOW_VRAM = 'low_vram'
    """Below the base's `fast_reported_vram_gib`: slow."""
    LOW_RAM = 'low_ram'
    """Below the base's `min_reported_ram_gib`: not enough memory."""


@dataclass(frozen=True)
class FitVerdict:
    """A verdict for one model base. `reasons` is empty when `level` is `FitLevel.FINE`, and otherwise in
    `FitReason` order."""
    level: FitLevel
    reasons: tuple[FitReason, ...]
    requirements: BaseRequirements = field(compare=False)
    """The thresholds the verdict was judged against, which messages name sizes from."""


def figures_from_profile(profile: MachineProfile, accelerator: Accelerator) -> MemoryFigures:
    """Returns the memory an install for `accelerator` would run with on the computer `profile` describes.

    For NVIDIA or AMD, the figures use that vendor's GPU with the most known VRAM. Intel Arc, which is never detected,
    and a chosen accelerator with no matching detected GPU have unknown VRAM.
    """
    ram_bytes = profile.ram_bytes
    if accelerator == Accelerator.CPU:
        return MemoryFigures(ram_bytes, None, DeviceKind.CPU)
    if accelerator == Accelerator.APPLE_SILICON:
        vram_bytes = _shared_vram(ram_bytes) if profile.has_gpu(GpuVendor.APPLE) else None
        return MemoryFigures(ram_bytes, vram_bytes, DeviceKind.SHARED_MEMORY_GPU)
    vendor = _VENDOR_ACCELERATORS.get(accelerator)
    gpus = [gpu for gpu in profile.gpus if gpu.vendor == vendor]
    known_vram = [gpu.vram_bytes for gpu in gpus if gpu.vram_bytes is not None]
    vram_bytes = max(known_vram) if known_vram else None
    if vendor == GpuVendor.AMD and vram_bytes is not None and vram_bytes <= INTEGRATED_AMD_MAX_VRAM_BYTES:
        return MemoryFigures(ram_bytes, vram_bytes, DeviceKind.INTEGRATED_GPU)
    return MemoryFigures(ram_bytes, vram_bytes, DeviceKind.DISCRETE_GPU)


def figures_from_system_stats(stats: SystemStatResponse) -> MemoryFigures:
    """Returns the memory a running ComfyUI reports, from its first device.

    A device of type `mps` is a shared-memory GPU, and one of type `cpu`, or no device, is the CPU. Any other type is
    a discrete GPU, with unknown VRAM when it reports none.
    """
    ram_bytes = stats.system.ram_total if stats.system.ram_total > 0 else None
    if not stats.devices or stats.devices[0].type == _CPU_DEVICE_TYPE:
        return MemoryFigures(ram_bytes, None, DeviceKind.CPU)
    if stats.devices[0].type == _SHARED_MEMORY_DEVICE_TYPE:
        return MemoryFigures(ram_bytes, _shared_vram(ram_bytes), DeviceKind.SHARED_MEMORY_GPU)
    vram_total = stats.devices[0].vram_total
    return MemoryFigures(ram_bytes, vram_total if vram_total > 0 else None, DeviceKind.DISCRETE_GPU)


def assess(figures: MemoryFigures, requirements: BaseRequirements) -> FitVerdict:
    """Returns how well a device with `figures` can run a model base that has `requirements`.

    RAM below `min_reported_ram_gib` gives `NOT_ENOUGH_MEMORY`. The CPU, an integrated GPU, or VRAM below
    `fast_reported_vram_gib` give `SLOW`. A figure that is None never lowers the level.
    """
    reasons = []
    if figures.device == DeviceKind.CPU:
        reasons.append(FitReason.CPU)
    elif figures.device == DeviceKind.INTEGRATED_GPU:
        reasons.append(FitReason.INTEGRATED_GPU)
    elif figures.vram_bytes is not None and figures.vram_bytes < requirements.fast_reported_vram_gib * GIB:
        reasons.append(FitReason.LOW_VRAM)
    if figures.ram_bytes is not None and figures.ram_bytes < requirements.min_reported_ram_gib * GIB:
        reasons.append(FitReason.LOW_RAM)
    if FitReason.LOW_RAM in reasons:
        level = FitLevel.NOT_ENOUGH_MEMORY
    elif reasons:
        level = FitLevel.SLOW
    else:
        level = FitLevel.FINE
    return FitVerdict(level, tuple(reasons), requirements)


def assess_bases(figures: MemoryFigures, manifest: InstallManifest) -> dict[ModelBase, FitVerdict]:
    """Returns `assess`'s verdict for every model base in the manifest."""
    return {base: assess(figures, requirements) for base, requirements in manifest.model_bases.items()}


def default_starter_model(models: Sequence[StarterModel], figures: MemoryFigures,
                          model_bases: Mapping[ModelBase, BaseRequirements]) -> Optional[StarterModel]:
    """Returns the starter model to suggest for a device with `figures`, or None if `models` is empty.

    That is the most demanding model whose base is `FitLevel.FINE`, or else the least demanding model. Demand is the
    base's `min_reported_ram_gib`, and the first of several equally demanding models wins. Unknown RAM or VRAM counts
    as not fine here, although `assess` ignores it.
    """
    def demand(model: StarterModel) -> float:
        return model_bases[model.base].min_reported_ram_gib

    fine: list[StarterModel] = []
    if figures.ram_bytes is not None and figures.vram_bytes is not None:
        fine = [model for model in models if assess(figures, model_bases[model.base]).level == FitLevel.FINE]
    return max(fine, key=demand) if fine else min(models, key=demand, default=None)


def _shared_vram(ram_bytes: Optional[int]) -> Optional[int]:
    """Returns the share of `ram_bytes` a shared-memory GPU can use, or None when RAM is unknown."""
    return None if ram_bytes is None else ram_bytes * SHARED_VRAM_NUMERATOR // SHARED_VRAM_DENOMINATOR
