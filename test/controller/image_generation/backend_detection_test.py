"""Tests `backend_detection`: listing detection results, checking a saved backend, and saving a chosen result."""
import tempfile
from pathlib import Path
from typing import Optional
from unittest.mock import Mock, patch

from sd_backend_client import BackendKind, DetectedServer, Finding, FindingCode, InstallOwner, ServerError

from intrapaint.config.saved_backends import KIND_COMFYUI, KIND_WEBUI, SavedBackend, load_backends, save_backend
from intrapaint.controller.image_generation.backend_detection import check_backend, entry_environments, \
    entry_install_path, install_url, save_found
from intrapaint.controller.image_generation.backend_install.managed_comfyui import INSTALL_LAUNCH_COMMAND_KEY, \
    INSTALL_OWNER_KEY, INSTALL_PORT_KEY
from test.base_test_case import IntraPaintTestCase
from test.controller.image_generation.detection_fixtures import comfyui_install, forge_install, found, server

MODULE = 'intrapaint.controller.image_generation.backend_detection'


class BackendDetectionTest(IntraPaintTestCase):
    """Covers the functions the backend window calls, with detection results built in place."""

    def test_running_backends_sort_first(self) -> None:
        """Running installs and servers come before installs that aren't running, keeping detection's order."""
        running = comfyui_install('/a')
        running.server = server('http://localhost:8188')
        results = found(forge_install('/b'), running, servers=(server('http://localhost:7860', BackendKind.WEBUI),))
        self.assertEqual([(result.kind, result.url, result.is_running) for result in results],
                         [(KIND_COMFYUI, 'http://localhost:8188', True), (KIND_WEBUI, 'http://localhost:7860', True),
                          (KIND_WEBUI, 'http://127.0.0.1:7860', False)])

    def test_unknown_server_kind(self) -> None:
        """A server that answered as neither kind is listed at a default URL, as that URL's kind, and dropped
        elsewhere."""
        refused = DetectedServer('http://localhost:7860', None, findings=[Finding(FindingCode.API_DISABLED)])
        elsewhere = DetectedServer('http://localhost:9000', None)
        results = found(servers=(refused, elsewhere))
        self.assertEqual([(result.kind, result.url) for result in results], [(KIND_WEBUI, 'http://localhost:7860')])
        self.assertEqual([finding.code for finding in results[0].findings], [FindingCode.API_DISABLED])

    def test_install_url_reads_port(self) -> None:
        """An install's URL uses its `--port`, in either form, or its kind's default port."""
        self.assertEqual(install_url(comfyui_install()), 'http://127.0.0.1:8188')
        self.assertEqual(install_url(comfyui_install(launch_command=['python', 'main.py', '--port', '8190'])),
                         'http://127.0.0.1:8190')
        self.assertEqual(install_url(forge_install(launch_args=['--api', '--port=7870'])), 'http://127.0.0.1:7870')
        self.assertEqual(install_url(forge_install()), 'http://127.0.0.1:7860')

    def test_launchable(self) -> None:
        """Only a ComfyUI install the user set up, with a launch command, is launchable."""
        self.assertTrue(found(comfyui_install())[0].is_launchable)
        self.assertFalse(found(comfyui_install(owner=InstallOwner.STABILITY_MATRIX))[0].is_launchable)
        self.assertFalse(found(forge_install())[0].is_launchable)

    def test_save_running_server(self) -> None:
        """A running server is saved by URL once, except at its kind's local default URL."""
        local, other = found(servers=(server('http://localhost:8188'), server('http://localhost:8190')))
        self.assertEqual(save_found(self.cache, local, ''), 'local:comfyui')
        self.assertEqual(load_backends(self.cache), [])
        key = save_found(self.cache, other, '')
        self.assertEqual(save_found(self.cache, other, ''), key)
        self.assertEqual([(entry.id, entry.url, entry.install) for entry in load_backends(self.cache)],
                         [(key, 'http://localhost:8190', None)])

    def test_save_running_server_reuses_local_entries(self) -> None:
        """A running local server reuses an entry saved for the same port under another local host name, and the
        entry saved at its kind's local default URL."""
        default_entry = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8188')
        other_entry = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8190')
        save_backend(self.cache, default_entry)
        save_backend(self.cache, other_entry)
        local, other = found(servers=(server('http://localhost:8188'), server('http://localhost:8190')))
        self.assertEqual(save_found(self.cache, local, ''), default_entry.id)
        self.assertEqual(save_found(self.cache, other, ''), other_entry.id)
        self.assertEqual(load_backends(self.cache), [default_entry, other_entry])

    def test_save_running_install_reuses_folder_entry(self) -> None:
        """An install saved while stopped is the entry its running server reuses, whatever URL the server is at."""
        install = comfyui_install(launch_command=['python', 'main.py', '--port', '8190'])
        key = save_found(self.cache, found(install)[0], 'name')
        install.server = server('http://localhost:8190')
        running = found(install)[0]
        self.assertTrue(running.is_running)
        self.assertEqual(save_found(self.cache, running, 'name'), key)
        self.assertEqual([entry.id for entry in load_backends(self.cache)], [key])

    def test_save_launchable_install(self) -> None:
        """A launchable ComfyUI is saved with its launch command and port, once per folder."""
        result = found(comfyui_install(launch_command=['python', 'main.py', '--port', '8190']))[0]
        key = save_found(self.cache, result, 'ComfyUI (ComfyUI)')
        self.assertEqual(save_found(self.cache, result, 'Another name'), key)
        entry = load_backends(self.cache)[0]
        assert entry.install is not None
        self.assertEqual((entry.id, entry.name, entry.url), (key, 'ComfyUI (ComfyUI)', 'http://127.0.0.1:8190'))
        self.assertEqual(entry_install_path(entry), '/home/user/ComfyUI')
        self.assertEqual((entry.install[INSTALL_LAUNCH_COMMAND_KEY], entry.install[INSTALL_PORT_KEY],
                          entry.install[INSTALL_OWNER_KEY]), (['python', 'main.py', '--port', '8190'], 8190, 'user'))

    def test_save_install_that_is_not_launched(self) -> None:
        """A WebUI or another app's ComfyUI is saved with only its folder and owner, so it is never launched."""
        for install, owner in ((forge_install(), 'user'),
                               (comfyui_install(owner=InstallOwner.STABILITY_MATRIX), 'stability_matrix')):
            with self.subTest(owner=owner):
                key = save_found(self.cache, found(install)[0], 'name')
                entry = next(entry for entry in load_backends(self.cache) if entry.id == key)
                self.assertEqual(entry.install, {'path': str(install.path), INSTALL_OWNER_KEY: owner})

    def test_check_backend(self) -> None:
        """A check reports whether the URL answered, the install's findings, then the server's, and a missing
        install folder as `ENTRY_POINT_MISSING`."""
        refused = DetectedServer('http://box:7860', None, findings=[Finding(FindingCode.AUTH_REQUIRED)])
        with patch(f'{MODULE}.probe_server', return_value=None):
            result = check_backend('http://box:8188', None)
        self.assertEqual((result.reached, result.findings, result.install), (False, [], None))
        missing = str(Path(self.id()).with_name('missing-install'))
        install = comfyui_install(findings=[Finding(FindingCode.NO_MODELS)])
        with patch(f'{MODULE}.probe_server', return_value=refused), \
                patch(f'{MODULE}.inspect_own_install', side_effect=[None, install]):
            result = check_backend('http://box:7860', missing)
            self.assertEqual([finding.code for finding in result.findings],
                             [FindingCode.ENTRY_POINT_MISSING, FindingCode.AUTH_REQUIRED])
            result = check_backend('http://box:7860', '/home/user/ComfyUI')
        self.assertEqual([finding.code for finding in result.findings],
                         [FindingCode.NO_MODELS, FindingCode.AUTH_REQUIRED])
        self.assertIs(result.install, install)

    def test_check_backend_finds_installed_environment(self) -> None:
        """An install IntraPaint created, whose venv is beside its ComfyUI folder, has its interpreter found through
        `entry_environments`, and gets no `INTERPRETER_UNKNOWN`."""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            comfyui = root / 'ComfyUI'
            (comfyui / 'comfy').mkdir(parents=True)
            (comfyui / 'models' / 'checkpoints').mkdir(parents=True)
            for name in ('main.py', 'nodes.py', 'models/checkpoints/model.safetensors'):
                (comfyui / name).touch()
            venv = root / 'venv'
            for interpreter in ('bin/python3', 'Scripts/python.exe'):
                (venv / interpreter).parent.mkdir(parents=True, exist_ok=True)
                (venv / interpreter).touch()
            (venv / 'pyvenv.cfg').write_text(f'home = {root}\nversion_info = 3.12.8\n', encoding='utf-8')
            for site_packages in ('lib/python3.12/site-packages', 'Lib/site-packages'):
                (venv / site_packages / 'torch-2.5.1+cu124.dist-info').mkdir(parents=True, exist_ok=True)
            entry = SavedBackend('id', 'name', KIND_COMFYUI, 'http://127.0.0.1:8188',
                                 {'path': str(comfyui), INSTALL_LAUNCH_COMMAND_KEY: [str(venv / 'bin' / 'python3'),
                                                                                     str(comfyui / 'main.py')]})
            with patch(f'{MODULE}.probe_server', return_value=None):
                unknown = check_backend(entry.url, str(comfyui))
                result = check_backend(entry.url, str(comfyui), environments=entry_environments(entry))
            self.assertIn(FindingCode.INTERPRETER_UNKNOWN, [finding.code for finding in unknown.findings])
            self.assertEqual(result.findings, [])
            assert result.install is not None and result.install.interpreter is not None
            self.assertEqual(result.install.interpreter.parent.parent, venv)

    def test_entry_environments(self) -> None:
        """An entry's environment is the folder holding its launch interpreter's `bin` or `Scripts` folder, and an
        entry with no launch command, or one starting a bare `python`, has none."""
        def entry(install: Optional[dict]) -> SavedBackend:
            return SavedBackend('id', 'name', KIND_COMFYUI, 'http://127.0.0.1:8188', install)

        posix = str(Path('/', 'apps', 'comfyui', 'venv', 'bin', 'python'))
        windows = str(Path(Path.cwd().anchor, 'apps', 'comfyui', 'venv', 'Scripts', 'python.exe'))
        self.assertEqual(entry_environments(entry({INSTALL_LAUNCH_COMMAND_KEY: [posix, 'main.py']})),
                         [str(Path(posix).parent.parent)])
        self.assertEqual(entry_environments(entry({INSTALL_LAUNCH_COMMAND_KEY: [windows, 'main.py']})),
                         [str(Path(windows).parent.parent)])
        for install in (None, {'path': '/apps/comfyui/ComfyUI'}, {INSTALL_LAUNCH_COMMAND_KEY: ['python', 'main.py']},
                        {INSTALL_LAUNCH_COMMAND_KEY: []}):
            with self.subTest(install=install):
                self.assertEqual(entry_environments(entry(install)), [])

    def test_check_backend_counts_checkpoints(self) -> None:
        """A server that answers reports its checkpoint count, which replaces the install's `NO_MODELS`. A server
        that can't list them, or wants a login, reports no count."""
        install = comfyui_install(findings=[Finding(FindingCode.NO_MODELS)])
        backend = Mock()
        backend.list_checkpoints.return_value = ['a.safetensors', 'b.safetensors']
        with patch(f'{MODULE}.probe_server', return_value=server('http://localhost:8188')), \
                patch(f'{MODULE}.inspect_own_install', return_value=install), \
                patch(f'{MODULE}.connect_to_backend', return_value=backend):
            result = check_backend('http://localhost:8188', '/home/user/ComfyUI')
            self.assertEqual((result.checkpoint_count, result.findings), (2, []))
            backend.list_checkpoints.side_effect = ServerError(500, 'error', '/models/checkpoints', 'GET')
            result = check_backend('http://localhost:8188', '/home/user/ComfyUI')
            self.assertEqual(result.checkpoint_count, None)
            self.assertEqual([finding.code for finding in result.findings], [FindingCode.NO_MODELS])
            result = check_backend('http://localhost:8188', '/home/user/ComfyUI', has_model_folders=True)
            self.assertEqual(result.findings, [])
        refused = DetectedServer('http://box:8188', None, findings=[Finding(FindingCode.AUTH_REQUIRED)])
        with patch(f'{MODULE}.probe_server', return_value=refused), \
                patch(f'{MODULE}.connect_to_backend') as connect:
            self.assertIsNone(check_backend('http://box:8188', None).checkpoint_count)
        connect.assert_not_called()
