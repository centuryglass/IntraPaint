"""Tests `BackendLauncher` with fake processes: launch results, stopping, restarting, and what quitting stops."""
from sd_backend_client import BackendLaunchError, BackendTimeoutError

from intrapaint.config.saved_backends import KIND_WEBUI, SavedBackend
from intrapaint.controller.image_generation.backend_install.backend_launcher import BackendLauncher, LOG_TAIL_LINES
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_EXTRA_ARGS_KEY, \
    INSTALL_OWNER_KEY, INSTALL_PATH_KEY, INSTALL_STOP_ON_EXIT_KEY, WaitResult
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import FakeManagedProcesses, \
    launchable_entry


class BackendLauncherTest(IntraPaintTestCase):
    """Drives `BackendLauncher` through each launch result without a process or a wait."""

    def setUp(self) -> None:
        super().setUp()
        self.processes = FakeManagedProcesses()
        self.processes.start()
        self.launcher = BackendLauncher(managed_factory=self.processes.factory)
        self.started: list[str] = []
        self.finished: list[tuple[str, WaitResult, str, list]] = []
        self.lines: list[tuple[str, str]] = []
        self.launcher.launch_started.connect(self.started.append)
        self.launcher.launch_finished.connect(self._record_finished)
        self.launcher.log_line.connect(self._record_line)
        self.running: list[tuple[str, bool]] = []
        self.launcher.running_changed.connect(self._record_running)

    def tearDown(self) -> None:
        self.processes.stop()
        self.launcher.deleteLater()
        self.launcher = None  # type: ignore[assignment]
        super().tearDown()

    def _record_finished(self, entry_id: str, result: WaitResult, message: str, log_tail: list) -> None:
        self.finished.append((entry_id, result, message, log_tail))

    def _record_line(self, entry_id: str, line: str) -> None:
        self.lines.append((entry_id, line))

    def _record_running(self, entry_id: str, running: bool) -> None:
        self.running.append((entry_id, running))

    def test_launch_ready(self) -> None:
        """A launch reports its start, its output, then one `READY` result."""
        entry = launchable_entry('first', 8189)
        self.assertTrue(self.launcher.launch(entry))
        self.processes.runners['first'].output.append('Starting server')
        self.assertTrue(self.launcher.is_starting(entry.id))
        self.assertFalse(self.launcher.launch(entry))
        self.processes.run_tasks()
        self.assertEqual(self.started, [entry.id])
        self.assertEqual(self.lines, [(entry.id, 'Starting server')])
        self.assertEqual(self.finished, [(entry.id, WaitResult.READY, '', ['Starting server'])])
        self.assertFalse(self.launcher.is_starting(entry.id))
        self.assertTrue(self.launcher.is_running(entry.id))

    def test_failed_launch_reports_message_and_tail(self) -> None:
        """A failed launch carries the library's message and the last output lines."""
        entry = launchable_entry('first', 8189)
        self.launcher.launch(entry)
        runner = self.processes.runners['first']
        runner.output.extend(f'line {i}' for i in range(LOG_TAIL_LINES + 3))
        runner.wait_error = lambda: BackendLaunchError('exited with code 1', 1, [])
        self.processes.run_tasks()
        self.assertEqual(self.finished, [(entry.id, WaitResult.FAILED, 'exited with code 1',
                                          [f'line {i}' for i in range(3, LOG_TAIL_LINES + 3)])])
        self.assertEqual(len(self.launcher.output(entry.id)), LOG_TAIL_LINES + 3)

    def test_timeout_stops_process(self) -> None:
        """A launch that times out is reported and its process is stopped."""
        entry = launchable_entry('first', 8189)
        self.launcher.launch(entry)
        runner = self.processes.runners['first']
        runner.wait_error = lambda: BackendTimeoutError('not ready after 300 s')
        self.processes.run_tasks()
        self.assertEqual([result[1] for result in self.finished], [WaitResult.TIMED_OUT])
        self.assertEqual(runner.stopped, 1)
        self.assertFalse(self.launcher.is_running(entry.id))

    def test_stop_others_keeps_one(self) -> None:
        """`stop_others` stops every started process but the named one, and a launch in progress ends cancelled."""
        first, second, third = (launchable_entry(name, port) for name, port in (('first', 8189), ('second', 8190),
                                                                                ('third', 8191)))
        for entry in (first, second):
            self.launcher.launch(entry)
        self.processes.run_tasks()
        self.launcher.launch(third)
        self.launcher.stop_others(first.id)
        self.processes.run_tasks()
        runners = self.processes.runners
        self.assertEqual([runners[name].stopped > 0 for name in ('first', 'second', 'third')], [False, True, True])
        self.assertEqual(self.finished[-1][:2], (third.id, WaitResult.CANCELLED))
        self.assertTrue(self.launcher.is_running(first.id))
        self.assertFalse(self.launcher.is_running(second.id))

    def test_shutdown_stops_only_stop_on_exit(self) -> None:
        """Quitting stops started processes whose install has "Stop on exit" on, and leaves the rest running."""
        stops = launchable_entry('stops', 8189)
        stays = launchable_entry('stays', 8190, stop_on_exit=False)
        idle = launchable_entry('idle', 8191)
        for entry in (stops, stays):
            self.launcher.launch(entry)
        self.processes.run_tasks()
        self.assertTrue(self.launcher.is_launchable(idle))
        self.launcher.shutdown()
        runners = self.processes.runners
        self.assertEqual((runners['stops'].stopped, runners['stays'].stopped, runners['idle'].stopped), (1, 0, 0))

    def test_not_launchable(self) -> None:
        """Entries without an install, of another kind, with a malformed install, or with an install that records
        only its folder aren't launched."""
        webui = launchable_entry('webui', 8189)
        webui.kind = KIND_WEBUI
        malformed = launchable_entry('malformed', 8190)
        assert malformed.install is not None
        malformed.install['port'] = 'not a port'
        plain = SavedBackend.create(webui.kind, 'http://box:7860')
        folder_only = launchable_entry('folder_only', 8191)
        folder_only.install = {INSTALL_PATH_KEY: '/comfyui', INSTALL_OWNER_KEY: 'stability_matrix'}
        for entry in (webui, malformed, plain, folder_only):
            with self.subTest(entry=entry.name):
                self.assertFalse(self.launcher.is_launchable(entry))
                self.assertFalse(self.launcher.launch(entry))
        self.assertEqual(self.started, [])

    def test_start_with_app_switch(self) -> None:
        """"Start with IntraPaint" is on unless stored as off, and off for an entry with no install."""
        self.assertTrue(BackendLauncher.starts_with_app(launchable_entry('on', 8189)))
        self.assertFalse(BackendLauncher.starts_with_app(launchable_entry('off', 8189, start_with_app=False)))
        missing = launchable_entry('missing', 8189)
        assert missing.install is not None
        del missing.install['start_with_intrapaint']
        self.assertTrue(BackendLauncher.starts_with_app(missing))
        self.assertFalse(BackendLauncher.starts_with_app(SavedBackend.create(KIND_WEBUI, 'http://box:7860')))

    def test_extra_args_follow_launch_command(self) -> None:
        """Extra arguments are passed after the launch command, and a malformed value is ignored."""
        entry = launchable_entry('first', 8189)
        assert entry.install is not None
        entry.install[INSTALL_EXTRA_ARGS_KEY] = ['--lowvram']
        self.launcher.launch(entry)
        self.assertEqual(self.processes.runners['first'].launch_command, ['python', 'main.py', '--lowvram'])
        malformed = launchable_entry('malformed', 8190)
        assert malformed.install is not None
        malformed.install[INSTALL_EXTRA_ARGS_KEY] = '--lowvram'
        with self.assertLogs(level='WARNING'):
            self.launcher.launch(malformed)
        self.assertEqual(self.processes.runners['malformed'].launch_command, ['python', 'main.py'])

    def test_running_changed(self) -> None:
        """`running_changed` reports a process starting to run and stopping, once each."""
        entry = launchable_entry('first', 8189)
        self.launcher.launch(entry)
        self.processes.run_tasks()
        self.launcher.stop(entry.id)
        self.processes.run_tasks()
        self.assertEqual(self.running, [(entry.id, True), (entry.id, False)])

    def test_restart_applies_new_launch_settings(self) -> None:
        """A changed launch setting needs a restart, which stops the process and launches it with the new
        settings."""
        entry = launchable_entry('first', 8189)
        self.assertFalse(self.launcher.restart(entry))
        self.launcher.launch(entry)
        self.processes.run_tasks()
        first_runner = self.processes.runners['first']
        assert entry.install is not None
        entry.install = {**entry.install, INSTALL_EXTRA_ARGS_KEY: ['--cpu']}
        self.assertTrue(self.launcher.needs_restart(entry))
        self.assertTrue(self.launcher.restart(entry))
        self.processes.run_tasks()
        self.assertEqual(first_runner.stopped, 1)
        self.assertEqual(self.processes.runners['first'].launch_command, ['python', 'main.py', '--cpu'])
        self.assertEqual(self.started, [entry.id, entry.id])
        self.assertEqual([result[1] for result in self.finished], [WaitResult.READY, WaitResult.READY])
        self.assertTrue(self.launcher.is_running(entry.id))
        self.assertFalse(self.launcher.needs_restart(entry))

    def test_stop_cancels_restart(self) -> None:
        """Stopping a process that is restarting leaves it stopped."""
        entry = launchable_entry('first', 8189)
        self.launcher.launch(entry)
        self.processes.run_tasks()
        self.launcher.restart(entry)
        self.launcher.stop(entry.id)
        self.processes.run_tasks()
        self.assertEqual(self.started, [entry.id])
        self.assertFalse(self.launcher.is_running(entry.id))

    def test_switch_changes_while_running(self) -> None:
        """Changing a switch needs no restart, and turning "Stop on exit" off while running leaves the process running
        at quit."""
        entry = launchable_entry('first', 8189)
        self.launcher.launch(entry)
        self.processes.run_tasks()
        assert entry.install is not None
        entry.install = {**entry.install, INSTALL_STOP_ON_EXIT_KEY: False}
        self.assertFalse(self.launcher.needs_restart(entry))
        self.launcher.update_install(entry)
        self.launcher.shutdown()
        self.assertEqual(self.processes.runners['first'].stopped, 0)
