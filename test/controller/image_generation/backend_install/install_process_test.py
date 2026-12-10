"""Tests running an installer command as a child process: its output lines, its exit code and cancelling it."""
import os
import sys

from intrapaint.controller.image_generation.backend_install.install_process import ProcessCancelledError, \
    decode_line, run_process
from test.base_test_case import IntraPaintTestCase

READY_LINE = 'ready'


def _python(code: str) -> list[str]:
    """Returns a command that runs `code` in this test's interpreter."""
    return [sys.executable, '-c', code]


class InstallProcessTest(IntraPaintTestCase):
    """Runs short Python child processes, so each test needs no network and no installed tool."""

    def test_lines_and_exit_code(self) -> None:
        """Standard output and error arrive line by line, decoded, and the exit code is returned."""
        lines: list[str] = []
        code = ("import sys\n"
                "print('first')\n"
                "sys.stdout.flush()\n"
                "print('second', file=sys.stderr)\n"
                "sys.stderr.flush()\n"
                "sys.stdout.buffer.write('\\u256d box\\n'.encode('utf-8'))\n"
                "sys.exit(3)\n")
        exit_code = run_process(_python(code), dict(os.environ), lines.append, lambda: False)
        self.assertEqual(exit_code, 3)
        self.assertEqual(lines, ['first', 'second', '╭ box'])

    def test_environment_is_used(self) -> None:
        """The child gets exactly the environment given."""
        lines: list[str] = []
        env = {**os.environ, 'INTRAPAINT_INSTALL_TEST': 'value'}
        run_process(_python("import os; print(os.environ['INTRAPAINT_INSTALL_TEST'])"), env, lines.append,
                    lambda: False)
        self.assertEqual(lines, ['value'])

    def test_cancel_stops_the_child(self) -> None:
        """Once the cancel check returns True, a child that would run for minutes is stopped and the call raises."""
        lines: list[str] = []
        code = f"import time; print('{READY_LINE}', flush=True); time.sleep(600)"
        with self.assertRaises(ProcessCancelledError):
            run_process(_python(code), dict(os.environ), lines.append, lambda: READY_LINE in lines)
        self.assertEqual(lines, [READY_LINE])

    def test_missing_command(self) -> None:
        """A command that doesn't exist raises `OSError`."""
        with self.assertRaises(OSError):
            run_process(['intrapaint-no-such-command'], dict(os.environ), lambda line: None, lambda: False)

    def test_decode_line(self) -> None:
        """Line endings go, a carriage-return progress line keeps its last part, and bad UTF-8 is replaced."""
        self.assertEqual(decode_line(b'plain\r\n'), 'plain')
        self.assertEqual(decode_line(b' 10%\r 50%\r100%\n'), '100%')
        self.assertEqual(decode_line(b'bad \xff\n'), 'bad �')
