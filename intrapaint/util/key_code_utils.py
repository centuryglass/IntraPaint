"""Utilities for managing Qt keycodes and strings, and displaying input hints."""
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

from intrapaint.util.visual.text_drawing_utils import get_key_display_string

KEY_REQUIRES_SHIFT = '~!@#$%^&*()_+{}|:<>?"'


def get_key_code(key_string: str) -> Qt.Key:
    """Get a key code for a given key string, or throw ValueError if the key string was invalid."""
    key = QKeySequence(key_string)
    # noinspection PyUnresolvedReferences
    if key.count() != 1 or key[0] == Qt.Key.Key_unknown:
        raise ValueError(f'Expected a single key string, got "{key_string}" (key count={key.count()})')
    # noinspection PyUnresolvedReferences
    return key[0].key()


def get_key_string(key: Qt.Key) -> str:
    """Gets the string representation of a given key."""
    return QKeySequence(key).toString()


def get_key_with_modifiers(key_string: str) -> tuple[Optional[Qt.Key], Qt.KeyboardModifier]:
    """Converts a key string to a key code and a set of key modifiers. A trailing `+` is the plus key itself, as in
       `+` or `Ctrl++`, and a trailing `,` is the comma key, as in `,` or `Ctrl+,`."""
    assert key_string == ',' or key_string.endswith('+,') or ',' not in key_string, \
        f'Expected single key with possible modifiers, got key list {key_string}'
    modifiers = Qt.KeyboardModifier.NoModifier
    if key_string == '+':
        keys = ['+']
    elif key_string.endswith('++'):
        keys = [*key_string[:-2].split('+'), '+']
    else:
        keys = key_string.split('+')
    if len(keys) > 1:
        modifiers = get_modifiers(keys[:-1])
    try:
        key = get_key_code(keys[-1])
    except ValueError:
        modifiers = get_modifiers(keys)
        key = None
    if keys[-1] and keys[-1] in KEY_REQUIRES_SHIFT:
        modifiers = modifiers | Qt.KeyboardModifier.ShiftModifier
    return key, modifiers


def get_modifiers(modifier_str: str | list[str]) -> Qt.KeyboardModifier:
    """Return the modifiers represented by a string."""
    modifiers = Qt.KeyboardModifier.NoModifier
    if not isinstance(modifier_str, list):
        modifier_str = modifier_str.split('+')
    for mod_str in modifier_str:
        if not mod_str:
            continue  # An empty binding means no modifier.
        match mod_str.lower():
            case 'control' | 'ctrl':
                modifiers = modifiers | Qt.KeyboardModifier.ControlModifier
            case 'shift':
                modifiers = modifiers | Qt.KeyboardModifier.ShiftModifier
            case 'alt':
                modifiers = modifiers | Qt.KeyboardModifier.AltModifier
            case 'meta' | 'super':
                modifiers = modifiers | Qt.KeyboardModifier.MetaModifier
            case _:
                raise ValueError(f'Unexpected modifier key string {mod_str}')
    return modifiers


def get_modifier_string(modifiers: Qt.KeyboardModifier) -> str:
    """Get the string representation of one or more keyboard modifiers."""
    mod_strings = []
    for code, name in ((Qt.KeyboardModifier.AltModifier, 'Alt'),
                       (Qt.KeyboardModifier.ShiftModifier, 'Shift'),
                       (Qt.KeyboardModifier.ControlModifier, 'Ctrl'),
                       (Qt.KeyboardModifier.MetaModifier, 'Meta')):
        if (code & modifiers) == code:
            mod_strings.append(get_key_display_string(name, rich_text=False))
    return '+'.join(mod_strings)


# Keys no configurable binding may use, as binding text. Escape cancels and Enter/Return confirm throughout the app,
# and Tab/Shift+Tab move focus. `is_reserved_binding` defines which modifiers each takes.
RESERVED_KEY_TEXTS = ('Esc', 'Tab', 'Shift+Tab', 'Return', 'Enter')

_RESERVED_KEY_MODIFIERS: dict[Qt.Key, tuple[Qt.KeyboardModifier, ...]] = {
    Qt.Key.Key_Tab: (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier),
    Qt.Key.Key_Backtab: (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier),
    Qt.Key.Key_Return: (Qt.KeyboardModifier.NoModifier,),
    Qt.Key.Key_Enter: (Qt.KeyboardModifier.NoModifier,),
}


def is_reserved_binding(text: str) -> bool:
    """Returns whether binding text uses a key in `RESERVED_KEY_TEXTS`, compared by key and modifiers, not spelling.

    Escape is reserved with any modifiers, because cancel actions take it whatever is held. Tab and Backtab are
    reserved unmodified or with Shift, since Qt records Shift+Tab as Shift+Backtab. Return and Enter are reserved only
    unmodified. A multi-key sequence is reserved if any of its keys is.
    """
    if text.strip() == '':
        return False
    sequence = QKeySequence(text)
    for i in range(sequence.count()):
        # noinspection PyUnresolvedReferences
        combination = sequence[i]
        key = combination.key()
        modifiers = combination.keyboardModifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if key == Qt.Key.Key_Escape:
            return True
        if key in _RESERVED_KEY_MODIFIERS and modifiers in _RESERVED_KEY_MODIFIERS[key]:
            return True
    return False
