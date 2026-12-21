"""Installs ComfyUI with comfy-cli, under a Python that a pinned `uv` downloads, on every platform `uv` has a build for.

`ComfyCliLayout` defines where each part of an install lives under its target directory, and `install_environment`
keeps `uv`, pip and comfy-cli inside it. comfy-cli detects the CUDA driver version and picks the PyTorch build itself,
so a plan only chooses the accelerator. comfy-cli keeps its own `config.ini` (tracking off, the latest workspace) in the
user's config folder, outside the target directory.
"""
import os
import shutil
import stat
import sys
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import IO, Callable, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from intrapaint.controller.image_generation.backend_install.download import DownloadCancelledError, DownloadError, \
    download_file
from intrapaint.controller.image_generation.backend_install.install_engine import COMFY_CLI_ENGINE_ID, Accelerator, \
    DiskFree, InstallCancelledError, InstallEngine, InstalledBackend, InstallError, InstallPlan, InstallProgress, \
    InstallStep, InstallStepId, default_accelerator, default_disk_free, measure_free_bytes
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest
from intrapaint.controller.image_generation.backend_install.install_process import ProcessCancelledError, \
    ProcessRunner, run_process
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile, Platform
from intrapaint.controller.image_generation.hardware_fit import assess_bases, figures_from_profile

# The `comfy install` option that picks each accelerator's PyTorch build:
ACCELERATOR_FLAGS = {
    Accelerator.NVIDIA: '--nvidia',
    Accelerator.AMD: '--amd',
    Accelerator.INTEL_ARC: '--intel-arc',
    Accelerator.APPLE_SILICON: '--m-series',
    Accelerator.CPU: '--cpu',
}
# ComfyUI arguments an accelerator's installs launch with. A CPU build of PyTorch needs `--cpu`, or ComfyUI asks it
# for a CUDA device:
ACCELERATOR_LAUNCH_ARGS = {
    Accelerator.CPU: ('--cpu',),
}

# Variables that would point uv, pip or comfy-cli at another Python or another install location:
_CLEARED_VARIABLES = ('CONDA_PREFIX', 'PYTHONHOME', 'PYTHONPATH', 'UV_PYTHON', 'UV_NO_MANAGED_PYTHON',
                      'UV_PYTHON_PREFERENCE', 'UV_PYTHON_DOWNLOADS', 'PIP_USER', 'PIP_TARGET', 'PIP_PREFIX')
# The variable a PyInstaller bundle's bootloader saves the user's library path in, before pointing it at the bundle:
_PYINSTALLER_ORIGINAL_LIBRARY_PATH = 'LD_LIBRARY_PATH_ORIG'
_LIBRARY_PATH = 'LD_LIBRARY_PATH'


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
    def pip_cache_dir(self) -> Path:
        """pip's download cache (`PIP_CACHE_DIR`). comfy-cli installs PyTorch and ComfyUI's requirements with pip."""
        return self.root / 'pip-cache'

    @property
    def venv_dir(self) -> Path:
        """The virtual environment comfy-cli and ComfyUI run in."""
        return self.root / 'venv'

    @property
    def comfyui_dir(self) -> Path:
        """The ComfyUI checkout, comfy-cli's workspace."""
        return self.root / 'ComfyUI'

    def uv_executable(self, platform: Platform) -> Path:
        """Returns the extracted `uv` binary for `platform`."""
        return self.uv_dir / ('uv.exe' if _is_windows(platform) else 'uv')

    def venv_python(self, platform: Platform) -> Path:
        """Returns the interpreter of the virtual environment, as installed on `platform`."""
        if _is_windows(platform):
            return self.venv_dir / 'Scripts' / 'python.exe'
        return self.venv_dir / 'bin' / 'python'


def _is_windows(platform: Platform) -> bool:
    return platform == Platform.WINDOWS_X86_64


def install_environment(layout: ComfyCliLayout, base_env: Mapping[str, str], frozen: bool) -> dict[str, str]:
    """Returns the environment every install command runs with: `base_env`, kept inside `layout`.

    - The `uv` and pip folders are under `layout.root`, so nothing lands in the user's global `uv` or pip folders.
    - `VIRTUAL_ENV` names the install's venv, so comfy-cli installs ComfyUI there. Without it comfy-cli 1.29.0 creates
      `ComfyUI/.venv`, or uses the venv IntraPaint itself runs from.
    - Variables in `_CLEARED_VARIABLES` are removed, and a PyInstaller bundle's (`frozen`) library path is undone.
    - Output is UTF-8 and plain, since comfy-cli prints box-drawing characters a Windows pipe can't encode.
    """
    env = {key: value for key, value in base_env.items() if key not in _CLEARED_VARIABLES}
    if frozen:
        original_library_path = env.pop(_PYINSTALLER_ORIGINAL_LIBRARY_PATH, None)
        if original_library_path is None:
            env.pop(_LIBRARY_PATH, None)
        else:
            env[_LIBRARY_PATH] = original_library_path
    env.update({
        'UV_PYTHON_INSTALL_DIR': str(layout.python_dir),
        'UV_CACHE_DIR': str(layout.uv_cache_dir),
        'UV_TOOL_DIR': str(layout.uv_tool_dir),
        'PIP_CACHE_DIR': str(layout.pip_cache_dir),
        'VIRTUAL_ENV': str(layout.venv_dir),
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONUNBUFFERED': '1',
        'NO_COLOR': '1',
    })
    return env


