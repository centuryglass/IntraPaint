"""Updates the pins in `intrapaint/resources/install_manifest.json`, filling in a `uv` release's URLs, sizes and SHA-256s.

Each `uv` build's checksum comes from the `<asset>.sha256` file the release publishes beside it, and its size from the
asset's `Content-Length`, so a bump is never copied by hand. The other pins are set as given. The script validates the
result with `load_install_manifest` before writing it.

Bumps are manual: Dependabot can't see these pins. A bump changes what users download and run, so it goes through a
normal PR and CI like any dependency.

`estimates` are not updated here. Run with `--estimate-steps` to print how to re-measure them.

Usage:
    python scripts/update_install_manifest.py --uv 0.13.13
    python scripts/update_install_manifest.py --python 3.13.18 --comfy-cli 1.29.0 --comfyui 0.47.3
    python scripts/update_install_manifest.py --estimate-steps
"""
import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import requests

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_DIR)

# pylint: disable=wrong-import-position
from intrapaint.controller.image_generation.backend_install.install_manifest import BUNDLED_MANIFEST_PATH, \
    InstallManifestError, UV_RELEASE_PATH_PREFIX, load_install_manifest  # noqa: E402
from intrapaint.controller.image_generation.backend_install.machine_profile import Platform  # noqa: E402

REQUEST_TIMEOUT_SECONDS = 30.0

UV_ASSETS = {
    Platform.WINDOWS_X86_64: 'uv-x86_64-pc-windows-msvc.zip',
    Platform.LINUX_X86_64: 'uv-x86_64-unknown-linux-gnu.tar.gz',
    Platform.LINUX_AARCH64: 'uv-aarch64-unknown-linux-gnu.tar.gz',
    Platform.MACOS_AARCH64: 'uv-aarch64-apple-darwin.tar.gz',
}

ESTIMATE_STEPS = """\
To re-measure `estimates` for an accelerator, on Linux x86_64 (or the platform it needs, such as macOS for
apple_silicon), with the pinned uv on PATH:
  1. In an empty directory, keep every download and cache inside it:
       export UV_CACHE_DIR=$PWD/uv-cache UV_PYTHON_INSTALL_DIR=$PWD/python UV_TOOL_DIR=$PWD/uv-tools \\
              PIP_CACHE_DIR=$PWD/pip-cache
  2. Install the pinned Python, a venv, comfy-cli and ComfyUI, saving the output:
       uv venv --managed-python --python <python> venv && uv pip install --python venv comfy-cli==<comfy_cli>
       VIRTUAL_ENV=$PWD/venv venv/bin/comfy --skip-prompt --workspace $PWD/ComfyUI install --version <comfyui> \\
           --skip-manager --<flag> > install.log 2>&1
     where <flag> is nvidia, amd, intel-arc, m-series or cpu. No GPU is needed: comfy-cli installs the wheels for the
     flag it is given.
  3. download_bytes: the sum of the sizes on install.log's "Downloading ... (<size>)" lines, plus 0.1 GB for Python and
     comfy-cli. pip's cache undercounts, so don't measure the cache directory.
     disk_bytes: `du -sb .` of the whole directory, caches included.
     Round both up to the next 0.5 GB (500000000 bytes).
Record the date, platform and pins measured in the PR that changes them."""


def uv_builds(version: str, session: requests.Session) -> dict[str, dict[str, Any]]:
    """Returns the manifest's `uv.builds` section for a uv release, read from the release's published files."""
    builds = {}
    for platform, asset in UV_ASSETS.items():
        url = f'https://github.com{UV_RELEASE_PATH_PREFIX}{version}/{asset}'
        checksum_response = session.get(f'{url}.sha256', timeout=REQUEST_TIMEOUT_SECONDS)
        checksum_response.raise_for_status()
        sha256 = checksum_response.text.split()[0].lower()
        head_response = session.head(url, allow_redirects=True, timeout=REQUEST_TIMEOUT_SECONDS)
        head_response.raise_for_status()
        size = int(head_response.headers['Content-Length'])
        builds[platform.value] = {'url': url, 'sha256': sha256, 'size': size}
        print(f'{platform.value}: {size} bytes, {sha256}')
    return builds


def main() -> int:
    """Applies the requested pin changes to the manifest, validates it and writes it back."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--uv', help='uv release version, without a v prefix')
    parser.add_argument('--python', help='CPython version uv installs')
    parser.add_argument('--comfy-cli', dest='comfy_cli', help='comfy-cli version on PyPI')
    parser.add_argument('--comfyui', help='ComfyUI release version, without a v prefix')
    parser.add_argument('--estimate-steps', action='store_true', help='print how to re-measure the size estimates')
    parser.add_argument('--manifest', type=Path, default=BUNDLED_MANIFEST_PATH, help='manifest file to update')
    args = parser.parse_args()
    if args.estimate_steps:
        print(ESTIMATE_STEPS)
        if not any((args.uv, args.python, args.comfy_cli, args.comfyui)):
            return 0

    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    if args.uv:
        with requests.Session() as session:
            manifest['uv'] = {'version': args.uv, 'builds': uv_builds(args.uv, session)}
    for key in ('python', 'comfy_cli', 'comfyui'):
        version = getattr(args, key)
        if version:
            manifest[key] = {'version': version.removeprefix('v')}

    updated = json.dumps(manifest, indent=2) + '\n'
    temp_path = args.manifest.with_name(args.manifest.name + '.new')
    temp_path.write_text(updated, encoding='utf-8')
    try:
        load_install_manifest(temp_path)
    except InstallManifestError as err:
        temp_path.unlink()
        print(err, file=sys.stderr)
        return 1
    os.replace(temp_path, args.manifest)
    print(f'Wrote {args.manifest}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
