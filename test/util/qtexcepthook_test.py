"""Tests that the exception hook logs every exception, shows one dialog at a time and helps report the error."""
import threading
import traceback
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from intrapaint.util.qtexcepthook import NEW_ISSUE_URL, QtExceptHook
from intrapaint.util.shared_constants import LOG_FILE_PATH
from test.base_test_case import IntraPaintTestCase


def _exc_info() -> tuple:
    """Returns exception info for an exception that was never raised, so it has no traceback.

    A raised exception's traceback keeps the frame that raised it alive, and that frame keeps the calling test's frame
    alive. The test holds the hook and its dialog, so the patched `sys.__excepthook__` recording the arguments would
    leave them in a reference cycle.
    """
    return ValueError, ValueError('test error'), None


class QtExceptHookTest(IntraPaintTestCase):
    """Covers re-entrant exceptions raised while the bug dialog is open."""

    def test_nested_exception_does_not_reopen_dialog(self) -> None:
        """An exception raised while the dialog is open is logged and doesn't call exec again."""
        hook = QtExceptHook()
        exec_calls = []

        def _fake_exec() -> int:
            exec_calls.append(hook._dialog.detailedText())  # pylint: disable=protected-access
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
            return 0

        with patch.object(hook._dialog, 'exec', _fake_exec), \
                patch('sys.__excepthook__') as logged:
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
        self.assertEqual(len(exec_calls), 1)
        self.assertEqual(logged.call_count, 2)

    def test_quit_keeps_recovery_copy(self) -> None:
        """Clicking Quit asks the recovery callback to keep the work before quitting."""
        calls: list[str] = []
        hook = QtExceptHook(recovery_cb=lambda: calls.append('recover') or True, recovery_enabled_cb=lambda: True)

        def _click_quit() -> int:
            hook.b_quit.click()
            return 0

        with patch.object(hook._dialog, 'exec', _click_quit), \
                patch('intrapaint.util.qtexcepthook.QApplication.quit', lambda *_: calls.append('quit')), \
                patch('sys.__excepthook__'):
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
        self.assertEqual(['recover', 'quit'], calls)
        self.assertIn('recovered', hook.b_quit.text())

    def test_quit_label_without_recovery(self) -> None:
        """The Quit button warns about lost changes when recovery is unavailable."""
        hook = QtExceptHook(recovery_cb=lambda: False, recovery_enabled_cb=lambda: False)
        with patch.object(hook._dialog, 'exec', return_value=0), patch('sys.__excepthook__'):
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
        self.assertIn('lost', hook.b_quit.text())

    def test_dialog_available_after_close(self) -> None:
        """A new exception after the dialog closes shows it again."""
        hook = QtExceptHook()
        with patch.object(hook._dialog, 'exec', return_value=0) as exec_mock, \
                patch('sys.__excepthook__'):
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
            hook._excepthook(*_exc_info())  # pylint: disable=protected-access
        self.assertEqual(exec_mock.call_count, 2)

    def test_main_thread_exception_logged_with_traceback(self) -> None:
        """An exception on the main thread is logged with its exc_info, so IntraPaint.log gets the traceback."""
        hook = QtExceptHook()
        exc_info = _exc_info()
        with patch.object(hook._dialog, 'exec', return_value=0), patch('sys.__excepthook__'), \
                self.assertLogs('intrapaint.util.qtexcepthook', 'ERROR') as logs:
            hook._excepthook(*exc_info)  # pylint: disable=protected-access
        self.assertEqual(1, len(logs.records))
        self.assertEqual(exc_info, logs.records[0].exc_info)

    def test_worker_thread_exception_logged_and_queued(self) -> None:
        """An exception on a worker thread is logged there and shown through the main thread, not on the worker."""
        hook = QtExceptHook()
        queued: list = []
        exc_info = _exc_info()

        def _worker() -> None:
            hook._excepthook(*exc_info)  # pylint: disable=protected-access

        with patch.object(hook._dialog, 'exec', return_value=0) as exec_mock, patch('sys.__excepthook__'), \
                patch('intrapaint.util.qtexcepthook.run_on_main_thread', queued.append), \
                self.assertLogs('intrapaint.util.qtexcepthook', 'ERROR') as logs:
            thread = threading.Thread(target=_worker)
            thread.start()
            thread.join()
            exec_mock.assert_not_called()
            self.assertEqual(1, len(queued))
            queued[0]()
            exec_mock.assert_called_once()
        self.assertEqual(exc_info, logs.records[0].exc_info)

    def test_report_has_no_locals_and_includes_extra_info(self) -> None:
        """The report is a plain traceback without local variable values, followed by the environment details."""
        hook = QtExceptHook(extra_info_cb=lambda: 'IntraPaint version: test')

        def _raise() -> None:
            secret = 'secret-local-value'  # pylint: disable=unused-variable
            raise ValueError('boom')

        try:
            _raise()
        except ValueError as err:
            report = hook._report_text(type(err), err, err.__traceback__)  # pylint: disable=protected-access
            traceback.clear_frames(err.__traceback__)
            err.__traceback__ = None
        self.assertNotIn('secret-local-value', report)
        self.assertIn('ValueError: boom', report)
        self.assertNotIn('\n\n', report.split('\n\nIntraPaint version')[0])
        self.assertTrue(report.endswith('IntraPaint version: test'))

    def test_open_issue_copies_details_and_opens_prefilled_issue(self) -> None:
        """Open issue on GitHub copies the report and opens a new issue titled with the error, without the traceback."""
        hook = QtExceptHook(extra_info_cb=lambda: 'environment details')
        opened: list[QUrl] = []
        message = 'bad value & more+text\nsecond line'

        def _click_open_issue() -> int:
            hook.b_open_issue.click()
            return 0

        with patch.object(hook._dialog, 'exec', _click_open_issue), patch('sys.__excepthook__'), \
                patch('intrapaint.util.qtexcepthook.QDesktopServices.openUrl', opened.append), \
                patch.object(QApplication, 'applicationVersion', return_value='v9.9.9'):
            hook._excepthook(ValueError, ValueError(message), None)  # pylint: disable=protected-access
        self.assertEqual(QApplication.clipboard().text(), hook._dialog.detailedText())
        self.assertIn('environment details', QApplication.clipboard().text())
        self.assertEqual(1, len(opened))
        url = opened[0].toString(QUrl.ComponentFormattingOption.FullyEncoded)
        self.assertTrue(url.startswith(NEW_ISSUE_URL + '?'))
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(['ValueError: bad value & more+text'], query['title'])
        body = query['body'][0]
        self.assertIn('IntraPaint version: v9.9.9', body)
        self.assertIn('Error: ValueError: bad value & more+text', body)
        self.assertNotIn('second line', body)
        self.assertNotIn('environment details', body)
        self.assertEqual('Details copied', hook.b_copy.text())

    def test_long_error_message_is_shortened_in_url(self) -> None:
        """A long exception message is cut short in the issue title, so the URL stays within GitHub's limits."""
        hook = QtExceptHook()
        with patch.object(hook._dialog, 'exec', return_value=0), patch('sys.__excepthook__'):
            hook._excepthook(ValueError, ValueError('x' * 5000), None)  # pylint: disable=protected-access
        url = hook.new_issue_url().toString(QUrl.ComponentFormattingOption.FullyEncoded)
        title = parse_qs(urlsplit(url).query)['title'][0]
        self.assertLessEqual(len(title), 100)
        self.assertTrue(title.endswith('...'))
        self.assertLess(len(url), 2000)

    def test_dialog_matches_app_dialogs(self) -> None:
        """The dialog uses the app's style, names the log file and links to the issues page."""
        hook = QtExceptHook()
        self.assertTrue(hook._dialog.testOption(QMessageBox.Option.DontUseNativeDialog))
        info = hook._dialog.informativeText()
        self.assertIn('href="https://github.com/centuryglass/IntraPaint/issues"', info)
        self.assertIn(LOG_FILE_PATH.replace('&', '&amp;'), info)

    def test_set_parent_keeps_dialog_a_window(self) -> None:
        """set_parent parents the dialog to the main window without embedding it there."""
        hook = QtExceptHook()
        window = QWidget()
        hook.set_parent(window)
        self.assertIs(window, hook._dialog.parentWidget())
        self.assertTrue(hook._dialog.isWindow())
