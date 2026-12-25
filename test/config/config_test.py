"""Tests for `Config` behavior that doesn't depend on a particular config file's contents, and for how the real
definition files map onto the config classes.

Most tests use `_ScratchConfig`, a private `Config` backed by a temporary definition file that covers every value type.
The test's own configs stay untouched, so these tests can construct, save and reload a config freely.
"""
import json
import os
import shutil
import tempfile
import threading
import warnings
from typing import Any
from unittest.mock import patch

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QCheckBox, QLabel
from shiboken6 import delete

from intrapaint.config import application_config
from intrapaint.config.a1111_config import A1111Config
from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import Config, CONFIG_VERSION_KEY
from intrapaint.config.config_entry import RangeKey
from intrapaint.config.config_from_key import config_for_key
from intrapaint.config.definition_tr_contexts import CONFIG_DEFINITION_FILES, HELP_DEFINITIONS_FILE
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.theme import THEME_INK, THEME_SYSTEM
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

# Upper bound for a worker thread that should finish immediately. Only a deadlock reaches it.
THREAD_JOIN_TIMEOUT_SECONDS = 10.0

TEST_KEY = 'test_flag'

# The version `_ScratchConfig` writes: one migration, from unversioned files.
CURRENT_VERSION = 1

# The largest seed the seed fields accept, beyond the range of a signed 64-bit int:
BIG_INT_MAX = 2 ** 64 - 1

# Definitions for _ScratchConfig, one or more for each value type the definition format supports:
BOOL_KEY = 'test_flag'
INT_KEY = 'test_int'
BIG_INT_KEY = 'test_big_int'
FLOAT_KEY = 'test_float'
STR_KEY = 'test_str'
OPTION_KEY = 'test_option'
SIZE_KEY = 'test_size'
LIST_KEY = 'test_list'
DICT_KEY = 'test_dict'
UNSAVED_KEY = 'test_unsaved'
SCRATCH_DEFINITIONS: dict[str, dict[str, Any]] = {
    BOOL_KEY: {'type': 'bool', 'default': False},
    INT_KEY: {'type': 'int', 'default': 5, 'range_options': {'min': 1, 'max': 10, 'step': 1}},
    BIG_INT_KEY: {'type': 'int', 'default': -1, 'range_options': {'min': -1, 'max': BIG_INT_MAX, 'step': 1}},
    FLOAT_KEY: {'type': 'float', 'default': 0.5, 'range_options': {'min': 0.0, 'max': 1.0, 'step': 0.1}},
    STR_KEY: {'type': 'string', 'default': 'text'},
    OPTION_KEY: {'type': 'string', 'default': 'first', 'options': ['first', 'second']},
    SIZE_KEY: {'type': 'Size', 'default': '64x32'},
    LIST_KEY: {'type': 'list', 'default': ['a']},
    DICT_KEY: {'type': 'dict', 'default': {'inner': 1}},
    UNSAVED_KEY: {'type': 'string', 'default': 'not saved', 'saved': False},
}
DEFAULT_VALUES: dict[str, Any] = {
    BOOL_KEY: False,
    INT_KEY: 5,
    BIG_INT_KEY: -1,
    FLOAT_KEY: 0.5,
    STR_KEY: 'text',
    OPTION_KEY: 'first',
    SIZE_KEY: QSize(64, 32),
    LIST_KEY: ['a'],
    DICT_KEY: {'inner': 1},
    UNSAVED_KEY: 'not saved',
}
# A valid non-default value for each key:
CHANGED_VALUES: dict[str, Any] = {
    BOOL_KEY: True,
    INT_KEY: 10,
    BIG_INT_KEY: BIG_INT_MAX,
    FLOAT_KEY: 0.25,
    STR_KEY: 'changed',
    OPTION_KEY: 'second',
    SIZE_KEY: QSize(16, 8),
    LIST_KEY: ['b', 'c'],
    DICT_KEY: {'inner': 2, 'other': 'x'},
    UNSAVED_KEY: 'changed',
}
# A value of the wrong type for each key:
WRONG_TYPE_VALUES: dict[str, Any] = {
    BOOL_KEY: 1,
    INT_KEY: 2.0,
    BIG_INT_KEY: 2.0,
    FLOAT_KEY: 1,
    STR_KEY: 3,
    OPTION_KEY: 3,
    SIZE_KEY: '16x8',
    LIST_KEY: 'a',
    DICT_KEY: ['inner'],
    UNSAVED_KEY: None,
}

CONFIG_DEFINITION_DIR = os.path.join(PROJECT_ROOT, 'intrapaint', 'resources', 'config')
DEFINITION_FILE_CLASSES: dict[str, type[Config]] = {
    'application_config_definitions.json': AppConfig,
    'cache_value_definitions.json': Cache,
    'key_config_definitions.json': KeyConfig,
    'a1111_setting_definitions.json': A1111Config,
}


class _ScratchConfig(Config):
    """A `Config` that no `AppServices` owns, backed by files in a temporary directory."""

    def __init__(self, definition_path: str, json_path: str) -> None:
        super().__init__(definition_path, json_path)


