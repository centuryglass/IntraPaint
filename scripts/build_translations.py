"""Builds IntraPaint's translation catalog and translation files, and checks them in CI.

`intrapaint/resources/translations/main.ts` is the catalog: every translatable string, with no translations. It is
extracted from the `_tr` and `QApplication.translate` calls under `intrapaint/`, from the config definition files and
from the help definitions, by reading them with `ast` and `json`. No source file is modified, and no Qt tool runs during extraction.

`en.ts` holds the English singular and plural forms of each plural message (a `_tr` call with a count, whose source
has `%n`), and is created with the first one. The build adds new plural messages to it with empty forms, drops removed
ones, and fails until every message's forms are written. It is compiled to `en.qm` like a translation, but has no
`languages.json` entry and no glossary.

Every other `.ts` file in `intrapaint/resources/translations/` is a translation into the language its `language`
attribute names. Each is merged with the catalog: translations of strings still in the catalog are kept, new strings are
added unfinished, and translations of removed strings are kept as vanished. Each is compiled with `lrelease` (see
`_find_lrelease`) into the `.qm` file of the same name beside it, which IntraPaint loads at startup.

Output is deterministic, so a rebuild with no source changes leaves the files untouched:
- Contexts are sorted by name. Messages keep the order they are first found in, reading files in sorted path order.
- Locations name the file only, so moving a string within a file changes nothing.

Extraction fails, naming the file and line, on calls it can't extract:
- `_tr`, or `translate(TR_ID, ...)`, in a file with no module-level `TR_ID`.
- A `_tr` call whose source text or disambiguation isn't a string literal. Text built at runtime has no catalog entry.
  Pass the variable parts as `str.format` placeholders.
- A `_tr` call with a plural count whose source text has no `%n`.
- A `translate` call whose literal context is neither the file's `TR_ID` nor a config definition context.
- A `TR_ID` that isn't the file's module path below `intrapaint`, like `ui.window.main_window` (`expected_tr_id`).

Since the context follows the module path, moving or renaming a module renames its context, and a plain rebuild would
turn the old context's translations into vanished ones. `--rename-context OLD NEW` carries them over instead: a string
of context NEW that has no translation of its own takes the translation of the same string under OLD, keeping its
finished state. A translation file that loses every string of a context with finished translations, and gets no
`--rename-context` for it, gets a warning naming the flag.

A translation file fails when it doesn't match a fresh merge, when its `.qm` file is missing or stale, or when a
finished translation:
- drops or adds a `{name}` or `%1` placeholder of its source.
- has different HTML tags, entities or line breaks than its source. Tags and entities may be reordered.
- has a different number of `&` accelerators than its source, or writes the accelerator in a form its language's
  glossary style section doesn't allow (`ACCELERATOR_FORMS`).
- shares an accelerator with another translation in the same context. Which strings share a menu isn't in the
  catalog, so a context is the closest approximation. Contexts that mix menus are not caught.
- breaks a punctuation or spacing rule of its language's style section that can be checked mechanically
  (`STYLE_RULES`), or ends without its language's colon when its source ends with `:` (`LABEL_COLONS`). A
  translation written only in Latin script keeps the half-width `:`.
- lacks the chosen rendering of a glossary term its source contains. The glossaries are `doc/translation/glossary.md`
  and the translation's language's file there (`glossary_problems`). A `glossary: not "Term"` line in the entry's
  translator comment exempts that spelling, and fails once the source no longer contains it. A translation with no
  glossary fails.

A `.qm` file with no `.ts` file also fails. `lrelease` runs with `-nounfinished`, so an unfinished entry falls back to
English instead of shipping its draft.

`languages.json` needs one entry per translation file, keyed by the file's name without `.ts`, whose
`machine_translated` value is true or false. The language picker labels a machine-translated language as such
(`intrapaint/util/translation.py`). An entry with no translation file fails.

Usage: python scripts/build_translations.py [--check] [--rename-context OLD NEW]...
  Without options, rewrites main.ts, merges every translation file and rebuilds its .qm file.
  --check changes nothing, and exits with status 1 if a rebuild would change any file or any problem is found.
  --rename-context carries translations from context OLD to context NEW. It can be repeated, and several OLD contexts
    may name one NEW context. OLD must be in a translation file and NEW in the catalog.
"""
import argparse
import ast
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from typing import Optional, TypeVar
from xml.sax.saxutils import escape, quoteattr

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_DIR)

# pylint: disable=wrong-import-position
from intrapaint.config.definition_tr_contexts import DEFINITION_TR_CONTEXTS, HELP_DEFINITIONS_FILE  # noqa: E402

TRANSLATION_DIR = 'intrapaint/resources/translations'
CATALOG_NAME = 'main.ts'
# English plural forms for the catalog's plural messages. Qt only applies plural forms through a loaded translation, so
# without this file English shows a plural source like '%n layer(s)' as written. intrapaint/util/translation.py loads it
# under every language.
ENGLISH_PLURALS_STEM = 'en'
ENGLISH_PLURAL_FORM_COUNT = 2
MANIFEST_NAME = 'languages.json'
MANIFEST_MACHINE_TRANSLATED = 'machine_translated'
GLOSSARY_DIR = 'doc/translation'
ENGLISH_GLOSSARY_NAME = 'glossary.md'
SOURCE_DIR = 'intrapaint'
DEFINITION_DIR = 'intrapaint/resources/config'
SOURCE_LANGUAGE = 'en_US'
UPDATE_COMMAND = 'python scripts/build_translations.py'

TRANSLATE_HELPER = '_tr'
TRANSLATE_CLASSES = ('QApplication', 'QCoreApplication')
TR_ID_NAME = 'TR_ID'

UNFINISHED = 'unfinished'
VANISHED = 'vanished'
OBSOLETE = 'obsolete'

_PERCENT_PLACEHOLDER = re.compile(r'%(?:\d+|n)')
_MARKUP = re.compile(r'</?[A-Za-z][^<>]*>|&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);|\n')
_ENTITY = re.compile(r'&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);')
_ACCELERATOR = re.compile(r'&(\w)')

# Where a language puts the `&` accelerator, keyed by language code prefix. A language not listed puts it directly
# before any letter of the label. The forms come from each language's style section in `doc/translation/`.
ACCELERATOR_FORMS: dict[str, re.Pattern[str]] = {
    # Chinese: a bracketed letter at the end, like `滑块(&I)`, optionally followed by an ellipsis or colon.
    'zh': re.compile(r'\(&\w\)(?:\.\.\.|\u2026)?[:\uff1a]?$'),
}