def extract_uv(archive: Path, executable: Path) -> None:
    """Extracts the `uv` binary from a `uv` release archive (`.zip` or `.tar.gz`) to `executable`, whose name it has
    in the archive, in whatever folder the archive holds it.

    Writes beside `executable` and renames, so a partial binary never appears. Raises `InstallError` for an archive
    without the binary, and `OSError` or the archive module's error for an unreadable one.
    """
    partial = executable.with_name(executable.name + '.part')
    if archive.name.endswith('.zip'):
        with zipfile.ZipFile(archive) as zip_file:
            name = _find_member(zip_file.namelist(), executable.name)
            with zip_file.open(name) as source:
                _write_file(source, partial)
    else:
        with tarfile.open(archive, 'r:gz') as tar_file:
            files = {member.name: member for member in tar_file.getmembers() if member.isfile()}
            source_file = tar_file.extractfile(files[_find_member(list(files), executable.name)])
            assert source_file is not None
            with source_file:
                _write_file(source_file, partial)
    partial.chmod(partial.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    os.replace(partial, executable)


def _find_member(names: Sequence[str], file_name: str) -> str:
    for name in names:
        if PurePosixPath(name).name == file_name:
            return name
    raise InstallError(InstallStepId.DOWNLOAD_UV, f'The uv archive has no {file_name}')


def _write_file(source: IO[bytes], target: Path) -> None:
    with open(target, 'wb') as file:
        shutil.copyfileobj(source, file)


def venv_python_version(venv_dir: Path) -> Optional[str]:
    """Returns the Python version a virtual environment's `pyvenv.cfg` records, or None if it records none."""
    try:
        lines = (venv_dir / 'pyvenv.cfg').read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeError):
        return None
    values = {}
    for line in lines:
        key, separator, value = line.partition('=')
        if separator:
            values[key.strip()] = value.strip()
    # `uv venv` writes `version_info`, and the standard library's `venv` writes `version`:
    return values.get('version_info', values.get('version'))


def remove_tree(path: Path) -> None:
    """Deletes a folder and everything in it, including read-only files such as git's on Windows."""
    def make_writable_and_retry(function: Callable[[str], object], failed_path: str, _error: object) -> None:
        os.chmod(failed_path, stat.S_IWRITE)
        function(failed_path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=make_writable_and_retry)
    else:
        shutil.rmtree(path, onerror=make_writable_and_retry)  # pylint: disable=deprecated-argument



