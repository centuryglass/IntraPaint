"""Tests that the bundled install manifest loads and that each kind of invalid manifest raises InstallManifestError."""
import copy
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.install_manifest import BUNDLED_MANIFEST_PATH, \
    InstallManifestError, ModelBase, load_install_manifest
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
        """The bundled manifest is valid, with a uv build for every platform, an estimate for every accelerator,
        requirements for every model base and at least one starter model."""
        manifest = load_install_manifest()
        self.assertEqual(manifest.manifest_version, 1)
        self.assertEqual(set(manifest.uv.builds), set(Platform))
        self.assertEqual(set(manifest.estimates), set(Accelerator))
        self.assertEqual(set(manifest.model_bases), set(ModelBase))
        self.assertGreater(len(manifest.models), 0)
        for model in manifest.models:
            self.assertTrue(model.file.file_name.endswith('.safetensors'), model.id)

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

    def test_missing_model_base_requirements_rejected(self) -> None:
        """Every model base needs requirements."""
        self._assert_rejected(lambda data: data['model_bases'].pop(ModelBase.SDXL.value), 'sdxl')

    def test_non_positive_requirement_rejected(self) -> None:
        """A memory requirement must be positive."""
        self._assert_rejected(lambda data: data['model_bases'][ModelBase.SD15.value].update(fast_reported_vram_gib=0),
                              'model_bases.sd15.fast_reported_vram_gib')

    def test_unknown_top_level_key_rejected(self) -> None:
        """A section with no model is rejected."""
        self._assert_rejected(lambda data: data.update(extras={}), 'extras')

    def test_unreadable_file_rejected(self) -> None:
        """A missing file and invalid JSON raise InstallManifestError too."""
        missing = Path(self._temp_dir.name) / 'missing.json'
        with self.assertRaises(InstallManifestError):
            load_install_manifest(missing)
        broken = Path(self._temp_dir.name) / 'broken.json'
        broken.write_text('{', encoding='utf-8')
        with self.assertRaises(InstallManifestError):
            load_install_manifest(broken)

    def test_model_url_must_be_pinned_to_a_commit(self) -> None:
        """A model URL on a branch such as `main`, rather than a commit SHA, is rejected."""
        def edit(data: dict[str, Any]) -> None:
            file = data['models'][0]['file']
            file['url'] = re.sub('/resolve/[0-9a-f]{40}/', '/resolve/main/', file['url'])
        self._assert_rejected(edit, 'models.0.file.url')

    def test_model_url_on_other_host_rejected(self) -> None:
        """A model URL that isn't on huggingface.co, or isn't https, is rejected."""
        def other_host(data: dict[str, Any]) -> None:
            file = data['models'][0]['file']
            file['url'] = file['url'].replace('huggingface.co', 'huggingface.co.example.invalid')
        self._assert_rejected(other_host, 'models.0.file.url')

        def plain_http(data: dict[str, Any]) -> None:
            file = data['models'][0]['file']
            file['url'] = file['url'].replace('https://', 'http://')
        self._assert_rejected(plain_http, 'models.0.file.url')

    def test_model_file_must_be_safetensors(self) -> None:
        """A model file other than `.safetensors`, which can't run code when loaded, is rejected."""
        def edit(data: dict[str, Any]) -> None:
            file = data['models'][0]['file']
            file['url'] = file['url'].replace('.safetensors', '.ckpt')
        self._assert_rejected(edit, 'models.0.file.url')

    def test_duplicate_model_rejected(self) -> None:
        """Two models with the same ID, or saving to the same file name, are rejected."""
        def same_id(data: dict[str, Any]) -> None:
            data['models'][1]['id'] = data['models'][0]['id']
        self._assert_rejected(same_id, 'duplicate model ID')

        def same_file(data: dict[str, Any]) -> None:
            data['models'][1]['file'] = data['models'][0]['file']
        self._assert_rejected(same_file, 'duplicate model file name')

    def test_model_steps_range_checked(self) -> None:
        """A recommended step range whose minimum is above its maximum is rejected."""
        self._assert_rejected(lambda data: data['models'][0]['recommended'].update(min_steps=50),
                              'models.0.recommended')

    def test_unknown_model_base_rejected(self) -> None:
        """A base other than a ModelBase value is rejected."""
        self._assert_rejected(lambda data: data['models'][0].update(base='sd3'), 'models.0.base')