@dataclass
class Message:
    """One translatable string, and its translation when read from a translation file."""
    context: str
    source: str
    comment: Optional[str] = None
    locations: list[str] = field(default_factory=list)
    translation: str = ''
    translation_type: Optional[str] = UNFINISHED
    translator_comment: Optional[str] = None
    # A plural message (the source has `%n`) is translated by one form per plural form of the language.
    plural: bool = False
    forms: list[str] = field(default_factory=list)

    @property
    def translated(self) -> bool:
        """Returns whether the message has any translation text."""
        return any(form != '' for form in self.forms) if self.plural else self.translation != ''

    @property
    def key(self) -> tuple[str, str, Optional[str]]:
        """Identifies the message the way Qt's translator does."""
        return self.context, self.source, self.comment


class Catalog:
    """Messages grouped by context, each group in the order its messages were added."""

    def __init__(self) -> None:
        self._contexts: dict[str, dict[tuple[str, Optional[str]], Message]] = {}

    def add(self, context: str, source: str, comment: Optional[str], location: str, plural: bool = False) -> None:
        """Adds a message, or adds a location to the message already added with the same context, source and comment."""
        messages = self._contexts.setdefault(context, {})
        message = messages.get((source, comment))
        if message is None:
            message = Message(context, source, comment, plural=plural)
            messages[(source, comment)] = message
        if location not in message.locations:
            message.locations.append(location)

    def add_message(self, message: Message) -> None:
        """Adds a message as-is, replacing any message with the same key."""
        self._contexts.setdefault(message.context, {})[(message.source, message.comment)] = message

    def contexts(self) -> list[str]:
        """Returns every context name, sorted."""
        return sorted(self._contexts)

    def messages(self, context: str) -> list[Message]:
        """Returns a context's messages in the order they were added."""
        return list(self._contexts.get(context, {}).values())

    def all_messages(self) -> list[Message]:
        """Returns every message, in output order."""
        return [message for context in self.contexts() for message in self.messages(context)]


