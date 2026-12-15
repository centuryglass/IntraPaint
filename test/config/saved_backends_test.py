"""Tests the saved backend model: parsing stored entries, naming them, and which URLs are saved."""
from intrapaint.config.saved_backends import BackendTarget, KIND_COMFYUI, KIND_WEBUI, \
    SavedBackend, default_name, find_by_url, is_local_default_url, load_backends, local_default_entry, \
    parse_backends, remove_backend, save_backend, target_for_active_id
from test.base_test_case import IntraPaintTestCase


class SavedBackendTest(IntraPaintTestCase):
    """Tests `SavedBackend` and the helpers around it."""

    def test_round_trip_keeps_unknown_fields(self) -> None:
        """An entry reads back as it was stored, including fields this version doesn't know."""
        stored = {'id': 'a', 'name': 'ComfyUI on box', 'kind': KIND_COMFYUI, 'url': 'http://box:8188',
                  'install': {'path': '/opt/comfy'}, 'future_field': [1, 2]}
        backend = SavedBackend.from_json(stored)
        assert backend is not None
        self.assertEqual(backend.install, {'path': '/opt/comfy'})
        self.assertEqual(backend.to_json(), stored)

    def test_malformed_entries_dropped(self) -> None:
        """Entries missing a field, with an unknown kind, or not objects are dropped with a warning."""
        good = {'id': 'a', 'name': 'n', 'kind': KIND_WEBUI, 'url': 'http://box:7861'}
        stored = [good, 'text', {'id': 'b', 'name': 'n', 'kind': KIND_WEBUI},
                  {'id': 'c', 'name': 'n', 'kind': 'other', 'url': 'http://x'},
                  {'id': 'd', 'name': 'n', 'kind': KIND_WEBUI, 'url': 'http://x', 'install': 'path'}]
        with self.assertLogs('intrapaint.config.saved_backends', 'WARNING') as logs:
            backends = parse_backends(stored)
        self.assertEqual([backend.id for backend in backends], ['a'])
        self.assertEqual(len(logs.records), 4)

    def test_local_default_urls(self) -> None:
        """Only this computer at the kind's default port counts as the local default."""
        for kind, url, expected in ((KIND_COMFYUI, 'http://localhost:8188', True),
                                    (KIND_COMFYUI, 'http://127.0.0.1:8188/', True),
                                    (KIND_COMFYUI, 'http://[::1]:8188', True),
                                    (KIND_COMFYUI, 'localhost:8188', True),
                                    (KIND_COMFYUI, 'http://localhost:7860', False),
                                    (KIND_WEBUI, 'http://localhost:7860', True),
                                    (KIND_WEBUI, 'http://localhost:7861', False),
                                    (KIND_WEBUI, 'http://192.168.1.20:7860', False)):
            with self.subTest(kind=kind, url=url):
                self.assertEqual(is_local_default_url(kind, url), expected)

    def test_local_host_names_match(self) -> None:
        """An entry's URL matches a URL that names this computer with another local host name, at the same port."""
        saved = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8190')
        for url, expected in (('http://localhost:8190/', saved), ('http://[::1]:8190', saved),
                              ('localhost:8190', saved), ('http://localhost:8191', None),
                              ('http://box:8190', None)):
            with self.subTest(url=url):
                self.assertIs(find_by_url([saved], KIND_COMFYUI, url), expected)

    def test_local_default_entry(self) -> None:
        """A kind's local default entry is its first entry at the local default URL, under any local host name."""
        remote = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        other_port = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8190')
        first = SavedBackend.create(KIND_COMFYUI, 'http://127.0.0.1:8188')
        second = SavedBackend.create(KIND_COMFYUI, 'http://localhost:8188')
        backends = [remote, other_port, first, second]
        self.assertIs(local_default_entry(backends, KIND_COMFYUI), first)
        self.assertIsNone(local_default_entry(backends, KIND_WEBUI))
        self.assertIsNone(local_default_entry([remote, other_port], KIND_COMFYUI))

    def test_default_names(self) -> None:
        """Names give the kind and host, and the port only when it isn't the kind's default."""
        self.assertEqual(default_name(KIND_COMFYUI, 'http://192.168.1.20:8188'), 'ComfyUI on 192.168.1.20')
        self.assertEqual(default_name(KIND_WEBUI, 'https://MyServer:7861/'), 'WebUI on myserver:7861')
        self.assertEqual(default_name(KIND_WEBUI, 'myserver'), 'WebUI on myserver')

    def test_save_adds_or_replaces(self) -> None:
        """Saving appends a new entry, and replaces one with the same id in place."""
        cache = self.cache
        first = SavedBackend.create(KIND_COMFYUI, 'http://a:8188')
        second = SavedBackend.create(KIND_WEBUI, 'http://b:7860')
        save_backend(cache, first)
        save_backend(cache, second)
        first.name = 'Renamed'
        save_backend(cache, first)
        self.assertEqual(load_backends(cache), [first, second])

    def test_remove(self) -> None:
        """Removing drops the entry with an id, and ignores an id that isn't saved."""
        cache = self.cache
        first = SavedBackend.create(KIND_COMFYUI, 'http://a:8188')
        second = SavedBackend.create(KIND_WEBUI, 'http://b:7860')
        save_backend(cache, first)
        save_backend(cache, second)
        remove_backend(cache, 'missing')
        remove_backend(cache, first.id)
        self.assertEqual(load_backends(cache), [second])

    def test_targets_for_server_urls(self) -> None:
        """A `--server_url` URL reuses a matching entry, and never becomes the active backend."""
        saved = SavedBackend.create(KIND_COMFYUI, 'http://box:8188')
        matched = BackendTarget.for_url(KIND_COMFYUI, 'HTTP://box:8188/', [saved])
        self.assertIs(matched.entry, saved)
        for target in (matched, BackendTarget.for_url(KIND_COMFYUI, 'http://127.0.0.1:8188', [saved]),
                       BackendTarget.for_url(KIND_WEBUI, 'http://box:8188', [saved])):
            with self.subTest(url=target.url):
                self.assertTrue(target.session_only)
                self.assertEqual(target.active_id, '')
        self.assertIsNone(BackendTarget.for_url(KIND_WEBUI, 'http://box:8188', [saved]).entry)

    def test_active_ids(self) -> None:
        """An active id names a saved entry or a kind's local default, and anything else names nothing."""
        saved = SavedBackend.create(KIND_WEBUI, 'http://box:7861')
        target = target_for_active_id(saved.id, [saved])
        assert target is not None
        self.assertIs(target.entry, saved)
        self.assertEqual(target_for_active_id('local:webui', [saved]), BackendTarget.local_default(KIND_WEBUI))
        self.assertIsNone(target_for_active_id('missing', [saved]))
        self.assertIsNone(target_for_active_id('local:other', [saved]))
        self.assertIsNone(target_for_active_id('', [saved]))
