"""Tests `ManagedComfyUI`'s signals and wait results with a fake library runner, the backend install config, and the
`install` keys of an unfinished install."""
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Optional, Sequence
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication
from sd_backend_client import BackendLaunchError, BackendTimeoutError, LaunchCancelledError, ManagedState

from intrapaint.config.application_config import AppConfig, BACKEND_INSTALL_DIR_NAME
from intrapaint.controller.image_generation.backend_install import managed_comfyui
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstalledBackend
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_OWNER_KEY, INSTALL_PATH_KEY, INSTALL_PENDING_KEY, INSTALL_PORT_KEY, INSTALL_START_WITH_APP_KEY, \
    InstallOwner, ManagedComfyUI, PendingInstall, WaitResult, completed_install, install_dict, new_install_dict, \
    next_install_dir, next_install_port, pending_install
from intrapaint.controller.image_generation.backend_install.process_records import ProcessRecords
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.shared_constants import DATA_DIR, PROJECT_DIR
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import FakeProcessTable

INSTALL_PATH = '/opt/ComfyUI'
LAUNCH_COMMAND = ['/opt/ComfyUI/venv/bin/python', '/opt/ComfyUI/main.py', '--lowvram']
PORT = 8189
OWNER_PID = 10
RECORDED_PID = 4242
URL = f'http://127.0.0.1:{PORT}'


class _FakeRunner:
    """Stands in for the library's `ManagedComfyUI`: tests script what each blocking call does."""

    def __init__(self, launch_command: list[str], cwd: str, port: int,
                 on_log: Callable[[str], None], on_state: Callable[[ManagedState], None],
                 extra_model_paths_configs: Sequence[str] = (),
                 process_factory: Optional[Callable[[list[str], str, dict[str, str]], Any]] = None) -> None:
        self.arguments = (list(launch_command), cwd, port)
        self.process_factory = process_factory
        self.extra_model_paths_configs = list(extra_model_paths_configs)
        self.on_log = on_log
        self.on_state = on_state
        self.url = URL
        # Factories, so a raised error's traceback doesn't keep a finished task alive through the runner:
        self.start_error: Optional[Callable[[], Exception]] = None
        self.wait_error: Optional[Callable[[], Exception]] = None
        self.started = 0
        self.stop_grace: list[float] = []
        self.wait_calls: list[tuple[float, Optional[threading.Event]]] = []

    def start(self) -> None:
        """Raise `start_error`, or launch through `process_factory` if given and report `STARTING`."""
        self.started += 1
        if self.start_error is not None:
            raise self.start_error()
        if self.process_factory is not None:
            self.process_factory(list(self.arguments[0]), self.arguments[1], {})
        self.on_state(ManagedState.STARTING)

    def wait_until_ready(self, timeout: float = 0.0, cancel: Optional[threading.Event] = None) -> None:
        """Raise `wait_error`, raise as the library does once `cancel` is set, or report `READY`."""
        self.wait_calls.append((timeout, cancel))
        if cancel is not None and cancel.is_set():
            raise LaunchCancelledError('cancelled')
        if self.wait_error is not None:
            raise self.wait_error()
        self.on_state(ManagedState.READY)

    def stop(self, grace_seconds: float = 0.0) -> None:
        """Record the grace period."""
        self.stop_grace.append(grace_seconds)

    def run_on_thread(self, action: Callable[[], None]) -> None:
        """Run `action` on a plain `threading.Thread`, as the library's reader thread would, and join it."""
        thread = threading.Thread(target=action)
        thread.start()
        thread.join()


