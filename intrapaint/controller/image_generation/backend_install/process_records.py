"""Records the ComfyUI processes IntraPaint launches, and stops those a previous IntraPaint left running.

An IntraPaint that crashes or is killed never runs `BackendLauncher.shutdown`, so a ComfyUI it launched keeps running.
That process is broken: its output went to a pipe only the dead IntraPaint read, so its next write raises
`BrokenPipeError`, and every generation fails. `ProcessRecords` writes one file per launched process, and at startup
stops each recorded process whose IntraPaint is gone.

A process is identified by its pid and its start time, so a pid the system has since reused is never stopped.
"""
import json
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Optional, Protocol

from intrapaint.util.shared_constants import DATA_DIR

logger = logging.getLogger(__name__)

PROCESS_RECORDS_DIR = os.path.join(DATA_DIR, 'comfyui_processes')
# How long a leftover process gets to exit after it is asked to, before it is killed:
LEFTOVER_STOP_GRACE_SECONDS = 3.0
# How long to wait for a killed process to end:
LEFTOVER_KILL_WAIT_SECONDS = 2.0
_POLL_SECONDS = 0.1

_PID_KEY = 'pid'
_IDENTITY_KEY = 'identity'
_OWNER_PID_KEY = 'owner_pid'
_OWNER_IDENTITY_KEY = 'owner_identity'
_PORT_KEY = 'port'
_RECORD_SUFFIX = '.json'


class ProcessTable(Protocol):
    """The operating system calls `ProcessRecords` uses. Tests replace them with a fake table."""

    def own_pid(self) -> int:
        """Returns this process's pid."""

    def identity(self, pid: int) -> Optional[str]:
        """Returns a string that differs between any two processes ever given `pid`, or None if no live process has
        it."""

    def end(self, pid: int, force: bool) -> None:
        """Asks a process to exit, or kills it if `force`. Raises `OSError` if it can't be signalled."""

    def sleep(self, seconds: float) -> None:
        """Waits between checks for a process to end."""

    def clock(self) -> float:
        """Returns a monotonic time in seconds."""


class SystemProcessTable:
    """The `ProcessTable` of the computer IntraPaint runs on."""

    def own_pid(self) -> int:
        """Returns this process's pid."""
        return os.getpid()

    def identity(self, pid: int) -> Optional[str]:
        """Returns the process's start time, with the boot id on Linux, or None if no live process has `pid`."""
        if pid <= 0:
            return None
        if sys.platform == 'win32':
            return _windows_identity(pid)
        if sys.platform.startswith('linux'):
            return _linux_identity(pid)
        return _ps_identity(pid)

    def end(self, pid: int, force: bool) -> None:
        """Sends `SIGTERM`, or `SIGKILL` if `force`. On Windows both end the process at once."""
        os.kill(pid, getattr(signal, 'SIGKILL', signal.SIGTERM) if force else signal.SIGTERM)

    def sleep(self, seconds: float) -> None:
        """Waits with `time.sleep`."""
        time.sleep(seconds)

    def clock(self) -> float:
        """Returns `time.monotonic()`."""
        return time.monotonic()


def _linux_identity(pid: int) -> Optional[str]:
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as stat_file:
            stat = stat_file.read()
        with open('/proc/sys/kernel/random/boot_id', encoding='utf-8') as boot_file:
            boot_id = boot_file.read().strip()
    except OSError:
        return None
    # The command name in parentheses may hold spaces. The fields after it start at field 3, the state, and
    # field 22 is the start time in clock ticks since boot:
    fields = stat[stat.rfind(')') + 2:].split()
    if len(fields) < 20 or fields[0] == 'Z':
        return None
    return f'{boot_id}:{fields[19]}'


def _ps_identity(pid: int) -> Optional[str]:
    try:
        result = subprocess.run(['ps', '-o', 'stat=', '-o', 'lstart=', '-p', str(pid)], capture_output=True,
                                text=True, check=False, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    parts = result.stdout.strip().split(None, 1)
    if result.returncode != 0 or len(parts) < 2 or parts[0].startswith('Z'):
        return None
    return parts[1]


def _windows_identity(pid: int) -> Optional[str]:
    # pylint: disable=import-outside-toplevel
    import ctypes
    from ctypes import wintypes
    process_query_limited_information = 0x1000
    still_active = 259
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    try:
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value != still_active:
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(filetime) for filetime in times)):
            return None
        return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


@dataclass(frozen=True)
class LeftoverProcess:
    """A recorded process whose IntraPaint is gone."""
    pid: int
    port: int