def _string_literal(node: Optional[ast.expr]) -> Optional[str]:
    """Returns the value of a string literal, or None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _module_tr_id(tree: ast.Module) -> Optional[str]:
    """Returns the string a module assigns to `TR_ID` at its top level, if any."""
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1 \
                and isinstance(statement.targets[0], ast.Name) and statement.targets[0].id == TR_ID_NAME:
            return _string_literal(statement.value)
    return None


def expected_tr_id(display_path: str) -> str:
    """Returns the `TR_ID` a source file must have: its module path below `intrapaint`, like `ui.window.main_window`."""
    module_path = os.path.splitext(display_path)[0].split('/')
    if module_path[0] == SOURCE_DIR:
        module_path = module_path[1:]
    return '.'.join(module_path)


def _call_argument(call: ast.Call, index: int, name: str) -> Optional[ast.expr]:
    """Returns a call's argument by position or keyword, or None if it wasn't passed."""
    if len(call.args) > index:
        return call.args[index]
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _is_translate_call(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == 'translate' \
        and isinstance(call.func.value, ast.Name) and call.func.value.id in TRANSLATE_CLASSES


def extract_python(path: str, display_path: str, location: str, catalog: Catalog, problems: list[str]) -> None:
    """Adds the strings one Python file translates, and reports the calls it can't extract.

    Parameters
    ----------
    path: str
        The file to read.
    display_path: str
        The file name to use in problem reports.
    location: str
        The file name to record in the catalog, relative to the translation directory.
    catalog: Catalog
        Receives the extracted messages.
    problems: list[str]
        Receives a description of each call that can't be extracted.
    """
    with open(path, encoding='utf-8') as source_file:
        tree = ast.parse(source_file.read(), path)
    tr_id = _module_tr_id(tree)
    allowed_contexts = set(DEFINITION_TR_CONTEXTS.values())
    if tr_id is not None:
        allowed_contexts.add(tr_id)

    def _problem(node: ast.AST, text: str) -> None:
        line = getattr(node, 'lineno', 0)
        problems.append(f'{display_path}:{line}: {text}')

    if tr_id is not None and tr_id != expected_tr_id(display_path):
        tr_id_node = next(statement for statement in tree.body if isinstance(statement, ast.Assign)
                          and isinstance(statement.targets[0], ast.Name) and statement.targets[0].id == TR_ID_NAME)
        _problem(tr_id_node, f'{TR_ID_NAME} is {tr_id!r}, but must be the module path {expected_tr_id(display_path)!r}. '
                             f'Rename it, and run `{UPDATE_COMMAND} --rename-context {tr_id} '
                             f'{expected_tr_id(display_path)}` to keep its translations.')

    calls = sorted((node for node in ast.walk(tree) if isinstance(node, ast.Call)),
                   key=lambda call: (call.lineno, call.col_offset))
    for node in calls:
        if isinstance(node.func, ast.Name) and node.func.id == TRANSLATE_HELPER:
            context = tr_id
            source_arg = _call_argument(node, 0, 'key')
            comment_arg = _call_argument(node, 1, 'disambiguation')
            count_arg = _call_argument(node, 2, 'n')
            if context is None:
                _problem(node, f'{TRANSLATE_HELPER}() is called, but the file has no module-level {TR_ID_NAME}.')
                continue
            source = _string_literal(source_arg)
            if source is None:
                _problem(node, f'{TRANSLATE_HELPER}() source text is not a string literal. Pass runtime values as '
                               'str.format placeholders.')
                continue
        elif _is_translate_call(node):
            context_arg = _call_argument(node, 0, 'context')
            source_arg = _call_argument(node, 1, 'key')
            comment_arg = _call_argument(node, 2, 'disambiguation')
            count_arg = _call_argument(node, 3, 'n')
            source = _string_literal(source_arg)
            if source is None:
                # Translates text known only at runtime, like config labels or the `_tr` helper's own argument.
                continue
            if isinstance(context_arg, ast.Name) and context_arg.id == TR_ID_NAME:
                context = tr_id
                if context is None:
                    _problem(node, f'translate() uses {TR_ID_NAME}, but the file has no module-level {TR_ID_NAME}.')
                    continue
            else:
                context = _string_literal(context_arg)
                if context is None:
                    _problem(node, 'translate() has literal source text but a context that is not a string literal.')
                    continue
                if context not in allowed_contexts:
                    _problem(node, f'translate() context {context!r} is neither the file\'s {TR_ID_NAME} nor a config '
                                   'definition context.')
                    continue
        else:
            continue
        comment = None
        if comment_arg is not None and not (isinstance(comment_arg, ast.Constant) and comment_arg.value is None):
            comment = _string_literal(comment_arg)
            if comment is None:
                _problem(node, 'The disambiguation is not a string literal.')
                continue
        plural = count_arg is not None and not (isinstance(count_arg, ast.Constant) and count_arg.value == -1)
        if plural and '%n' not in source:
            _problem(node, 'A _tr call with a count needs \'%n\' in its source text.')
            continue
        catalog.add(context, source, comment, location, plural)


def extract_definitions(path: str, display_path: str, location: str, context: str, catalog: Catalog,
                        problems: list[str]) -> None:
    """Adds the labels, descriptions, categories and option text of one config definition file.

    An entry marked `"translate": false` with no options is internal state that is never shown, so it is skipped. An
    entry with options is always extracted. Its option text is its `option_labels` where it has them, and its options
    themselves otherwise: options are stored untranslated, and widgets show this text's translation
    (`Config.get_option_display`).
    """
    with open(path, encoding='utf-8') as json_file:
        definitions = json.load(json_file)
    for key, entry in definitions.items():
        if entry.get('translate') is False and not entry.get('options'):
            continue
        if 'category' not in entry:
            problems.append(f'{display_path}: "{key}" has no category.')
            continue
        option_texts = entry['option_labels'].values() if 'option_labels' in entry else entry.get('options', [])
        texts = [entry['label'], entry['description'], *option_texts, entry['category']]
        if 'subcategory' in entry:
            texts.append(entry['subcategory'])
        for text in texts:
            if isinstance(text, str) and text != '':
                catalog.add(context, text, None, location)


def extract_help_definitions(path: str, location: str, context: str, catalog: Catalog) -> None:
    """Adds the titles, summaries and bodies of the help definitions file.

    An entry that references a config key takes its title and summary from that key, so only its body is extracted.
    `intrapaint/help/help_definitions.py` validates the file.
    """
    with open(path, encoding='utf-8') as json_file:
        definitions = json.load(json_file)
    for entry in definitions.values():
        for field_name in ('title', 'summary', 'body'):
            text = entry.get(field_name)
            if isinstance(text, str) and text != '':
                catalog.add(context, text, None, location)


def build_catalog(project_dir: str = PROJECT_DIR) -> tuple[Catalog, list[str]]:
    """Extracts every translatable string in a project, and returns the catalog and any extraction problems."""
    catalog = Catalog()
    problems: list[str] = []
    translation_dir = os.path.join(project_dir, TRANSLATION_DIR)

    def _location(path: str) -> str:
        return os.path.relpath(path, translation_dir).replace(os.sep, '/')

    def _display_path(path: str) -> str:
        return os.path.relpath(path, project_dir).replace(os.sep, '/')

    python_files = []
    for directory, _, files in os.walk(os.path.join(project_dir, SOURCE_DIR)):
        python_files.extend(os.path.join(directory, name) for name in files if name.endswith('.py'))
    for path in sorted(python_files, key=_display_path):
        extract_python(path, _display_path(path), _location(path), catalog, problems)
    for file_name, context in sorted(DEFINITION_TR_CONTEXTS.items()):
        path = os.path.join(project_dir, DEFINITION_DIR, file_name)
        if file_name == HELP_DEFINITIONS_FILE:
            extract_help_definitions(path, _location(path), context, catalog)
        else:
            extract_definitions(path, _display_path(path), _location(path), context, catalog, problems)
    return catalog, problems


def write_ts(catalog: Catalog, language: Optional[str] = None) -> str:
    """Returns a catalog as the text of a Qt Linguist `.ts` file."""
    language_attribute = '' if language is None else f' language={quoteattr(language)}'
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<!DOCTYPE TS>',
             f'<TS version="2.1"{language_attribute} sourcelanguage="{SOURCE_LANGUAGE}">']
    for context in catalog.contexts():
        lines += ['<context>', f'    <name>{escape(context)}</name>']
        for message in catalog.messages(context):
            lines.append('    <message numerus="yes">' if message.plural else '    <message>')
            for location in sorted(message.locations):
                lines.append(f'        <location filename={quoteattr(location)}/>')
            lines.append(f'        <source>{escape(message.source)}</source>')
            if message.comment is not None:
                lines.append(f'        <comment>{escape(message.comment)}</comment>')
            if message.translator_comment:
                lines.append(f'        <translatorcomment>{escape(message.translator_comment)}</translatorcomment>')
            type_attribute = '' if message.translation_type is None else f' type="{message.translation_type}"'
            if message.plural:
                forms = ''.join(f'<numerusform>{escape(form)}</numerusform>' for form in message.forms or [''])
                lines.append(f'        <translation{type_attribute}>{forms}</translation>')
            else:
                lines.append(f'        <translation{type_attribute}>{escape(message.translation)}</translation>')
            lines.append('    </message>')
        lines.append('</context>')
    lines.append('</TS>')
    return '\n'.join(lines) + '\n'


def read_ts(path: str) -> tuple[Optional[str], list[Message]]:
    """Reads a `.ts` file, returning its language and its messages."""
    root = ET.parse(path).getroot()
    messages = []
    for context_element in root.iter('context'):
        context = context_element.findtext('name', '')
        for message_element in context_element.iter('message'):
            translation_element = message_element.find('translation')
            forms = [] if translation_element is None else [
                ''.join(form.itertext()) for form in translation_element.findall('numerusform')]
            messages.append(Message(
                context=context,
                source=message_element.findtext('source', ''),
                comment=message_element.findtext('comment'),
                translation='' if translation_element is None else ''.join(translation_element.itertext()),
                translation_type=None if translation_element is None else translation_element.get('type'),
                translator_comment=message_element.findtext('translatorcomment'),
                plural=message_element.get('numerus') == 'yes',
                forms=forms))
    return root.get('language'), messages


def merge_translations(catalog: Catalog, existing: list[Message],
                       renames: Optional[dict[str, str]] = None) -> Catalog:
    """Returns a copy of the catalog carrying the translations of an existing translation file.

    A translation of a string that is no longer in the catalog is kept as vanished, so rewording a string doesn't
    discard work a translator may reuse. A vanished translation whose string returns comes back unfinished.

    `renames` maps an old context to the context that replaces it. A message with no translation under its own
    context takes the one under an old context that maps to it, as if it had never moved.
    """
    previous = {message.key: message for message in existing}
    old_contexts: dict[str, list[str]] = {}
    for old_context, new_context in sorted((renames or {}).items()):
        old_contexts.setdefault(new_context, []).append(old_context)
    used: set[tuple[str, str, Optional[str]]] = set()

    def _old_message(message: Message) -> Optional[Message]:
        for context in [message.context, *old_contexts.get(message.context, [])]:
            key = (context, message.source, message.comment)
            if key in previous:
                used.add(key)
                return previous[key]
        return None

    merged = Catalog()
    for message in catalog.all_messages():
        old = _old_message(message)
        new_message = Message(message.context, message.source, message.comment, list(message.locations),
                              plural=message.plural)
        if old is not None:
            new_message.translation = '' if message.plural else old.translation
            new_message.forms = list(old.forms) if message.plural else []
            if message.plural and old.plural != message.plural:
                new_message.forms = [old.translation] if old.translation else []
            elif not message.plural and old.plural:
                new_message.translation = next((form for form in old.forms if form), '')
            new_message.translator_comment = old.translator_comment
            if not new_message.translated or old.translation_type in (UNFINISHED, VANISHED, OBSOLETE):
                new_message.translation_type = UNFINISHED
            else:
                new_message.translation_type = None
        merged.add_message(new_message)
    for key, old in previous.items():
        if old.translated and key not in used:
            merged.add_message(Message(old.context, old.source, old.comment, [], old.translation, VANISHED,
                                       old.translator_comment, old.plural, list(old.forms)))
    return merged


def lost_context_warnings(file_name: str, catalog: Catalog, existing: list[Message],
                          renames: dict[str, str]) -> list[str]:
    """Warns of each context with finished translations in `existing` that has left the catalog and isn't renamed.

    Those translations become vanished in this build. A deleted module's translations are kept that way on purpose,
    so this is a warning, and it appears only in the build that makes them vanish.
    """
    catalog_contexts = set(catalog.contexts())
    lost = sorted({message.context for message in existing
                   if message.translated and message.translation_type is None
                   and message.context not in catalog_contexts and message.context not in renames})
    return [f'{file_name}: context {context!r} is no longer in the catalog, so its translations become vanished. If '
            f'its module moved, run `{UPDATE_COMMAND} --rename-context {context} <new context>` to keep them.'
            for context in lost]


def rename_problems(catalog: Catalog, existing_contexts: set[str], renames: dict[str, str]) -> list[str]:
    """Reports `--rename-context` pairs whose old context is in no translation file or whose new one isn't cataloged."""
    problems = []
    for old_context, new_context in sorted(renames.items()):
        if old_context not in existing_contexts:
            problems.append(f'--rename-context {old_context} {new_context}: no translation file has context '
                            f'{old_context!r}.')
        if new_context not in catalog.contexts():
            problems.append(f'--rename-context {old_context} {new_context}: the catalog has no context '
                            f'{new_context!r}.')
    return problems