class ManagedComfyUITest(IntraPaintTestCase):
    """Drives `ManagedComfyUI` through every result without a server or a process."""

    def setUp(self) -> None:
        super().setUp()
        self.runners: list[_FakeRunner] = []
        self.started_tasks: list[AsyncTask] = []
        self.queued: list[Callable[[], None]] = []
        self.queued_from: list[threading.Thread] = []
        self.states: list[ManagedState] = []
        self.results: list[tuple[WaitResult, str]] = []
        self.log_lines: list[str] = []
        self.emit_threads: list[QThread] = []
        self.managed = ManagedComfyUI(LAUNCH_COMMAND, INSTALL_PATH, PORT, runner_factory=self._create_runner,
                                      stop_grace_seconds=2.0)
        self.managed.state_signal.connect(self._record_state)
        self.managed.wait_result_signal.connect(self._record_result)
        self.managed.log_signal.connect(self._record_log)
        # Tasks and main-thread handoffs are queued, so each test runs them in the order it chooses:
        self._patches = [patch.object(AsyncTask, 'start', lambda task: self.started_tasks.append(task)),
                         patch.object(managed_comfyui, 'run_on_main_thread', self._queue)]
        for active_patch in self._patches:
            active_patch.start()

    def tearDown(self) -> None:
        for active_patch in self._patches:
            active_patch.stop()
        self.managed.deleteLater()
        self.managed = None  # type: ignore[assignment]
        self.runners.clear()
        self.started_tasks.clear()
        self.queued.clear()
        super().tearDown()

    def _create_runner(self, launch_command: list[str], cwd: str, port: int, **callbacks: Any) -> _FakeRunner:
        runner = _FakeRunner(launch_command, cwd, port, **callbacks)
        self.runners.append(runner)
        return runner

    def _queue(self, fn: Callable[[], None]) -> None:
        self.queued.append(fn)
        self.queued_from.append(threading.current_thread())

    def _record_state(self, state: ManagedState) -> None:
        self.states.append(state)
        self.emit_threads.append(QThread.currentThread())

    def _record_result(self, result: WaitResult, message: str) -> None:
        self.results.append((result, message))
        self.emit_threads.append(QThread.currentThread())

    def _record_log(self, line: str) -> None:
        self.log_lines.append(line)
        self.emit_threads.append(QThread.currentThread())

    @property
    def runner(self) -> _FakeRunner:
        """The runner `self.managed` wraps."""
        return self.runners[-1]

    def _deliver_queued(self) -> None:
        """Run the callbacks handed to the main thread, as the event loop would."""
        while self.queued:
            self.queued.pop(0)()

    def _run_task(self) -> None:
        """Run the one queued task on this thread, then deliver the runner's handoffs to the main thread."""
        self.assertEqual(len(self.started_tasks), 1)
        self.started_tasks.pop().run()
        self._deliver_queued()

    def _assert_emitted_on_main_thread(self) -> None:
        main_thread = QApplication.instance().thread()
        self.assertTrue(len(self.emit_threads) > 0)
        for thread in self.emit_threads:
            self.assertIs(thread, main_thread)

    def test_runner_receives_install(self) -> None:
        """The runner gets the launch command, the install folder as working directory, and the port."""
        self.assertEqual(self.runner.arguments, (LAUNCH_COMMAND, INSTALL_PATH, PORT))
        self.assertEqual(self.managed.url, URL)
        self.assertEqual(self.managed.state, ManagedState.STOPPED)

    def test_callbacks_from_reader_thread_emit_on_main_thread(self) -> None:
        """Log lines and an exit reported on another thread are emitted only once handed to the main thread."""
        self.runner.run_on_thread(lambda: (self.runner.on_log('Starting server'),
                                           self.runner.on_state(ManagedState.CRASHED)))
        self.assertEqual(self.log_lines, [])
        self.assertEqual(self.states, [])
        self.assertTrue(all(thread is not threading.main_thread() for thread in self.queued_from))
        self._deliver_queued()
        self.assertEqual(self.log_lines, ['Starting server'])
        self.assertEqual(self.states, [ManagedState.CRASHED])
        self.assertEqual(self.managed.state, ManagedState.CRASHED)
        self._assert_emitted_on_main_thread()

    def test_start_then_ready(self) -> None:
        """`start` launches and waits in a task, moving through `STARTING` to `READY` before the result."""
        self.managed.start(timeout_seconds=30)
        self.assertTrue(self.managed.is_waiting)
        self._run_task()
        self.assertEqual(self.runner.started, 1)
        self.assertEqual(self.runner.wait_calls[0][0], 30)
        self.assertEqual(self.states, [ManagedState.STARTING, ManagedState.READY])
        self.assertEqual(self.results, [(WaitResult.READY, '')])
        self.assertFalse(self.managed.is_waiting)
        self._assert_emitted_on_main_thread()

    def test_start_while_running_or_waiting_does_nothing(self) -> None:
        """A second `start` queues no task while one is waiting or the process runs."""
        self.managed.start()
        self.managed.start()
        self.assertEqual(len(self.started_tasks), 1)
        self._run_task()
        self.managed.start()
        self.assertEqual(self.started_tasks, [])

    def test_launch_error_fails(self) -> None:
        """A process that exits before serving, or another server on the port, ends the wait with `FAILED`."""
        self.runner.wait_error = lambda: BackendLaunchError('exited with code 1', 1, ['Traceback'])
        self.managed.start()
        self._run_task()
        self.assertEqual(self.results, [(WaitResult.FAILED, 'exited with code 1')])
        self.runner.run_on_thread(lambda: self.runner.on_state(ManagedState.CRASHED))
        self._deliver_queued()
        self.runner.start_error = lambda: BackendLaunchError('already running', None, [])
        self.managed.start()
        self._run_task()
        self.assertEqual(self.results[-1], (WaitResult.FAILED, 'already running'))

    def test_timeout_leaves_process_running(self) -> None:
        """A timeout reports `TIMED_OUT`, and `wait_until_ready` waits again without relaunching."""
        self.runner.wait_error = lambda: BackendTimeoutError('did not start serving')
        self.managed.start()
        self._run_task()
        self.assertEqual(self.results, [(WaitResult.TIMED_OUT, 'did not start serving')])
        self.assertEqual(self.managed.state, ManagedState.STARTING)
        self.runner.wait_error = None
        self.managed.wait_until_ready(timeout_seconds=5)
        self._run_task()
        self.assertEqual(self.runner.started, 1)
        self.assertEqual(self.results[-1], (WaitResult.READY, ''))
        self.assertEqual(self.managed.state, ManagedState.READY)

    def test_wait_until_ready_answers_at_once_when_not_starting(self) -> None:
        """Waiting on a stopped process fails at once, and on a ready one succeeds at once, with no task."""
        self.managed.wait_until_ready()
        self.assertEqual(self.results[0][0], WaitResult.FAILED)
        self.managed.set_state(ManagedState.READY)
        self.managed.wait_until_ready()
        self.assertEqual(self.results[1], (WaitResult.READY, ''))
        self.assertEqual(self.started_tasks, [])

    def test_cancel_wait(self) -> None:
        """`cancel_wait` ends the wait with `CANCELLED` and leaves the process running."""
        self.managed.start()
        self.managed.cancel_wait()
        self._run_task()
        self.assertEqual(self.results[0][0], WaitResult.CANCELLED)
        self.assertEqual(self.runner.stop_grace, [])
        self.assertEqual(self.managed.state, ManagedState.STARTING)

    def test_stop_during_start_stops_launched_process(self) -> None:
        """A stop requested before `start` launches cancels the wait, and the launch task stops the process."""
        self.managed.start()
        launch_task = self.started_tasks.pop()
        self.managed.stop()
        stop_task = self.started_tasks.pop()
        stop_task.run()
        launch_task.run()
        self._deliver_queued()
        self.assertEqual(self.runner.stop_grace, [2.0, 2.0])
        self.assertEqual(self.results[0][0], WaitResult.CANCELLED)
        self.assertFalse(self.managed.is_waiting)

    def test_stop_when_idle_does_nothing(self) -> None:
        """`stop` on a process that isn't running queues no task."""
        self.managed.stop()
        self.assertEqual(self.started_tasks, [])

    def test_stop_blocking_stops_on_main_thread(self) -> None:
        """`stop_blocking` calls the runner's blocking stop directly, with the quit grace period."""
        self.managed.set_state(ManagedState.READY)
        self.managed.stop_blocking(grace_seconds=1.5)
        self.assertEqual(self.runner.stop_grace, [1.5])
        self.assertEqual(self.started_tasks, [])

    def _recording_managed(self, records_dir: str) -> ManagedComfyUI:
        """Returns a `ManagedComfyUI` that records its processes in `records_dir`, launching each as pid
        `RECORDED_PID` in a fake process table."""
        table = FakeProcessTable(OWNER_PID)

        def _launch(command: list[str], cwd: str, env: dict[str, str]) -> SimpleNamespace:
            del command, cwd, env
            table.processes[RECORDED_PID] = 'comfyui'
            return SimpleNamespace(pid=RECORDED_PID)
        popen_patch = patch.object(managed_comfyui, '_library_popen', _launch)
        popen_patch.start()
        self.addCleanup(popen_patch.stop)
        managed = ManagedComfyUI(LAUNCH_COMMAND, INSTALL_PATH, PORT, runner_factory=self._create_runner,
                                 process_records=ProcessRecords(records_dir, table))
        self.addCleanup(managed.deleteLater)
        return managed

    def test_launched_process_is_recorded_until_it_ends(self) -> None:
        """A process launched with records has a record from launch until it exits."""
        with tempfile.TemporaryDirectory() as records_dir:
            managed = self._recording_managed(records_dir)
            managed.start()
            self._run_task()
            self.assertEqual(os.listdir(records_dir), [f'{RECORDED_PID}.json'])
            self.runner.on_state(ManagedState.CRASHED)
            self._deliver_queued()
            self.assertEqual(os.listdir(records_dir), [])

    def test_stop_blocking_deletes_the_record(self) -> None:
        """Stopping at quit deletes the record without waiting for the state change to reach the main thread."""
        with tempfile.TemporaryDirectory() as records_dir:
            managed = self._recording_managed(records_dir)
            managed.start()
            self._run_task()
            managed.stop_blocking()
            self.assertEqual(os.listdir(records_dir), [])

    def test_stale_result_is_ignored(self) -> None:
        """A task's result arriving after the instance moved to another task is not emitted."""
        self.managed.start()
        old_task = self.started_tasks.pop()
        self.managed._release_launch()  # pylint: disable=protected-access
        self.managed.start()
        old_task.run()
        self.assertEqual(self.results, [])
        self._run_task()
        self.assertEqual(len(self.results), 1)

    def test_from_install_round_trip(self) -> None:
        """`install_dict` builds an entry `from_install` loads, and a malformed entry loads as `None`."""
        install = install_dict(INSTALL_PATH, LAUNCH_COMMAND, PORT, InstallOwner.INTRAPAINT)
        self.assertEqual(install['owner'], 'intrapaint')
        with patch.object(managed_comfyui, 'LibraryManagedComfyUI', self._create_runner):
            loaded = ManagedComfyUI.from_install(install, runner_factory=self._create_runner,
                                                 extra_model_paths_configs=['/data/paths.yaml'])
            self.assertIsNotNone(loaded)
            self.assertEqual(self.runner.arguments, (LAUNCH_COMMAND, INSTALL_PATH, PORT))
            self.assertEqual(self.runner.extra_model_paths_configs, ['/data/paths.yaml'])
            for broken in ({**install, 'port': '8189'}, {**install, 'launch_command': 'python main.py'},
                           {key: value for key, value in install.items() if key != 'path'}):
                with self.assertLogs(managed_comfyui.logger, 'WARNING'):
                    self.assertIsNone(ManagedComfyUI.from_install(broken))
        assert loaded is not None
        loaded.deleteLater()

    def test_from_install_uses_library_runner(self) -> None:
        """Without a test runner, `from_install` wraps the library's `ManagedComfyUI` and rejects a bad port."""
        install = install_dict(INSTALL_PATH, LAUNCH_COMMAND, PORT, InstallOwner.USER)
        loaded = ManagedComfyUI.from_install(install)
        assert loaded is not None
        self.assertEqual(loaded.url, URL)
        loaded.deleteLater()
        with self.assertLogs(managed_comfyui.logger, 'WARNING'):
            self.assertIsNone(ManagedComfyUI.from_install({**install, 'port': 0}))


