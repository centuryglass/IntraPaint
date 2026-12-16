"""Tests `backend_checks`: every finding's wording and action, the check for a URL where nothing answers, and order."""
import sys
import tempfile

from PySide6.QtWidgets import QApplication
from sd_backend_client import Finding, FindingCode

from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.ui.window.generator_setup.backend_checks import (CheckAction, CheckState, FINDING_HINTS,
                                                                 SETUP_GUIDE_URL, ChecksView, api_line, build_checks,
                                                                 finding_check)
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.detection_fixtures import comfyui_install

app = QApplication.instance() or QApplication(sys.argv)

# Details each code's finding carries, so hints that format them have values:
DETAILS = {'path': '/missing/main.py', 'environment': '/venv', 'home': '/usr/bin', 'version': '3.9',
           'expected': '>=3.10', 'torch_version': '2.5.0+cpu', 'arguments': '--listen', 'url': 'http://box:7860'}


class BackendChecksTest(IntraPaintTestCase):
    """Checks built from findings and check results, without a window."""

    def test_every_finding_code_has_a_hint(self) -> None:
        """Each `FindingCode` has a title and a sentence with no unfilled fields."""
        for code in FindingCode:
            with self.subTest(code=code):
                self.assertIn(code, FINDING_HINTS)
                check = finding_check(Finding(code, DETAILS), self.id())
                self.assertNotEqual(check.title, '')
                self.assertNotEqual(check.detail, '')
                self.assertNotIn('{', check.detail)

    def test_finding_actions(self) -> None:
        """A turned-off API copies the launch line, CPU-only PyTorch links the guide, and folder actions open a
        folder only when it exists."""
        copy = finding_check(Finding(FindingCode.API_DISABLED, {'arguments': '--listen'}), None)
        self.assertEqual(copy.actions, ((CheckAction.COPY_LINE, api_line('--listen')),))
        guide = finding_check(Finding(FindingCode.CPU_ONLY_TORCH, {'torch_version': '2.5.0+cpu'}))
        self.assertEqual(guide.actions, ((CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL),))
        self.assertEqual(finding_check(Finding(FindingCode.TORCH_MISSING), '/no/such/folder').actions, ())
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(finding_check(Finding(FindingCode.TORCH_MISSING), folder).actions,
                             ((CheckAction.OPEN_FOLDER, folder),))

    def test_api_line(self) -> None:
        """The copied line keeps known arguments, and is only `--api` when they are unknown or redacted."""
        self.assertEqual(api_line('--listen --port 7861', 'win32'), 'set COMMANDLINE_ARGS=--listen --port 7861 --api')
        self.assertEqual(api_line('--listen', 'linux'), 'export COMMANDLINE_ARGS="--listen --api"')
        self.assertEqual(api_line('', 'linux'), '--api')
        self.assertEqual(api_line('--api-auth <redacted>', 'win32'), '--api')

    def test_unreachable_remote_asks_about_listen(self) -> None:
        """Nothing answering on another computer asks about --listen, and on this one says to start the backend."""
        remote = build_checks(CheckResult(False), 'http://box:8188', 'box:8188', 'ComfyUI')
        self.assertEqual(remote[0].title, 'Nothing answers at box:8188')
        self.assertIn('--listen', remote[0].detail)
        self.assertEqual(remote[0].actions, ((CheckAction.RETRY, 'http://box:8188'),))
        local = build_checks(CheckResult(False), 'http://127.0.0.1:8190', '127.0.0.1:8190', 'ComfyUI')
        self.assertNotIn('--listen', local[0].detail)

    def test_unreachable_installs(self) -> None:
        """A launchable install only needs using, a WebUI needs starting by hand, and another app's install needs
        starting from that app."""
        result = CheckResult(False)
        launchable = build_checks(result, 'http://127.0.0.1:8188', '', 'ComfyUI', '/comfyui', launchable=True)
        self.assertEqual([(check.state, check.title) for check in launchable],
                         [(CheckState.INFO, "ComfyUI isn't running")])
        webui = build_checks(result, 'http://127.0.0.1:7860', '', 'Forge', '/forge', is_webui=True)
        self.assertIn("doesn't start Forge", webui[0].detail)
        owned = build_checks(result, 'http://127.0.0.1:8188', '', 'ComfyUI', '/sm/ComfyUI', owner='stability_matrix')
        self.assertEqual(owned[0].detail, 'Start it from Stability Matrix, then Retry.')

    def test_order_and_passing_checks(self) -> None:
        """Failures come first, and passing checks show only beside a failure or warning."""
        install = comfyui_install()
        healthy = build_checks(CheckResult(True, [], install), 'http://127.0.0.1:8188', '', 'ComfyUI', '/comfyui')
        self.assertEqual(healthy, [])
        result = CheckResult(True, [Finding(FindingCode.NO_MODELS), Finding(FindingCode.API_DISABLED)], install)
        checks = build_checks(result, 'http://127.0.0.1:8188', '', 'ComfyUI', '/comfyui')
        self.assertEqual([(check.state, check.title) for check in checks],
                         [(CheckState.FAILED, 'The API is turned off'), (CheckState.WARNING, 'No checkpoints found'),
                          (CheckState.PASSED, "The install's files are in place"),
                          (CheckState.PASSED, 'PyTorch is installed with GPU support')])

    def test_checkpoint_count(self) -> None:
        """No checkpoints is a warning that opens a launchable install's Models section, or another install's models
        folder. A count passes, and shows only beside a failure."""
        with tempfile.TemporaryDirectory() as install_path:
            empty = CheckResult(True, [], comfyui_install(), checkpoint_count=0)
            launchable = build_checks(empty, 'http://127.0.0.1:8188', '', 'ComfyUI', install_path, launchable=True)
            self.assertEqual([(check.state, check.title, check.actions) for check in launchable],
                             [(CheckState.WARNING, 'No checkpoints found',
                               ((CheckAction.SHOW_MODELS, ''), (CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL))),
                              (CheckState.PASSED, 'The server answers', ()),
                              (CheckState.PASSED, "The install's files are in place", ()),
                              (CheckState.PASSED, 'PyTorch is installed with GPU support', ())])
            other = build_checks(empty, 'http://127.0.0.1:8188', '', 'ComfyUI', install_path)
            self.assertEqual(other[0].actions, ((CheckAction.OPEN_FOLDER, install_path),
                                                (CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL)))
        remote = build_checks(CheckResult(True, checkpoint_count=0), 'http://box:8188', '', 'ComfyUI')
        self.assertEqual(remote[0].actions, ((CheckAction.OPEN_GUIDE, SETUP_GUIDE_URL),))
        self.assertEqual(build_checks(CheckResult(True, checkpoint_count=3), 'http://box:8188', '', 'ComfyUI'), [])
        failing = build_checks(CheckResult(True, [Finding(FindingCode.CPU_ONLY_TORCH)], checkpoint_count=3),
                               'http://box:8188', '', 'ComfyUI')
        self.assertIn((CheckState.PASSED, '3 checkpoints found'),
                      [(check.state, check.title) for check in failing])

    def test_view_reports_actions(self) -> None:
        """A check's button reports its action and value."""
        view = ChecksView()
        triggered: list[tuple[CheckAction, str]] = []
        view.action_triggered.connect(lambda action, value: triggered.append((action, value)))
        view.set_checks(build_checks(CheckResult(False), 'http://box:8188', 'box:8188', 'ComfyUI'))
        self.assertEqual([button.text() for button in view.action_buttons()], ['Retry'])
        view.action_buttons()[0].click()
        self.assertEqual(triggered, [(CheckAction.RETRY, 'http://box:8188')])
