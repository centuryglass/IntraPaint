"""Loads and validates the bundled install manifest, the pinned upstream downloads and versions installers use.

The manifest ships in `intrapaint/resources/` and is never fetched, so each release installs exactly the versions and
starter models its own tests ran on. `scripts/update_install_manifest.py` fills in a new `uv` pin. Every model rejects
unknown keys, so a new manifest section needs its own model here. A manifest that fails validation is a packaging bug:
callers log `InstallManifestError` and hide the install route rather than crash.
"""
import re
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, \
    model_validator

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.machine_profile import Platform
from intrapaint.util.shared_constants import RESOURCES_DIR

BUNDLED_MANIFEST_PATH = Path(RESOURCES_DIR) / 'install_manifest.json'
DOWNLOAD_HOST = 'github.com'
UV_RELEASE_PATH_PREFIX = '/astral-sh/uv/releases/download/'
MODEL_HOST = 'huggingface.co'
MODEL_FILE_SUFFIX = '.safetensors'
# A Hugging Face file URL pinned to a commit: /<owner>/<repo>/resolve/<commit>/<file name>
_MODEL_PATH_PATTERN = re.compile(r'^/[^/]+/[^/]+/resolve/[0-9a-f]{40}/([^/]+)$')

Sha256 = Annotated[str, StringConstraints(strict=True, pattern=r'^[0-9a-f]{64}$')]
ByteCount = Annotated[int, Field(strict=True, gt=0)]
Version = Annotated[str, StringConstraints(strict=True, pattern=r'^\d+\.\d+\.\d+$')]

_MODEL_CONFIG = ConfigDict(frozen=True, extra='forbid')


class InstallManifestError(Exception):
    """The install manifest couldn't be read or failed validation. The message names the file and the field."""


