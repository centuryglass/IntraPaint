"""Tests the commands, environment and steps of a comfy-cli install, with the downloader and process runner faked."""
import io
import os
import stat
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import urlsplit

from intrapaint.controller.image_generation.backend_install.comfy_cli_engine import ACCELERATOR_FLAGS, \
    ComfyCliEngine, extract_uv, install_environment, venv_python_version
from intrapaint.controller.image_generation.backend_install.download import ChecksumMismatchError, \
    DownloadCancelledError
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, \
    InstallCancelledError, InstallError, InstallPlan, InstallProgress, InstallStepId
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest, \
    load_install_manifest
from intrapaint.controller.image_generation.backend_install.install_process import ProcessCancelledError
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile, \
    OperatingSystem, Platform
from test.base_test_case import IntraPaintTestCase

PLENTY_OF_SPACE = 10 ** 13
UV_BINARY = b'#!/bin/sh\necho fake uv\n'
PROFILES = {
    Platform.WINDOWS_X86_64: MachineProfile(OperatingSystem.WINDOWS, 'x86_64', ()),
    Platform.LINUX_X86_64: MachineProfile(OperatingSystem.LINUX, 'x86_64', ()),
    Platform.LINUX_AARCH64: MachineProfile(OperatingSystem.LINUX, 'aarch64', ()),
    Platform.MACOS_AARCH64: MachineProfile(OperatingSystem.MACOS, 'aarch64', ()),
}
PROCESS_STEPS = [InstallStepId.INSTALL_PYTHON, InstallStepId.INSTALL_COMFY_CLI, InstallStepId.INSTALL_COMFYUI]


def _write_uv_archive(path: Path, platform: Platform, binary_name: Optional[str] = None) -> None:
    """Writes an archive laid out like the `uv` release for `platform`, holding `UV_BINARY` under `binary_name`."""
    if platform == Platform.WINDOWS_X86_64:
        with zipfile.ZipFile(path, 'w') as zip_file:
            zip_file.writestr(binary_name or 'uv.exe', UV_BINARY)
            zip_file.writestr('uvx.exe', b'other')
        return
    with tarfile.open(path, 'w:gz') as tar_file:
        folder = path.name.removesuffix('.tar.gz')
        for name, data in ((binary_name or 'uv', UV_BINARY), ('uvx', b'other')):
            info = tarfile.TarInfo(f'{folder}/{name}')
            info.size = len(data)
            tar_file.addfile(info, io.BytesIO(data))


class _FakeDownloader:
    """Stands in for `download_file`: records each call and writes a `uv` archive, or raises `error`."""

    def __init__(self, platform: Platform, error: Optional[Exception] = None) -> None:
        self.platform = platform
        self.error = error
        self.calls: list[tuple[str, Path, str]] = []

    def __call__(self, url: str, target: Path, sha256: str, **kwargs: Any) -> Path:
        self.calls.append((url, target, sha256))
        kwargs['progress'](50, 100)
        if self.error is not None:
            raise self.error
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_uv_archive(target, self.platform)
        return target


class _FakeRunner:
    """Stands in for `run_process`: records each command and its environment, prints one line, and returns
    `exit_codes` by step or 0. A step in `cancel_steps` raises `ProcessCancelledError`."""

    def __init__(self, engine: Callable[[], ComfyCliEngine], plan: Callable[[], InstallPlan],
                 exit_codes: Optional[dict[InstallStepId, int]] = None,
                 cancel_steps: Sequence[InstallStepId] = ()) -> None:
        self._engine = engine
        self._plan = plan
        self.exit_codes = exit_codes or {}
        self.cancel_steps = cancel_steps
        self.steps: list[InstallStepId] = []
        self.envs: list[dict[str, str]] = []

    def __call__(self, args: Sequence[str], env: Mapping[str, str], on_line: Callable[[str], None],
                 is_cancelled: Callable[[], bool]) -> int:
        commands = self._engine().commands(self._plan())
        step = next(step for step, command in commands.items() if command == list(args))
        self.steps.append(step)
        self.envs.append(dict(env))
        on_line(f'output of {step.value}')
        if step in self.cancel_steps:
            raise ProcessCancelledError()
        return self.exit_codes.get(step, 0)


