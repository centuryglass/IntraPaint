"""Adds a "View/edit metadata" action to the right-click menu of each installed Linux file manager.

The action runs `<IntraPaint> --metadata <file>`, which opens only the metadata window. The `<IntraPaint>` command comes
from IntraPaint's desktop entry (`DESKTOP_ENTRY_NAME` in the XDG data directories, or `--desktop-entry`): the `Exec`
arguments before the first option or field code, with relative paths resolved against the entry's `Path`. The entry can
run either a bundle or `python IntraPaint.py`.

Every file the script writes carries `GENERATED_KEY`. `--remove` deletes only files that have it, from every supported
file manager whether or not it is still installed, and an install never overwrites a file without it. Thunar keeps
every custom action in one shared file, so there the script adds and removes only the action with `THUNAR_UNIQUE_ID`.
The generated actions hold the absolute command, so rerun the script after moving IntraPaint.

Changes are per user, under `$XDG_DATA_HOME` and `$XDG_CONFIG_HOME`. Standard library only, so it runs with any system
Python 3.

Usage:
    python3 scripts/file_manager_integration.py [--desktop-entry PATH]   # add the action to each file manager found
    python3 scripts/file_manager_integration.py --remove                 # remove what an install added
"""
import argparse
import glob
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from typing import Callable, Optional
from xml.sax.saxutils import escape as xml_escape

DESKTOP_ENTRY_NAME = 'IntraPaint.desktop'
GENERATED_KEY = 'X-IntraPaint-Generated'
ACTION_NAME = 'View/edit metadata (IntraPaint)'
METADATA_FLAG = '--metadata'

# The MIME type of each of `IMAGE_FORMATS_SUPPORTING_METADATA` (intrapaint/util/visual/image_format_utils.py).
METADATA_MIME_TYPES = {
    'ORA': 'image/openraster',
    'PNG': 'image/png',
    'APNG': 'image/apng',
    'JPG': 'image/jpeg',
    'JPEG': 'image/jpeg',
    'GIF': 'image/gif',
    'WEBP': 'image/webp',
    'TIF': 'image/tiff',
    'TIFF': 'image/tiff',
    'JPX': 'image/jpx',
    'JPC': 'image/x-jp2-codestream',
    'J2C': 'image/x-jp2-codestream',
    'JPM': 'image/jpm',
    'JPE': 'image/jpeg',
    'JP2': 'image/jp2',
}