class Download(BaseModel):
    """One file to download: an `https` URL on `DOWNLOAD_HOST`, its SHA-256 and its size in bytes."""
    model_config = _MODEL_CONFIG

    url: Annotated[str, StringConstraints(strict=True)]
    sha256: Sha256
    size: ByteCount

    @field_validator('url')
    @classmethod
    def _check_url(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.hostname != DOWNLOAD_HOST:
            raise ValueError(f'must be an https URL on {DOWNLOAD_HOST}')
        return url


class ModelBase(Enum):
    """The Stable Diffusion architecture a starter model is built on."""
    SD15 = 'sd15'
    SDXL = 'sdxl'


class ModelDownload(BaseModel):
    """A starter model's file: an `https` URL on `MODEL_HOST` pinned to a commit, its SHA-256 and its size in
    bytes."""
    model_config = _MODEL_CONFIG

    url: Annotated[str, StringConstraints(strict=True)]
    sha256: Sha256
    size: ByteCount

    @field_validator('url')
    @classmethod
    def _check_url(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme != 'https' or parts.hostname != MODEL_HOST or parts.query or parts.fragment:
            raise ValueError(f'must be an https URL on {MODEL_HOST}')
        match = _MODEL_PATH_PATTERN.match(parts.path)
        if match is None:
            raise ValueError('must be a /<owner>/<repo>/resolve/<commit SHA>/<file> URL')
        if not match.group(1).endswith(MODEL_FILE_SUFFIX):
            raise ValueError(f'must name a {MODEL_FILE_SUFFIX} file')
        return url

    @property
    def file_name(self) -> str:
        """The file name the model is saved under, the URL's last path segment."""
        return unquote(urlsplit(self.url).path.rsplit('/', 1)[-1])


class RecommendedSettings(BaseModel):
    """The generation settings a starter model's author recommends. Sampler and scheduler use ComfyUI's names."""
    model_config = _MODEL_CONFIG

    width: Annotated[int, Field(strict=True, gt=0)]
    height: Annotated[int, Field(strict=True, gt=0)]
    sampler: Annotated[str, StringConstraints(strict=True, min_length=1)]
    scheduler: Annotated[str, StringConstraints(strict=True, min_length=1)]
    min_steps: Annotated[int, Field(strict=True, gt=0)]
    max_steps: Annotated[int, Field(strict=True, gt=0)]
    cfg_scale: Annotated[float, Field(gt=0)]

    @model_validator(mode='after')
    def _check_steps(self) -> 'RecommendedSettings':
        if self.min_steps > self.max_steps:
            raise ValueError('min_steps is above max_steps')
        return self


class StarterModel(BaseModel):
    """A curated checkpoint the backend window offers to download.

    An entry qualifies when its author uploaded it ungated, with no terms objecting to links that download it, and it
    doesn't default to NSFW output. `license` is the license tag its host shows, and `page_url` its model page.
    """
    model_config = _MODEL_CONFIG

    id: Annotated[str, StringConstraints(strict=True, pattern=r'^[a-z0-9]+(-[a-z0-9]+)*$')]
    name: Annotated[str, StringConstraints(strict=True, min_length=1)]
    base: ModelBase
    license: Annotated[str, StringConstraints(strict=True, min_length=1)]
    page_url: Annotated[str, StringConstraints(strict=True, pattern=r'^https://')]
    file: ModelDownload
    recommended: RecommendedSettings


class UvPins(BaseModel):
    """The pinned `uv` release and its build for each supported `Platform`."""
    model_config = _MODEL_CONFIG

    version: Version
    builds: dict[Platform, Download]

    @model_validator(mode='after')
    def _check_release(self) -> 'UvPins':
        release_prefix = f'{UV_RELEASE_PATH_PREFIX}{self.version}/'
        for build_platform, build in self.builds.items():
            if not urlsplit(build.url).path.startswith(release_prefix):
                raise ValueError(f'builds.{build_platform.value}: URL is not from uv release {self.version}')
        return self


class VersionPin(BaseModel):
    """A pinned version, without a `v` prefix."""
    model_config = _MODEL_CONFIG

    version: Version


class SizeEstimate(BaseModel):
    """Rounded, measured sizes of a full install for one accelerator.

    `download_bytes` excludes the `uv` download, which the manifest sizes itself. `disk_bytes` covers the whole install.
    """
    model_config = _MODEL_CONFIG

    download_bytes: ByteCount
    disk_bytes: ByteCount


class BaseRequirements(BaseModel):
    """The memory a model base needs, which `hardware_fit.assess` compares a computer's figures with.

    `min_reported_ram_gib` is the RAM below which there is not enough memory, and `fast_reported_vram_gib` the VRAM
    below which generation is slow. Both are floors for the size a computer reports, which can be below the sold size:
    firmware and integrated graphics reserve some RAM, and some 8 GB cards report 8188 MiB.
    """
    model_config = _MODEL_CONFIG

    min_reported_ram_gib: Annotated[float, Field(gt=0)]
    fast_reported_vram_gib: Annotated[float, Field(gt=0)]


class InstallManifest(BaseModel):
    """The bundled install manifest. `estimates` has an entry for every `Accelerator`, and `model_bases` for every
    `ModelBase`."""
    model_config = _MODEL_CONFIG

    manifest_version: Literal[1]
    uv: UvPins
    python: VersionPin
    """The CPython version `uv` installs. `uv` checks the build it downloads against its own checksums."""
    comfy_cli: VersionPin
    comfyui: VersionPin
    """The ComfyUI release `comfy install --version` checks out."""
    estimates: dict[Accelerator, SizeEstimate]
    model_bases: dict[ModelBase, BaseRequirements]
    models: tuple[StarterModel, ...]
    """The starter models, in the order the backend window lists them."""

    @field_validator('models')
    @classmethod
    def _check_models(cls, models: tuple[StarterModel, ...]) -> tuple[StarterModel, ...]:
        """Rejects two models with the same ID, or that would save to the same file."""
        for label, values in (('ID', [model.id for model in models]),
                              ('file name', [model.file.file_name for model in models])):
            duplicates = sorted({value for value in values if values.count(value) > 1})
            if duplicates:
                raise ValueError(f'duplicate model {label}: ' + ', '.join(duplicates))
        return models

    @field_validator('estimates')
    @classmethod
    def _check_estimates(cls, estimates: dict[Accelerator, SizeEstimate]) -> dict[Accelerator, SizeEstimate]:
        missing = [accelerator.value for accelerator in Accelerator if accelerator not in estimates]
        if missing:
            raise ValueError('missing estimates for ' + ', '.join(missing))
        return estimates

    @field_validator('model_bases')
    @classmethod
    def _check_model_bases(cls, model_bases: dict[ModelBase, BaseRequirements]) -> dict[ModelBase, BaseRequirements]:
        missing = [base.value for base in ModelBase if base not in model_bases]
        if missing:
            raise ValueError('missing requirements for ' + ', '.join(missing))
        return model_bases


def load_install_manifest(path: Path = BUNDLED_MANIFEST_PATH) -> InstallManifest:
    """Reads and validates an install manifest. Raises `InstallManifestError` naming the file and the field."""
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeError) as err:
        raise InstallManifestError(f'Could not read install manifest {path}: {err}') from err
    try:
        return InstallManifest.model_validate_json(text)
    except ValidationError as err:
        problems = '; '.join(_describe_error(error['loc'], error['msg']) for error in err.errors())
        raise InstallManifestError(f'Invalid install manifest {path}: {problems}') from err


def _describe_error(location: tuple[int | str, ...], message: str) -> str:
    field_name = '.'.join(str(part) for part in location) or '<root>'
    return f'{field_name}: {message}'
