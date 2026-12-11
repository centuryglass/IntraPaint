"""The model folders of other installs that a launched ComfyUI reads in place, as a saved backend entry stores them.

A launchable entry's `install` dict lists the folders under `INSTALL_MODEL_FOLDERS_KEY`. `BackendLauncher` writes
them into the entry's file under `MODEL_PATHS_DIR` with the library's `write_extra_model_paths` and passes that file
to ComfyUI, which leaves the install's own `extra_model_paths.yaml` untouched. The file is derived from the saved list
and holds nothing else.
"""
import logging
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from sd_backend_client import DetectionResult, ModelFolderLayout, ModelSource, model_sources

from intrapaint.util.shared_constants import DATA_DIR

logger = logging.getLogger(__name__)

INSTALL_MODEL_FOLDERS_KEY = 'model_folders'
"""The `install` dict key listing the folders, each a `{'path': ..., 'layout': ...}` dict (`model_folder_item`)."""
_PATH_KEY = 'path'
_LAYOUT_KEY = 'layout'

MODEL_PATHS_DIR = os.path.join(DATA_DIR, 'comfyui_model_paths')
OWN_MODELS_FOLDER = 'models'

# The checkpoint subfolder that marks each layout, checked in order:
_LAYOUT_MARKERS = ((ModelFolderLayout.WEBUI, 'Stable-diffusion'),
                   (ModelFolderLayout.STABILITY_MATRIX, 'StableDiffusion'),
                   (ModelFolderLayout.COMFYUI, 'checkpoints'))
# Subfolders tried when a chosen folder has no marker itself, such as an install root or a Stability Matrix library:
_MODELS_SUBFOLDERS = ('models', 'Models')


def model_folder_item(source: ModelSource) -> dict[str, str]:
    """Returns the item `INSTALL_MODEL_FOLDERS_KEY` stores for a source."""
    return {_PATH_KEY: str(source.path), _LAYOUT_KEY: source.layout.value}


def install_model_sources(install: Mapping[str, Any]) -> list[ModelSource]:
    """Returns the model folders an `install` dict lists, skipping malformed items with a warning."""
    items = install.get(INSTALL_MODEL_FOLDERS_KEY, [])
    if not isinstance(items, list):
        logger.warning(f'Ignoring malformed model folders of a ComfyUI install: {items}')
        return []
    sources = []
    for item in items:
        try:
            path = Path(item[_PATH_KEY])
            if not path.is_absolute():
                raise ValueError(f'{path} is relative')
            sources.append(ModelSource(path, ModelFolderLayout(item[_LAYOUT_KEY])))
        except (KeyError, TypeError, ValueError) as err:
            logger.warning(f'Ignoring malformed model folder {item} of a ComfyUI install: {err}')
    return sources


def _same_folder(first: os.PathLike[str] | str, second: os.PathLike[str] | str) -> bool:
    try:
        return Path(first).resolve() == Path(second).resolve()
    except OSError:
        return Path(first) == Path(second)


def contains_source(sources: Iterable[ModelSource], folder: os.PathLike[str] | str) -> bool:
    """Returns whether one of `sources` is `folder`."""
    return any(_same_folder(source.path, folder) for source in sources)


def folder_source(folder: str) -> Optional[ModelSource]:
    """Returns the models folder in a folder the user chose, with its layout, or None if it has no known layout.

    The folder itself is checked for each layout's checkpoint subfolder, then its `models` or `Models` subfolder, so
    an install root or a Stability Matrix library works as well as the models folder. Blocks for the disk reads.
    """
    base = Path(folder).absolute()
    for candidate in (base, *(base / name for name in _MODELS_SUBFOLDERS)):
        for layout, marker in _LAYOUT_MARKERS:
            if (candidate / marker).is_dir():
                return ModelSource(candidate, layout)
    return None


def own_models_folder(install_path: str) -> Path:
    """Returns a ComfyUI install's own models folder, which ComfyUI always reads."""
    return Path(install_path) / OWN_MODELS_FOLDER


def suggested_sources(result: DetectionResult, install_path: Optional[str],
                      chosen: Iterable[ModelSource]) -> list[ModelSource]:
    """Returns the models folders detection found, less the install's own and those already chosen."""
    chosen = list(chosen)
    own = None if install_path is None else own_models_folder(install_path)
    return [source for source in model_sources(result)
            if (own is None or not _same_folder(source.path, own)) and not contains_source(chosen, source.path)]


def model_paths_file(entry_id: str, directory: str = MODEL_PATHS_DIR) -> str:
    """Returns the extra model paths file of a saved entry."""
    return os.path.join(directory, f'{entry_id}.yaml')


def delete_model_paths_file(entry_id: str, directory: str = MODEL_PATHS_DIR) -> None:
    """Deletes a saved entry's extra model paths file, if there is one, logging a failure."""
    try:
        os.remove(model_paths_file(entry_id, directory))
    except FileNotFoundError:
        pass
    except OSError as err:
        logger.warning(f'Could not delete the model paths file of backend {entry_id}: {err}')