def _placeholders(text: str) -> Optional[list[str]]:
    """Returns the sorted `{name}` fields and `%1` markers in text, or None if its braces don't parse."""
    found = _PERCENT_PLACEHOLDER.findall(text)
    try:
        for _, field_name, format_spec, conversion in string.Formatter().parse(text):
            if field_name is not None:
                found.append('{' + field_name + ('!' + conversion if conversion else '')
                             + (':' + format_spec if format_spec else '') + '}')
    except ValueError:
        return None
    return sorted(found)


_LanguageValue = TypeVar('_LanguageValue')


def _for_language(table: dict[str, _LanguageValue], language: str) -> Optional[_LanguageValue]:
    """Returns the value of the first key of `table` that prefixes `language`, ignoring case."""
    return next((value for prefix, value in table.items() if language.lower().startswith(prefix)), None)


def _finished(catalog: Catalog) -> list[Message]:
    """Returns the messages the checks apply to: those with a translation that is not vanished.

    A plural message yields one message per non-empty form, each marked `plural`, so checks see one text at a time.
    """
    checked = []
    for message in catalog.all_messages():
        if message.translation_type == VANISHED:
            continue
        if message.plural:
            checked.extend(replace(message, translation=form) for form in message.forms if form != '')
        elif message.translation != '':
            checked.append(message)
    return checked


def placeholder_problems(file_name: str, catalog: Catalog) -> list[str]:
    """Reports each translation whose placeholders differ from its source's."""
    problems = []
    for message in _finished(catalog):
        expected = _placeholders(message.source)
        actual = _placeholders(message.translation)
        if message.plural and expected is not None and actual is not None:
            # A plural form may spell a count out ('one layer') instead of using %n.
            expected = [name for name in expected if name != '%n']
            actual = [name for name in actual if name != '%n']
        if expected is not None and actual != expected:
            found = 'braces that do not parse' if actual is None else f'placeholders {actual}'
            problems.append(f'{file_name}: [{message.context}] {message.source!r}: the translation has {found}, '
                            f'expected {expected}.')
    return problems


def _markup(text: str) -> list[str]:
    """Returns the sorted HTML tags, entities and line breaks of a string."""
    return sorted(token.lower() if token != '\n' else '\\n' for token in _MARKUP.findall(text))


def markup_problems(file_name: str, catalog: Catalog) -> list[str]:
    """Reports each translation whose HTML tags, entities or line breaks differ from its source's."""
    problems = []
    for message in _finished(catalog):
        expected, actual = _markup(message.source), _markup(message.translation)
        if expected != actual:
            problems.append(f'{file_name}: [{message.context}] {message.source!r}: the translation has markup '
                            f'{actual}, expected {expected}.')
    return problems


def _accelerators(text: str) -> list[str]:
    """Returns the lower-cased accelerator letters in a string, ignoring HTML entities and literal `&&`."""
    return [letter.lower() for letter in _ACCELERATOR.findall(_ENTITY.sub('', text.replace('&&', '')))]


def accelerator_problems(file_name: str, language: str, catalog: Catalog) -> list[str]:
    """Reports translations that lose, add, misplace or duplicate a `&` accelerator."""
    form = _for_language(ACCELERATOR_FORMS, language)
    problems = []
    used: dict[tuple[str, str], str] = {}
    for message in _finished(catalog):
        expected, actual = _accelerators(message.source), _accelerators(message.translation)
        if len(expected) != len(actual):
            problems.append(f'{file_name}: [{message.context}] {message.source!r}: the translation has '
                            f'{len(actual)} accelerator(s), expected {len(expected)}.')
            continue
        if not actual:
            continue
        if form is not None and not form.search(message.translation):
            problems.append(f'{file_name}: [{message.context}] {message.source!r}: the accelerator is not in the '
                            f'form {form.pattern!r} that the language\'s style section gives.')
        for letter in actual:
            other = used.setdefault((message.context, letter), message.source)
            if other != message.source:
                problems.append(f'{file_name}: [{message.context}] {message.source!r}: the accelerator &{letter} is '
                                f'also used by {other!r}.')
    return problems


# CJK ideographs. Full-width punctuation is not included, so `：80` needs no space.
_CJK = '\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff'


@dataclass(frozen=True)
class StyleRule:
    """A mechanical style rule: `pattern` matches where a translation breaks it.

    `problem` describes the match and `fix` says what to do.
    """
    pattern: re.Pattern[str]
    problem: str
    fix: str


