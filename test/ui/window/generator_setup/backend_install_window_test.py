"""Tests installing ComfyUI from `GeneratorSetupWindow`: the add page's card, the plan page, and an install's row and
page, with a fake engine, detection run in place and every dialog mocked."""
import sys
from pathlib import Path
from typing import Any, Optional
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.saved_backends import SavedBackend, load_backends
from intrapaint.controller.image_generation.backend_install.backend_installer import InstallOutcome, InstallResult
from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator, InstalledBackend, \
    InstallPlan, InstallProgress, InstallStepId
from intrapaint.controller.image_generation.backend_install.machine_profile import MachineProfile
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_PENDING_KEY, INSTALL_PORT_KEY, PendingInstall, new_install_dict, pending_install
from intrapaint.controller.image_generation.backend_detection import CheckResult
from intrapaint.controller.image_generation.backend_status import BackendState, BackendStatus
from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.ui.window.generator_setup.backend_checks import SETUP_GUIDE_URL
from intrapaint.ui.window.generator_setup.generator_setup_window import GeneratorSetupWindow
from intrapaint.ui.window.generator_setup.install_plan_page import DOWNLOAD_LABEL, FREE_LABEL, InstallPlanPage
from intrapaint.ui.window.generator_setup.install_progress import STEP_FAILURES, STEP_LABELS
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.backend_install.fake_install_engine import GB, NVIDIA_PROFILE, \
    UNSUPPORTED_PROFILE, FakeInstallEngine, fake_fit
from test.ui.window.generator_setup.add_backend_page_test import run_in_place

app = QApplication.instance() or QApplication(sys.argv)

WINDOW_MODULE = 'intrapaint.ui.window.generator_setup.generator_setup_window'
PAGE_MODULE = 'intrapaint.ui.window.generator_setup.add_backend_page'
PLAN_MODULE = 'intrapaint.ui.window.generator_setup.install_plan_page'
ROOT = Path('/installs')


