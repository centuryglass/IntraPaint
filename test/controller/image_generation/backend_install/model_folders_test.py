"""Tests reading, choosing and suggesting the model folders a launched ComfyUI reads from other installs."""
import os
import tempfile
from pathlib import Path

from sd_backend_client import BackendKind, DetectedInstall, DetectionResult, InstallOwner, ModelFolderLayout, \
    ModelSource

from intrapaint.controller.image_generation.backend_install import model_folders
from intrapaint.controller.image_generation.backend_install.model_folders import INSTALL_MODEL_FOLDERS_KEY, \
    delete_model_paths_file, folder_source, install_model_sources, model_folder_item, model_paths_file, \
    suggested_sources
from test.base_test_case import IntraPaintTestCase


def _install(path: Path, kind: BackendKind = BackendKind.WEBUI) -> DetectedInstall:
    entry_point = path / ('main.py' if kind == BackendKind.COMFYUI else 'webui.py')
    return DetectedInstall(kind, InstallOwner.NONE, path, entry_point)


class ModelFoldersTest(IntraPaintTestCase):
    """Tests `model_folders` against folders in a temporary directory."""

    def setUp(self) -> None:
        super().setUp()
        self.temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.root = Path(self.temp_dir.name).resolve()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()
        super().tearDown()

    def _make(self, *parts: str) -> Path:
        folder = self.root.joinpath(*parts)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def test_folder_source_layouts(self) -> None:
        """A chosen models folder, install root or Stability Matrix library is read with its layout."""
        forge_models = self._make('forge', 'models', 'Stable-diffusion').parent
        comfy_models = self._make('comfy', 'models', 'checkpoints').parent
        library_models = self._make('StabilityMatrix', 'Models', 'StableDiffusion').parent
        self._make('empty')
        cases = {
            str(forge_models): ModelSource(forge_models, ModelFolderLayout.WEBUI),
            str(self.root / 'forge'): ModelSource(forge_models, ModelFolderLayout.WEBUI),
            str(comfy_models): ModelSource(comfy_models, ModelFolderLayout.COMFYUI),
            str(self.root / 'comfy'): ModelSource(comfy_models, ModelFolderLayout.COMFYUI),
            str(self.root / 'StabilityMatrix'): ModelSource(library_models, ModelFolderLayout.STABILITY_MATRIX),
            str(self.root / 'empty'): None,
            str(self.root / 'missing'): None,
        }
        for folder, expected in cases.items():
            with self.subTest(folder=folder):
                self.assertEqual(folder_source(folder), expected)

    def test_install_sources_round_trip(self) -> None:
        """Stored items read back as sources, and malformed ones are skipped with a warning."""
        source = ModelSource(self.root / 'models', ModelFolderLayout.COMFYUI)
        self.assertEqual(install_model_sources({INSTALL_MODEL_FOLDERS_KEY: [model_folder_item(source)]}), [source])
        self.assertEqual(install_model_sources({}), [])
        for malformed in ('models', [{'path': 'relative', 'layout': 'comfyui'}],
                          [{'path': str(self.root), 'layout': 'unknown'}], [{'layout': 'webui'}], ['models']):
            with self.subTest(malformed=malformed), self.assertLogs(model_folders.logger, 'WARNING'):
                self.assertEqual(install_model_sources({INSTALL_MODEL_FOLDERS_KEY: malformed}), [])

    def test_suggestions_skip_own_and_chosen(self) -> None:
        """Suggestions leave out the install's own models folder and folders already chosen."""
        own = self._make('own', 'models').parent
        forge = self._make('forge', 'models').parent
        a1111 = self._make('a1111', 'models').parent
        result = DetectionResult([_install(own, BackendKind.COMFYUI), _install(forge), _install(a1111)])
        chosen = [ModelSource(forge / 'models', ModelFolderLayout.WEBUI)]
        self.assertEqual(suggested_sources(result, str(own), chosen),
                         [ModelSource(a1111 / 'models', ModelFolderLayout.WEBUI)])
        self.assertEqual(len(suggested_sources(result, None, [])), 3)

    def test_delete_model_paths_file(self) -> None:
        """Deleting removes the entry's file, and a missing file is not an error."""
        path = model_paths_file('entry', str(self.root))
        Path(path).write_text('text', encoding='utf-8')
        delete_model_paths_file('entry', str(self.root))
        self.assertFalse(os.path.exists(path))
        delete_model_paths_file('entry', str(self.root))