class BackendInstallDirConfigTest(IntraPaintTestCase):
    """Tests the `AppConfig.BACKEND_INSTALL_DIR` default and that a chosen folder is saved and reloaded."""

    def setUp(self) -> None:
        super().setUp()
        self.temp_dir = tempfile.mkdtemp()
        self.json_path = os.path.join(self.temp_dir, 'config.json')

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        super().tearDown()

    def test_default_is_in_data_dir(self) -> None:
        """A new config defaults to a folder in `DATA_DIR`, never under `PROJECT_DIR`, without creating it."""
        config = AppConfig(self.json_path)
        try:
            install_dir = config.get(AppConfig.BACKEND_INSTALL_DIR)
        finally:
            config.close()
        self.assertEqual(install_dir, os.path.join(DATA_DIR, BACKEND_INSTALL_DIR_NAME))
        self.assertFalse(os.path.abspath(install_dir).startswith(os.path.abspath(PROJECT_DIR) + os.sep))
        self.assertFalse(os.path.exists(install_dir))

    def test_round_trip(self) -> None:
        """A chosen folder is saved and loads again."""
        config = AppConfig(self.json_path)
        chosen = os.path.join(self.temp_dir, 'backends')
        config.set(AppConfig.BACKEND_INSTALL_DIR, chosen)
        config.save_pending_changes()
        config.close()
        reloaded = AppConfig(self.json_path)
        try:
            self.assertEqual(reloaded.get(AppConfig.BACKEND_INSTALL_DIR), chosen)
        finally:
            reloaded.close()