class BackendInstallWindowTest(IntraPaintTestCase):
    """Drives a GeneratorSetupWindow with a fake engine, built without GeneratorManager."""

    def setUp(self) -> None:
        super().setUp()
        self.app_config.set(AppConfig.BACKEND_INSTALL_DIR, str(ROOT))
        self.engine = FakeInstallEngine()
        self.requests: list[tuple[str, InstallPlan]] = []
        self.cancels: list[str] = []
        self.starts: list[str] = []

    def _window(self, backends: tuple[SavedBackend, ...] = (), engines: Optional[list[FakeInstallEngine]] = None,
                profile: MachineProfile = NVIDIA_PROFILE) -> GeneratorSetupWindow:
        """Returns a window whose add page has detected `profile`."""
        self.cache.set(Cache.BACKENDS, [backend.to_json() for backend in backends])
        window = GeneratorSetupWindow(self.cache, [], [], [], run_in_place, self.app_config,
                                      [self.engine] if engines is None else engines)
        window.mark_active_generator(NullGenerator(None, None, self.app_state, self.cache,  # type: ignore[arg-type]
                                                   self.app_config, self.key_config))
        window.install_requested.connect(lambda key, plan: self.requests.append((key, plan)))
        window.cancel_install_requested.connect(self.cancels.append)
        window.start_requested.connect(self.starts.append)
        with patch(f'{PAGE_MODULE}.detect_machine_profile', return_value=profile):
            window.add_page().detect_machine()
        return window

    def _plan_page(self, window: GeneratorSetupWindow) -> InstallPlanPage:
        page = window.plan_page()
        assert page is not None
        return page

    def _install(self, window: GeneratorSetupWindow) -> SavedBackend:
        """Opens the plan page from the add page's card, confirms it, and returns the saved entry."""
        window.show_add_page()
        window.add_page().install_button.click()
        self.assertTrue(window.is_plan_page_shown())
        self._plan_page(window).install_button.click()
        key = self.requests[-1][0]
        return next(backend for backend in load_backends(self.cache) if backend.id == key)

    def _pending_entry(self, port: int = 8188, folder: str = 'comfyui') -> SavedBackend:
        entry = SavedBackend.create('comfyui', f'http://127.0.0.1:{port}')
        entry.install = new_install_dict(PendingInstall(self.engine.engine_id, ROOT / folder, Accelerator.AMD), port)
        return entry

    @staticmethod
    def _strip_texts(window: GeneratorSetupWindow) -> list[str]:
        return [button.text() for button in window.backend_page().strip_buttons()]

    def test_card_follows_offered_engines(self) -> None:
        """The add page offers "Install ComfyUI" only once an engine supports this computer, with its download
        size."""
        cases = (([], NVIDIA_PROFILE, False), ([self.engine], UNSUPPORTED_PROFILE, False),
                 ([self.engine], NVIDIA_PROFILE, True))
        for engines, profile, shown in cases:
            with self.subTest(engines=len(engines), profile=profile.platform):
                window = self._window(engines=engines, profile=profile)
                self.assertEqual(window.add_page().is_install_card_shown(), shown)
        self.assertIn('About 5 GB', window.add_page()._install_text.text())  # pylint: disable=protected-access

    def test_card_hidden_until_profile_known(self) -> None:
        """The card stays hidden while the machine profile is being detected."""
        self.cache.set(Cache.BACKENDS, [])
        window = GeneratorSetupWindow(self.cache, [], [], [], lambda _work, _done: None, self.app_config,
                                      [self.engine])
        window.add_page().detect_machine()
        self.assertFalse(window.add_page().is_install_card_shown())
        window.show_plan_page()
        self.assertFalse(window.is_plan_page_shown())

    def test_plan_page(self) -> None:
        """The plan page shows the next free folder and the detected accelerator, re-plans on a change, and
        "Change..." sets the install root."""
        window = self._window()
        window.add_page().install_button.click()
        page = self._plan_page(window)
        self.assertTrue(window.is_plan_page_shown())
        self.assertEqual(page.location_field.text(), str(ROOT / 'comfyui'))
        self.assertEqual(page.accelerator_combo.currentText(), 'NVIDIA CUDA (detected)')
        self.assertEqual((page.size_text(DOWNLOAD_LABEL), page.size_text(FREE_LABEL)), ('about 5.0 GB', '100.0 GB'))
        page.accelerator_combo.setCurrentIndex(list(Accelerator).index(Accelerator.CPU))
        self.assertEqual(self.engine.plans[-1], (ROOT / 'comfyui', Accelerator.CPU))
        with patch(f'{PLAN_MODULE}.choose_install_root', lambda _parent, _current: '/big-drive'):
            page.change_button.click()
        self.assertEqual(self.app_config.get(AppConfig.BACKEND_INSTALL_DIR), '/big-drive')
        self.assertEqual(self.engine.plans[-1], (Path('/big-drive/comfyui'), Accelerator.CPU))
        with patch(f'{PLAN_MODULE}.choose_install_root', lambda _parent, _current: ''):
            page.change_button.click()
        self.assertEqual(self.app_config.get(AppConfig.BACKEND_INSTALL_DIR), '/big-drive')
        page.back_button.click()
        self.assertTrue(window.is_add_page_shown())

    def test_low_disk_refuses_to_start(self) -> None:
        """Without room on the drive, Install is disabled, says how much space is needed, and saves nothing."""
        self.engine.free_bytes = 2 * GB
        window = self._window()
        window.show_plan_page()
        page = self._plan_page(window)
        self.assertFalse(page.install_button.isEnabled())
        self.assertIn('needs 10.0 GB free', page.message())
        page._confirm()  # pylint: disable=protected-access
        self.assertEqual((self.requests, load_backends(self.cache)), ([], []))

    def test_plan_page_warns_about_hardware(self) -> None:
        """Every verdict but a fine one shows the warning strip, and none disables Install. A re-plan updates it."""
        cases = (((FitLevel.FINE,), ''),
                 ((FitLevel.SLOW, FitReason.CPU), 'Generation will be very slow'),
                 ((FitLevel.NOT_ENOUGH_MEMORY, FitReason.CPU, FitReason.LOW_RAM),
                  'This computer may not have enough memory'),
                 ((FitLevel.FINE,), ''))
        window = self._window()
        window.show_plan_page()
        page = self._plan_page(window)
        for index, (fit, title) in enumerate(cases):
            with self.subTest(fit=fit):
                self.engine.fit = fake_fit(*fit)
                page.accelerator_combo.setCurrentIndex(index + 1)
                self.assertEqual(page.fit_strip.isVisibleTo(page), title != '')
                if title != '':
                    self.assertEqual(page.fit_strip.state_label.text(), title)
                self.assertTrue(page.install_button.isEnabled())

    def test_hardware_warning_with_other_messages(self) -> None:
        """The warning shows along with the not-enough-space message, and hides when planning fails."""
        self.engine.fit = fake_fit(FitLevel.SLOW, FitReason.CPU)
        self.engine.free_bytes = 2 * GB
        window = self._window()
        window.show_plan_page()
        page = self._plan_page(window)
        self.assertTrue(page.fit_strip.isVisibleTo(page))
        self.assertIn('needs 10.0 GB free', page.message())

        def _fail(*_args: Any) -> InstallPlan:
            raise ValueError('no plan')
        with patch.object(self.engine, 'plan', new=_fail):
            page.accelerator_combo.setCurrentIndex(list(Accelerator).index(Accelerator.CPU))
        self.assertFalse(page.fit_strip.isVisibleTo(page))
        self.assertIn('no plan', page.message())

    def test_connect_link_opens_add_page(self) -> None:
        """"Connect to a server instead" shows the add page with the address field focused."""
        self.engine.fit = fake_fit(FitLevel.SLOW, FitReason.CPU)
        window = self._window()
        window.show_plan_page()
        self._plan_page(window).connect_link.linkActivated.emit('#')
        self.assertTrue(window.is_add_page_shown())
        self.assertIs(window.focusWidget(), window.add_page().url_field)

    def test_add_page_puts_install_last_without_enough_memory(self) -> None:
        """Too little memory moves "Install ComfyUI" last in the layout and tab order and says why. A slow verdict
        changes nothing, and a later detection that finds enough memory restores the page."""
        window = self._window()
        page = window.add_page()
        for fit, last in (((FitLevel.SLOW, FitReason.CPU), False),
                          ((FitLevel.NOT_ENOUGH_MEMORY, FitReason.LOW_RAM), True),
                          ((FitLevel.FINE,), False)):
            with self.subTest(fit=fit):
                self.engine.fit = fake_fit(*fit)
                with patch(f'{PAGE_MODULE}.detect_machine_profile', return_value=NVIDIA_PROFILE):
                    page.detect_machine()
                self.assertTrue(page.is_install_card_shown())
                self.assertEqual(page.is_install_card_last(), last)
                self.assertEqual('may not have enough memory' in page.fit_warning(), last)
                tab_order = []
                widget = page.nextInFocusChain()
                while widget is not page:
                    tab_order.append(widget)
                    widget = widget.nextInFocusChain()
                connect_button = page._connect_button  # pylint: disable=protected-access
                expected = [page.url_field, connect_button, page.install_button] if last \
                    else [page.install_button, page.url_field, connect_button]
                self.assertEqual([widget for widget in tab_order if widget in expected], expected)

    def test_install_saves_pending_entry(self) -> None:
        """Install saves a ComfyUI entry with its pending install and no launch command, selects it, and asks to run
        the plan. A second install takes the next folder and port."""
        window = self._window()
        entry = self._install(window)
        assert entry.install is not None
        self.assertNotIn(INSTALL_LAUNCH_COMMAND_KEY, entry.install)
        self.assertEqual(pending_install(entry.install),
                         PendingInstall(self.engine.engine_id, ROOT / 'comfyui', Accelerator.NVIDIA))
        self.assertEqual((entry.name, entry.url), ('ComfyUI', 'http://127.0.0.1:8188'))
        self.assertEqual(window.selected_key, entry.id)
        self.assertEqual(self.requests[-1][1].target_dir, ROOT / 'comfyui')
        second = self._install(window)
        assert second.install is not None
        self.assertEqual((second.name, second.install[INSTALL_PORT_KEY]), ('ComfyUI (comfyui-2)', 8189))

    def test_progress_reaches_row_and_page(self) -> None:
        """A running install shows its step on its row and strip, lists its steps, sends its output to the Log, and
        hides the sections that need a finished install."""
        window = self._window()
        entry = self._install(window)
        window.show_install_started(entry.id)
        window.show_install_progress(entry.id, InstallProgress(InstallStepId.INSTALL_PYTHON, None, None))
        window.show_install_progress(entry.id, InstallProgress(InstallStepId.INSTALL_PYTHON, None, 'Using CPython'))
        row = window.backend_list().row_widget(entry.id)
        self.assertIn('installing, step 2 of 4', row.subtitle.full_text)
        page = window.backend_page()
        self.assertEqual(page.status_text(), ('Installing', f'Step 2 of 4: {STEP_LABELS[InstallStepId.INSTALL_PYTHON]}'))
        self.assertEqual(self._strip_texts(window), ['Cancel'])
        steps = page.install_controls().steps_view
        self.assertTrue(steps.isVisibleTo(window))
        self.assertEqual(steps.step_marks(), ['✓', '●', '○', '○'])
        self.assertTrue(page.log_view().toPlainText().endswith('Using CPython'))
        self.assertFalse(page.address_field().isVisibleTo(window))
        self.assertFalse(page.is_launch_section_shown())
        self.assertFalse(page.models_section().isVisibleTo(window))
        page.strip_buttons()[0].click()
        self.assertEqual(self.cancels, [entry.id])

    def test_hidden_window_keeps_install_state(self) -> None:
        """Progress reported while the window is closed shows when it opens again."""
        window = self._window()
        entry = self._install(window)
        window.show()
        window.hide()
        window.show_install_started(entry.id)
        window.show_install_progress(entry.id, InstallProgress(InstallStepId.INSTALL_COMFYUI, None, 'Resolved'))
        with patch(f'{PAGE_MODULE}.detect_machine_profile', return_value=NVIDIA_PROFILE), \
                patch(f'{WINDOW_MODULE}.probe_backend', return_value=BackendStatus(BackendState.UNREACHABLE)), \
                patch(f'{WINDOW_MODULE}.check_backend', return_value=CheckResult(False)):
            window.show()
        self.assertEqual(window.backend_page().status_text()[0], 'Installing')
        window.hide()

    def test_stopped_install_resumes(self) -> None:
        """A cancelled install, or one an earlier session left, shows Resume, which plans its folder and accelerator
        again."""
        entry = self._pending_entry()
        window = self._window((entry,))
        self.assertEqual(window.backend_page().status_text(),
                         ('Install stopped', 'Resume continues where the install stopped.'))
        self.assertEqual(self._strip_texts(window), ['Resume'])
        self.assertEqual(window.backend_page().install_controls().steps_view.step_marks(), ['\u25cb'] * 4)
        window.backend_page().strip_buttons()[0].click()
        self.assertEqual([(key, plan.target_dir, plan.accelerator) for key, plan in self.requests],
                         [(entry.id, ROOT / 'comfyui', Accelerator.AMD)])
        window.show_install_started(entry.id)
        window.show_install_finished(entry.id, InstallOutcome(InstallResult.CANCELLED, step=InstallStepId.DOWNLOAD_UV))
        self.assertEqual(window.backend_page().status_text()[0], 'Install stopped')

    def test_resume_waits_for_profile(self) -> None:
        """Resume is disabled until the machine profile is known."""
        entry = self._pending_entry()
        self.cache.set(Cache.BACKENDS, [entry.to_json()])
        window = GeneratorSetupWindow(self.cache, [], [], [], lambda _work, _done: None, self.app_config,
                                      [self.engine])
        self.assertFalse(window.backend_page().strip_buttons()[0].isEnabled())

    def test_failure_and_retry(self) -> None:
        """A failure says which step failed with the engine's message, opens the Log, and offers Retry, Change
        location and the guide."""
        entry = self._pending_entry()
        window = self._window((entry,))
        window.show_install_started(entry.id)
        window.show_install_progress(entry.id, InstallProgress(InstallStepId.INSTALL_COMFYUI, None, None))
        window.show_install_finished(entry.id, InstallOutcome(InstallResult.FAILED, step=InstallStepId.INSTALL_COMFYUI,
                                                              message='comfy exited with code 1'))
        self.assertEqual(window.backend_page().status_text(),
                         ('Install failed', f'{STEP_FAILURES[InstallStepId.INSTALL_COMFYUI]}\ncomfy exited with code 1'))
        self.assertEqual(self._strip_texts(window), ['Change location...', 'Manual setup guide', 'Retry'])
        self.assertTrue(window.backend_page().log_section().is_expanded())
        self.assertEqual(window.backend_page().install_controls().steps_view.step_marks(),
                         ['\u2713', '\u2713', '\u2713', '\u2715'])
        opened: list[Any] = []
        with patch(f'{WINDOW_MODULE}.open_url', opened.append):
            window.backend_page().strip_buttons()[1].click()
        self.assertEqual([url.toString() for url in opened], [SETUP_GUIDE_URL])
        window.backend_page().strip_buttons()[2].click()
        self.assertEqual([key for key, _plan in self.requests], [entry.id])

    def test_change_location_updates_entry(self) -> None:
        """Change location opens the plan page for the failed entry, and its Install updates that entry."""
        entry = self._pending_entry()
        window = self._window((entry,))
        window.show_install_finished(entry.id, InstallOutcome(InstallResult.FAILED, step=InstallStepId.DOWNLOAD_UV))
        window.backend_page().strip_buttons()[0].click()
        page = self._plan_page(window)
        self.assertEqual((page.entry_id, page.location_field.text()), (entry.id, str(ROOT / 'comfyui')))
        self.assertEqual(page.accelerator_combo.currentData(), Accelerator.AMD)
        with patch(f'{PLAN_MODULE}.choose_install_root', lambda _parent, _current: '/big-drive'):
            page.change_button.click()
        page.install_button.click()
        backends = load_backends(self.cache)
        self.assertEqual([backend.id for backend in backends], [entry.id])
        self.assertEqual(pending_install(backends[0].install),
                         PendingInstall(self.engine.engine_id, Path('/big-drive/comfyui'), Accelerator.AMD))
        self.assertEqual(self.requests[-1][0], entry.id)
        window.show_plan_page(entry.id)
        page.back_button.click()
        self.assertEqual(window.selected_key, entry.id)

    def test_low_disk_resume_opens_plan(self) -> None:
        """Resume on a drive without room shows the entry's plan page, which says why."""
        self.engine.free_bytes = 0
        entry = self._pending_entry()
        window = self._window((entry,))
        window.backend_page().strip_buttons()[0].click()
        self.assertTrue(window.is_plan_page_shown())
        self.assertEqual(self.requests, [])

    def test_success_starts_install(self) -> None:
        """A finished install gets its launch command, is started, and opens Models without model folders."""
        entry = self._pending_entry(port=8190)
        window = self._window((entry,))
        window.show_install_started(entry.id)
        installed = InstalledBackend(ROOT / 'comfyui' / 'ComfyUI', ('python', 'main.py'))
        window.show_install_finished(entry.id, InstallOutcome(InstallResult.SUCCEEDED, installed))
        saved = load_backends(self.cache)[0]
        assert saved.install is not None
        self.assertNotIn(INSTALL_PENDING_KEY, saved.install)
        self.assertEqual((saved.install[INSTALL_LAUNCH_COMMAND_KEY], saved.install[INSTALL_PORT_KEY]),
                         (['python', 'main.py'], 8190))
        self.assertEqual(self.starts, [entry.id])
        self.assertEqual(window.backend_page().status_text()[0], 'Installed')
        self.assertTrue(window.backend_page().models_section().is_expanded())
        self.assertTrue(window.backend_page().is_launch_section_shown())
        window.show_launch_started(entry.id)
        self.assertEqual(window.backend_page().status_text()[0], 'Starting...')

    def test_remove_cancels_install(self) -> None:
        """Removing an entry whose install runs cancels it, then removes it, keeping its files."""
        window = self._window()
        entry = self._install(window)
        window.show_install_started(entry.id)
        window.backend_page().remove_button().click()
        self.assertEqual(self.cancels, [entry.id])
        self.assertEqual(load_backends(self.cache), [])
        window.show_install_finished(entry.id, InstallOutcome(InstallResult.CANCELLED))
        self.assertIsNone(window._row_states[entry.id].install)  # pylint: disable=protected-access