class ComfyCliEngineRunTest(IntraPaintTestCase):
    """Runs installs into a temporary folder with no network and no child processes."""

    manifest: InstallManifest

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.manifest = load_install_manifest()

    def setUp(self) -> None:
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()
        self.target = Path(self._temp_dir.name) / 'ComfyUI-install'
        self.progress: list[InstallProgress] = []
        self.engine = self._engine(Platform.LINUX_X86_64)
        self.plan = self.engine.plan(PROFILES[Platform.LINUX_X86_64], self.target, Accelerator.CPU)

    def tearDown(self) -> None:
        self._temp_dir.cleanup()
        super().tearDown()

    def _engine(self, platform: Platform, download_error: Optional[Exception] = None,
                exit_codes: Optional[dict[InstallStepId, int]] = None,
                cancel_steps: Sequence[InstallStepId] = (), base_env: Optional[dict[str, str]] = None) -> ComfyCliEngine:
        self.downloader = _FakeDownloader(platform, download_error)
        self.runner = _FakeRunner(lambda: self.engine, lambda: self.plan, exit_codes, cancel_steps)
        return ComfyCliEngine(self.manifest, disk_free=lambda _path: PLENTY_OF_SPACE, downloader=self.downloader,
                              process_runner=self.runner, base_env=base_env or {'PATH': '/usr/bin'}, frozen=False)

    def _use(self, platform: Platform, accelerator: Accelerator = Accelerator.CPU, **engine_args: Any) -> None:
        self.engine = self._engine(platform, **engine_args)
        self.plan = self.engine.plan(PROFILES[platform], self.target, accelerator)

    def _run(self, is_cancelled: Callable[[], bool] = lambda: False):
        return self.engine.run(self.plan, self.progress.append, is_cancelled)

    def _write_venv(self, version: str) -> None:
        layout = ComfyCliEngine.layout(self.target)
        python = layout.venv_python(self.plan.platform)
        python.parent.mkdir(parents=True)
        python.write_bytes(b'')
        (layout.venv_dir / 'pyvenv.cfg').write_text(f'home = /x\nversion_info = {version}\n', encoding='utf-8')

    def test_commands_for_each_platform_and_accelerator(self) -> None:
        """Each command uses the extracted `uv` or the venv's Python, the manifest's pins and the accelerator flag."""
        for platform in Platform:
            for accelerator in Accelerator:
                with self.subTest(platform=platform, accelerator=accelerator):
                    self._use(platform, accelerator)
                    layout = ComfyCliEngine.layout(self.target)
                    windows = platform == Platform.WINDOWS_X86_64
                    uv = str(self.target / 'uv' / ('uv.exe' if windows else 'uv'))
                    python = str(self.target / 'venv' / ('Scripts/python.exe' if windows else 'bin/python'))
                    self.assertEqual(str(layout.venv_python(platform)), str(Path(python)))
                    commands = self.engine.commands(self.plan)
                    self.assertEqual(list(commands), PROCESS_STEPS)
                    self.assertEqual(commands[InstallStepId.INSTALL_PYTHON],
                                     [str(Path(uv)), 'venv', '--python', self.manifest.python.version,
                                      '--managed-python', '--seed', '--clear', str(self.target / 'venv')])
                    self.assertEqual(commands[InstallStepId.INSTALL_COMFY_CLI],
                                     [str(Path(uv)), 'pip', 'install', '--python', str(Path(python)),
                                      f'comfy-cli=={self.manifest.comfy_cli.version}'])
                    self.assertEqual(commands[InstallStepId.INSTALL_COMFYUI],
                                     [str(Path(python)), '-m', 'comfy_cli', '--skip-prompt', '--workspace',
                                      str(self.target / 'ComfyUI'), 'install', '--version',
                                      self.manifest.comfyui.version, '--restore', ACCELERATOR_FLAGS[accelerator]])

    def test_accelerator_flags(self) -> None:
        """Each accelerator maps to the comfy-cli 1.29.0 option for it."""
        self.assertEqual(ACCELERATOR_FLAGS, {Accelerator.NVIDIA: '--nvidia', Accelerator.AMD: '--amd',
                                             Accelerator.INTEL_ARC: '--intel-arc',
                                             Accelerator.APPLE_SILICON: '--m-series', Accelerator.CPU: '--cpu'})

    def test_installed_backend(self) -> None:
        """The venv's Python runs the checkout's `main.py`, with `--cpu` only for a CPU install."""
        for accelerator in Accelerator:
            with self.subTest(accelerator=accelerator):
                self._use(Platform.LINUX_X86_64, accelerator)
                backend = self.engine.installed_backend(self.plan)
                self.assertEqual(backend.path, self.target / 'ComfyUI')
                cpu_args = ('--cpu',) if accelerator == Accelerator.CPU else ()
                self.assertEqual(backend.launch_command, (str(self.target / 'venv' / 'bin' / 'python'),
                                                          str(self.target / 'ComfyUI' / 'main.py'), *cpu_args))

    def test_environment(self) -> None:
        """Every `uv` and pip folder is under the target, the venv is named, and redirecting variables are gone."""
        layout = ComfyCliEngine.layout(self.target)
        base = {'PATH': '/usr/bin', 'CONDA_PREFIX': '/conda', 'PYTHONPATH': '/elsewhere', 'UV_PYTHON': '3.10',
                'PIP_USER': '1', 'VIRTUAL_ENV': '/intrapaint/.venv', 'LD_LIBRARY_PATH': '/bundle'}
        env = install_environment(layout, base, frozen=False)
        for name, directory in (('UV_PYTHON_INSTALL_DIR', 'python'), ('UV_CACHE_DIR', 'uv-cache'),
                                ('UV_TOOL_DIR', 'uv-tools'), ('PIP_CACHE_DIR', 'pip-cache'),
                                ('VIRTUAL_ENV', 'venv')):
            self.assertEqual(env[name], str(self.target / directory))
        for name in ('CONDA_PREFIX', 'PYTHONPATH', 'UV_PYTHON', 'PIP_USER'):
            self.assertNotIn(name, env)
        self.assertEqual(env['PATH'], '/usr/bin')
        self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')
        self.assertEqual(env['LD_LIBRARY_PATH'], '/bundle')
        self.assertEqual(base['CONDA_PREFIX'], '/conda')

    def test_bundle_library_path(self) -> None:
        """In a bundle, commands get the library path the bundle replaced, or none."""
        layout = ComfyCliEngine.layout(self.target)
        restored = install_environment(layout, {'LD_LIBRARY_PATH': '/bundle', 'LD_LIBRARY_PATH_ORIG': '/user'}, True)
        self.assertEqual(restored['LD_LIBRARY_PATH'], '/user')
        self.assertNotIn('LD_LIBRARY_PATH_ORIG', restored)
        self.assertNotIn('LD_LIBRARY_PATH', install_environment(layout, {'LD_LIBRARY_PATH': '/bundle'}, True))

    def test_run_success(self) -> None:
        """A run downloads and extracts `uv`, runs each step in order with the install environment, and reports
        progress and output for each step."""
        for platform in Platform:
            with self.subTest(platform=platform):
                self.target = Path(self._temp_dir.name) / platform.value
                self._use(platform)
                self.progress.clear()
                backend = self._run()
                self.assertEqual(backend, self.engine.installed_backend(self.plan))
                build = self.manifest.uv.builds[platform]
                archive = self.target / 'uv' / PurePosixPath(urlsplit(build.url).path).name
                self.assertEqual(self.downloader.calls, [(build.url, archive, build.sha256)])
                uv = ComfyCliEngine.layout(self.target).uv_executable(platform)
                self.assertEqual(uv.read_bytes(), UV_BINARY)
                if os.name != 'nt':
                    self.assertTrue(uv.stat().st_mode & stat.S_IXUSR)
                self.assertEqual(self.runner.steps, PROCESS_STEPS)
                expected_env = install_environment(ComfyCliEngine.layout(self.target), {'PATH': '/usr/bin'}, False)
                self.assertEqual(self.runner.envs, [expected_env] * 3)
                self.assertIn(InstallProgress(InstallStepId.DOWNLOAD_UV, 0.5, None), self.progress)
                for step in [InstallStepId.DOWNLOAD_UV, *PROCESS_STEPS]:
                    self.assertEqual(self.progress.count(InstallProgress(step, 1.0, None)), 1)
                for step in PROCESS_STEPS:
                    self.assertIn(InstallProgress(step, None, f'output of {step.value}'), self.progress)
                self.assertEqual([update.step for update in self.progress],
                                 sorted((update.step for update in self.progress),
                                        key=list(InstallStepId).index))

    def test_checksum_failure(self) -> None:
        """A `uv` download that fails its checksum fails the first step, and nothing runs."""
        self._use(Platform.LINUX_X86_64, download_error=ChecksumMismatchError('bad'))
        with self.assertRaises(InstallError) as context:
            self._run()
        self.assertNotIsInstance(context.exception, InstallCancelledError)
        self.assertEqual(context.exception.step, InstallStepId.DOWNLOAD_UV)
        self.assertEqual(self.runner.steps, [])

    def test_archive_without_uv(self) -> None:
        """An archive without the `uv` binary fails the first step."""
        for platform in (Platform.WINDOWS_X86_64, Platform.LINUX_X86_64):
            with self.subTest(platform=platform):
                archive = Path(self._temp_dir.name) / ('uv.zip' if platform == Platform.WINDOWS_X86_64
                                                       else 'uv-x.tar.gz')
                _write_uv_archive(archive, platform, binary_name='not-uv')
                with self.assertRaises(InstallError) as context:
                    extract_uv(archive, Path(self._temp_dir.name) / 'uv')
                self.assertEqual(context.exception.step, InstallStepId.DOWNLOAD_UV)

    def test_non_zero_exit(self) -> None:
        """A command that fails stops the install at its step."""
        self._use(Platform.LINUX_X86_64, exit_codes={InstallStepId.INSTALL_COMFY_CLI: 2})
        with self.assertRaises(InstallError) as context:
            self._run()
        self.assertEqual(context.exception.step, InstallStepId.INSTALL_COMFY_CLI)
        self.assertIn('exited with code 2', str(context.exception))
        self.assertEqual(self.runner.steps, PROCESS_STEPS[:2])

    def test_command_cannot_start(self) -> None:
        """A command that can't be started fails its step."""
        def missing(*_args: Any) -> int:
            raise FileNotFoundError('no such file')
        self.engine = ComfyCliEngine(self.manifest, disk_free=lambda _path: PLENTY_OF_SPACE,
                                     downloader=self.downloader, process_runner=missing, base_env={}, frozen=False)
        with self.assertRaises(InstallError) as context:
            self._run()
        self.assertEqual(context.exception.step, InstallStepId.INSTALL_PYTHON)

    def test_cancel_during_download(self) -> None:
        """Cancelling the `uv` download cancels the install."""
        self._use(Platform.LINUX_X86_64, download_error=DownloadCancelledError('cancelled'))
        with self.assertRaises(InstallCancelledError) as context:
            self._run()
        self.assertEqual(context.exception.step, InstallStepId.DOWNLOAD_UV)
        self.assertEqual(self.runner.steps, [])

    def test_cancel_during_command(self) -> None:
        """Cancelling a running command cancels the install at its step."""
        self._use(Platform.LINUX_X86_64, cancel_steps=[InstallStepId.INSTALL_COMFYUI])
        with self.assertRaises(InstallCancelledError) as context:
            self._run()
        self.assertEqual(context.exception.step, InstallStepId.INSTALL_COMFYUI)

    def test_cancel_between_steps(self) -> None:
        """A cancel noticed between steps starts no further command."""
        with self.assertRaises(InstallCancelledError) as context:
            self._run(is_cancelled=lambda: bool(self.runner.steps))
        self.assertEqual(context.exception.step, InstallStepId.INSTALL_COMFY_CLI)
        self.assertEqual(self.runner.steps, [InstallStepId.INSTALL_PYTHON])

    def test_rerun_keeps_matching_venv(self) -> None:
        """A rerun skips creating a venv already on the pinned Python, and reinstalls the rest."""
        self._write_venv(self.manifest.python.version)
        self._run()
        self.assertEqual(self.runner.steps, PROCESS_STEPS[1:])
        self.assertIn(InstallProgress(InstallStepId.INSTALL_PYTHON, 1.0, None), self.progress)

    def test_rerun_replaces_other_venv(self) -> None:
        """A venv on another Python is recreated."""
        self._write_venv('3.10.0')
        self._run()
        self.assertEqual(self.runner.steps, PROCESS_STEPS)

    def test_rerun_after_interrupted_clone(self) -> None:
        """A ComfyUI folder without `main.py` is deleted before comfy-cli runs, and a complete one is kept."""
        comfyui = self.target / 'ComfyUI'
        (comfyui / '.git' / 'objects').mkdir(parents=True)
        pack = comfyui / '.git' / 'objects' / 'pack'
        pack.write_bytes(b'')
        pack.chmod(stat.S_IREAD)
        self._run()
        self.assertFalse(comfyui.exists())

        (comfyui / 'models').mkdir(parents=True)
        (comfyui / 'main.py').write_text('', encoding='utf-8')
        self._run()
        self.assertTrue((comfyui / 'models').is_dir())

    def test_venv_python_version(self) -> None:
        """`uv`'s `version_info` and the standard library's `version` are both read, and a missing file is None."""
        venv = Path(self._temp_dir.name) / 'venv'
        self.assertIsNone(venv_python_version(venv))
        venv.mkdir()
        (venv / 'pyvenv.cfg').write_text('home = /x\nversion = 3.12.1\n', encoding='utf-8')
        self.assertEqual(venv_python_version(venv), '3.12.1')
        (venv / 'pyvenv.cfg').write_text('version_info = 3.13.18\nversion = 3.12.1\n', encoding='utf-8')
        self.assertEqual(venv_python_version(venv), '3.13.18')

    def test_rejects_other_engines_plan(self) -> None:
        """A plan from another engine is refused."""
        plan = InstallPlan(**{**self.plan.__dict__, 'engine_id': 'other'})
        with self.assertRaises(ValueError):
            self.engine.run(plan, self.progress.append, lambda: False)