class ComfyCliEngine(InstallEngine):
    """Plans and runs comfy-cli installs from the install manifest's pins.

    `run` takes four steps, in `InstallStepId` order: download and extract `uv`, create the venv under the pinned
    Python, install comfy-cli into it, and install ComfyUI with comfy-cli.
    """

    def __init__(self, manifest: InstallManifest, disk_free: DiskFree = default_disk_free,
                 downloader: Callable[..., Path] = download_file, process_runner: ProcessRunner = run_process,
                 base_env: Optional[Mapping[str, str]] = None, frozen: Optional[bool] = None) -> None:
        """Tests inject `downloader` (`download_file`'s signature), `process_runner`, the environment commands start
        from (default `os.environ` when `run` is called) and whether IntraPaint runs from a bundle (default
        `sys.frozen`)."""
        self._manifest = manifest
        self._disk_free = disk_free
        self._downloader = downloader
        self._process_runner = process_runner
        self._base_env = base_env
        self._frozen = frozen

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
        return InstallPlan(engine_id=self.engine_id, platform=platform, target_dir=target_dir,
                           accelerator=accelerator, steps=steps, download_bytes=uv_size + estimate.download_bytes,
                           disk_bytes=estimate.disk_bytes, free_bytes=measure_free_bytes(target_dir, self._disk_free),
                           fit=assess_bases(figures_from_profile(profile, accelerator), self._manifest))

    def commands(self, plan: InstallPlan) -> dict[InstallStepId, list[str]]:
        """Returns the command each step after `DOWNLOAD_UV` runs.

        `--managed-python` makes `uv` download the pinned Python even when the computer has one, and `--seed` installs
        pip, which comfy-cli runs. `--restore` makes a rerun check out the pinned ComfyUI and reinstall what's missing,
        where comfy-cli would otherwise skip a workspace that exists.
        """
        layout = self.layout(plan.target_dir)
        uv = str(layout.uv_executable(plan.platform))
        python = str(layout.venv_python(plan.platform))
        return {
            InstallStepId.INSTALL_PYTHON: [uv, 'venv', '--python', self._manifest.python.version, '--managed-python',
                                           '--seed', '--clear', str(layout.venv_dir)],
            InstallStepId.INSTALL_COMFY_CLI: [uv, 'pip', 'install', '--python', python,
                                              f'comfy-cli=={self._manifest.comfy_cli.version}'],
            InstallStepId.INSTALL_COMFYUI: [python, '-m', 'comfy_cli', '--skip-prompt', '--workspace',
                                            str(layout.comfyui_dir), 'install', '--version',
                                            self._manifest.comfyui.version, '--restore',
                                            ACCELERATOR_FLAGS[plan.accelerator]],
        }

    def installed_backend(self, plan: InstallPlan) -> InstalledBackend:
        """Returns what `run` installs for `plan`: the ComfyUI checkout, started by the venv's Python."""
        layout = self.layout(plan.target_dir)
        launch_command = (str(layout.venv_python(plan.platform)), str(layout.comfyui_dir / 'main.py'),
                          *ACCELERATOR_LAUNCH_ARGS.get(plan.accelerator, ()))
        return InstalledBackend(layout.comfyui_dir, launch_command)

    def run(self, plan: InstallPlan, progress: Callable[[InstallProgress], None],
            is_cancelled: Callable[[], bool]) -> InstalledBackend:
        """Installs ComfyUI as `plan` describes, and returns `installed_backend(plan)`.

        A rerun downloads `uv` only if its archive is missing or corrupt, keeps a venv already on the pinned Python,
        and deletes a ComfyUI folder without `main.py`, which an interrupted clone leaves behind.
        """
        if plan.engine_id != self.engine_id:
            raise ValueError(f'Plan from engine {plan.engine_id} given to {self.engine_id}')
        layout = self.layout(plan.target_dir)
        frozen = getattr(sys, 'frozen', False) if self._frozen is None else self._frozen
        env = install_environment(layout, os.environ if self._base_env is None else self._base_env, frozen)
        commands = self.commands(plan)

        self._install_uv(plan, layout, progress, is_cancelled)

        step = InstallStepId.INSTALL_PYTHON
        if layout.venv_python(plan.platform).is_file() \
                and venv_python_version(layout.venv_dir) == self._manifest.python.version:
            progress(InstallProgress(step, 1.0, None))
        else:
            self._run_command(step, commands[step], env, progress, is_cancelled)

        step = InstallStepId.INSTALL_COMFY_CLI
        self._run_command(step, commands[step], env, progress, is_cancelled)

        step = InstallStepId.INSTALL_COMFYUI
        if layout.comfyui_dir.exists() and not (layout.comfyui_dir / 'main.py').is_file():
            remove_tree(layout.comfyui_dir)
        self._run_command(step, commands[step], env, progress, is_cancelled)
        return self.installed_backend(plan)

    def _install_uv(self, plan: InstallPlan, layout: ComfyCliLayout, progress: Callable[[InstallProgress], None],
                    is_cancelled: Callable[[], bool]) -> None:
        """Downloads the `uv` archive into `layout.uv_dir`, keeping it so a rerun skips the download, and extracts
        the binary."""
        step = InstallStepId.DOWNLOAD_UV
        build = self._manifest.uv.builds[plan.platform]
        archive = layout.uv_dir / PurePosixPath(urlsplit(build.url).path).name

        def download_progress(done: int, total: Optional[int]) -> None:
            progress(InstallProgress(step, done / total if total else None, None))
        progress(InstallProgress(step, 0.0, None))
        try:
            self._downloader(build.url, archive, build.sha256, expected_size=build.size, progress=download_progress,
                             is_cancelled=is_cancelled)
            extract_uv(archive, layout.uv_executable(plan.platform))
        except DownloadCancelledError as err:
            raise InstallCancelledError(step) from err
        except (DownloadError, OSError, tarfile.TarError, zipfile.BadZipFile) as err:
            raise InstallError(step, f'Could not install uv: {err}') from err
        progress(InstallProgress(step, 1.0, None))

    def _run_command(self, step: InstallStepId, command: list[str], env: Mapping[str, str],
                     progress: Callable[[InstallProgress], None], is_cancelled: Callable[[], bool]) -> None:
        """Runs one step's command, reporting each output line, and raises `InstallError` if it fails."""
        if is_cancelled():
            raise InstallCancelledError(step)
        progress(InstallProgress(step, 0.0, None))
        try:
            exit_code = self._process_runner(command, env, lambda line: progress(InstallProgress(step, None, line)),
                                             is_cancelled)
        except ProcessCancelledError as err:
            raise InstallCancelledError(step) from err
        except OSError as err:
            raise InstallError(step, f'Could not run {command[0]}: {err}') from err
        if exit_code != 0:
            raise InstallError(step, f'{step.value} failed: {Path(command[0]).name} exited with code {exit_code}')
        progress(InstallProgress(step, 1.0, None))