class ConfigTest(IntraPaintTestCase):
    """Tests for `Config`."""

    def setUp(self) -> None:
        super().setUp()
        self.temp_dir = tempfile.mkdtemp(prefix='intrapaint-config-test-')
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.definition_path = os.path.join(self.temp_dir, 'scratch_definitions.json')
        self.json_path = os.path.join(self.temp_dir, 'scratch.json')
        definitions = {key: {'label': key, 'category': 'Test', 'description': key, 'saved': True, **definition}
                       for key, definition in SCRATCH_DEFINITIONS.items()}
        with open(self.definition_path, 'w', encoding='utf-8') as file:
            json.dump(definitions, file)

    def _config(self) -> _ScratchConfig:
        """Creates a scratch config from the definition file, loading the saved JSON file if it exists.

        Its save timer stops at cleanup. Otherwise a save scheduled by `set` would fire in a later test, after the
        temporary directory is gone. Cleanup also drops its connections, whose callbacks often refer back to the
        config and would leave Qt objects in a reference cycle.
        """
        config = _ScratchConfig(self.definition_path, self.json_path)
        self.addCleanup(config.close)
        self.addCleanup(config._save_timer.stop)  # pylint: disable=protected-access
        return config

    def _change_definition(self, key: str, **fields: Any) -> None:
        """Updates fields of a key in the scratch definition file, as if a later release had edited it."""
        with open(self.definition_path, encoding='utf-8') as file:
            definitions = json.load(file)
        definitions[key].update(fields)
        with open(self.definition_path, 'w', encoding='utf-8') as file:
            json.dump(definitions, file)

    def _write_saved_values(self, values: dict[str, Any]) -> None:
        with open(self.json_path, 'w', encoding='utf-8') as file:
            json.dump(values, file)

    def _read_saved_values(self) -> dict[str, Any]:
        with open(self.json_path, encoding='utf-8') as file:
            return json.load(file)

    def test_get_returns_defaults(self) -> None:
        """A new config with no saved file returns each definition's default, converted to its type."""
        config = self._config()
        for key, expected in DEFAULT_VALUES.items():
            with self.subTest(key=key):
                self.assertEqual(config.get(key), expected)
                self.assertIs(type(config.get(key)), type(expected))

    def test_get_returns_copies(self) -> None:
        """Changing a list, dict or QSize returned by `get` leaves the stored value unchanged."""
        config = self._config()
        config.get(LIST_KEY).append('changed')
        config.get(DICT_KEY)['inner'] = 'changed'
        config.get(SIZE_KEY).setWidth(1)
        self.assertEqual(config.get(LIST_KEY), DEFAULT_VALUES[LIST_KEY])
        self.assertEqual(config.get(DICT_KEY), DEFAULT_VALUES[DICT_KEY])
        self.assertEqual(config.get(SIZE_KEY), DEFAULT_VALUES[SIZE_KEY])

    def test_set_and_connect(self) -> None:
        """`set` changes each value type and calls its connected callbacks with the new value."""
        config = self._config()
        for key, new_value in CHANGED_VALUES.items():
            with self.subTest(key=key):
                calls: list[Any] = []
                config.connect(self, key, calls.append)
                config.set(key, new_value, save_change=False)
                self.assertEqual(config.get(key), new_value)
                self.assertEqual(calls, [new_value])

    def test_connect_accepts_qt_methods(self) -> None:
        """`connect` takes a Qt built-in method as the callback, and `set` calls it with the new value."""
        config = self._config()
        checkbox = QCheckBox()
        checkbox.setChecked(config.get(BOOL_KEY))
        config.connect(checkbox, BOOL_KEY, checkbox.setChecked)
        config.set(BOOL_KEY, not config.get(BOOL_KEY), save_change=False)
        self.assertEqual(checkbox.isChecked(), config.get(BOOL_KEY))

    def test_set_unchanged_value_skips_callbacks(self) -> None:
        """Setting the value a key already holds doesn't call its callbacks."""
        config = self._config()
        calls: list[Any] = []
        config.connect(self, STR_KEY, calls.append)
        config.set(STR_KEY, DEFAULT_VALUES[STR_KEY], save_change=False)
        self.assertEqual(calls, [])

    def test_disconnect_stops_callbacks(self) -> None:
        """After `disconnect`, and after `disconnect_all`, a callback no longer runs."""
        config = self._config()
        calls: list[Any] = []
        config.connect(self, STR_KEY, calls.append)
        config.connect(self, INT_KEY, calls.append)
        config.disconnect(self, STR_KEY)
        config.set(STR_KEY, 'changed', save_change=False)
        self.assertEqual(calls, [])
        config.disconnect_all(self)
        config.set(INT_KEY, 2, save_change=False)
        self.assertEqual(calls, [])

    def test_connect_replaces_callback_for_same_object(self) -> None:
        """A second `connect` with the same object and key replaces the first callback."""
        config = self._config()
        first_calls: list[Any] = []
        second_calls: list[Any] = []
        config.connect(self, STR_KEY, first_calls.append)
        config.connect(self, STR_KEY, second_calls.append)
        config.set(STR_KEY, 'changed', save_change=False)
        self.assertEqual(first_calls, [])
        self.assertEqual(second_calls, ['changed'])

    def test_set_wrong_type_raises_type_error(self) -> None:
        """Setting a value of another type raises TypeError and keeps the old value."""
        config = self._config()
        for key, wrong_value in WRONG_TYPE_VALUES.items():
            with self.subTest(key=key):
                with self.assertRaises(TypeError):
                    config.set(key, wrong_value, save_change=False)
                self.assertEqual(config.get(key), DEFAULT_VALUES[key])

    def test_range_limits(self) -> None:
        """Numeric keys accept their range limits, reject values outside them, and report them through `get`."""
        config = self._config()
        for key, minimum, maximum, step, below, above in ((INT_KEY, 1, 10, 1, 0, 11),
                                                          (BIG_INT_KEY, -1, BIG_INT_MAX, 1, -2, BIG_INT_MAX + 1),
                                                          (FLOAT_KEY, 0.0, 1.0, 0.1, -0.01, 1.01)):
            with self.subTest(key=key):
                self.assertEqual(config.get(key, RangeKey.MIN), minimum)
                self.assertEqual(config.get(key, RangeKey.MAX), maximum)
                self.assertEqual(config.get(key, RangeKey.STEP), step)
                for valid_value in (minimum, maximum):
                    config.set(key, valid_value, save_change=False)
                    self.assertEqual(config.get(key), valid_value)
                for invalid_value in (below, above):
                    with self.assertRaises(ValueError):
                        config.set(key, invalid_value, save_change=False)
                    self.assertEqual(config.get(key), maximum)

    def test_big_int_key_stores_text_as_int(self) -> None:
        """An int key whose range exceeds a C int stores decimal text as an int, and passes the int to callbacks, at
        every magnitude a seed field accepts."""
        config = self._config()
        calls: list[Any] = []
        config.connect(self, BIG_INT_KEY, calls.append)
        for value in (5, -1, 2 ** 31, 2 ** 63, BIG_INT_MAX):
            with self.subTest(value=value):
                config.set(BIG_INT_KEY, str(value), save_change=False)
                self.assertEqual(config.get(BIG_INT_KEY), value)
                self.assertIs(type(config.get(BIG_INT_KEY)), int)
                self.assertEqual(calls[-1], value)
                self.assertIs(type(calls[-1]), int)

    def test_big_int_key_rejects_invalid_text(self) -> None:
        """Text that isn't an integer raises TypeError, and an integer outside the range raises ValueError. Neither
        changes the value. Ordinary int keys still reject text."""
        config = self._config()
        for text in ('', '12.5', 'seed'):
            with self.subTest(text=text):
                with self.assertRaises(TypeError):
                    config.set(BIG_INT_KEY, text, save_change=False)
        with self.assertRaises(ValueError):
            config.set(BIG_INT_KEY, str(BIG_INT_MAX + 1), save_change=False)
        self.assertEqual(config.get(BIG_INT_KEY), DEFAULT_VALUES[BIG_INT_KEY])
        with self.assertRaises(TypeError):
            config.set(INT_KEY, '7', save_change=False)

    def test_big_int_saved_as_text_loads_as_int(self) -> None:
        """A big int key saved as text loads as an int, and a saved default in text form is dropped on the next
        write."""
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION,
                                  BIG_INT_KEY: {'min': -1, 'max': BIG_INT_MAX, 'step': 1, 'value': str(BIG_INT_MAX)},
                                  INT_KEY: {'min': 1, 'max': 10, 'step': 1, 'value': 7}})
        config = self._config()
        self.assertEqual(config.get(BIG_INT_KEY), BIG_INT_MAX)
        self.assertIs(type(config.get(BIG_INT_KEY)), int)
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION,
                                  BIG_INT_KEY: {'min': -1, 'max': BIG_INT_MAX, 'step': 1, 'value': '-1'},
                                  INT_KEY: {'min': 1, 'max': 10, 'step': 1, 'value': 7}})
        config = self._config()
        config.set(INT_KEY, 8, save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertNotIn(BIG_INT_KEY, self._read_saved_values())

    def test_options(self) -> None:
        """A key with an options list rejects other values, unless `add_missing_options` adds them to the list."""
        config = self._config()
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'second'])
        with self.assertRaises(ValueError):
            config.set(OPTION_KEY, 'third', save_change=False)
        self.assertEqual(config.get(OPTION_KEY), 'first')
        config.set(OPTION_KEY, 'third', save_change=False, add_missing_options=True)
        self.assertEqual(config.get(OPTION_KEY), 'third')
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'second', 'third'])
        self.assertEqual(config.get_option_index(OPTION_KEY), 2)
        with self.assertRaises(RuntimeError):
            config.get_options(STR_KEY)

    def test_update_options_replaces_invalid_value(self) -> None:
        """Replacing the options list notifies option listeners, and moves a value no longer listed to the first
        new option."""
        config = self._config()
        option_lists: list[list[Any]] = []
        values: list[Any] = []
        config.connect_to_option_changes(self, OPTION_KEY, option_lists.append)
        config.connect(self, OPTION_KEY, values.append)
        config.update_options(OPTION_KEY, ['x', 'y'])
        self.assertEqual(option_lists, [['x', 'y']])
        self.assertEqual(config.get(OPTION_KEY), 'x')
        self.assertEqual(values, ['x'])

    def test_callback_setting_the_value_again_leaves_no_stale_callback(self) -> None:
        """When a callback sets its key again, no callback is left holding the value it replaced."""
        config = self._config()
        last_seen: dict[str, Any] = {}

        def _clamp(value: int) -> None:
            last_seen['clamp'] = value
            if value > 7:
                config.set(INT_KEY, 7, save_change=False)

        config.connect('before', INT_KEY, lambda value: last_seen.__setitem__('before', value))
        config.connect('clamp', INT_KEY, _clamp)
        config.connect('after', INT_KEY, lambda value: last_seen.__setitem__('after', value))
        config.set(INT_KEY, 9, save_change=False)
        self.assertEqual(config.get(INT_KEY), 7)
        self.assertEqual(last_seen, {'before': 7, 'clamp': 7, 'after': 7})

    def test_callback_disconnecting_itself_stops_later_calls(self) -> None:
        """A callback that disconnects itself during a change doesn't run again, and the other callbacks still do."""
        config = self._config()
        once_calls: list[Any] = []
        other_calls: list[Any] = []

        def _once(value: str) -> None:
            once_calls.append(value)
            config.disconnect('once', STR_KEY)

        config.connect('once', STR_KEY, _once)
        config.connect('other', STR_KEY, other_calls.append)
        config.set(STR_KEY, 'first', save_change=False)
        config.set(STR_KEY, 'second', save_change=False)
        self.assertEqual(once_calls, ['first'])
        self.assertEqual(other_calls, ['first', 'second'])

    def test_deleted_owner_is_disconnected(self) -> None:
        """Once an owner widget is deleted, `set` and `update_options` don't raise, and its callbacks stop running.

        The first change after the deletion may still call a callback, so only later changes are checked.
        """
        config = self._config()
        label = QLabel()
        value_calls: list[Any] = []
        option_calls: list[Any] = []

        def _show_value(value: str) -> None:
            value_calls.append(value)
            label.setText(value)

        def _show_options(options: list[Any]) -> None:
            option_calls.append(options)
            label.setText(', '.join(options))

        config.connect(label, STR_KEY, _show_value)
        config.connect_to_option_changes(label, OPTION_KEY, _show_options)
        delete(label)
        config.set(STR_KEY, 'first', save_change=False)
        config.update_options(OPTION_KEY, ['x', 'y'])
        value_call_count = len(value_calls)
        option_call_count = len(option_calls)
        config.set(STR_KEY, 'second', save_change=False)
        config.update_options(OPTION_KEY, ['y', 'z'])
        self.assertEqual(len(value_calls), value_call_count)
        self.assertEqual(len(option_calls), option_call_count)
        self.assertEqual(config.get(STR_KEY), 'second')
        self.assertEqual(config.get(OPTION_KEY), 'y')

    def test_remove_connection_after_qt_deleted_its_objects(self) -> None:
        """Removing a connection whose notifier, connection or owner Qt already deleted (as at quit) doesn't raise."""
        for deleted in ('notifier', 'connection', 'owner'):
            with self.subTest(deleted=deleted):
                config = _ScratchConfig(self.definition_path, self.json_path)
                self.addCleanup(config._save_timer.stop)  # pylint: disable=protected-access
                self.addCleanup(config.close)
                owner = QLabel()
                config.connect(owner, STR_KEY, lambda _value: None)
                config.connect_to_option_changes(owner, OPTION_KEY, lambda _options: None)
                connections = [config._connected[STR_KEY][owner],  # pylint: disable=protected-access
                               config._option_connected[OPTION_KEY][owner]]  # pylint: disable=protected-access
                if deleted == 'notifier':
                    delete(config._notifiers[STR_KEY])  # pylint: disable=protected-access
                    delete(config._notifiers[OPTION_KEY])  # pylint: disable=protected-access
                elif deleted == 'connection':
                    for connection in connections:
                        delete(connection)
                else:
                    delete(owner)
                for connection in connections:
                    config._remove_connection(connection)  # pylint: disable=protected-access
                self.assertNotIn(owner, config._connected[STR_KEY])  # pylint: disable=protected-access

    def test_removing_a_connection_twice_does_not_warn(self) -> None:
        """Removing a connection its owner's deletion already removed emits no PySide disconnect warning.

        `close` does this when a garbage collection pass deletes an owner while it copies a registry.
        """
        config = self._config()
        owner = QLabel()
        config.connect(owner, STR_KEY, lambda _value: None)
        config.connect_to_option_changes(owner, OPTION_KEY, lambda _options: None)
        connections = [config._connected[STR_KEY][owner],  # pylint: disable=protected-access
                       config._option_connected[OPTION_KEY][owner]]  # pylint: disable=protected-access
        delete(owner)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            for connection in connections:
                config._remove_connection(connection)  # pylint: disable=protected-access
        self.assertEqual([str(warning.message) for warning in caught], [])

    def test_get_inner_key(self) -> None:
        """`get` with an inner key reads one entry of a dict value, returning None for a missing entry, and raises
        TypeError for a value that is neither a dict nor a range."""
        config = self._config()
        self.assertEqual(config.get(DICT_KEY, 'inner'), DEFAULT_VALUES[DICT_KEY]['inner'])
        self.assertIsNone(config.get(DICT_KEY, 'missing'))
        with self.assertRaises(TypeError):
            config.get(STR_KEY, 'inner')

    def test_missing_key_raises_key_error(self) -> None:
        """Every method that takes a key raises KeyError for a key the config doesn't define."""
        config = self._config()
        for name, call in (('get', lambda: config.get('missing')),
                           ('set', lambda: config.set('missing', 1, save_change=False)),
                           ('connect', lambda: config.connect(self, 'missing', lambda _: None)),
                           ('disconnect', lambda: config.disconnect(self, 'missing')),
                           ('get_label', lambda: config.get_label('missing')),
                           ('get_data_type', lambda: config.get_data_type('missing')),
                           ('get_options', lambda: config.get_options('missing'))):
            with self.subTest(method=name):
                with self.assertRaises(KeyError):
                    call()

    def test_missing_key_raises_key_error_on_shared_configs(self) -> None:
        """The shared configs raise KeyError for an unknown key, and so does looking up its owner."""
        for config in (self.app_config, self.cache, self.key_config):
            with self.subTest(config=type(config).__name__):
                with self.assertRaises(KeyError):
                    config.get('not_a_config_key')
        with self.assertRaises(KeyError):
            config_for_key('not_a_config_key', self.app_config, self.cache, self.key_config)

    def test_new_config_writes_defaults(self) -> None:
        """A config with no saved file creates one holding only its version, since nothing differs from the
        defaults."""
        self._config()
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: CURRENT_VERSION})

    def test_saved_file_format(self) -> None:
        """Changed values are written in the saved file format. Ranged values are saved without their ranges."""
        config = self._config()
        for key, new_value in CHANGED_VALUES.items():
            config.set(key, new_value, save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values(), {
            CONFIG_VERSION_KEY: CURRENT_VERSION,
            BOOL_KEY: True,
            INT_KEY: 10,
            BIG_INT_KEY: BIG_INT_MAX,
            FLOAT_KEY: 0.25,
            STR_KEY: 'changed',
            OPTION_KEY: 'second',
            SIZE_KEY: '16x8',
            LIST_KEY: ['b', 'c'],
            DICT_KEY: {'inner': 2, 'other': 'x'},
        })

    def test_save_and_reload(self) -> None:
        """Saved changes to every value type load back into a new config from the same file. Keys defined with
        `"saved": false` go back to their defaults."""
        config = self._config()
        for key, new_value in CHANGED_VALUES.items():
            config.set(key, new_value, save_change=False)
        # On the main thread `set` saves on a timer, and tests don't run the event loop:
        config._write_to_json()  # pylint: disable=protected-access
        reloaded = self._config()
        for key, expected in CHANGED_VALUES.items():
            with self.subTest(key=key):
                self.assertEqual(reloaded.get(key), DEFAULT_VALUES[key] if key == UNSAVED_KEY else expected)

    def test_save_pending_changes_writes_without_event_loop(self) -> None:
        """`save_pending_changes` writes a change `set` scheduled, without waiting for the save timer, and cancels
        the timer."""
        config = self._config()
        config.set(STR_KEY, CHANGED_VALUES[STR_KEY])
        self.assertNotIn(STR_KEY, self._read_saved_values())
        config.save_pending_changes()
        self.assertEqual(self._read_saved_values()[STR_KEY], CHANGED_VALUES[STR_KEY])
        self.assertFalse(config._save_timer.isActive())  # pylint: disable=protected-access

    def test_load_with_unknown_and_missing_keys(self) -> None:
        """Loading a file ignores keys the definitions don't have, and uses defaults for keys the file lacks. The next
        save drops the unknown keys and doesn't write the missing ones."""
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION, STR_KEY: 'saved', 'removed_key': 'stale'})
        config = self._config()
        self.assertEqual(config.get(STR_KEY), 'saved')
        self.assertEqual(config.get(INT_KEY), DEFAULT_VALUES[INT_KEY])
        with self.assertRaises(KeyError):
            config.get('removed_key')
        config._write_to_json()  # pylint: disable=protected-access
        saved = self._read_saved_values()
        self.assertNotIn('removed_key', saved)
        self.assertEqual(saved[STR_KEY], 'saved')
        self.assertNotIn(INT_KEY, saved)

    def test_default_follows_definition_change(self) -> None:
        """A value that was never changed follows a changed default after reload."""
        config = self._config()
        config.set(STR_KEY, CHANGED_VALUES[STR_KEY], save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        config.set(INT_KEY, 7, save_change=False)
        config.set(INT_KEY, DEFAULT_VALUES[INT_KEY], save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self._change_definition(STR_KEY, default='new text')
        self._change_definition(INT_KEY, default=6)
        reloaded = self._config()
        self.assertEqual(reloaded.get(STR_KEY), CHANGED_VALUES[STR_KEY])
        self.assertEqual(reloaded.get(INT_KEY), 6)
        self.assertEqual(reloaded.get(BOOL_KEY), DEFAULT_VALUES[BOOL_KEY])

    def test_resetting_to_default_removes_saved_value(self) -> None:
        """Setting a value back to its default removes it from the file."""
        config = self._config()
        config.set(STR_KEY, CHANGED_VALUES[STR_KEY], save_change=False)
        config.set(INT_KEY, 7, save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertIn(STR_KEY, self._read_saved_values())
        self.assertIn(INT_KEY, self._read_saved_values())
        config.set(STR_KEY, DEFAULT_VALUES[STR_KEY], save_change=False)
        config.set(INT_KEY, DEFAULT_VALUES[INT_KEY], save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: CURRENT_VERSION})

    def test_first_loaded_option_is_saved(self) -> None:
        """Choosing the option that loaded first is saved, though loading the options made it the entry's default.

        The entry is defined like `Cache.SD_MODEL`, with an empty default and no options until a generator loads them.
        """
        self._change_definition(OPTION_KEY, default='', options=[])
        config = self._config()
        config.update_options(OPTION_KEY, ['b', 'c'])
        self.assertEqual(config.get_default(OPTION_KEY), 'b')
        config.set(OPTION_KEY, 'b', save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values()[OPTION_KEY], 'b')
        reloaded = self._config()
        reloaded.update_options(OPTION_KEY, ['a', 'b', 'c'])
        self.assertEqual(reloaded.get(OPTION_KEY), 'b')

    def test_unknown_saved_option_falls_back_to_default(self) -> None:
        """A saved value outside a fixed option list loads as the default."""
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION, OPTION_KEY: 'third'})
        config = self._config()
        self.assertEqual(config.get(OPTION_KEY), 'first')
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'second'])

    def test_saved_backend_option_loads_before_the_backend_connects(self) -> None:
        """A saved value of an `options_from_backend` entry loads as an extra option, until loaded options lack it."""
        self._change_definition(OPTION_KEY, options=['first'], options_from_backend=True)
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION, OPTION_KEY: 'third'})
        config = self._config()
        self.assertEqual(config.get(OPTION_KEY), 'third')
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'third'])
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values()[OPTION_KEY], 'third')
        config.update_options(OPTION_KEY, ['first', 'second', 'third'])
        self.assertEqual(config.get(OPTION_KEY), 'third')
        config.update_options(OPTION_KEY, ['first', 'second'])
        self.assertEqual(config.get(OPTION_KEY), 'first')

    def test_saved_backend_option_of_the_wrong_type_is_skipped(self) -> None:
        """An `options_from_backend` entry still rejects a saved value of another type."""
        self._change_definition(OPTION_KEY, options=['first'], options_from_backend=True)
        for bad_value in (3, None, ['third']):
            with self.subTest(value=bad_value):
                self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION, OPTION_KEY: bad_value})
                config = self._config()
                self.assertEqual(config.get(OPTION_KEY), 'first')
                self.assertEqual(config.get_options(OPTION_KEY), ['first'])

    def test_cache_keeps_backend_options_between_launches(self) -> None:
        """The ComfyUI model config and the scheduler load as saved, before a backend lists them."""
        path = os.path.join(self.temp_dir, 'cache.json')
        saved = {Cache.COMFYUI_MODEL_CONFIG: 'v1-inference.yaml', Cache.SCHEDULER: 'karras'}
        cache = Cache(path)
        self.addCleanup(cache.close)
        for key, value in saved.items():
            cache.update_options(key, [*cache.get_options(key), value])
            cache.set(key, value)
        cache.save_pending_changes()
        reloaded = Cache(path)
        self.addCleanup(reloaded.close)
        for key, value in saved.items():
            self.assertEqual(reloaded.get(key), value)

    def test_restore_default_options_keeps_the_value(self) -> None:
        """Restoring the default options keeps a value they lack as an extra option, and drops the other options."""
        config = self._config()
        config.update_options(OPTION_KEY, ['first', 'third', 'fourth'])
        config.set(OPTION_KEY, 'third')
        config.restore_default_options(OPTION_KEY)
        self.assertEqual(config.get(OPTION_KEY), 'third')
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'second', 'third'])
        config.set(OPTION_KEY, 'second')
        config.restore_default_options(OPTION_KEY)
        self.assertEqual(config.get_options(OPTION_KEY), ['first', 'second'])

    def test_definition_default_option_is_not_saved(self) -> None:
        """An option entry left at its definition's default stays out of the file after other options load."""
        config = self._config()
        config.update_options(OPTION_KEY, ['first', 'second', 'third'])
        config._write_to_json()  # pylint: disable=protected-access
        self.assertNotIn(OPTION_KEY, self._read_saved_values())

    def test_saved_range_is_dropped_on_save(self) -> None:
        """A versioned file's saved range doesn't keep a default value saved, and a custom value is rewritten without
        its range."""
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION,
                                  INT_KEY: {'min': 2, 'max': 20, 'step': 1, 'value': DEFAULT_VALUES[INT_KEY]},
                                  FLOAT_KEY: {'min': 0.0, 'max': 5.0, 'step': 1.0, 'value': 0.25}})
        config = self._config()
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: CURRENT_VERSION, FLOAT_KEY: 0.25})

    def test_pinned_value_keeps_saved_default(self) -> None:
        """A pinned value is saved even when it equals the default, so a changed default doesn't alter it."""
        self._change_definition(STR_KEY, pinned=True)
        config = self._config()
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values()[STR_KEY], DEFAULT_VALUES[STR_KEY])
        self.assertNotIn(BOOL_KEY, self._read_saved_values())
        self._change_definition(STR_KEY, default='new text')
        self.assertEqual(self._config().get(STR_KEY), DEFAULT_VALUES[STR_KEY])

    def test_unversioned_file_sheds_default_values(self) -> None:
        """Migrating an unversioned file drops values equal to the default or to a previous default, whatever range
        is saved with them, keeps custom values, and rewrites the file with the version and without ranges."""
        self._write_saved_values({
            STR_KEY: 'old text',
            OPTION_KEY: DEFAULT_VALUES[OPTION_KEY],
            INT_KEY: {'min': 1, 'max': 10, 'step': 1, 'value': 3},
            FLOAT_KEY: {'min': 0.0, 'max': 30.0, 'step': 10.0, 'value': 0.5},
            SIZE_KEY: '64x32',
            BOOL_KEY: True})
        _ScratchConfig.PREVIOUS_DEFAULTS = {STR_KEY: ['old text']}
        self.addCleanup(setattr, _ScratchConfig, 'PREVIOUS_DEFAULTS', {})
        self._change_definition(STR_KEY, default='new text')
        config = self._config()
        self.assertEqual(config.get(STR_KEY), 'new text')
        self.assertEqual(config.get(INT_KEY), 3)
        self.assertTrue(config.get(BOOL_KEY))
        self.assertEqual(self._read_saved_values(), {
            CONFIG_VERSION_KEY: CURRENT_VERSION,
            INT_KEY: 3,
            BOOL_KEY: True})

    def test_unversioned_file_keeps_custom_value_over_previous_default(self) -> None:
        """A custom value survives migration even when the default changed."""
        self._write_saved_values({STR_KEY: 'custom'})
        _ScratchConfig.PREVIOUS_DEFAULTS = {STR_KEY: ['old text']}
        self.addCleanup(setattr, _ScratchConfig, 'PREVIOUS_DEFAULTS', {})
        self._change_definition(STR_KEY, default='new text')
        self.assertEqual(self._config().get(STR_KEY), 'custom')
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: CURRENT_VERSION, STR_KEY: 'custom'})

    def test_unversioned_file_keeps_pinned_default(self) -> None:
        """Migration doesn't drop a pinned value that equals the default."""
        self._change_definition(STR_KEY, pinned=True)
        self._write_saved_values({STR_KEY: DEFAULT_VALUES[STR_KEY]})
        self._config()
        self.assertEqual(self._read_saved_values()[STR_KEY], DEFAULT_VALUES[STR_KEY])

    def test_reset_keys_drop_whatever_they_hold(self) -> None:
        """Keys in `RESET_KEYS` return to their defaults when an unversioned file migrates, but a versioned file
        keeps them."""
        _ScratchConfig.RESET_KEYS = (STR_KEY,)
        self.addCleanup(setattr, _ScratchConfig, 'RESET_KEYS', ())
        self._write_saved_values({STR_KEY: 'custom', BOOL_KEY: True})
        config = self._config()
        self.assertEqual(config.get(STR_KEY), DEFAULT_VALUES[STR_KEY])
        self.assertTrue(config.get(BOOL_KEY))
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION, STR_KEY: 'custom'})
        self.assertEqual(self._config().get(STR_KEY), 'custom')

    def test_newer_version_loads_without_rewrite(self) -> None:
        """A file from a newer version loads its values and is never rewritten."""
        saved = {CONFIG_VERSION_KEY: CURRENT_VERSION + 1, STR_KEY: 'custom', 'future_key': 5}
        self._write_saved_values(saved)
        config = self._config()
        self.assertEqual(config.get(STR_KEY), 'custom')
        config.set(BOOL_KEY, True, save_change=False)
        config._write_to_json()  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values(), saved)

    def test_version_is_not_a_config_key(self) -> None:
        """The version key in a saved file isn't an entry."""
        self._write_saved_values({CONFIG_VERSION_KEY: CURRENT_VERSION})
        with self.assertRaises(KeyError):
            self._config().get(CONFIG_VERSION_KEY)

    def test_migrations_run_in_order_from_the_file_version(self) -> None:
        """Each migration applies once, in order, starting from the file's version."""
        calls: list[str] = []

        class _TwoStepConfig(_ScratchConfig):
            def _migrations(self):
                return [*super()._migrations(),
                        lambda data: (calls.append('1 to 2'), data.update({STR_KEY: 'migrated'}))]

        self._write_saved_values({CONFIG_VERSION_KEY: 1, STR_KEY: 'old'})
        config = _TwoStepConfig(self.definition_path, self.json_path)
        self.addCleanup(config._save_timer.stop)  # pylint: disable=protected-access
        self.assertEqual(calls, ['1 to 2'])
        self.assertEqual(config.get(STR_KEY), 'migrated')
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: 2, STR_KEY: 'migrated'})

    def test_load_skips_invalid_saved_values(self) -> None:
        """A saved value with the wrong type, outside its range, or not in its options keeps the default."""
        self._write_saved_values({BOOL_KEY: 'yes', INT_KEY: {'value': 50}, OPTION_KEY: 'unknown', STR_KEY: 7})
        config = self._config()
        for key in (BOOL_KEY, INT_KEY, OPTION_KEY, STR_KEY):
            with self.subTest(key=key):
                self.assertEqual(config.get(key), DEFAULT_VALUES[key])

    def test_load_ignores_saved_range(self) -> None:
        """A range saved with a value doesn't replace the definition's range, and a value outside the definition's
        range keeps the default."""
        self._write_saved_values({INT_KEY: {'min': 2, 'max': 20, 'step': 2, 'value': 8},
                                  FLOAT_KEY: {'min': 0.0, 'max': 30.0, 'step': 10.0, 'value': 20.0}})
        config = self._config()
        self.assertEqual(config.get(INT_KEY), 8)
        self.assertEqual(config.get_range(INT_KEY), (1, 10, 1))
        self.assertEqual(config.get(FLOAT_KEY), DEFAULT_VALUES[FLOAT_KEY])
        self.assertEqual(config.get_range(FLOAT_KEY), (0.0, 1.0, 0.1))

    def test_close_discards_connections(self) -> None:
        """Value and option callbacks connected before `close` don't run after it."""
        config = self._config()
        values: list[Any] = []
        option_lists: list[list[Any]] = []
        config.connect(self, OPTION_KEY, values.append)
        config.connect_to_option_changes(self, OPTION_KEY, option_lists.append)
        config.close()
        config.update_options(OPTION_KEY, ['x', 'y'])
        self.assertEqual(values, [])
        self.assertEqual(option_lists, [])

    def test_close_cancels_pending_save(self) -> None:
        """A change saved before `close` never reaches the JSON file."""
        config = self._config()
        saved_values = self._read_saved_values()
        config.set(STR_KEY, 'changed')
        config.close()
        self.assertFalse(config._save_timer.isActive())  # pylint: disable=protected-access
        self.assertEqual(self._read_saved_values(), saved_values)

    def test_load_invalid_json_restores_defaults(self) -> None:
        """A saved file that isn't valid JSON loads as defaults, and is replaced with a file of just the version."""
        with open(self.json_path, 'w', encoding='utf-8') as file:
            file.write('{"test_str": "trunc')
        config = self._config()
        self.assertEqual(config.get(STR_KEY), DEFAULT_VALUES[STR_KEY])
        self.assertEqual(self._read_saved_values(), {CONFIG_VERSION_KEY: CURRENT_VERSION})

    def test_failed_write_keeps_previous_file(self) -> None:
        """A save that fails partway through leaves the previous file intact and no temporary file behind."""
        config = self._config()
        with open(self.json_path, encoding='utf-8') as file:
            saved_text = file.read()
        config.set(STR_KEY, 'changed', save_change=False)

        def _fail_partway(data: Any, file: Any, **_kwargs: Any) -> None:
            file.write(json.dumps(data)[:10])
            raise OSError('disk full')

        with patch('intrapaint.config.config.json.dump', _fail_partway):
            with self.assertRaises(OSError):
                config._write_to_json()  # pylint: disable=protected-access
        with open(self.json_path, encoding='utf-8') as file:
            self.assertEqual(file.read(), saved_text)
        self.assertEqual(sorted(os.listdir(self.temp_dir)), sorted([os.path.basename(self.definition_path),
                                                                    os.path.basename(self.json_path)]))

    def test_set_from_worker_thread_raises_without_changing_value(self) -> None:
        """`Config.set` off the main thread raises RuntimeError, leaving the value alone and running no callbacks."""
        config = self._config()
        callback_threads: list[threading.Thread] = []
        config.connect(self, STR_KEY, lambda _: callback_threads.append(threading.current_thread()))
        original = config.get(STR_KEY)
        errors: list[BaseException] = []

        def set_value() -> None:
            try:
                config.set(STR_KEY, 'changed', save_change=True)
            except BaseException as err:  # pylint: disable=broad-exception-caught
                errors.append(err)

        worker = threading.Thread(target=set_value, daemon=True)
        worker.start()
        worker.join(THREAD_JOIN_TIMEOUT_SECONDS)
        self.assertFalse(worker.is_alive())
        self.assertEqual(1, len(errors))
        self.assertIsInstance(errors[0], RuntimeError)
        self.assertEqual(original, config.get(STR_KEY))
        self.assertEqual([], callback_threads)


