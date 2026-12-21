"""Loads `help_definitions.json`, the reference text behind each help ID, and the IDs config keys imply.

An explicit entry is keyed by a dotted help ID, whose prefixes form the reference tree. Its fields are `HelpField`'s.
A config key that no entry references has the implicit ID `config.<key>`, whose title and summary are the key's label
and description. Validation runs when the definitions are first used, and rejects the whole file on any problem
(`HelpDefinitions`).

Text is translated when read: an entry's own text in this module's `TR_ID`, which `scripts/build_translations.py`
extracts to, and config text in its definition file's context (`DEFINITION_TR_CONTEXTS`).
"""
import json
import os
import re
from dataclasses import dataclass
from functools import cache
from typing import Any, Optional

from PySide6.QtWidgets import QApplication

from intrapaint.config.definition_tr_contexts import (CONFIG_DEFINITION_FILES, DEFINITION_TR_CONTEXTS,
                                                      HELP_DEFINITIONS_FILE)
from intrapaint.util.shared_constants import RESOURCES_DIR

# The `QCoreApplication.translate` context of the help definitions' text (`DEFINITION_TR_CONTEXTS`).
TR_ID = 'help.help_definitions'

DEFINITION_DIR = os.path.join(RESOURCES_DIR, 'config')
HELP_DEFINITIONS_PATH = os.path.join(DEFINITION_DIR, HELP_DEFINITIONS_FILE)

# Prefix of a config key's implicit help ID. No explicit ID may start with it.
IMPLICIT_ID_PREFIX = 'config.'

# Dot-separated segments of lowercase letters, digits and underscores:
HELP_ID_PATTERN = re.compile(r'^[a-z0-9_]+(\.[a-z0-9_]+)*$')


class HelpField:
    """The fields of a help definition entry."""
    # The entry's name. Required, unless the entry gives `CONFIG`.
    TITLE = 'title'
    # Optional one-paragraph description.
    SUMMARY = 'summary'
    # Optional longer text, in paragraphs separated by blank lines. An entry with no summary or body is a stub.
    BODY = 'body'
    # Optional list of related help IDs.
    LINKS = 'links'
    # Optional config key. Its label and description are the entry's title and summary, so the entry can't give
    # `TITLE` or `SUMMARY`. At most one entry may reference a key.
    CONFIG = 'config'


ENTRY_FIELDS = (HelpField.TITLE, HelpField.SUMMARY, HelpField.BODY, HelpField.LINKS, HelpField.CONFIG)


class HelpDefinitionError(ValueError):
    """The help definitions are malformed. The message lists every problem found."""


@dataclass(frozen=True)
class HelpEntry:
    """One help ID's reference text, in English, with the contexts that translate it."""
    help_id: str
    title: str
    summary: str
    body: str
    links: tuple[str, ...]
    config_key: Optional[str]
    # Translation context of the title and summary: a config definition file's when `config_key` is set.
    text_context: str = TR_ID

    @property
    def is_stub(self) -> bool:
        """Returns whether the entry has no summary or body to show."""
        return self.summary == '' and self.body == ''

    def translated_title(self) -> str:
        """Returns the title in the active language."""
        return _translate(self.text_context, self.title)

    def translated_summary(self) -> str:
        """Returns the summary in the active language, or an empty string."""
        return _translate(self.text_context, self.summary)

    def translated_body(self) -> str:
        """Returns the body in the active language, or an empty string."""
        return _translate(TR_ID, self.body)


def _translate(context: str, text: str) -> str:
    """Translates non-empty text in a context."""
    return QApplication.translate(context, text) if text != '' else ''


@dataclass(frozen=True)
class _ConfigText:
    """A config key's label and description, and their translation context."""
    label: str
    description: str
    context: str