# Mechanical rules from each language's style section in `doc/translation/`, keyed by language code prefix.
STYLE_RULES: dict[str, tuple[StyleRule, ...]] = {
    # Chinese: full-width punctuation in sentences, and a half-width space between Chinese and Latin letters or digits.
    # A `...` ellipsis stays half-width, as in the accelerator form.
    'zh': (
        StyleRule(re.compile(rf'[{_CJK}](?:[,;:!?]|\.(?!\.))'),
                  'has half-width punctuation after Chinese text', 'Use full-width punctuation (，；：！？。).'),
        StyleRule(re.compile(rf'[{_CJK}][A-Za-z0-9]|[A-Za-z0-9][{_CJK}]'),
                  'has no space between Chinese text and Latin letters or digits', 'Add a half-width space.'),
    ),
}


@dataclass(frozen=True)
class LabelColon:
    """The colon a translation ends with when its source ends with `:`.

    A translation with no character of `script` (a regex character class) keeps the source's half-width `:`.
    """
    colon: str
    script: str


# Label colons from each language's style section in `doc/translation/`, keyed by language code prefix. A language not
# listed is not checked.
LABEL_COLONS: dict[str, LabelColon] = {
    # Chinese: full-width after Chinese text, as in `宽度：`; a Latin-only label like `X:` keeps `:`.
    'zh': LabelColon('\uff1a', rf'[{_CJK}]'),
}


def style_problems(file_name: str, language: str, catalog: Catalog) -> list[str]:
    """Reports translations that break a mechanical rule of their language's style section.

    The rules are `STYLE_RULES` and `LABEL_COLONS`. Each rule reports its first match in a translation only.
    """
    rules = _for_language(STYLE_RULES, language) or ()
    label_colon = _for_language(LABEL_COLONS, language)
    problems = []
    for message in _finished(catalog):
        prefix = f'{file_name}: [{message.context}] {message.source!r}: the translation'
        for rule in rules:
            found = rule.pattern.search(message.translation)
            if found is not None:
                problems.append(f'{prefix} {rule.problem} at {found.group()!r}. {rule.fix}')
        if label_colon is not None and message.source.rstrip().endswith(':'):
            expected = label_colon.colon if re.search(label_colon.script, message.translation) else ':'
            if not message.translation.rstrip().endswith(expected):
                problems.append(f'{prefix} does not end with {expected!r}, as a label ending in \':\' must.')
    return problems


@dataclass(frozen=True)
class Spelling:
    """One way a glossary term is written in a source string. `whole` spellings match a whole UI string only."""
    text: str
    whole: bool = False


@dataclass
class GlossaryTerm:
    """A term of one glossary row: its English spellings, and the renderings that translate it."""
    spellings: list[Spelling]
    renderings: list[str]


@dataclass
class GlossaryRow:
    """One row of the glossaries: the English term cell, its terms, and the line it is on."""
    line: int
    cell: str
    terms: list[GlossaryTerm]


@dataclass
class Glossary:
    """A per-language glossary joined to the English one."""
    path: str
    rows: list[GlossaryRow]
    kept_names: list[str]


_GLOSSARY_LABEL = re.compile(r'\s*\(([^()"]*)\)\s*$')
_NAMES_HEADING = 'Names kept as they are'
_RENDERING_HEADER = 'Chosen rendering'
_TERM_HEADERS = ('Term', 'English term')


def parse_glossary_cell(text: str, allow_label: bool) -> list[list[Spelling]]:
    """Parses a Term or Chosen rendering cell into items of spellings, per "Glossary format" in the process doc.

    Commas outside quotes separate items and `/` outside quotes separates the spellings of one item. A quoted spelling
    is `whole`, and its commas and slashes are literal. A trailing `(label)` is dropped when `allow_label` is set.

    Raises
    ------
    ValueError
        If the cell is empty, holds `—`, has an unbalanced quote or text beside a quoted spelling, or has an empty
        item or spelling.
    """
    text = text.strip()
    if allow_label and (match := _GLOSSARY_LABEL.search(text)):
        text = text[:match.start()]
    if not text or text == '\u2014':
        raise ValueError('the cell is empty or holds an em dash.')
    items: list[list[Spelling]] = [[]]
    buffer = ''
    quoted: Optional[str] = None

    def _end_spelling() -> None:
        nonlocal buffer, quoted
        if quoted is not None:
            if buffer.strip():
                raise ValueError(f'text beside the quoted "{quoted}".')
            spelling = Spelling(quoted, True)
        else:
            spelling = Spelling(buffer.strip())
        if not spelling.text:
            raise ValueError('an empty term or spelling.')
        items[-1].append(spelling)
        buffer, quoted = '', None

    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            end = text.find('"', index + 1)
            if end < 0:
                raise ValueError('an unbalanced quote.')
            if quoted is not None or buffer.strip():
                raise ValueError(f'text beside the quoted "{text[index + 1:end]}".')
            quoted = text[index + 1:end]
            index = end
        elif char in ',/':
            _end_spelling()
            if char == ',':
                items.append([])
        else:
            buffer += char
        index += 1
    _end_spelling()
    return items


def _table_rows(lines: list[str]) -> list[tuple[int, list[str], list[str]]]:
    """Returns (line number, header cells, row cells) for every body row of every Markdown table in `lines`."""
    rows = []
    header: Optional[list[str]] = None
    for number, line in enumerate(lines, start=1):
        if not line.startswith('|'):
            header = None
            continue
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if header is None:
            header = cells
        elif not all(re.fullmatch(r':?-+:?', cell) for cell in cells):
            rows.append((number, header, cells))
    return rows


def _kept_names(lines: list[str], problems: list[str], path: str) -> list[str]:
    """Reads the names after the label of each bullet under the "Names kept as they are" heading.

    A bullet continues on the following lines until a blank line or the next bullet.
    """
    bullets: list[tuple[int, str]] = []
    in_bullet = False
    in_section = False
    for number, line in enumerate(lines, start=1):
        if line.startswith('#'):
            in_section = _NAMES_HEADING in line
            in_bullet = False
        elif not in_section:
            continue
        elif line.startswith('- '):
            bullets.append((number, line[2:].strip()))
            in_bullet = True
        elif in_bullet and line.strip():
            bullets[-1] = (bullets[-1][0], bullets[-1][1] + ' ' + line.strip())
        else:
            in_bullet = False
    names: list[str] = []
    for number, bullet in bullets:
        label, colon, rest = bullet.partition(':')
        listed = [name.strip() for name in rest.strip().rstrip('.').split(',')]
        if not colon or not label.strip():
            problems.append(f'{path}:{number}: a "{_NAMES_HEADING}" bullet needs the form "Label: name, name".')
        elif not all(listed):
            problems.append(f'{path}:{number}: an empty name in the list.')
        else:
            names.extend(listed)
    return names


