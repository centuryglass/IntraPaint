"""Runs one installer command as a child process, streaming its output and stopping its process tree on cancel.

Installer commands start their own children (comfy-cli runs pip and git), so cancelling stops the child's process
group on Linux and macOS and its process tree on Windows, never just the child. `run_process` blocks, so callers run it
in an `AsyncTask`.
"""
import os
import queue
import signal
import subprocess
import threading
from typing import IO, Callable, Mapping, Optional, Sequence

# How often `run_process` checks for cancellation while the child prints nothing:
POLL_SECONDS = 0.1
# How long a cancelled child's process group gets to exit after SIGTERM before SIGKILL:
STOP_GRACE_SECONDS = 5.0

ProcessRunner = Callable[[Sequence[str], Mapping[str, str], Callable[[str], None], Callable[[], bool]], int]
"""Takes the command, the environment, a callback for each output line and a cancel check, and returns the exit
code. `run_process` is the default; tests inject a fake."""


class ProcessCancelledError(Exception):
    """The cancel check returned True, and the child's process tree has been stopped."""


def run_process(args: Sequence[str], env: Mapping[str, str], on_line: Callable[[str], None],
                is_cancelled: Callable[[], bool]) -> int:
    """Runs `args` with exactly `env`, and returns its exit code once it exits.

    - Standard error is merged into standard output, and standard input is empty.
    - `on_line` receives each output line, decoded as UTF-8 without its line ending, on the calling thread.
    - `is_cancelled` is checked on the calling thread after each line, and at least every `POLL_SECONDS`. Once it
      returns True, the child's process tree is stopped and `ProcessCancelledError` is raised.

    Raises `OSError` if the command can't be started.
    """
    if os.name == 'nt':
        # No console window for children of a windowless IntraPaint, and a group taskkill can stop as one:
        platform_kwargs = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    else:
        platform_kwargs = {'start_new_session': True}
    with subprocess.Popen(list(args), env=dict(env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, **platform_kwargs) as process:  # type: ignore[call-overload]
        assert process.stdout is not None
        lines: queue.Queue[Optional[bytes]] = queue.Queue()
        reader = threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True)
        reader.start()
        try:
            while True:
                if is_cancelled():
                    _stop_tree(process)
                    raise ProcessCancelledError(f'Cancelled {args[0]}')
                try:
                    line = lines.get(timeout=POLL_SECONDS)
                except queue.Empty:
                    continue
                if line is None:
                    break
                on_line(decode_line(line))
            return process.wait()
        finally:
            if process.poll() is None:
                _stop_tree(process)
            reader.join(STOP_GRACE_SECONDS)


def decode_line(line: bytes) -> str:
    """Returns one raw output line as text, without its line ending, keeping only what follows its last carriage
    return, as a terminal would show it."""
    text = line.decode('utf-8', errors='replace').rstrip('\r\n')
    return text.rsplit('\r', 1)[-1]


def _read_lines(stream: IO[bytes], lines: 'queue.Queue[Optional[bytes]]') -> None:
    """Queues each line of `stream`, then None at its end. Runs on the reader thread."""
    try:
        for line in iter(stream.readline, b''):
            lines.put(line)
    except (OSError, ValueError):
        pass  # The stream was closed after a cancel.
    finally:
        lines.put(None)


def _stop_tree(process: subprocess.Popen) -> None:
    """Stops `process` and every process it started, blocking until `process` has exited."""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False,
                       creationflags=subprocess.CREATE_NO_WINDOW)  # type: ignore[attr-defined]
        process.wait()
        return
    for group_signal, grace in ((signal.SIGTERM, STOP_GRACE_SECONDS), (signal.SIGKILL, None)):
        try:
            os.killpg(process.pid, group_signal)
        except ProcessLookupError:
            pass  # Every process in the group has exited.
        try:
            process.wait(grace)
            return
        except subprocess.TimeoutExpired:
            continue