class HelpDefinitions:
    """The validated help entries, explicit and implicit, and the help ID of each config key."""

    def __init__(self, help_data: Any, config_definitions: dict[str, Any]) -> None:
        """Validates the help definitions against the config definitions, raising `HelpDefinitionError` on any problem.

        Parameters
        ----------
        help_data: Any
            The parsed help definitions file.
        config_definitions: dict[str, Any]
            Each parsed config definition file, by file name (`CONFIG_DEFINITION_FILES`).
        """
        problems: list[str] = []
        self._config_text: dict[str, _ConfigText] = {}
        for file_name, definitions in config_definitions.items():
            context = DEFINITION_TR_CONTEXTS[file_name]
            for key, definition in definitions.items():
                if key in self._config_text:
                    problems.append(f'Config key "{key}" is defined in more than one definition file.')
                    continue
                self._config_text[key] = _ConfigText(definition.get('label', ''), definition.get('description', ''),
                                                     context)
        self._explicit: dict[str, HelpEntry] = {}
        self._config_ids: dict[str, str] = {}
        links: dict[str, list[str]] = {}
        if not isinstance(help_data, dict):
            problems.append('The help definitions are not a JSON object.')
            help_data = {}
        for help_id, definition in help_data.items():
            entry = self._read_entry(help_id, definition, problems)
            if entry is not None:
                self._explicit[help_id] = entry
                links[help_id] = list(entry.links)
        for help_id, entry_links in links.items():
            for link in entry_links:
                if not self.has_id(link):
                    problems.append(f'"{help_id}" links to unknown help ID "{link}".')
        if problems:
            raise HelpDefinitionError('Invalid help definitions:\n' + '\n'.join(problems))

    @classmethod
    def load(cls, help_path: str = HELP_DEFINITIONS_PATH, definition_dir: str = DEFINITION_DIR) -> 'HelpDefinitions':
        """Reads and validates a help definitions file, checking config keys against the config definition files in
        `definition_dir`."""
        config_definitions = {}
        for file_name in CONFIG_DEFINITION_FILES:
            with open(os.path.join(definition_dir, file_name), encoding='utf-8') as file:
                config_definitions[file_name] = json.load(file)
        with open(help_path, encoding='utf-8') as file:
            try:
                help_data = json.load(file)
            except json.JSONDecodeError as err:
                raise HelpDefinitionError(f'Invalid help definitions: {err}') from err
        return cls(help_data, config_definitions)

    def _read_entry(self, help_id: str, definition: Any, problems: list[str]) -> Optional[HelpEntry]:
        """Returns one explicit entry, or adds its problems and returns None."""
        start_count = len(problems)
        if not HELP_ID_PATTERN.match(help_id):
            problems.append(f'"{help_id}" is not a valid help ID: use dot-separated lowercase words.')
        elif help_id.startswith(IMPLICIT_ID_PREFIX):
            problems.append(f'"{help_id}" uses the "{IMPLICIT_ID_PREFIX}" prefix, which only implicit IDs may use.')
        if not isinstance(definition, dict):
            problems.append(f'"{help_id}" is not a JSON object.')
            return None
        for name in definition:
            if name not in ENTRY_FIELDS:
                problems.append(f'"{help_id}" has unknown field "{name}".')
        for name in (HelpField.TITLE, HelpField.SUMMARY, HelpField.BODY, HelpField.CONFIG):
            if name in definition and not isinstance(definition[name], str):
                problems.append(f'"{help_id}" field "{name}" is not a string.')
        links = definition.get(HelpField.LINKS, [])
        if not isinstance(links, list) or not all(isinstance(link, str) for link in links):
            problems.append(f'"{help_id}" field "{HelpField.LINKS}" is not a list of help IDs.')
            links = []
        config_key = definition.get(HelpField.CONFIG)
        if config_key is None:
            if not definition.get(HelpField.TITLE):
                problems.append(f'"{help_id}" has no title, and no config key to take one from.')
        else:
            for name in (HelpField.TITLE, HelpField.SUMMARY):
                if name in definition:
                    problems.append(f'"{help_id}" gives "{name}" and a config key, which supplies it.')
            if isinstance(config_key, str):
                if config_key not in self._config_text:
                    problems.append(f'"{help_id}" references unknown config key "{config_key}".')
                elif config_key in self._config_ids:
                    problems.append(f'"{help_id}" references config key "{config_key}", which '
                                    f'"{self._config_ids[config_key]}" already references.')
                else:
                    self._config_ids[config_key] = help_id
        if len(problems) > start_count:
            return None
        body = definition.get(HelpField.BODY, '')
        if config_key is not None:
            config_text = self._config_text[config_key]
            return HelpEntry(help_id, config_text.label, config_text.description, body, tuple(links), config_key,
                             config_text.context)
        return HelpEntry(help_id, definition[HelpField.TITLE], definition.get(HelpField.SUMMARY, ''), body,
                         tuple(links), None)

    def help_id_for_config_key(self, key: str) -> str:
        """Returns the ID of the entry that references a config key, or the key's implicit ID. Raises `KeyError` for an
        unknown key."""
        if key not in self._config_text:
            raise KeyError(f'Unknown config key "{key}"')
        return self._config_ids.get(key, IMPLICIT_ID_PREFIX + key)

    def has_id(self, help_id: str) -> bool:
        """Returns whether a help ID names an explicit entry or an implicit one."""
        return help_id in self._explicit or self._implicit_key(help_id) is not None

    def entry(self, help_id: str) -> HelpEntry:
        """Returns a help ID's entry, explicit or implicit. Raises `KeyError` for an unknown ID."""
        if help_id in self._explicit:
            return self._explicit[help_id]
        key = self._implicit_key(help_id)
        if key is None:
            raise KeyError(f'Unknown help ID "{help_id}"')
        config_text = self._config_text[key]
        return HelpEntry(help_id, config_text.label, config_text.description, '', (), key, config_text.context)

    def explicit_ids(self) -> list[str]:
        """Returns the explicit entries' IDs, in file order."""
        return list(self._explicit)

    def _implicit_key(self, help_id: str) -> Optional[str]:
        """Returns the config key a help ID implies, or None if it isn't an implicit ID."""
        if not help_id.startswith(IMPLICIT_ID_PREFIX):
            return None
        key = help_id[len(IMPLICIT_ID_PREFIX):]
        if key not in self._config_text or key in self._config_ids:
            return None
        return key


@cache
def default_definitions() -> HelpDefinitions:
    """Returns the application's help definitions, loading and validating them on first use."""
    return HelpDefinitions.load()


def help_id_for_config_key(key: str) -> str:
    """Returns a config key's help ID in the application's definitions (`HelpDefinitions.help_id_for_config_key`)."""
    return default_definitions().help_id_for_config_key(key)


def help_entry(help_id: str) -> HelpEntry:
    """Returns a help ID's entry in the application's definitions (`HelpDefinitions.entry`)."""
    return default_definitions().entry(help_id)