class AppConfigDataDirTest(IntraPaintTestCase):
    """Tests `AppConfig._adjust_defaults`, which fills empty user data directory settings."""

    def test_adjust_defaults_with_existing_directories(self) -> None:
        """Filling empty directory settings works when the directories already exist, as when another instance
        created them first, and the settings point at those directories."""
        data_dir = tempfile.mkdtemp(prefix='intrapaint-data-dir-test-')
        self.addCleanup(shutil.rmtree, data_dir, ignore_errors=True)
        keys_and_names = ((AppConfig.LIBMYPAINT_LIBRARY_DIR, 'libmypaint-lib-files'),
                          (AppConfig.ADDED_FONT_DIR, 'fonts'),
                          (AppConfig.ADDED_MYPAINT_BRUSH_DIR, 'mypaint-brushes'))
        for _, dir_name in keys_and_names:
            os.mkdir(os.path.join(data_dir, dir_name))
        config = self.app_config
        for key, _ in keys_and_names:
            config.set(key, '', save_change=False)
        with patch.object(application_config, 'DATA_DIR', data_dir):
            config._adjust_defaults()  # pylint: disable=protected-access
        for key, dir_name in keys_and_names:
            with self.subTest(key=key):
                self.assertEqual(config.get(key), os.path.join(data_dir, dir_name))


