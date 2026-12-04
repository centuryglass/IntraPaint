"""Tests scripts/file_manager_integration.py against desktop entries and a data home in a temporary directory."""
import importlib.util
import os
import shutil
import stat
import sys
import tempfile

from intrapaint.util.visual.image_format_utils import IMAGE_FORMATS_SUPPORTING_METADATA
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location('file_manager_integration',
                                               os.path.join(PROJECT_ROOT, 'scripts', 'file_manager_integration.py'))
assert _SPEC is not None and _SPEC.loader is not None
integration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(integration)


class FileManagerIntegrationTest(IntraPaintTestCase):
    """Launch command parsing, Exec quoting, and writing and removing each file manager's files."""

    def setUp(self) -> None:
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        [self.dolphin] = [manager for manager in integration.FILE_MANAGERS if manager.name == 'Dolphin']

    def _write_entry(self, *lines: str) -> str:
        path = os.path.join(self.dir, 'IntraPaint.desktop')
        with open(path, 'w', encoding='utf-8') as file:
            file.write('\n'.join(['[Desktop Entry]', 'Type=Application', 'Name=IntraPaint', *lines]) + '\n')
        return path

    def test_mime_types_cover_metadata_formats(self) -> None:
        """Every format the metadata window supports has a MIME type in the menu entries."""
        self.assertEqual(set(integration.METADATA_MIME_TYPES), set(IMAGE_FORMATS_SUPPORTING_METADATA))

    def test_source_checkout_command_resolves_against_path(self) -> None:
        """A relative script path in Exec resolves against Path, and options and field codes are dropped."""
        with open(os.path.join(self.dir, 'IntraPaint.py'), 'w', encoding='utf-8') as file:
            file.write('')
        python = os.path.basename(sys.executable)
        entry_path = self._write_entry(f'Exec={python} IntraPaint.py --init_image %f', f'Path={self.dir}')
        action = integration.metadata_action(entry_path)
        self.assertEqual(action.command, [python, os.path.join(self.dir, 'IntraPaint.py'), '--metadata'])

    def test_bundle_command_with_quoted_path(self) -> None:
        """A quoted executable path with spaces and escaped characters comes back as one argument."""
        bundle_dir = os.path.join(self.dir, 'Intra Paint $1')
        os.makedirs(bundle_dir)
        executable = os.path.join(bundle_dir, 'IntraPaint')
        with open(executable, 'w', encoding='utf-8') as file:
            file.write('#!/bin/sh\n')
        os.chmod(executable, 0o755)
        quoted = executable.replace('$', '\\\\$')
        entry_path = self._write_entry(f'Exec="{quoted}" %F')
        self.assertEqual(integration.metadata_action(entry_path).command, [executable, '--metadata'])

    def test_missing_program_raises(self) -> None:
        """An Exec program that doesn't exist fails with a message naming it."""
        entry_path = self._write_entry('Exec=/nonexistent/IntraPaint %f')
        with self.assertRaisesRegex(integration.SetupError, '/nonexistent/IntraPaint'):
            integration.metadata_action(entry_path)

    def test_exec_value_round_trips(self) -> None:
        """Arguments written with exec_value read back unchanged."""
        args = ['/opt/Intra Paint/IntraPaint', 'a"b', 'c$d', 'e\\f', 'g`h', '100%', 'plain', '']
        line = os.path.join(self.dir, 'entry.desktop')
        with open(line, 'w', encoding='utf-8') as file:
            file.write('[Desktop Entry]\nExec=' + integration.exec_value(args, '%f') + '\n')
        self.assertEqual(integration.split_exec(integration.read_desktop_entry(line)['Exec']),
                         [arg.replace('%', '%%') for arg in args] + ['%f'])

    def test_dolphin_install_and_remove(self) -> None:
        """Dolphin's service menu is executable, runs the command on the file, and is removed again."""
        action = integration.MenuAction('Name', ['/opt/Intra Paint/IntraPaint', '--metadata'], 'icon',
                                        ['image/png'])
        [path] = self.dolphin.install(action, self.dir)
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
        with open(path, encoding='utf-8') as file:
            content = file.read()
        self.assertIn('Exec="/opt/Intra Paint/IntraPaint" --metadata %f\n', content)
        self.assertIn('MimeType=image/png;\n', content)
        self.assertEqual(self.dolphin.install(action, self.dir), [path])
        self.assertEqual(self.dolphin.remove(self.dir), [path])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.dolphin.remove(self.dir), [])

    def test_foreign_file_is_never_replaced_or_removed(self) -> None:
        """A file at a generated path that the script didn't write survives both install and removal."""
        action = integration.MenuAction('Name', ['/bin/true'], None, ['image/png'])
        [path] = self.dolphin.install(action, self.dir)
        with open(path, 'w', encoding='utf-8') as file:
            file.write('[Desktop Entry]\n')
        with self.assertRaises(integration.SetupError):
            self.dolphin.install(action, self.dir)
        self.assertEqual(self.dolphin.remove(self.dir), [])
        self.assertTrue(os.path.exists(path))
