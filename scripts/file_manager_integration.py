"""Adds a "View/edit metadata" action to the right-click menu of each installed Linux file manager.

The action runs `<IntraPaint> --metadata <file>`, which opens only the metadata window. The `<IntraPaint>` command comes
from IntraPaint's desktop entry (`DESKTOP_ENTRY_NAME` in the XDG data directories, or `--desktop-entry`): the `Exec`
arguments before the first option or field code, with relative paths resolved against the entry's `Path`. The entry can
run either a bundle or `python IntraPaint.py`.

Every file the script writes carries `GENERATED_KEY`. `--remove` deletes only files that have it, from every supported
file manager whether or not it is still installed, and an install never overwrites a file without it. The generated
files hold the absolute command, so rerun the script after moving IntraPaint.

Changes are per user, under `$XDG_DATA_HOME`. Standard library only, so it runs with any system Python 3.

Usage:
    python3 scripts/file_manager_integration.py [--desktop-entry PATH]   # add the action to each file manager found
    python3 scripts/file_manager_integration.py --remove                 # remove what an install added
"""
import argparse
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from typing import Callable, Optional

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


def data_home() -> str:
    """Returns `$XDG_DATA_HOME`, or its default when it is unset or relative."""
    path = os.environ.get('XDG_DATA_HOME', '')
    return path if os.path.isabs(path) else os.path.join(os.path.expanduser('~'), '.local', 'share')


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
                      mime_types=sorted(set(METADATA_MIME_TYPES.values())))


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
    install: Callable[[MenuAction, str], list[str]]  # (action, data home) -> paths written
    remove: Callable[[str], list[str]]  # data home -> paths removed

    def is_installed(self) -> bool:
        """Returns whether the file manager's program is on PATH."""
        return any(shutil.which(executable) is not None for executable in self.executables)


def _single_file_manager(name: str, executables: tuple[str, ...], relative_path: str,
                         build: Callable[[MenuAction], list[str]], file_executable: bool = False) -> FileManager:
    """Returns a file manager whose integration is one file under the data home, holding the lines `build` returns."""

    def install_file(action: MenuAction, home: str) -> list[str]:
        path = os.path.join(home, relative_path)
        _write_generated(path, '\n'.join(build(action)) + '\n', file_executable)
        return [path]

    def remove_file(home: str) -> list[str]:
        path = os.path.join(home, relative_path)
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


FILE_MANAGERS = [
    # KF6 ignores a user's service menu unless it is executable.
    _single_file_manager('Dolphin', ('dolphin',), os.path.join('kio', 'servicemenus', 'intrapaint-metadata.desktop'),
                         _dolphin_menu, file_executable=True),
    _single_file_manager('Nemo', ('nemo',), os.path.join('nemo', 'actions', 'intrapaint-metadata.nemo_action'),
                         _nemo_action),
    _single_file_manager('PCManFM', ('pcmanfm', 'pcmanfm-qt'),
                         os.path.join('file-manager', 'actions', 'intrapaint-metadata.desktop'), _file_manager_action),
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
    home = data_home()
    found = [manager for manager in FILE_MANAGERS if manager.is_installed()]
    for manager in FILE_MANAGERS:
        if manager not in found:
            print(f'{manager.name}: not installed, skipped.')
            continue
        for path in manager.install(action, home):
            print(f'{manager.name}: wrote {path}')
    if not found:
        names = ', '.join(manager.name for manager in FILE_MANAGERS)
        raise SetupError(f'None of the supported file managers ({names}) were found on PATH.')


def remove() -> None:
    """Removes the metadata action from every supported file manager."""
    home = data_home()
    for manager in FILE_MANAGERS:
        removed = manager.remove(home)
        for path in removed:
            print(f'{manager.name}: removed {path}')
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