class ConfigMigrationTest(IntraPaintTestCase):
    """Loads unversioned files into the real `AppConfig` and `Cache`, to check the version 0 to 1 migration."""

    def _load(self, config_class: type[AppConfig] | type[Cache], saved: dict[str, Any]) -> tuple[Config, dict[str, Any]]:
        """Creates a config from a saved file, returning it and the rewritten file."""
        temp_dir = tempfile.mkdtemp(prefix='intrapaint-config-migration-test-')
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        path = os.path.join(temp_dir, 'saved.json')
        with open(path, 'w', encoding='utf-8') as file:
            json.dump(saved, file)
        config = config_class(path)
        self.addCleanup(config.close)
        with open(path, encoding='utf-8') as file:
            return config, json.load(file)

    def test_theme_and_style_reset_once(self) -> None:
        """An unversioned file's theme and style return to the Ink defaults, and a versioned file keeps its own."""
        custom = {AppConfig.THEME: THEME_SYSTEM, AppConfig.STYLE: 'Windows'}
        self.assertNotEqual(self.app_config.get_default(AppConfig.THEME), THEME_SYSTEM)
        config, saved = self._load(AppConfig, dict(custom))
        self.assertEqual(config.get(AppConfig.THEME), THEME_INK)
        self.assertEqual(config.get(AppConfig.STYLE), 'Fusion')
        self.assertEqual(saved[CONFIG_VERSION_KEY], 2)
        self.assertNotIn(AppConfig.THEME, saved)
        self.assertNotIn(AppConfig.STYLE, saved)
        config, saved = self._load(AppConfig, {CONFIG_VERSION_KEY: 1, **custom})
        self.assertEqual(config.get(AppConfig.THEME), THEME_SYSTEM)
        self.assertEqual(config.get(AppConfig.STYLE), 'Windows')
        self.assertEqual({key: saved[key] for key in custom}, custom)

    def test_old_selection_color_default_follows_new_default(self) -> None:
        """An unversioned file holding the previous selection color default loads the current default, and a custom
        color is kept."""
        old_default = AppConfig.PREVIOUS_DEFAULTS[AppConfig.SELECTION_COLOR][0]
        config, saved = self._load(AppConfig, {AppConfig.SELECTION_COLOR: old_default})
        self.assertEqual(config.get(AppConfig.SELECTION_COLOR), config.get_default(AppConfig.SELECTION_COLOR))
        self.assertNotIn(AppConfig.SELECTION_COLOR, saved)
        config, saved = self._load(AppConfig, {AppConfig.SELECTION_COLOR: '#8800ff00'})
        self.assertEqual(config.get(AppConfig.SELECTION_COLOR), '#8800ff00')
        self.assertEqual(saved[AppConfig.SELECTION_COLOR], '#8800ff00')


