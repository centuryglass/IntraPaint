"""Tests scripts/file_manager_integration.py against desktop entries and XDG homes in a temporary directory."""
import importlib.util
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import types
from unittest import mock
from xml.sax.saxutils import unescape

from intrapaint.util.visual.image_format_utils import IMAGE_FORMATS_SUPPORTING_METADATA
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location('file_manager_integration',
                                               os.path.join(PROJECT_ROOT, 'scripts', 'file_manager_integration.py'))
assert _SPEC is not None and _SPEC.loader is not None
integration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(integration)

ACTION = integration.MenuAction('Name', ['/opt/Intra Paint/IntraPaint', "it's 100%", '--metadata'], 'icon',
                                ['image/png', 'image/jpeg'], ['png', 'jpg'])
TRICKY_ACTION = integration.MenuAction('Name', ['/opt/Intra Paint/IntraPaint', 'a\\b<&>', "it's 100%", '--metadata'],
                                       'icon', ['image/png'], ['png'])
USER_ACTIONS = '''<?xml encoding="UTF-8" version="1.0"?>
<actions>
<action>
\t<name>Mine</name>
\t<unique-id>1494828571531866-1</unique-id>
\t<command>echo %f</command>
</action>
</actions>
'''


class FileManagerIntegrationTest(IntraPaintTestCase):
    """Launch command parsing, Exec quoting, and writing and removing each file manager's files."""

    def setUp(self) -> None:
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.dirs = integration.UserDirs(os.path.join(self.dir, 'data'), os.path.join(self.dir, 'config'))
        self.uca_path = os.path.join(self.dirs.config, 'Thunar', 'uca.xml')
        self.enterContext(mock.patch.dict(os.environ, {'XDG_CONFIG_DIRS': os.path.join(self.dir, 'no-system-config')}))
        self.has_nautilus_python = self.enterContext(
            mock.patch.object(integration, '_nautilus_python_installed', return_value=False))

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

    def _manager(self, name: str):
        [manager] = [manager for manager in integration.FILE_MANAGERS if manager.name == name]
        return manager

    def _install_one(self, name: str, action) -> str:
        """Installs one file manager's integration and returns the content of the file it wrote."""
        [path] = self._manager(name).install(action, self.dirs)
        with open(path, encoding='utf-8') as file:
            return file.read()

    def _write_uca(self, text: str) -> None:
        os.makedirs(os.path.dirname(self.uca_path), exist_ok=True)
        with open(self.uca_path, 'w', encoding='utf-8') as file:
            file.write(text)

    def _read_uca(self) -> str:
        with open(self.uca_path, encoding='utf-8') as file:
            return file.read()

    def test_install_and_remove(self) -> None:
        """Each file manager's install is repeatable, and removal reverses it and then finds nothing more to do."""
        for manager in integration.FILE_MANAGERS:
            with self.subTest(manager.name):
                paths = manager.install(ACTION, self.dirs)
                self.assertTrue(all(os.path.isfile(path) for path in paths))
                self.assertEqual(manager.install(ACTION, self.dirs), paths)
                self.assertEqual(manager.remove(self.dirs), paths)
                self.assertEqual(manager.remove(self.dirs), [])

    def test_foreign_file_is_never_replaced_or_removed(self) -> None:
        """A file at a generated path that the script didn't write survives both install and removal."""
        for manager in integration.FILE_MANAGERS:
            if manager.name == 'Thunar':  # Shares its file with the user's actions: test_thunar_keeps_user_actions.
                continue
            with self.subTest(manager.name):
                [path] = manager.install(ACTION, self.dirs)
                self.assertEqual(manager.remove(self.dirs), [path])
                self.assertFalse(os.path.exists(path))
                with open(path, 'w', encoding='utf-8') as file:
                    file.write('[Desktop Entry]\n')
                with self.assertRaises(integration.SetupError):
                    manager.install(ACTION, self.dirs)
                self.assertEqual(manager.remove(self.dirs), [])
                self.assertTrue(os.path.exists(path))

    def test_dolphin_menu(self) -> None:
        """Dolphin's service menu is executable and passes the file with a Desktop Entry Specification Exec."""
        content = self._install_one('Dolphin', ACTION)
        [path] = self._manager('Dolphin').install(ACTION, self.dirs)
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
        self.assertIn('Exec="/opt/Intra Paint/IntraPaint" "it\'s 100%%" --metadata %f\n', content)
        self.assertIn('MimeType=image/png;image/jpeg;\n', content)

    def test_nemo_action(self) -> None:
        """Nemo's Exec reads back, through GKeyFile unescaping and shell splitting, as the command and %F."""
        content = self._install_one('Nemo', TRICKY_ACTION)
        [exec_line] = [line for line in content.splitlines() if line.startswith('Exec=')]
        args = shlex.split(exec_line.removeprefix('Exec=').replace('\\\\', '\\'))
        self.assertEqual(args, [arg.replace('%', '%%') for arg in TRICKY_ACTION.command] + ['%F'])
        self.assertIn('Mimetypes=image/png;\n', content)
        self.assertIn('Selection=s\n', content)

    def test_pcmanfm_action(self) -> None:
        """PCManFM's DES-EMA action limits itself to one selected image and passes its path."""
        content = self._install_one('PCManFM', ACTION)
        self.assertIn('Type=Action\nName=Name\nProfiles=intrapaint_metadata;\n', content)
        self.assertIn('[X-Action-Profile intrapaint_metadata]\nMimeTypes=image/png;image/jpeg;\nSelectionCount==1\n'
                      'Exec="/opt/Intra Paint/IntraPaint" "it\'s 100%%" --metadata %f\n', content)

    def test_thunar_action(self) -> None:
        """Thunar's command reads back, through XML unescaping and shell splitting, as the command and %f."""
        content = self._install_one('Thunar', TRICKY_ACTION)
        command = content[content.index('<command>') + len('<command>'):content.index('</command>')]
        self.assertEqual(shlex.split(unescape(command)),
                         [arg.replace('%', '%%') for arg in TRICKY_ACTION.command] + ['%f'])
        self.assertIn('<range>1-1</range>', content)
        self.assertIn('<patterns>*.png;*.PNG</patterns>\n\t<image-files/>', content)

    def test_thunar_keeps_user_actions(self) -> None:
        """Install adds one action before </actions>, and removal restores the user's file byte for byte."""
        self._write_uca(USER_ACTIONS)
        self._manager('Thunar').install(ACTION, self.dirs)
        self._manager('Thunar').install(ACTION, self.dirs)
        installed = self._read_uca()
        self.assertTrue(installed.startswith(USER_ACTIONS.removesuffix('</actions>\n')))
        self.assertEqual(installed.count('<action>'), 2)
        self.assertTrue(installed.endswith('</action>\n</actions>\n'))
        self._manager('Thunar').remove(self.dirs)
        self.assertEqual(self._read_uca(), USER_ACTIONS)

    def test_thunar_starts_from_system_actions(self) -> None:
        """With no user uca.xml, the new one keeps the system file's actions, which Thunar would otherwise show."""
        system_dir = os.path.join(self.dir, 'xdg')
        os.makedirs(os.path.join(system_dir, 'Thunar'))
        with open(os.path.join(system_dir, 'Thunar', 'uca.xml'), 'w', encoding='utf-8') as file:
            file.write(USER_ACTIONS)
        with mock.patch.dict(os.environ, {'XDG_CONFIG_DIRS': system_dir}):
            self._manager('Thunar').install(ACTION, self.dirs)
        self.assertIn('<name>Mine</name>', self._read_uca())
        self._manager('Thunar').remove(self.dirs)
        self.assertEqual(self._read_uca(), USER_ACTIONS)

    def test_nautilus_script(self) -> None:
        """Nautilus's script runs the command on one supported image, and explains every other selection."""
        bin_dir = os.path.join(self.dir, 'bin')
        os.makedirs(bin_dir)
        stubs = {'gio': 'case "$5" in *.png) echo "  standard::content-type: image/png" ;; '
                        '*) echo "  standard::content-type: text/plain" ;; esac',
                 'notify-send': 'printf "%s\\n" "$*" >> notifications.txt',
                 'intrapaint-stub': 'printf "%s\\n" "$@" > launched.txt'}
        for name, body in stubs.items():
            with open(os.path.join(bin_dir, name), 'w', encoding='utf-8') as file:
                file.write(f'#!/bin/sh\n{body}\n')
            os.chmod(os.path.join(bin_dir, name), 0o755)
        action = integration.MenuAction('Name', ['intrapaint-stub', '--metadata'], None, ['image/png'], ['png'])
        [script] = self._manager('Nautilus').install(action, self.dirs)
        self.assertTrue(os.stat(script).st_mode & stat.S_IXUSR)
        work_dir = os.path.join(self.dir, 'images')
        os.makedirs(work_dir)
        for name in ('it\'s an image.png', 'notes.txt'):
            with open(os.path.join(work_dir, name), 'w', encoding='utf-8') as file:
                file.write('')
        env = {**os.environ, 'PATH': bin_dir + os.pathsep + os.environ['PATH']}

        def run(*args: str) -> int:
            return subprocess.run([script, *args], cwd=work_dir, env=env, check=False).returncode

        self.assertEqual(run('it\'s an image.png'), 0)
        with open(os.path.join(work_dir, 'launched.txt'), encoding='utf-8') as file:
            self.assertEqual(file.read().splitlines(), ['--metadata', os.path.join(work_dir, 'it\'s an image.png')])
        self.assertEqual(run('notes.txt'), 1)
        self.assertEqual(run('it\'s an image.png', 'notes.txt'), 1)
        self.assertEqual(run('missing.png'), 1)
        with open(os.path.join(work_dir, 'notifications.txt'), encoding='utf-8') as file:
            notifications = file.read().splitlines()
        self.assertEqual(notifications, ['Name IntraPaint cannot edit metadata in notes.txt (text/plain).',
                                         'Name Select a single image.',
                                         'Name Only local image files can be opened.'])

    def test_nautilus_switches_between_script_and_extension(self) -> None:
        """Nautilus gets the extension only with nautilus-python, and installing one variant removes the other."""
        script_path, extension_path = integration._nautilus_paths(self.dirs)  # pylint: disable=protected-access
        manager = self._manager('Nautilus')
        self.assertEqual(manager.install(ACTION, self.dirs), [script_path])
        self.has_nautilus_python.return_value = True
        self.assertEqual(manager.install(ACTION, self.dirs), [extension_path])
        self.assertFalse(os.path.exists(script_path))
        self.has_nautilus_python.return_value = False
        manager.install(ACTION, self.dirs)
        self.assertFalse(os.path.exists(extension_path))
        self.has_nautilus_python.return_value = True
        manager.install(ACTION, self.dirs)
        self.has_nautilus_python.return_value = False
        self.assertEqual(manager.remove(self.dirs), [extension_path])

    def test_nautilus_extension(self) -> None:
        """The extension offers its item for one supported local image only, and launches the command on its path."""
        self.has_nautilus_python.return_value = True
        content = self._install_one('Nautilus', ACTION)
        spawned: list[list[str]] = []

        class MenuItem:
            """Stands in for Nautilus.MenuItem, calling the activate handler on demand."""

            def __init__(self, name: str, label: str) -> None:
                self.name, self.label, self.handler = name, label, None

            def connect(self, _signal: str, handler, *args) -> None:
                """Records the handler and its arguments."""
                self.handler = lambda: handler(self, *args)

        class FileInfo:
            """Stands in for Nautilus.FileInfo."""

            def __init__(self, path: str, mime_type: str, scheme: str = 'file') -> None:
                self.path, self.mime_type, self.scheme = path, mime_type, scheme

            def get_uri_scheme(self) -> str:
                """Returns the URI scheme."""
                return self.scheme

            def get_mime_type(self) -> str:
                """Returns the MIME type."""
                return self.mime_type

            def get_location(self):
                """Returns an object with the file's path."""
                return types.SimpleNamespace(get_path=lambda: self.path)

        glib = types.SimpleNamespace(spawn_async=lambda argv, flags: spawned.append(argv),
                                     SpawnFlags=types.SimpleNamespace(SEARCH_PATH=1))
        gobject = types.SimpleNamespace(GObject=type('GObject', (), {}))
        nautilus = types.SimpleNamespace(MenuProvider=type('MenuProvider', (), {}), MenuItem=MenuItem)
        repository = types.SimpleNamespace(GLib=glib, GObject=gobject, Nautilus=nautilus)
        modules = {'gi': types.ModuleType('gi'), 'gi.repository': repository}
        namespace: dict = {}
        with mock.patch.dict(sys.modules, modules):
            exec(compile(content, 'intrapaint_metadata.py', 'exec'), namespace)  # pylint: disable=exec-used
        menu = namespace['IntraPaintMetadataMenu']()
        image = FileInfo('/images/a b.png', 'image/png')
        self.assertEqual(menu.get_file_items([image, image]), [])
        self.assertEqual(menu.get_file_items([FileInfo('/notes.txt', 'text/plain')]), [])
        self.assertEqual(menu.get_file_items([FileInfo('/a.png', 'image/png', 'sftp')]), [])
        self.assertEqual(menu.get_file_items(None, [FileInfo('/a.png', 'image/gif')]), [])
        [item] = menu.get_file_items(None, [image])  # The Nautilus 3 API passes the window first.
        self.assertEqual(item.label, 'Name')
        item.handler()
        self.assertEqual(spawned, [ACTION.command + ['/images/a b.png']])
