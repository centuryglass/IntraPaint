"""Tests the cache migrations of saved backend entries: server URLs becoming entries, and removed install keys."""
import json
import os
import tempfile
from typing import Any

from intrapaint.config.cache import Cache
from intrapaint.config.config import CONFIG_VERSION_KEY
from intrapaint.config.saved_backends import load_backends
from test.base_test_case import IntraPaintTestCase

COMFYUI_KEY = 'sd_comfyui_server_url'
WEBUI_KEY = 'sd_webui_server_url'
CURRENT_VERSION = 5


class CacheBackendMigrationTest(IntraPaintTestCase):
    """Version 2 files' server URLs load as saved backends, and version 4 files lose removed install keys."""

    def _load(self, saved: dict[str, Any]) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
        """Loads a cache from `saved`, returning its backends as (kind, name, url) and the file it writes back."""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, 'cache.json')
            with open(path, 'w', encoding='utf-8') as file:
                json.dump(saved, file)
            cache = Cache(path)
            try:
                backends = [(backend.kind, backend.name, backend.url) for backend in load_backends(cache)]
                with open(path, encoding='utf-8') as file:
                    written = json.load(file)
            finally:
                cache.close()
        return backends, written

    def test_url_values(self) -> None:
        """Custom URLs become entries. Defaults, local defaults, empty and missing URLs don't. Both keys go."""
        cases = (
            # (comfyui url, webui url, expected backends)
            ('http://localhost:8188', 'http://localhost:7860', []),
            ('http://127.0.0.1:8188', None, []),
            (None, None, []),
            ('', 'http://localhost:7860', []),
            ('http://192.168.1.20:8188', 'http://localhost:7861',
             [('comfyui', 'ComfyUI on 192.168.1.20', 'http://192.168.1.20:8188'),
              ('webui', 'WebUI on localhost:7861', 'http://localhost:7861')]),
            ('http://localhost:8188', 'https://gpu.example:7860/',
             [('webui', 'WebUI on gpu.example', 'https://gpu.example:7860/')]),
        )
        for comfyui_url, webui_url, expected in cases:
            saved: dict[str, Any] = {CONFIG_VERSION_KEY: 2}
            for key, url in ((COMFYUI_KEY, comfyui_url), (WEBUI_KEY, webui_url)):
                if url is not None:
                    saved[key] = url
            with self.subTest(comfyui=comfyui_url, webui=webui_url):
                backends, written = self._load(saved)
                self.assertEqual(backends, expected)
                self.assertNotIn(COMFYUI_KEY, written)
                self.assertNotIn(WEBUI_KEY, written)
                self.assertEqual(written[CONFIG_VERSION_KEY], CURRENT_VERSION)

    def test_unversioned_file_migrates(self) -> None:
        """A file from before versioning passes through every migration, its pinned URLs included."""
        backends, _ = self._load({COMFYUI_KEY: 'http://box:8188'})
        self.assertEqual(backends, [('comfyui', 'ComfyUI on box', 'http://box:8188')])

    def test_current_version_untouched(self) -> None:
        """A file already at the current version keeps its backends, and stray URL keys don't become entries."""
        stored = [{'id': 'a', 'name': 'Mine', 'kind': 'webui', 'url': 'http://box:7861'}]
        backends, written = self._load({CONFIG_VERSION_KEY: CURRENT_VERSION, Cache.BACKENDS: stored,
                                        COMFYUI_KEY: 'http://other:8188'})
        self.assertEqual(backends, [('webui', 'Mine', 'http://box:7861')])
        self.assertEqual(written[Cache.BACKENDS], stored)

    def test_stop_on_exit_switch_removed(self) -> None:
        """Version 4 files lose each saved install's "Stop on exit" switch, and keep the rest of the entry."""
        install = {'path': '/comfy', 'launch_command': ['python', 'main.py'], 'port': 8188, 'owner': 'user',
                   'start_with_intrapaint': False, 'stop_on_exit': False}
        stored = [{'id': 'a', 'name': 'Mine', 'kind': 'comfyui', 'url': 'http://127.0.0.1:8188', 'install': install},
                  {'id': 'b', 'name': 'Remote', 'kind': 'webui', 'url': 'http://box:7861'}]
        _, written = self._load({CONFIG_VERSION_KEY: 4, Cache.BACKENDS: stored})
        expected_install = {key: value for key, value in install.items() if key != 'stop_on_exit'}
        self.assertEqual(written[Cache.BACKENDS], [{**stored[0], 'install': expected_install}, stored[1]])
        self.assertEqual(written[CONFIG_VERSION_KEY], CURRENT_VERSION)