class ConfigKeyOwnershipTest(IntraPaintTestCase):
    """Checks the real definition files in `intrapaint/resources/config/` against the config classes and
    `config_for_key`."""

    def setUp(self) -> None:
        super().setUp()
        self.a1111_config  # Normally created only once the WebUI generator connects.

    def _definition_keys(self) -> dict[str, list[str]]:
        """Returns each definition file's keys, by file name."""
        keys: dict[str, list[str]] = {}
        for file_name in DEFINITION_FILE_CLASSES:
            with open(os.path.join(CONFIG_DEFINITION_DIR, file_name), encoding='utf-8') as file:
                keys[file_name] = list(json.load(file).keys())
        return keys

    def _configs(self) -> dict[type[Config], Config]:
        """Returns the test context's configs, by class."""
        return {type(config): config for config in (self.app_config, self.cache, self.key_config, self.a1111_config)}

    def test_definition_files_match_config_classes(self) -> None:
        """Every config definition file in `intrapaint/resources/config/` belongs to a config class, which defines
        exactly its keys. The help definitions file is the one other file there."""
        self.assertEqual(sorted(name for name in os.listdir(CONFIG_DEFINITION_DIR) if name.endswith('.json')),
                         sorted([*DEFINITION_FILE_CLASSES, HELP_DEFINITIONS_FILE]))
        self.assertEqual(sorted(CONFIG_DEFINITION_FILES), sorted(DEFINITION_FILE_CLASSES))
        configs = self._configs()
        for file_name, keys in self._definition_keys().items():
            config_class = DEFINITION_FILE_CLASSES[file_name]
            with self.subTest(config=config_class.__name__):
                self.assertEqual(sorted(configs[config_class].get_keys()), sorted(keys))

    def test_keys_are_unique_across_definition_files(self) -> None:
        """No key is defined in more than one definition file, so `config_for_key` can't shadow one."""
        owners: dict[str, list[str]] = {}
        for file_name, keys in self._definition_keys().items():
            for key in keys:
                owners.setdefault(key, []).append(file_name)
        self.assertEqual({key: files for key, files in owners.items() if len(files) > 1}, {})

    def test_every_key_resolves_to_its_config(self) -> None:
        """`config_for_key`, given every config, returns the one whose definition file defines the key."""
        configs = list(self._configs().values())
        for file_name, keys in self._definition_keys().items():
            config_class = DEFINITION_FILE_CLASSES[file_name]
            with self.subTest(config=config_class.__name__):
                wrong_owners = {key: type(config_for_key(key, *configs)).__name__ for key in keys
                                if not isinstance(config_for_key(key, *configs), config_class)}
                self.assertEqual(wrong_owners, {})
