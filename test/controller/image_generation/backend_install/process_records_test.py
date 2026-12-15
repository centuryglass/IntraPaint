"""Tests that `ProcessRecords` stops only processes a dead IntraPaint launched, with a fake process table."""
import json
import os
import sys
import tempfile

from intrapaint.controller.image_generation.backend_install.process_records import LeftoverProcess, ProcessRecords, \
    SystemProcessTable
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_managed_processes import FakeProcessTable

FIRST_OWNER = 100
SECOND_OWNER = 101
COMFYUI_PID = 200
PORT = 8188
GRACE = 3.0


class ProcessRecordsTest(IntraPaintTestCase):
    """Records processes, and stops the ones whose IntraPaint is gone."""

    def setUp(self) -> None:
        super().setUp()
        self.temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.table = FakeProcessTable(FIRST_OWNER)
        self.records = ProcessRecords(self.temp_dir.name, self.table)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()
        super().tearDown()

    def _record_files(self) -> list[str]:
        return sorted(os.listdir(self.temp_dir.name))

    def _launch_comfyui(self, pid: int = COMFYUI_PID) -> None:
        self.table.processes[pid] = f'comfyui-{pid}'
        self.records.add(pid, PORT)

    def _next_intrapaint(self) -> ProcessRecords:
        self.table.restart_owner(SECOND_OWNER)
        return ProcessRecords(self.temp_dir.name, self.table)

    def test_add_and_remove_keep_one_file_while_the_process_runs(self) -> None:
        """A launched process has a record until it is removed."""
        self._launch_comfyui()
        self.assertEqual([f'{COMFYUI_PID}.json'], self._record_files())
        self.records.remove(COMFYUI_PID)
        self.assertEqual([], self._record_files())

    def test_add_skips_a_process_that_already_ended(self) -> None:
        """A process that exited before it could be recorded leaves no record."""
        self.records.add(COMFYUI_PID, PORT)
        self.assertEqual([], self._record_files())

    def test_a_dead_intrapaints_process_is_stopped(self) -> None:
        """The next IntraPaint asks the leftover process to exit and deletes its record."""
        self._launch_comfyui()
        stopped = self._next_intrapaint().stop_leftovers(GRACE)
        self.assertEqual([LeftoverProcess(COMFYUI_PID, PORT)], stopped)
        self.assertEqual([(COMFYUI_PID, False)], self.table.signals)
        self.assertNotIn(COMFYUI_PID, self.table.processes)
        self.assertEqual([], self._record_files())

    def test_a_process_that_ignores_the_request_is_killed_after_the_grace_period(self) -> None:
        """A leftover still running after the grace period is killed."""
        self._launch_comfyui()
        self.table.ignores_request.add(COMFYUI_PID)
        stopped = self._next_intrapaint().stop_leftovers(GRACE)
        self.assertEqual([LeftoverProcess(COMFYUI_PID, PORT)], stopped)
        self.assertEqual([(COMFYUI_PID, False), (COMFYUI_PID, True)], self.table.signals)
        self.assertGreaterEqual(self.table.time, GRACE)
        self.assertEqual([], self._record_files())

    def test_a_running_intrapaints_processes_are_left_alone(self) -> None:
        """Processes of the current IntraPaint, or of another one still running, are neither stopped nor forgotten."""
        self._launch_comfyui()
        self.assertEqual([], self.records.stop_leftovers(GRACE))
        self.table.own = SECOND_OWNER
        self.table.processes[SECOND_OWNER] = 'second'
        second = ProcessRecords(self.temp_dir.name, self.table)
        self.assertEqual([], second.stop_leftovers(GRACE))
        self.assertEqual([], self.table.signals)
        self.assertEqual([f'{COMFYUI_PID}.json'], self._record_files())

    def test_a_reused_pid_is_not_stopped(self) -> None:
        """A pid now held by another process only loses its record."""
        self._launch_comfyui()
        self.table.processes[COMFYUI_PID] = 'some other program'
        self.assertEqual([], self._next_intrapaint().stop_leftovers(GRACE))
        self.assertEqual([], self.table.signals)
        self.assertEqual([], self._record_files())

    def test_a_process_that_cannot_be_signalled_keeps_its_record(self) -> None:
        """A leftover that can't be stopped is reported by log and tried again at the next startup."""
        self._launch_comfyui()
        self.table.refuses_signal.add(COMFYUI_PID)
        with self.assertLogs(level='WARNING'):
            self.assertEqual([], self._next_intrapaint().stop_leftovers(GRACE))
        self.assertEqual([f'{COMFYUI_PID}.json'], self._record_files())

    def test_a_malformed_record_is_deleted(self) -> None:
        """A record that can't be read is deleted without stopping anything."""
        with open(os.path.join(self.temp_dir.name, '5.json'), 'w', encoding='utf-8') as record_file:
            json.dump({'pid': 'five'}, record_file)
        with self.assertLogs(level='WARNING'):
            self.assertEqual([], self._next_intrapaint().stop_leftovers(GRACE))
        self.assertEqual([], self.table.signals)
        self.assertEqual([], self._record_files())

    def test_no_records_folder_stops_nothing(self) -> None:
        """Before any process was recorded, there is nothing to stop."""
        self.assertEqual([], ProcessRecords(os.path.join(self.temp_dir.name, 'missing'), self.table)
                         .stop_leftovers(GRACE))


class SystemProcessTableTest(IntraPaintTestCase):
    """Reads process identities from the computer the tests run on."""

    def test_this_process_has_a_stable_identity(self) -> None:
        """A live process's identity is the same on every read."""
        table = SystemProcessTable()
        identity = table.identity(os.getpid())
        self.assertIsNotNone(identity, sys.platform)
        self.assertEqual(identity, table.identity(os.getpid()))

    def test_a_missing_process_has_no_identity(self) -> None:
        """A pid no process holds has no identity."""
        self.assertIsNone(SystemProcessTable().identity(2 ** 31 - 1))
        self.assertIsNone(SystemProcessTable().identity(0))