def _glossary_cells(path: str, term_column: str, problems: list[str]) -> list[tuple[int, str, Optional[str]]]:
    """Returns (line, term cell, rendering cell or None) for every row of the glossary tables in `path`."""
    with open(path, encoding='utf-8') as glossary_file:
        lines = glossary_file.read().splitlines()
    cells = []
    for number, header, row in _table_rows(lines):
        if term_column not in header:
            continue
        if len(row) != len(header):
            problems.append(f'{path}:{number}: {len(row)} cells, expected {len(header)}.')
            continue
        rendering_index = next((i for i, name in enumerate(header) if name.endswith(_RENDERING_HEADER)), None)
        rendering = None if rendering_index is None else row[rendering_index]
        cells.append((number, row[header.index(term_column)], rendering))
    return cells


def _parse_row_terms(path: str, number: int, cell: str, problems: list[str]) -> Optional[list[GlossaryTerm]]:
    try:
        items = parse_glossary_cell(cell, allow_label=True)
    except ValueError as error:
        problems.append(f'{path}:{number}: Term cell {cell!r}: {error}')
        return None
    return [GlossaryTerm(item, []) for item in items]


def parse_english_glossary(path: str) -> tuple[list[GlossaryRow], list[str], list[str]]:
    """Reads the Term column and the "Names kept as they are" bullets of the English glossary.

    Returns
    -------
    rows, names, problems
        Rows have no renderings. Problems name the file and line.
    """
    problems: list[str] = []
    rows = []
    for number, cell, _ in _glossary_cells(path, _TERM_HEADERS[0], problems):
        terms = _parse_row_terms(path, number, cell, problems)
        if terms is not None:
            rows.append(GlossaryRow(number, cell, terms))
    with open(path, encoding='utf-8') as glossary_file:
        names = _kept_names(glossary_file.read().splitlines(), problems, path)
    return rows, names, problems


def parse_language_glossary(path: str, english_rows: list[GlossaryRow]) -> tuple[Glossary, list[str]]:
    """Reads a per-language glossary and joins its rows to the English rows.

    Problems name the file and line: a cell that does not parse, a row with no English counterpart or one repeated, an
    English row with no row here, and a rendering list that is neither one item nor one per term.
    """
    problems: list[str] = []
    english = {row.cell: row for row in english_rows}
    joined: dict[str, GlossaryRow] = {}
    for number, cell, rendering_cell in _glossary_cells(path, _TERM_HEADERS[1], problems):
        if cell not in english:
            problems.append(f'{path}:{number}: {cell!r} is not a Term in the English glossary.')
            continue
        if cell in joined:
            problems.append(f'{path}:{number}: {cell!r} is already on line {joined[cell].line}.')
            continue
        try:
            items = parse_glossary_cell(rendering_cell or '', allow_label=False)
        except ValueError as error:
            problems.append(f'{path}:{number}: Chosen rendering cell {rendering_cell!r}: {error}')
            continue
        terms = english[cell].terms
        if len(items) not in (1, len(terms)):
            problems.append(f'{path}:{number}: {len(items)} renderings for {len(terms)} terms, expected 1 or '
                            f'{len(terms)}.')
            continue
        renderings = [[spelling.text for spelling in item] for item in items]
        joined[cell] = GlossaryRow(number, cell, [
            GlossaryTerm(term.spellings, renderings[0] if len(renderings) == 1 else renderings[i])
            for i, term in enumerate(terms)])
    problems.extend(f'{path}: no row for the English term {row.cell!r} (English glossary line {row.line}).'
                    for row in english_rows if row.cell not in joined)
    with open(path, encoding='utf-8') as glossary_file:
        names = _kept_names(glossary_file.read().splitlines(), problems, path)
    return Glossary(path, [joined[row.cell] for row in english_rows if row.cell in joined], names), problems


_SOURCE_NOISE = re.compile(r'<[^<>]*>|&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);|%(?:\d+|n)|\{[^{}]*\}')
_WHOLE_SUFFIX = re.compile(r'(?:\.\.\.|\u2026|:|\s)+$')
_TARGET_ACCELERATOR = re.compile(r'\(&\w\)')
_GLOSSARY_EXEMPTION = re.compile(r'glossary:\s*not\s*"([^"]+)"')
_CONSUMED = '\x00'


def _glossary_source_text(source: str) -> str:
    """Strips markup, entities, placeholders and `&` accelerators from a source string, keeping a literal `&&` as `&`."""
    text = _SOURCE_NOISE.sub(' ', source)
    return ' '.join(text.replace('&&', _CONSUMED).replace('&', '').replace(_CONSUMED, '&').split())


def _glossary_target_text(text: str) -> str:
    """Casefolds a translation or rendering and removes whitespace and accelerators, for substring matching."""
    return ''.join(_TARGET_ACCELERATOR.sub('', text).replace('&', '').casefold().split())


def _spelling_pattern(spelling: str) -> re.Pattern[str]:
    """Returns a case-insensitive pattern for an English spelling on word boundaries, allowing -s, -es, -ed and -ing."""
    words = spelling.split()
    last = words[-1]
    if last.endswith('e'):
        ending = re.escape(last) + '(?:s|d)?|' + re.escape(last[:-1]) + 'ing'
    else:
        ending = re.escape(last) + '(?:s|es|ed|ing)?'
    body = r'\s+'.join([*(re.escape(word) for word in words[:-1]), f'(?:{ending})'])
    return re.compile(f'(?<![A-Za-z]){body}(?![A-Za-z])', re.IGNORECASE)


def match_glossary_terms(source: str, rows: list[GlossaryRow]) -> list[tuple[GlossaryRow, GlossaryTerm, Spelling]]:
    """Returns the glossary terms a source string contains, each once, in order of appearance, with the matching spelling.

    A quoted spelling matches when it is the whole string, after removing markup, placeholders, `&` accelerators and a
    trailing colon or ellipsis. A string that matches one consumes the rest of the matching, so a quoted option value
    does not also match the words in it. Other spellings match words, longest first, and each match consumes its
    span, so "Layer group" hides the "layer" in it.
    """
    text = _glossary_source_text(source)
    whole = _WHOLE_SUFFIX.sub('', text)
    candidates = [(row, term, spelling) for row in rows for term in row.terms for spelling in term.spellings]
    found: list[tuple[GlossaryRow, GlossaryTerm, Spelling]] = []
    for row, term, spelling in candidates:
        if spelling.whole and spelling.text == whole:
            found.append((row, term, spelling))
    if found:
        return found
    seen: set[int] = set()
    positions: dict[int, int] = {}
    for row, term, spelling in sorted((c for c in candidates if not c[2].whole), key=lambda c: -len(c[2].text)):
        for match in _spelling_pattern(spelling.text).finditer(text):
            text = text[:match.start()] + _CONSUMED * (match.end() - match.start()) + text[match.end():]
            if id(term) not in seen:
                seen.add(id(term))
                positions[id(term)] = match.start()
                found.append((row, term, spelling))
    return sorted(found, key=lambda item: positions[id(item[1])])