class PendingInstallTest(IntraPaintTestCase):
    """Tests the `install` keys of an unfinished install, and the folder and port a new install takes."""

    def test_pending_round_trip(self) -> None:
        """A new install's dict records its folder, port and owner, and no launch command, and its pending install
        reads back."""
        pending = PendingInstall('comfy-cli', Path('/installs/comfyui'), Accelerator.AMD)
        install = new_install_dict(pending, 8190)
        self.assertNotIn(INSTALL_LAUNCH_COMMAND_KEY, install)
        self.assertEqual((install[INSTALL_PATH_KEY], install[INSTALL_PORT_KEY], install[INSTALL_OWNER_KEY]),
                         (str(Path('/installs/comfyui')), 8190, InstallOwner.INTRAPAINT.value))
        self.assertEqual(pending_install(install), pending)
        self.assertIsNone(pending_install({INSTALL_PATH_KEY: '/opt/ComfyUI'}))
        self.assertIsNone(pending_install(None))

    def test_malformed_pending_is_skipped(self) -> None:
        """A pending install with a missing or unknown value reads as none, with a warning."""
        for value in ('comfy-cli', {'engine': 'comfy-cli', 'target': '/x'},
                      {'engine': 'comfy-cli', 'target': '/x', 'accelerator': 'quantum'}):
            with self.subTest(value=value), self.assertLogs(managed_comfyui.logger, 'WARNING'):
                self.assertIsNone(pending_install({INSTALL_PENDING_KEY: value}))

    def test_starter_model_round_trip(self) -> None:
        """The starter model's ID reads back, and is left out of the stored dict when there is none."""
        for model_id in ('dreamshaper-8-lcm', None):
            with self.subTest(model_id=model_id):
                pending = PendingInstall('comfy-cli', Path('/installs/comfyui'), Accelerator.CPU, model_id)
                install = new_install_dict(pending, 8190)
                self.assertEqual('starter_model' in install[INSTALL_PENDING_KEY], model_id is not None)
                self.assertEqual(pending_install(install), pending)

    def test_malformed_starter_model_keeps_pending(self) -> None:
        """A starter model that isn't a non-empty string reads as none, with a warning, and the install stays
        pending."""
        pending = PendingInstall('comfy-cli', Path('/installs/comfyui'), Accelerator.CPU)
        for value in ('', 3, ['dreamshaper-8-lcm']):
            install = new_install_dict(pending, 8190)
            install[INSTALL_PENDING_KEY]['starter_model'] = value
            with self.subTest(value=value), self.assertLogs(managed_comfyui.logger, 'WARNING'):
                self.assertEqual(pending_install(install), pending)

    def test_completed_install(self) -> None:
        """A finished install gets `install_dict`'s keys, keeps its port, switches and model folders, and drops its
        pending install."""
        install = new_install_dict(PendingInstall('comfy-cli', Path('/installs/comfyui'), Accelerator.CPU), 8190)
        install[INSTALL_START_WITH_APP_KEY] = False
        install['model_folders'] = [{'path': '/models'}]
        installed = InstalledBackend(Path('/installs/comfyui/ComfyUI'), ('python', 'main.py', '--cpu'))
        completed = completed_install(install, installed)
        expected = install_dict(str(installed.path), installed.launch_command, 8190, InstallOwner.INTRAPAINT,
                                start_with_app=False)
        expected['model_folders'] = [{'path': '/models'}]
        self.assertEqual(completed, expected)

    def test_next_install_dir(self) -> None:
        """A new install takes `comfyui`, or the next numbered folder no saved install uses or lies inside."""
        root = Path('/installs')
        self.assertEqual(next_install_dir([], root), root / 'comfyui')
        installs = [install_dict(str(root / 'comfyui' / 'ComfyUI'), ['python'], 8188, InstallOwner.INTRAPAINT),
                    new_install_dict(PendingInstall('comfy-cli', root / 'comfyui-2', Accelerator.CPU), 8189),
                    {INSTALL_PATH_KEY: '/elsewhere/comfyui-3'}]
        self.assertEqual(next_install_dir(installs, root), root / 'comfyui-3')

    def test_next_install_port(self) -> None:
        """A new install takes 8188, or the next port no saved install uses."""
        self.assertEqual(next_install_port([]), 8188)
        self.assertEqual(next_install_port([{INSTALL_PORT_KEY: 8188}, {INSTALL_PORT_KEY: 8189},
                                            {INSTALL_PORT_KEY: 8191}]), 8190)
