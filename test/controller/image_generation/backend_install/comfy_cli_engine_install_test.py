"""Installs ComfyUI for real with `ComfyCliEngine` and the bundled manifest, then launches it and checks that it serves.

Every test here is marked `backend_install`, so it runs only with `pytest --backend-install`. The tests download
several GB from GitHub and PyPI, and `.github/workflows/backend-install.yml` runs them on each platform the manifest
pins a `uv` build for. They build for the CPU, so no runner needs a GPU, and download no model.
"""
import json
import os
import socket
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from sd_backend_client import ManagedState

from intrapaint.controller.image_generation.backend_install.comfy_cli_engine import ComfyCliEngine
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstalledBackend, \
    InstallError, InstallPlan, InstallProgress, InstallStepId
from intrapaint.controller.image_generation.backend_install.install_manifest import InstallManifest, \
    load_install_manifest
from intrapaint.controller.image_generation.backend_install.machine_profile import Platform, detect_machine_profile
from intrapaint.controller.image_generation.backend_install.managed_comfyui import InstallOwner, ManagedComfyUI, \
    WaitResult, install_dict
from test.base_test_case import IntraPaintTestCase

READY_TIMEOUT_SECONDS = 600.0
# How long past the library's own timeout the test waits for `wait_result_signal` before failing:
RESULT_SIGNAL_MARGIN_SECONDS = 60.0
STOP_GRACE_SECONDS = 10.0
HTTP_TIMEOUT_SECONDS = 30.0
# A node every ComfyUI release defines, so its presence in `/object_info` shows the built-in nodes loaded:
BUILT_IN_NODE = 'KSampler'
# Output lines shown when a step fails:
LOG_TAIL_LINES = 80


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def _get_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:
        return json.load(response)


def _print_garbage_diagnostic() -> None:
    """TEMPORARY: prints what the cycles the test made so far hold (qt_cycles saves them in gc.garbage)."""
    import gc
    import types
    from collections import Counter
    gc.collect()
    kinds: Counter[str] = Counter()
    for obj in gc.garbage:
        if isinstance(obj, types.FrameType):
            print(f'CYCLE FRAME {obj.f_code.co_qualname} {obj.f_code.co_filename}:{obj.f_lineno}', flush=True)
        elif isinstance(obj, BaseException):
            print(_printable(f'CYCLE EXCEPTION {type(obj).__module__}.{type(obj).__qualname__}: {obj}'), flush=True)
        elif isinstance(obj, types.TracebackType):
            kinds['traceback'] += 1
        else:
            kinds[f'{type(obj).__module__}.{type(obj).__qualname__}'] += 1
    print(f'CYCLE OBJECTS {len(gc.garbage)}: {kinds.most_common(40)}', flush=True)


def _printable(text: str) -> str:
    """Returns `text` with characters stdout's encoding can't hold replaced, such as comfy-cli's box drawing on a
    Windows console's cp1252."""
    encoding = sys.stdout.encoding or 'utf-8'
    return text.encode(encoding, errors='replace').decode(encoding)


class _ProgressLog:
    """Records an install's progress: the steps that finished, in order, and every line of output."""

    def __init__(self) -> None:
        self.finished_steps: list[InstallStepId] = []
        self.lines: list[str] = []

    def __call__(self, progress: InstallProgress) -> None:
        if progress.line is not None:
            self.lines.append(progress.line)
            print(_printable(f'[{progress.step.value}] {progress.line}'), flush=True)
        # A download's last chunk reports 1.0 before its step does:
        if progress.fraction == 1.0 and progress.step not in self.finished_steps:
            self.finished_steps.append(progress.step)

    def tail(self) -> str:
        """Returns the last lines of output, for a failure message."""
        return '\n'.join(self.lines[-LOG_TAIL_LINES:])