# Desktop Entry Specification, "The Exec key": characters that make an argument need double quotes.
_EXEC_RESERVED_CHARS = set(' \t\n"\'\\><~|&;$*?#()`')
_EXEC_QUOTED_ESCAPES = set('"`$\\')
_FIELD_CODE = re.compile(r'%[a-zA-Z]')
_VALUE_ESCAPES = {'s': ' ', 'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}


class SetupError(Exception):
    """A problem the user has to fix before the script can continue, with a message saying how."""


@dataclass
class MenuAction:
    """One right-click menu entry, in the terms every file manager's format needs."""
    name: str
    command: list[str]  # Program and arguments, followed by the selected file when the action runs.
    icon: Optional[str]
    mime_types: list[str]
    extensions: list[str]  # Lowercase, without the dot, for file managers that match by file name.


@dataclass
class UserDirs:
    """The per-user XDG base directories that file managers read their actions from."""
    data: str
    config: str


def _xdg_home(variable: str, *default: str) -> str:
    """Returns an XDG base directory variable, or its default under the home directory when unset or relative."""
    path = os.environ.get(variable, '')
    return path if os.path.isabs(path) else os.path.join(os.path.expanduser('~'), *default)


def data_home() -> str:
    """Returns `$XDG_DATA_HOME`, or its default."""
    return _xdg_home('XDG_DATA_HOME', '.local', 'share')


def user_dirs() -> UserDirs:
    """Returns the current user's XDG data and config homes."""
    return UserDirs(data_home(), _xdg_home('XDG_CONFIG_HOME', '.config'))


def find_desktop_entry() -> Optional[str]:
    """Returns the path of IntraPaint's desktop entry, searched in XDG data directory order, or None if none exists."""
    data_dirs = [data_home()] + (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')
    for data_dir in data_dirs:
        path = os.path.join(data_dir, 'applications', DESKTOP_ENTRY_NAME)
        if data_dir and os.path.isfile(path):
            return path
    return None


def _unescape_value(value: str) -> str:
    """Decodes the backslash escapes the desktop entry format allows in a string value."""
    result = []
    chars = iter(value)
    for char in chars:
        if char == '\\':
            escaped = next(chars, '')
            result.append(_VALUE_ESCAPES.get(escaped, '\\' + escaped))
        else:
            result.append(char)
    return ''.join(result)


def read_desktop_entry(path: str) -> dict[str, str]:
    """Returns the unescaped, untranslated keys of a desktop file's `[Desktop Entry]` group."""
    entry: dict[str, str] = {}
    in_main_group = False
    with open(path, encoding='utf-8') as file:
        for line in file:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('['):
                in_main_group = line == '[Desktop Entry]'
            elif in_main_group and '=' in line:
                key, value = line.split('=', 1)
                entry[key.strip()] = _unescape_value(value.strip())
    return entry


def split_exec(value: str) -> list[str]:
    """Splits an unescaped `Exec` value into arguments, leaving field codes and `%%` as they are."""
    args: list[str] = []
    current: list[str] = []
    in_arg = False  # Distinct from `current` being empty, since `""` is an empty argument.
    in_quotes = False
    chars = iter(value)
    for char in chars:
        if in_quotes:
            if char == '"':
                in_quotes = False
            elif char == '\\':
                escaped = next(chars, '')
                current.append(escaped if escaped in _EXEC_QUOTED_ESCAPES else '\\' + escaped)
            else:
                current.append(char)
        elif char in ' \t\n':
            if in_arg:
                args.append(''.join(current))
                current = []
                in_arg = False
        else:
            in_arg = True
            if char == '"':
                in_quotes = True
            else:
                current.append(char)
    if in_quotes:
        raise SetupError(f'Exec value has an unclosed double quote: {value}')
    if in_arg:
        args.append(''.join(current))
    return args


def _quote_exec_arg(arg: str) -> str:
    """Quotes one literal argument for an `Exec` value, before the value's own escaping."""
    arg = arg.replace('%', '%%')
    if not arg or any(char in _EXEC_RESERVED_CHARS for char in arg):
        arg = '"' + ''.join('\\' + char if char in _EXEC_QUOTED_ESCAPES else char for char in arg) + '"'
    return arg


def exec_value(args: list[str], field_code: str) -> str:
    """Returns the escaped `Exec` value that runs `args` followed by `field_code`, ready to write to a desktop file."""
    value = ' '.join(_quote_exec_arg(arg) for arg in args) + ' ' + field_code
    return value.replace('\\', '\\\\')


def launch_command(entry: dict[str, str], entry_path: str) -> list[str]:
    """Returns the command that starts IntraPaint, from the `Exec` and `Path` keys of its desktop entry."""
    if 'Exec' not in entry:
        raise SetupError(f'{entry_path} has no Exec key. Add one that runs IntraPaint.')
    command = []
    for arg in split_exec(entry['Exec']):
        if arg.startswith('-') or _FIELD_CODE.fullmatch(arg):
            break
        command.append(arg.replace('%%', '%'))
    if not command:
        raise SetupError(f'The Exec key in {entry_path} names no program: ' + entry['Exec'])
    work_dir = entry.get('Path')
    if work_dir:
        command = [os.path.join(work_dir, arg) if not os.path.isabs(arg) and os.path.exists(os.path.join(work_dir, arg))
                   else arg for arg in command]
    if shutil.which(command[0]) is None:
        raise SetupError(f'The program {command[0]} that {entry_path} runs was not found. If IntraPaint has moved, '
                         'update the Exec and Path keys there, then run this script again.')
    return command


def metadata_action(entry_path: str) -> MenuAction:
    """Returns the "View/edit metadata" action for the IntraPaint that a desktop entry launches."""
    entry = read_desktop_entry(entry_path)
    return MenuAction(name=ACTION_NAME,
                      command=launch_command(entry, entry_path) + [METADATA_FLAG],
                      icon=entry.get('Icon') or None,
                      mime_types=sorted(set(METADATA_MIME_TYPES.values())),
                      extensions=sorted(image_format.lower() for image_format in METADATA_MIME_TYPES))


def _is_generated(path: str) -> bool:
    with open(path, encoding='utf-8') as file:
        return GENERATED_KEY in file.read()


def _write_generated(path: str, content: str, executable: bool = False) -> None:
    """Writes a file this script owns, refusing to replace one it didn't write."""
    if os.path.exists(path) and not _is_generated(path):
        raise SetupError(f'{path} already exists and was not written by this script. Move or delete it, then run '
                         'this script again.')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        file.write(content)
    os.chmod(path, 0o755 if executable else 0o644)


def _remove_generated(path: str) -> bool:
    """Deletes a file this script wrote, returning whether it did. A file it didn't write is left with a warning."""
    if not os.path.exists(path):
        return False
    if not _is_generated(path):
        print(f'Leaving {path}: it was not written by this script.', file=sys.stderr)
        return False
    os.remove(path)
    return True


@dataclass
class FileManager:
    """A file manager's right-click integration: where it lives, and how to write and remove it."""
    name: str
    executables: tuple[str, ...]  # Any one of these on PATH means the file manager is installed.
    install: Callable[[MenuAction, UserDirs], list[str]]  # Returns the paths written.
    remove: Callable[[UserDirs], list[str]]  # Returns the paths changed or deleted.

    def is_installed(self) -> bool:
        """Returns whether the file manager's program is on PATH."""
        return any(shutil.which(executable) is not None for executable in self.executables)


def _single_file_manager(name: str, executables: tuple[str, ...], relative_path: str,
                         build: Callable[[MenuAction], list[str]], file_executable: bool = False) -> FileManager:
    """Returns a file manager whose integration is one file under the data home, holding the lines `build` returns."""

    def install_file(action: MenuAction, dirs: UserDirs) -> list[str]:
        path = os.path.join(dirs.data, relative_path)
        _write_generated(path, '\n'.join(build(action)) + '\n', file_executable)
        return [path]

    def remove_file(dirs: UserDirs) -> list[str]:
        path = os.path.join(dirs.data, relative_path)
        return [path] if _remove_generated(path) else []

    return FileManager(name, executables, install_file, remove_file)


def _keyfile_list(values: list[str]) -> str:
    return ''.join(f'{value};' for value in values)


def _dolphin_menu(action: MenuAction) -> list[str]:
    """Returns a KDE service menu, whose Exec follows the Desktop Entry Specification."""
    lines = ['[Desktop Entry]',
             'Type=Service',
             'X-KDE-ServiceTypes=KonqPopupMenu/Plugin',
             f'MimeType={_keyfile_list(action.mime_types)}',
             'Actions=intrapaintMetadata;',
             'X-KDE-Priority=TopLevel',
             f'{GENERATED_KEY}=true',
             '',
             '[Desktop Action intrapaintMetadata]',
             f'Name={action.name}',
             'Exec=' + exec_value(action.command, '%f')]
    if action.icon:
        lines.append(f'Icon={action.icon}')
    return lines


def _nemo_action(action: MenuAction) -> list[str]:
    """Returns a Nemo action.

    Nemo splits Exec with shell quoting rather than the Desktop Entry Specification's, and its `%F` is the selected
    path (`%f` is the display name). The value is a GKeyFile string, so backslashes are doubled.
    """
    command = ' '.join(shlex.quote(arg).replace('%', '%%') for arg in action.command) + ' %F'
    lines = ['[Nemo Action]',
             f'Name={action.name}',
             'Exec=' + command.replace('\\', '\\\\'),
             'Selection=s',
             f'Mimetypes={_keyfile_list(action.mime_types)}',
             f'{GENERATED_KEY}=true']
    if action.icon:
        lines.append(f'Icon-Name={action.icon}')
    return lines


def _file_manager_action(action: MenuAction) -> list[str]:
    """Returns a DES-EMA action, the Desktop Entry Specification extension that libfm and libfm-qt read.

    Its Exec follows the Desktop Entry Specification, and its `%f` is the first selected file's path.
    """
    lines = ['[Desktop Entry]',
             'Type=Action',
             f'Name={action.name}',
             'Profiles=intrapaint_metadata;',
             f'{GENERATED_KEY}=true']
    if action.icon:
        lines.append(f'Icon={action.icon}')
    lines += ['',
              '[X-Action-Profile intrapaint_metadata]',
              f'MimeTypes={_keyfile_list(action.mime_types)}',
              'SelectionCount==1',
              'Exec=' + exec_value(action.command, '%f')]
    return lines


NAUTILUS_SCRIPT_NAME = 'View or edit metadata (IntraPaint)'  # The menu label. A file name cannot hold '/'.


def _nautilus_script(action: MenuAction) -> list[str]:
    """Returns a Nautilus script, which Nautilus lists under "Scripts" for every selection.

    Nautilus can't filter scripts by type, so the script checks the selection itself, with the same MIME detection
    Nautilus uses, and explains a rejection with `notify-send` where it is installed. Nautilus runs it in the
    selection's folder with the selected names as arguments.
    """
    command = ' '.join(shlex.quote(arg) for arg in action.command)
    icon = f'-i {shlex.quote(action.icon)} ' if action.icon else ''
    mime_types = '|'.join(action.mime_types)
    return ['#!/bin/sh',
            f'# {GENERATED_KEY}: added by IntraPaint\'s scripts/file_manager_integration.py, which --remove deletes.',
            'fail() {',
            f'    command -v notify-send >/dev/null && notify-send {icon}{shlex.quote(action.name)} "$1"',
            '    exit 1',
            '}',
            '[ "$#" -eq 1 ] || fail "Select a single image."',
            '[ -f "$1" ] || fail "Only local image files can be opened."',
            'mime_type=$(gio info -a standard::content-type -- "$1" | sed -n \'s/^ *standard::content-type: //p\')',
            'case "$mime_type" in',
            f'    {mime_types}) ;;',
            '    *) fail "IntraPaint cannot edit metadata in $1 ($mime_type)." ;;',
            'esac',
            f'exec {command} "$(realpath -- "$1")"']


# Where distributions install nautilus-python's loader, for the Nautilus 3 and 4 extension APIs.
_NAUTILUS_PYTHON_GLOBS = ('/usr/lib*/nautilus/extensions-*/libnautilus-python.so',
                          '/usr/lib/*/nautilus/extensions-*/libnautilus-python.so')


def _nautilus_python_installed() -> bool:
    return any(glob.glob(pattern) for pattern in _NAUTILUS_PYTHON_GLOBS)


def _nautilus_extension(action: MenuAction) -> list[str]:
    """Returns a nautilus-python extension, which adds a top-level item for one selected local image.

    nautilus-python picks the Nautilus API version before loading it. `get_file_items` takes `(files)` from API 4 and
    `(window, files)` before it. `GLib.spawn_async` detaches the child, so Nautilus is never left with a zombie.
    """
    return ['"""Adds "View/edit metadata (IntraPaint)" to the right-click menu for one selected image."""',
            f'# {GENERATED_KEY}: added by IntraPaint\'s scripts/file_manager_integration.py, which --remove deletes.',
            'from gi.repository import GLib, GObject, Nautilus',
            '',
            f'COMMAND = {action.command!r}',
            f'MIME_TYPES = frozenset({sorted(action.mime_types)!r})',
            '',
            '',
            'class IntraPaintMetadataMenu(GObject.GObject, Nautilus.MenuProvider):',
            '    def get_file_items(self, *args):',
            '        files = args[-1]',
            '        if len(files) != 1:',
            '            return []',
            '        file = files[0]',
            '        if file.get_uri_scheme() != "file" or file.get_mime_type() not in MIME_TYPES:',
            '            return []',
            f'        item = Nautilus.MenuItem(name="IntraPaint::metadata", label={action.name!r})',
            '        item.connect("activate", self._open, file.get_location().get_path())',
            '        return [item]',
            '',
            '    def _open(self, _item, path):',
            '        GLib.spawn_async(COMMAND + [path], flags=GLib.SpawnFlags.SEARCH_PATH)']


def _nautilus_paths(dirs: UserDirs) -> tuple[str, str]:
    """Returns the paths of the Nautilus script and of the nautilus-python extension."""
    return (os.path.join(dirs.data, 'nautilus', 'scripts', NAUTILUS_SCRIPT_NAME),
            os.path.join(dirs.data, 'nautilus-python', 'extensions', 'intrapaint_metadata.py'))


def _install_nautilus(action: MenuAction, dirs: UserDirs) -> list[str]:
    """Writes the extension when nautilus-python is installed, and the script otherwise, removing the other one."""
    script_path, extension_path = _nautilus_paths(dirs)
    if _nautilus_python_installed():
        path, content, unused_path = extension_path, _nautilus_extension(action), script_path
    else:
        path, content, unused_path = script_path, _nautilus_script(action), extension_path
    _write_generated(path, '\n'.join(content) + '\n', executable=path == script_path)
    if _remove_generated(unused_path):
        print(f'Nautilus: removed {unused_path}')
    if _is_running('nautilus'):
        print('Nautilus: it is running, and loads extensions only when it starts. Run "nautilus -q" to load it.')
    return [path]


def _remove_nautilus(dirs: UserDirs) -> list[str]:
    return [path for path in _nautilus_paths(dirs) if _remove_generated(path)]


THUNAR_UNIQUE_ID = 'intrapaint-metadata'
# One <action> holding THUNAR_UNIQUE_ID, with the whitespace around it, never reaching into a neighboring action.
_THUNAR_ACTION = re.compile(r'[ \t]*<action>(?:(?!</action>).)*?<unique-id>' + re.escape(THUNAR_UNIQUE_ID)
                            + r'</unique-id>.*?</action>[ \t]*\n?', re.DOTALL)
_THUNAR_EMPTY_ACTIONS = '<?xml version="1.0" encoding="UTF-8"?>\n<actions>\n</actions>\n'


def _thunar_actions_path(dirs: UserDirs) -> str:
    return os.path.join(dirs.config, 'Thunar', 'uca.xml')


def _thunar_default_actions() -> str:
    """Returns the system `uca.xml` Thunar shows when the user has none, so creating the user's file hides nothing."""
    for config_dir in (os.environ.get('XDG_CONFIG_DIRS') or '/etc/xdg').split(':'):
        path = os.path.join(config_dir, 'Thunar', 'uca.xml')
        if config_dir and os.path.isfile(path):
            with open(path, encoding='utf-8') as file:
                return file.read()
    return _THUNAR_EMPTY_ACTIONS


def _thunar_action(action: MenuAction) -> str:
    """Returns Thunar's `<action>` element.

    Thunar shell-quotes the path it substitutes for `%f`, then splits the command with shell quoting.
    """
    command = ' '.join(shlex.quote(arg).replace('%', '%%') for arg in action.command) + ' %f'
    patterns = ';'.join(f'*.{extension};*.{extension.upper()}' for extension in action.extensions)
    lines = ['<action>',
             '\t<icon>' + xml_escape(action.icon or '') + '</icon>',
             f'\t<name>{xml_escape(action.name)}</name>',
             f'\t<unique-id>{THUNAR_UNIQUE_ID}</unique-id>',
             f'\t<command>{xml_escape(command)}</command>',
             '\t<description></description>',
             '\t<range>1-1</range>',
             f'\t<patterns>{xml_escape(patterns)}</patterns>',
             '\t<image-files/>',
             '</action>']
    return '\n'.join(lines) + '\n'


def _install_thunar(action: MenuAction, dirs: UserDirs) -> list[str]:
    """Adds the action to Thunar's `uca.xml`, replacing an earlier copy and leaving the user's own actions alone.

    The file is edited as text: Thunar writes an XML declaration that strict parsers reject.
    """
    path = _thunar_actions_path(dirs)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as file:
            text = file.read()
    else:
        text = _thunar_default_actions()
    text = _THUNAR_ACTION.sub('', text)
    end = text.rfind('</actions>')
    if end < 0:
        raise SetupError(f'{path} has no closing </actions> tag. Fix or move the file, then run this script again.')
    text = text[:end] + _thunar_action(action) + text[end:]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        file.write(text)
    if _is_running('thunar', 'Thunar'):
        print('Thunar: it is running, and reads uca.xml only when it starts. Run "thunar -q" to load the action.')
    return [path]


def _remove_thunar(dirs: UserDirs) -> list[str]:
    """Removes the action from Thunar's `uca.xml`, keeping the file and the user's own actions."""
    path = _thunar_actions_path(dirs)
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as file:
        text = file.read()
    remaining = _THUNAR_ACTION.sub('', text)
    if remaining == text:
        return []
    with open(path, 'w', encoding='utf-8') as file:
        file.write(remaining)
    return [path]


def _is_running(*names: str) -> bool:
    """Returns whether a process of the current user has one of `names` as its command name."""
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            if os.stat(f'/proc/{pid}').st_uid != os.getuid():
                continue
            with open(f'/proc/{pid}/comm', encoding='utf-8') as file:
                if file.read().strip() in names:
                    return True
        except OSError:
            continue
    return False


FILE_MANAGERS = [
    # KF6 ignores a user's service menu unless it is executable.
    _single_file_manager('Dolphin', ('dolphin',), os.path.join('kio', 'servicemenus', 'intrapaint-metadata.desktop'),
                         _dolphin_menu, file_executable=True),
    _single_file_manager('Nemo', ('nemo',), os.path.join('nemo', 'actions', 'intrapaint-metadata.nemo_action'),
                         _nemo_action),
    _single_file_manager('PCManFM', ('pcmanfm', 'pcmanfm-qt'),
                         os.path.join('file-manager', 'actions', 'intrapaint-metadata.desktop'), _file_manager_action),
    FileManager('Thunar', ('thunar',), _install_thunar, _remove_thunar),
    FileManager('Nautilus', ('nautilus',), _install_nautilus, _remove_nautilus),
]


def install(entry_path: Optional[str]) -> None:
    """Adds the metadata action to every installed file manager."""
    entry_path = entry_path or find_desktop_entry()
    if entry_path is None:
        raise SetupError(f'No {DESKTOP_ENTRY_NAME} found in the applications folder of {data_home()} or '
                         '$XDG_DATA_DIRS. Create one that runs IntraPaint, or pass its path with --desktop-entry.')
    if not os.path.isfile(entry_path):
        raise SetupError(f'{entry_path} does not exist.')
    action = metadata_action(entry_path)
    print(f'Launch command from {entry_path}: ' + ' '.join(action.command))
    dirs = user_dirs()
    found = [manager for manager in FILE_MANAGERS if manager.is_installed()]
    for manager in FILE_MANAGERS:
        if manager not in found:
            print(f'{manager.name}: not installed, skipped.')
            continue
        for path in manager.install(action, dirs):
            print(f'{manager.name}: wrote {path}')
    if not found:
        names = ', '.join(manager.name for manager in FILE_MANAGERS)
        raise SetupError(f'None of the supported file managers ({names}) were found on PATH.')


def remove() -> None:
    """Removes the metadata action from every supported file manager."""
    dirs = user_dirs()
    for manager in FILE_MANAGERS:
        removed = manager.remove(dirs)
        for path in removed:
            print(f'{manager.name}: removed the action from {path}' if os.path.exists(path)
                  else f'{manager.name}: removed {path}')
        if not removed:
            print(f'{manager.name}: nothing to remove.')


def main() -> int:
    """Runs the install or the removal, returning the exit code."""
    parser = argparse.ArgumentParser(description='Add or remove the IntraPaint metadata action in Linux file '
                                                 'manager right-click menus, for the current user.')
    parser.add_argument('--remove', action='store_true', help='remove the actions an earlier run added')
    parser.add_argument('--desktop-entry', metavar='PATH',
                        help=f'IntraPaint desktop entry to read the launch command from (default: {DESKTOP_ENTRY_NAME} '
                             'in the XDG data directories)')
    args = parser.parse_args()
    try:
        if args.remove:
            remove()
        else:
            install(args.desktop_entry)
    except SetupError as err:
        print(f'Error: {err}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