def find_language_glossary(directory: str, language: str) -> Optional[str]:
    """Returns the path of `<language>.md` in the directory, or of the file for the language's prefix (`zh.md`)."""
    for name in (language, re.split(r'[_-]', language)[0]):
        path = os.path.join(directory, f'{name}.md')
        if os.path.isfile(path):
            return path
    return None


def glossary_problems(file_name: str, glossary: Glossary, catalog: Catalog) -> list[str]:
    """Reports each translation that lacks the chosen rendering of a glossary term its source contains.

    A `glossary: not "Term"` line in the entry's translator comment exempts that spelling from the check. An exemption
    whose spelling the source no longer contains is reported.
    """
    problems = []
    for message in _finished(catalog):
        target = _glossary_target_text(message.translation)
        matches = match_glossary_terms(message.source, glossary.rows)
        exempt = [spelling.casefold() for spelling in _GLOSSARY_EXEMPTION.findall(message.translator_comment or '')]
        for spelling in exempt:
            if not any(spelling == match[2].text.casefold() for match in matches):
                problems.append(f'{file_name}: [{message.context}] {message.source!r}: the exemption '
                                f'\'glossary: not "{spelling}"\' names a term the source does not contain.')
        for row, term, spelling in matches:
            if spelling.text.casefold() in exempt:
                continue
            if not any(_glossary_target_text(rendering) in target for rendering in term.renderings):
                chosen = ' / '.join(term.renderings)
                problems.append(f'{file_name}: [{message.context}] {message.source!r}: the source contains '
                                f'{spelling.text!r} (English glossary line {row.line}), but the translation lacks '
                                f'{chosen!r}. Use it, or exempt the term with a translator comment '
                                f'\'glossary: not "{spelling.text}"\' and a reason.')
    return problems


def english_plural_catalog(catalog: Catalog, existing: list[Message],
                           renames: Optional[dict[str, str]] = None) -> Catalog:
    """Returns the English plural file's messages: the catalog's plural messages, with forms kept from `existing`.

    Each message has ENGLISH_PLURAL_FORM_COUNT forms, and is finished when all of them are written, so an author only
    fills in the forms. Messages no longer in the catalog are dropped.
    """
    plurals = Catalog()
    for message in catalog.all_messages():
        if message.plural:
            plurals.add_message(message)
    english = Catalog()
    for message in merge_translations(plurals, existing, renames).all_messages():
        if message.translation_type == VANISHED:
            continue
        message.forms += [''] * (ENGLISH_PLURAL_FORM_COUNT - len(message.forms))
        complete = len(message.forms) == ENGLISH_PLURAL_FORM_COUNT and all(message.forms)
        message.translation_type = None if complete else UNFINISHED
        english.add_message(message)
    return english


def english_plural_problems(file_name: str, english: Catalog) -> list[str]:
    """Reports English plural messages without exactly ENGLISH_PLURAL_FORM_COUNT written forms, and broken forms."""
    problems = [f'{file_name}: [{message.context}] {message.source!r}: needs its English singular and plural forms, '
                f'in its {ENGLISH_PLURAL_FORM_COUNT} <numerusform> elements, such as "%n layer" and "%n layers".'
                for message in english.all_messages() if message.translation_type == UNFINISHED]
    problems.extend(placeholder_problems(file_name, english))
    problems.extend(markup_problems(file_name, english))
    problems.extend(accelerator_problems(file_name, ENGLISH_PLURALS_STEM, english))
    return problems


def _find_lrelease() -> str:
    """Locates an lrelease executable, preferring the one bundled with the PySide6 package.

    A PySide6 package installed from a system package manager (e.g. Arch's `pyside6`) may not bundle lrelease,
    unlike the PyPI wheel. Fall back to a Qt6 lrelease on PATH, such as the one Arch's `qt6-tools` package provides.
    """
    import PySide6  # pylint: disable=import-outside-toplevel
    bundled = os.path.join(os.path.dirname(PySide6.__file__), 'lrelease' + ('.exe' if os.name == 'nt' else ''))
    if os.path.isfile(bundled):
        return bundled
    for name in ('pyside6-lrelease', 'lrelease6', 'lrelease'):
        found = shutil.which(name)
        if found is not None:
            return found
    raise FileNotFoundError('lrelease not found: install PySide6 from PyPI (it bundles lrelease), or install Qt6\'s'
                             ' lrelease tools (e.g. Arch\'s qt6-tools package) so lrelease6 or lrelease is on PATH.')


def compile_qm(ts_path: str, qm_path: str) -> None:
    """Compiles a `.ts` file into a `.qm` file with lrelease."""
    subprocess.run([_find_lrelease(), '-silent', '-nounfinished', ts_path, '-qm', qm_path], check=True)


def _read_bytes(path: str) -> Optional[bytes]:
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as file:
        return file.read()


def manifest_problems(translation_dir: str, translations: list[str]) -> list[str]:
    """Checks that `languages.json` has a valid entry for each named translation, and none for anything else."""
    manifest_path = f'{TRANSLATION_DIR}/{MANIFEST_NAME}'
    try:
        with open(os.path.join(translation_dir, MANIFEST_NAME), encoding='utf-8') as file:
            manifest = json.load(file)
    except FileNotFoundError:
        manifest = {}
        if translations:
            return [f'{manifest_path} is missing.']
    except json.JSONDecodeError as err:
        return [f'{manifest_path} is not valid JSON: {err}']
    if not isinstance(manifest, dict):
        return [f'{manifest_path} must hold a JSON object.']
    problems = []
    for language in translations:
        entry = manifest.get(language)
        if not isinstance(entry, dict) or not isinstance(entry.get(MANIFEST_MACHINE_TRANSLATED), bool):
            problems.append(f'{manifest_path} needs an entry for {language}.ts, like '
                            f'"{language}": {{"{MANIFEST_MACHINE_TRANSLATED}": true}}.')
    for language in manifest:
        if language not in translations:
            problems.append(f'{manifest_path} has an entry for {language}, which has no {language}.ts.')
    return problems


def _relative_problems(project_dir: str, problems: list[str]) -> list[str]:
    """Shortens the project directory out of problem messages that name a file."""
    return [problem.replace(project_dir + os.sep, '') for problem in problems]