@pytest.mark.backend_install
class ComfyCliEngineInstallTest(IntraPaintTestCase):
    """Runs the real comfy-cli install on this computer, building for the CPU."""

    def setUp(self) -> None:
        super().setUp()
        self.manifest = load_install_manifest()
        profile = detect_machine_profile()
        self.assertIsNotNone(profile.platform, f'No install platform for {profile.os} {profile.arch}')
        self.platform: Platform = profile.platform  # type: ignore[assignment]
        self.assertIn(self.platform, self.manifest.uv.builds, f'The manifest pins no uv build for {self.platform}')
        self.profile = profile
        temp_dir = tempfile.TemporaryDirectory(prefix='intrapaint-backend-install-', ignore_cleanup_errors=True)
        self.addCleanup(temp_dir.cleanup)
        self.temp_dir = Path(temp_dir.name)

    def _engine(self, manifest: InstallManifest) -> ComfyCliEngine:
        """Returns an engine with the real downloader and process runner. On Linux, comfy-cli's `config.ini` goes in
        the temporary directory, so a developer's own comfy-cli settings stay untouched."""
        env = dict(os.environ)
        if sys.platform.startswith('linux'):
            env['XDG_CONFIG_HOME'] = str(self.temp_dir / 'config')
        return ComfyCliEngine(manifest, base_env=env)

    def _run(self, engine: ComfyCliEngine, plan: InstallPlan) -> tuple[InstalledBackend, _ProgressLog]:
        log = _ProgressLog()
        try:
            installed = engine.run(plan, log, lambda: False)
        except InstallError as err:
            self.fail(f'{err.step.value} failed: {err}\nLast output:\n{log.tail()}')
        return installed, log

    def _launch(self, installed: InstalledBackend) -> None:
        """Starts the install from the `install` dict a saved backend entry would hold, and checks that it serves."""
        managed = ManagedComfyUI.from_install(install_dict(str(installed.path), installed.launch_command,
                                                           _free_port(), InstallOwner.INTRAPAINT))
        assert managed is not None
        output: list[str] = []
        managed.log_signal.connect(output.append)
        self.addCleanup(managed.stop_blocking, STOP_GRACE_SECONDS)

        loop = QEventLoop()
        results: list[tuple[WaitResult, str]] = []

        def record(result: WaitResult, message: str) -> None:
            results.append((result, message))
            loop.quit()
        guard = QTimer()
        guard.setSingleShot(True)
        guard.timeout.connect(loop.quit)
        managed.wait_result_signal.connect(record)
        try:
            managed.start(READY_TIMEOUT_SECONDS)
            guard.start(int((READY_TIMEOUT_SECONDS + RESULT_SIGNAL_MARGIN_SECONDS) * 1000))
            loop.exec()
        finally:
            guard.stop()
            guard.timeout.disconnect(loop.quit)
            managed.wait_result_signal.disconnect(record)
            managed.log_signal.disconnect(output.append)

        output_tail = '\n'.join(output[-LOG_TAIL_LINES:])
        self.assertEqual(len(results), 1, f'ComfyUI never reported a result. Last output:\n{output_tail}')
        result, message = results[0]
        self.assertEqual(result, WaitResult.READY, f'{message}\nLast output:\n{output_tail}')
        self.assertEqual(managed.state, ManagedState.READY)

        stats = _get_json(f'{managed.url}/system_stats')
        self.assertEqual(stats['system']['comfyui_version'], self.manifest.comfyui.version)
        self.assertIn(BUILT_IN_NODE, _get_json(f'{managed.url}/object_info'))
        _print_garbage_diagnostic()  # TEMPORARY: find the Windows-only _LaunchTask cycle

    def test_install_rerun_and_launch(self) -> None:
        """Installs ComfyUI, reruns the same plan over the finished install, and launches the result."""
        engine = self._engine(self.manifest)
        plan = engine.plan(self.profile, self.temp_dir / 'install', Accelerator.CPU)

        installed, log = self._run(engine, plan)
        self.assertEqual(log.finished_steps, list(InstallStepId))
        self.assertEqual(installed, engine.installed_backend(plan))
        self.assertTrue((installed.path / 'main.py').is_file())

        rerun, log = self._run(engine, plan)
        self.assertEqual(log.finished_steps, list(InstallStepId))
        self.assertEqual(rerun, installed)

        self._launch(installed)

    def test_missing_uv_download_fails_its_step(self) -> None:
        """A manifest whose `uv` URL is gone fails the download step, before anything else runs."""
        build = self.manifest.uv.builds[self.platform]
        missing_url = build.url.rsplit('/', 1)[0] + '/uv-missing-from-this-release.tar.gz'
        builds = {**self.manifest.uv.builds, self.platform: build.model_copy(update={'url': missing_url})}
        manifest = self.manifest.model_copy(update={'uv': self.manifest.uv.model_copy(update={'builds': builds})})
        engine = self._engine(manifest)
        plan = engine.plan(self.profile, self.temp_dir / 'install', Accelerator.CPU)

        with self.assertRaises(InstallError) as context:
            engine.run(plan, _ProgressLog(), lambda: False)
        self.assertEqual(context.exception.step, InstallStepId.DOWNLOAD_UV)
        self.assertFalse((self.temp_dir / 'install' / 'venv').exists())
