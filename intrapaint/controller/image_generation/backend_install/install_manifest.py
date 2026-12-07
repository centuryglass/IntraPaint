"""Loads and validates the bundled install manifest, the pinned upstream downloads and versions installers use.

The manifest ships in `intrapaint/resources/` and is never fetched, so each release installs exactly the versions its
own tests ran on. `scripts/update_install_manifest.py` fills in a new `uv` pin. Every model rejects unknown keys, so a
new manifest section needs its own model here. A manifest that fails validation is a packaging bug: callers log
`InstallManifestError` and hide the install route rather than crash.
"""
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, \
    model_validator

from intrapaint.controller.image_generation.backend_install.install_engine import Accelerator
from intrapaint.controller.image_generation.backend_install.machine_profile import Platform
from intrapaint.util.shared_constants import RESOURCES_DIR

BUNDLED_MANIFEST_PATH = Path(RESOURCES_DIR) / 'install_manifest.json'
DOWNLOAD_HOST = 'github.com'
UV_RELEASE_PATH_PREFIX = '/astral-sh/uv/releases/download/'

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


class InstallManifest(BaseModel):
    """The bundled install manifest. `estimates` has an entry for every `Accelerator`."""
    model_config = _MODEL_CONFIG

    manifest_version: Literal[1]
    uv: UvPins
    python: VersionPin
    """The CPython version `uv` installs. `uv` checks the build it downloads against its own checksums."""
    comfy_cli: VersionPin
    comfyui: VersionPin
    """The ComfyUI release `comfy install --version` checks out."""
    estimates: dict[Accelerator, SizeEstimate]

    @field_validator('estimates')
    @classmethod
    def _check_estimates(cls, estimates: dict[Accelerator, SizeEstimate]) -> dict[Accelerator, SizeEstimate]:
        missing = [accelerator.value for accelerator in Accelerator if accelerator not in estimates]
        if missing:
            raise ValueError('missing estimates for ' + ', '.join(missing))
        return estimates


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