def build(project_dir: str = PROJECT_DIR, check: bool = False, renames: Optional[dict[str, str]] = None,
          warnings: Optional[list[str]] = None) -> tuple[list[str], list[str]]:
    """Rebuilds the catalog and translation files, or only checks them.

    Parameters
    ----------
    renames: dict[str, str], optional
        Old contexts mapped to the contexts that replace them, as `merge_translations` takes them.
    warnings: list[str], optional
        Receives notices that don't fail the build, like `lost_context_warnings`.

    Returns
    -------
    problems: list[str]
        Errors that need a source or translation fix.
    stale: list[str]
        Project-relative paths of files a rebuild changes. When `check` is False they have been rewritten.
    """
    renames = renames or {}
    warnings = [] if warnings is None else warnings
    catalog, problems = build_catalog(project_dir)
    existing_contexts: set[str] = set()
    stale: list[str] = []
    translation_dir = os.path.join(project_dir, TRANSLATION_DIR)

    def _update(relative_path: str, content: bytes) -> None:
        path = os.path.join(translation_dir, relative_path)
        current = _read_bytes(path)
        if current is not None and relative_path.endswith('.ts'):
            # A Windows checkout may have converted line endings.
            current = current.replace(b'\r\n', b'\n')
        if current == content:
            return
        stale.append(f'{TRANSLATION_DIR}/{relative_path}')
        if not check:
            with open(path, 'wb') as file:
                file.write(content)

    _update(CATALOG_NAME, write_ts(catalog).encode('utf-8'))

    def _update_translation(file_name: str, merged: Catalog, language: str) -> None:
        ts_text = write_ts(merged, language)
        _update(file_name, ts_text.encode('utf-8'))
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_ts = os.path.join(temp_dir, file_name)
            temp_qm = os.path.join(temp_dir, f'{os.path.splitext(file_name)[0]}.qm')
            with open(temp_ts, 'w', encoding='utf-8') as ts_file:
                ts_file.write(ts_text)
            compile_qm(temp_ts, temp_qm)
            qm_content = _read_bytes(temp_qm)
            assert qm_content is not None
        _update(os.path.basename(temp_qm), qm_content)

    english_name = f'{ENGLISH_PLURALS_STEM}.ts'
    english_path = os.path.join(translation_dir, english_name)
    english_existing = read_ts(english_path)[1] if os.path.isfile(english_path) else None
    if english_existing is not None:
        existing_contexts.update(message.context for message in english_existing)
    if english_existing is not None or any(message.plural for message in catalog.all_messages()):
        english = english_plural_catalog(catalog, english_existing or [], renames)
        problems.extend(english_plural_problems(f'{TRANSLATION_DIR}/{english_name}', english))
        _update_translation(english_name, english, ENGLISH_PLURALS_STEM)

    file_names = sorted(os.listdir(translation_dir))
    translations = [os.path.splitext(name)[0] for name in file_names
                    if name.endswith('.ts') and name not in (CATALOG_NAME, english_name)]
    problems.extend(manifest_problems(translation_dir, translations))
    glossary_dir = os.path.join(project_dir, *GLOSSARY_DIR.split('/'))
    english_rows: list[GlossaryRow] = []
    if translations:
        english_path = os.path.join(glossary_dir, ENGLISH_GLOSSARY_NAME)
        if os.path.isfile(english_path):
            english_rows, _, english_problems = parse_english_glossary(english_path)
            problems.extend(_relative_problems(project_dir, english_problems))
            if english_problems:
                english_rows = []
        else:
            problems.append(f'{GLOSSARY_DIR}/{ENGLISH_GLOSSARY_NAME} is missing.')
    for file_name in file_names:
        stem, extension = os.path.splitext(file_name)
        if extension == '.qm' and f'{stem}.ts' not in file_names:
            problems.append(f'{TRANSLATION_DIR}/{file_name} has no {stem}.ts to build it from. Remove it.')
        if extension != '.ts' or file_name in (CATALOG_NAME, english_name):
            continue
        language, existing = read_ts(os.path.join(translation_dir, file_name))
        if not language:
            problems.append(f'{TRANSLATION_DIR}/{file_name} has no language attribute.')
            continue
        existing_contexts.update(message.context for message in existing)
        warnings.extend(lost_context_warnings(f'{TRANSLATION_DIR}/{file_name}', catalog, existing, renames))
        merged = merge_translations(catalog, existing, renames)
        problems.extend(placeholder_problems(f'{TRANSLATION_DIR}/{file_name}', merged))
        problems.extend(markup_problems(f'{TRANSLATION_DIR}/{file_name}', merged))
        problems.extend(accelerator_problems(f'{TRANSLATION_DIR}/{file_name}', language, merged))
        problems.extend(style_problems(f'{TRANSLATION_DIR}/{file_name}', language, merged))
        glossary_path = find_language_glossary(glossary_dir, language)
        if glossary_path is None:
            problems.append(f'{TRANSLATION_DIR}/{file_name}: no glossary {GLOSSARY_DIR}/{language}.md for {language}.')
        elif english_rows:
            glossary, glossary_parse_problems = parse_language_glossary(glossary_path, english_rows)
            problems.extend(_relative_problems(project_dir, glossary_parse_problems))
            if not glossary_parse_problems:
                problems.extend(glossary_problems(f'{TRANSLATION_DIR}/{file_name}', glossary, merged))
        _update_translation(file_name, merged, language)
    problems.extend(rename_problems(catalog, existing_contexts, renames))
    return problems, stale


def main() -> int:
    """Runs the build or check, prints what it found, and returns the exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--check', action='store_true', help='change nothing, and fail if anything is stale')
    parser.add_argument('--rename-context', nargs=2, action='append', default=[], metavar=('OLD', 'NEW'),
                        help='carry translations from context OLD to context NEW; may be repeated')
    args = parser.parse_args()
    renames: dict[str, str] = {}
    for old_context, new_context in args.rename_context:
        if renames.setdefault(old_context, new_context) != new_context:
            parser.error(f'--rename-context names {old_context} twice, with different new contexts.')
    warnings: list[str] = []
    problems, stale = build(check=args.check, renames=renames, warnings=warnings)
    for warning in warnings:
        print(f'Warning: {warning}')
    for problem in problems:
        print(problem)
    if args.check and stale:
        print('Out of date: ' + ', '.join(stale))
        print(f'Run `{UPDATE_COMMAND}` and commit the result.')
    elif stale:
        print('Updated: ' + ', '.join(stale))
    if problems:
        print(f'{len(problems)} translation problem(s).')
    return 1 if problems or (args.check and stale) else 0


if __name__ == '__main__':
    sys.exit(main())
