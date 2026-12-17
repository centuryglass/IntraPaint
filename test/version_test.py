"""Tests that the app version has one source, `intrapaint/version.py`, and that release-please and packaging use it."""
import json
import os
import tomllib

from intrapaint.controller.app_controller import APP_VERSION
from intrapaint.version import __version__
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

VERSION_FILE = 'intrapaint/version.py'


def _read_json(file_name: str) -> dict:
    with open(os.path.join(PROJECT_ROOT, file_name), encoding='utf-8') as file:
        return json.load(file)


class VersionTest(IntraPaintTestCase):
    """`intrapaint.version.__version__` is the only place the version is written."""

    def test_version_matches_release_manifest(self) -> None:
        """release-please's manifest holds the last released version, which the source carries until the next one."""
        self.assertEqual(__version__, _read_json('.release-please-manifest.json')['.'])

    def test_release_please_updates_version_file(self) -> None:
        """release-please rewrites the annotated line in the version file, and no other file."""
        config = _read_json('release-please-config.json')
        self.assertEqual(config['packages']['.']['extra-files'], [VERSION_FILE])
        with open(os.path.join(PROJECT_ROOT, VERSION_FILE), encoding='utf-8') as file:
            annotated = [line for line in file if 'x-release-please-version' in line]
        self.assertEqual(annotated, [f"__version__ = '{__version__}'  # x-release-please-version\n"])

    def test_pyproject_reads_version_file(self) -> None:
        """The package version comes from `__version__`, not a second literal in `pyproject.toml`."""
        with open(os.path.join(PROJECT_ROOT, 'pyproject.toml'), 'rb') as file:
            pyproject = tomllib.load(file)
        self.assertNotIn('version', pyproject['project'])
        self.assertIn('version', pyproject['project']['dynamic'])
        self.assertEqual(pyproject['tool']['setuptools']['dynamic']['version'],
                         {'attr': 'intrapaint.version.__version__'})

    def test_app_version_uses_version_file(self) -> None:
        self.assertEqual(APP_VERSION, f'v{__version__}')