class ProcessRecords:
    """One file per ComfyUI process this IntraPaint launched, under `records_dir`.

    `add` runs on the thread that launched the process, and `remove` and `stop_leftovers` on any thread. Each record
    has its own file, so they don't share state.
    """

    def __init__(self, records_dir: str = PROCESS_RECORDS_DIR,
                 process_table: Optional[ProcessTable] = None) -> None:
        self._records_dir = records_dir
        self._table: ProcessTable = SystemProcessTable() if process_table is None else process_table
        self._owner_pid = self._table.own_pid()
        self._owner_identity = self._table.identity(self._owner_pid)

    def add(self, pid: int, port: int) -> None:
        """Records a process this IntraPaint launched. Does nothing if it has already ended."""
        identity = self._table.identity(pid)
        if identity is None or self._owner_identity is None:
            return
        record = {_PID_KEY: pid, _IDENTITY_KEY: identity, _OWNER_PID_KEY: self._owner_pid,
                  _OWNER_IDENTITY_KEY: self._owner_identity, _PORT_KEY: port}
        try:
            os.makedirs(self._records_dir, exist_ok=True)
            with open(self._path(pid), 'w', encoding='utf-8') as record_file:
                json.dump(record, record_file)
        except OSError as err:
            logger.warning(f'Could not record ComfyUI process {pid}, so it is not stopped if IntraPaint crashes: {err}')

    def remove(self, pid: int) -> None:
        """Deletes a process's record, if it has one."""
        try:
            os.remove(self._path(pid))
        except FileNotFoundError:
            pass
        except OSError as err:
            logger.warning(f'Could not delete the record of ComfyUI process {pid}: {err}')

    def stop_leftovers(self, grace_seconds: float = LEFTOVER_STOP_GRACE_SECONDS) -> list[LeftoverProcess]:
        """Stops each recorded process whose IntraPaint is gone, and deletes the records of processes that ended.
        Blocks until they end, killing any still running after `grace_seconds`. Returns the processes it stopped.

        Records of processes another running IntraPaint launched are kept.
        """
        try:
            names = [name for name in os.listdir(self._records_dir) if name.endswith(_RECORD_SUFFIX)]
        except FileNotFoundError:
            return []
        except OSError as err:
            logger.warning(f'Could not read the ComfyUI process records: {err}')
            return []
        leftovers: list[tuple[LeftoverProcess, str]] = []
        for name in sorted(names):
            path = os.path.join(self._records_dir, name)
            record = _read_record(path)
            if record is None:
                logger.warning(f'Deleting a malformed ComfyUI process record: {path}')
                self._delete(path)
                continue
            pid, identity, owner_pid, owner_identity, port = record
            if owner_pid == self._owner_pid and owner_identity == self._owner_identity:
                continue
            if self._table.identity(owner_pid) == owner_identity:
                continue  # Another IntraPaint that is still running launched it.
            if self._table.identity(pid) != identity:
                self._delete(path)
                continue
            leftovers.append((LeftoverProcess(pid, port), identity))
        stopped = []
        for leftover, identity in leftovers:
            logger.warning(f'Stopping ComfyUI process {leftover.pid} on port {leftover.port}, which an IntraPaint '
                           'that has since exited left running')
            if self._end(leftover.pid, identity, grace_seconds):
                stopped.append(leftover)
                self.remove(leftover.pid)
            else:
                logger.warning(f'Could not stop ComfyUI process {leftover.pid} on port {leftover.port}')
        return stopped

    def _end(self, pid: int, identity: str, grace_seconds: float) -> bool:
        """Asks a process to exit, kills it after `grace_seconds`, and returns whether it ended."""
        for force, wait_seconds in ((False, grace_seconds), (True, LEFTOVER_KILL_WAIT_SECONDS)):
            try:
                self._table.end(pid, force)
            except ProcessLookupError:
                return True
            except OSError as err:
                logger.warning(f'Could not signal ComfyUI process {pid}: {err}')
                return False
            deadline = self._table.clock() + wait_seconds
            while self._table.identity(pid) == identity:
                if self._table.clock() >= deadline:
                    break
                self._table.sleep(_POLL_SECONDS)
            else:
                return True
        return False

    def _path(self, pid: int) -> str:
        return os.path.join(self._records_dir, f'{pid}{_RECORD_SUFFIX}')

    @staticmethod
    def _delete(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            pass


def _read_record(path: str) -> Optional[tuple[int, str, int, str, int]]:
    """Returns a record's pid, identity, owner pid, owner identity and port, or None if it is malformed."""
    try:
        with open(path, encoding='utf-8') as record_file:
            record = json.load(record_file)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    values = (record.get(_PID_KEY), record.get(_IDENTITY_KEY), record.get(_OWNER_PID_KEY),
              record.get(_OWNER_IDENTITY_KEY), record.get(_PORT_KEY))
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in values[::2]) \
            or not all(isinstance(value, str) for value in values[1::2]):
        return None
    return values  # type: ignore[return-value]
