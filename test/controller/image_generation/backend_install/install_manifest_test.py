"""Tests that the bundled install manifest loads and that each kind of invalid manifest raises InstallManifestError."""
import copy
import json
import tempfile
from pathlib import Path
from typing import Any, Callable

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import BUNDLED_MANIFEST_PATH, \
    InstallManifestError, load_install_manifest
from intrapaint.controller.image_generation.backend_install.machine_profile import Platform
from test.base_test_case import IntraPaintTestCase


def _bundled_data() -> dict[str, Any]:
    return json.loads(BUNDLED_MANIFEST_PATH.read_text(encoding='utf-8'))


class InstallManifestTest(IntraPaintTestCase):
    """Loads the bundled manifest and edited copies of it."""

    def setUp(self) -> None:
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self._temp_dir.cleanup)

    def _load_edited(self, edit: Callable[[dict[str, Any]], None]) -> None:
        data = copy.deepcopy(_bundled_data())
        edit(data)
        path = Path(self._temp_dir.name) / 'manifest.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        load_install_manifest(path)

    def _assert_rejected(self, edit: Callable[[dict[str, Any]], None], field: str) -> None:
        with self.assertRaises(InstallManifestError) as context:
            self._load_edited(edit)
        message = str(context.exception)
        self.assertIn('manifest.json', message)
        self.assertIn(field, message)

    def test_bundled_manifest_loads(self) -> None:
        """The bundled manifest is valid, with a uv build for every platform and an estimate for every
        accelerator."""
        manifest = load_install_manifest()
        self.assertEqual(manifest.manifest_version, 1)
        self.assertEqual(set(manifest.uv.builds), set(Platform))
        self.assertEqual(set(manifest.estimates), set(Accelerator))

    def test_unedited_copy_loads(self) -> None:
        """The edit helper loads an unedited copy, so each rejection below comes from its edit."""
        self._load_edited(lambda data: None)

    def test_missing_field_rejected(self) -> None:
        """A missing required field names it."""
        self._assert_rejected(lambda data: data['comfyui'].pop('version'), 'comfyui.version')

    def test_wrong_manifest_version_rejected(self) -> None:
        """Only manifest version 1 loads."""
        self._assert_rejected(lambda data: data.update(manifest_version=2), 'manifest_version')

    def test_bad_sha256_rejected(self) -> None:
        """A SHA-256 that isn't 64 lowercase hex characters is rejected."""
        def edit(data: dict[str, Any]) -> None:
            build = data['uv']['builds'][Platform.LINUX_X86_64.value]
            build['sha256'] = build['sha256'].upper()
        self._assert_rejected(edit, 'uv.builds.linux-x86_64.sha256')
        self._assert_rejected(lambda data: data['uv']['builds'][Platform.LINUX_X86_64.value].update(sha256='abc'),
                              'sha256')

    def test_non_positive_size_rejected(self) -> None:
        """A build size must be positive."""
        self._assert_rejected(lambda data: data['uv']['builds'][Platform.LINUX_X86_64.value].update(size=0), 'size')

    def test_non_https_url_rejected(self) -> None:
        """A plain http URL is rejected."""
        def edit(data: dict[str, Any]) -> None:
            build = data['uv']['builds'][Platform.WINDOWS_X86_64.value]
            build['url'] = build['url'].replace('https://', 'http://')
        self._assert_rejected(edit, 'uv.builds.windows-x86_64.url')

    def test_non_github_url_rejected(self) -> None:
        """A URL on another host is rejected."""
        def edit(data: dict[str, Any]) -> None:
            build = data['uv']['builds'][Platform.WINDOWS_X86_64.value]
            build['url'] = build['url'].replace('github.com', 'github.com.example.invalid')
        self._assert_rejected(edit, 'uv.builds.windows-x86_64.url')

    def test_url_from_other_uv_release_rejected(self) -> None:
        """A build URL from a release other than the pinned uv version is rejected."""
        self._assert_rejected(lambda data: data['uv'].update(version='0.0.1'), 'uv')

    def test_unknown_platform_rejected(self) -> None:
        """A build key that isn't a Platform value is rejected."""
        def edit(data: dict[str, Any]) -> None:
            builds = data['uv']['builds']
            builds['macos-x86_64'] = builds[Platform.MACOS_AARCH64.value]
        self._assert_rejected(edit, 'macos-x86_64')

    def test_missing_accelerator_estimate_rejected(self) -> None:
        """Every accelerator needs an estimate."""
        self._assert_rejected(lambda data: data['estimates'].pop(Accelerator.INTEL_ARC.value), 'intel_arc')

    def test_unknown_top_level_key_rejected(self) -> None:
        """A section with no model is rejected."""
        self._assert_rejected(lambda data: data.update(models={}), 'models')

    def test_unreadable_file_rejected(self) -> None:
        """A missing file and invalid JSON raise InstallManifestError too."""
        missing = Path(self._temp_dir.name) / 'missing.json'
        with self.assertRaises(InstallManifestError):
            load_install_manifest(missing)
        broken = Path(self._temp_dir.name) / 'broken.json'
        broken.write_text('{', encoding='utf-8')
        with self.assertRaises(InstallManifestError):
            load_install_manifest(broken)
