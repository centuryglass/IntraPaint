"""Installs ComfyUI with comfy-cli, under a Python that a pinned `uv` downloads, on every platform `uv` has a build for.

`ComfyCliLayout` defines where each part of an install lives under its target directory. comfy-cli detects the CUDA
driver version and picks the PyTorch build itself, so a plan only chooses the accelerator.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from intrapaint.controller.image_generation.backend_install.install_engine import COMFY_CLI_ENGINE_ID, Accelerator, \
    DiskFree, InstallEngine, InstallPlan, InstallProgress, InstallStep, InstallStepId, default_accelerator, \
    default_disk_free, measure_free_bytes
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile


@dataclass(frozen=True)
class ComfyCliLayout:
    """The directories of a comfy-cli install under its target directory, `root`."""
    root: Path

    @property
    def uv_dir(self) -> Path:
        """Holds the extracted `uv` binary."""
        return self.root / 'uv'

    @property
    def python_dir(self) -> Path:
        """Holds the Python `uv` installs (`UV_PYTHON_INSTALL_DIR`)."""
        return self.root / 'python'

    @property
    def uv_cache_dir(self) -> Path:
        """`uv`'s download and build cache (`UV_CACHE_DIR`)."""
        return self.root / 'uv-cache'

    @property
    def uv_tool_dir(self) -> Path:
        """Where `uv` installs tools (`UV_TOOL_DIR`)."""
        return self.root / 'uv-tools'

    @property
    def venv_dir(self) -> Path:
        """The virtual environment comfy-cli and ComfyUI run in."""
        return self.root / 'venv'

    @property
    def comfyui_dir(self) -> Path:
        """The ComfyUI checkout, comfy-cli's workspace."""
        return self.root / 'ComfyUI'


class ComfyCliEngine(InstallEngine):
    """Plans comfy-cli installs from the install manifest's pins. `run` is not implemented yet."""

    def __init__(self, manifest: InstallManifest, disk_free: DiskFree = default_disk_free) -> None:
        self._manifest = manifest
        self._disk_free = disk_free

    @property
    def engine_id(self) -> str:
        return COMFY_CLI_ENGINE_ID

    @staticmethod
    def layout(target_dir: Path) -> ComfyCliLayout:
        """Returns where each part of an install into `target_dir` goes."""
        return ComfyCliLayout(target_dir)

    def is_supported(self, profile: MachineProfile) -> bool:
        """Returns whether the manifest has a `uv` build for the profile's platform."""
        return profile.platform is not None and profile.platform in self._manifest.uv.builds

    def plan(self, profile: MachineProfile, target_dir: Path,
             accelerator: Optional[Accelerator] = None) -> InstallPlan:
        platform = profile.platform
        if platform is None or platform not in self._manifest.uv.builds:
            raise ValueError(f'No uv build for {profile.os} {profile.arch}')
        if accelerator is None:
            accelerator = default_accelerator(profile)
        uv_size = self._manifest.uv.builds[platform].size
        estimate = self._manifest.estimates[accelerator]
        steps = (InstallStep(InstallStepId.DOWNLOAD_UV, uv_size),
                 InstallStep(InstallStepId.INSTALL_PYTHON, None),
                 InstallStep(InstallStepId.INSTALL_COMFY_CLI, None),
                 InstallStep(InstallStepId.INSTALL_COMFYUI, estimate.download_bytes))
        return InstallPlan(engine_id=self.engine_id, target_dir=target_dir, accelerator=accelerator, steps=steps,
                           download_bytes=uv_size + estimate.download_bytes, disk_bytes=estimate.disk_bytes,
                           free_bytes=measure_free_bytes(target_dir, self._disk_free))

    def run(self, plan: InstallPlan, progress: Callable[[InstallProgress], None],
            is_cancelled: Callable[[], bool]) -> None:
        raise NotImplementedError('comfy-cli installs are not implemented yet')
