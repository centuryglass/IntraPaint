"""Tests that `HelpDefinitions` loads valid help definitions, rejects malformed ones, and resolves config keys' IDs."""
import json
import os
from typing import Any

from intrapaint.config.definition_tr_contexts import CONFIG_DEFINITION_FILES
from intrapaint.help.help_definitions import (DEFINITION_DIR, HelpDefinitionError, HelpDefinitions,
                                              default_definitions, help_id_for_config_key)
from test.base_test_case import IntraPaintTestCase, TEST_RESOURCE_DIR

FIXTURE_PATH = os.path.join(TEST_RESOURCE_DIR, 'help_definitions_test.json')

CONFIG_DEFINITIONS = {
    'application_config_definitions.json': {'max_undo': {'label': 'Undo limit', 'description': 'Undo steps kept.'}},
    'cache_value_definitions.json': {'denoising_strength': {'label': 'Denoising strength',
                                                            'description': 'How much the image changes.'}},
}


class HelpDefinitionsTest(IntraPaintTestCase):
    """Loading and validating help definitions."""

    def _assert_rejected(self, help_data: Any, expected: str,
                         config_definitions: dict[str, Any] | None = None) -> None:
        with self.assertRaises(HelpDefinitionError) as context:
            HelpDefinitions(help_data, CONFIG_DEFINITIONS if config_definitions is None else config_definitions)
        self.assertIn(expected, str(context.exception))

    def test_loads_fixture(self) -> None:
        """The fixture loads, with each entry's text, links and config key."""
        definitions = HelpDefinitions.load(FIXTURE_PATH)
        self.assertEqual(definitions.explicit_ids(), ['panel', 'panel.generation',
                                                      'panel.generation.denoising_strength', 'tool.brush'])
        generation = definitions.entry('panel.generation')
        self.assertEqual(generation.title, 'Generation panel')
        self.assertEqual(generation.links, ('panel.generation.denoising_strength', 'config.max_undo'))
        self.assertIsNone(generation.config_key)
        self.assertFalse(generation.is_stub)
        self.assertTrue(definitions.entry('tool.brush').is_stub)

    def test_config_entry_takes_config_text(self) -> None:
        """An entry that references a config key takes the key's label and description, and adds its own body."""
        definitions = HelpDefinitions.load(FIXTURE_PATH)
        entry = definitions.entry('panel.generation.denoising_strength')
        with open(os.path.join(DEFINITION_DIR, 'cache_value_definitions.json'), encoding='utf-8') as file:
            config_definition = json.load(file)['denoising_strength']
        self.assertEqual(entry.title, config_definition['label'])
        self.assertEqual(entry.summary, config_definition['description'])
        self.assertEqual(entry.body, 'Values above 0.8 <mostly> ignore the original image.')
        self.assertEqual(entry.config_key, 'denoising_strength')
        self.assertEqual(entry.text_context, 'config.cache')

    def test_config_key_ids(self) -> None:
        """A referenced key's ID is its entry's, and any other key's is implicit, with the key's text."""
        definitions = HelpDefinitions.load(FIXTURE_PATH)
        self.assertEqual(definitions.help_id_for_config_key('denoising_strength'),
                         'panel.generation.denoising_strength')
        self.assertEqual(definitions.help_id_for_config_key('max_undo'), 'config.max_undo')
        implicit = definitions.entry('config.max_undo')
        with open(os.path.join(DEFINITION_DIR, 'application_config_definitions.json'), encoding='utf-8') as file:
            label = json.load(file)['max_undo']['label']
        self.assertEqual((implicit.title, implicit.config_key, implicit.text_context),
                         (label, 'max_undo', 'config.application_config'))
        self.assertFalse(definitions.has_id('config.denoising_strength'))
        with self.assertRaises(KeyError):
            definitions.entry('config.denoising_strength')
        with self.assertRaises(KeyError):
            definitions.help_id_for_config_key('not_a_key')

    def test_committed_definitions_load(self) -> None:
        """The committed help definitions load, and give every config key an ID with an entry."""
        definitions = default_definitions()
        for file_name in CONFIG_DEFINITION_FILES:
            with open(os.path.join(DEFINITION_DIR, file_name), encoding='utf-8') as file:
                keys = list(json.load(file))
            for key in keys:
                self.assertTrue(definitions.has_id(help_id_for_config_key(key)), key)

    def test_rejects_unknown_field(self) -> None:
        """An entry with a field `HelpField` doesn't define is rejected."""
        self._assert_rejected({'panel': {'title': 'Panels', 'tooltip': 'x'}}, 'unknown field "tooltip"')

    def test_rejects_missing_title(self) -> None:
        """An entry with no title and no config key is rejected."""
        self._assert_rejected({'panel': {'summary': 'Panels'}}, '"panel" has no title')

    def test_rejects_title_with_config(self) -> None:
        """An entry with a config key can't also give the title or summary the key supplies."""
        self._assert_rejected({'undo': {'config': 'max_undo', 'title': 'Undo'}}, 'gives "title" and a config key')

    def test_rejects_unknown_config_key(self) -> None:
        """An entry referencing a key no config definition file defines is rejected."""
        self._assert_rejected({'undo': {'config': 'no_such_key'}}, 'unknown config key "no_such_key"')

    def test_rejects_doubly_referenced_config_key(self) -> None:
        """Two entries referencing one config key are rejected."""
        self._assert_rejected({'undo': {'config': 'max_undo'}, 'history': {'config': 'max_undo'}},
                              '"history" references config key "max_undo", which "undo" already references')

    def test_rejects_unknown_link(self) -> None:
        """A link to an ID with no entry, explicit or implicit, is rejected. A referenced key has no implicit ID."""
        self._assert_rejected({'panel': {'title': 'Panels', 'links': ['tool.brush']}},
                              'links to unknown help ID "tool.brush"')
        self._assert_rejected({'undo': {'config': 'max_undo'},
                               'panel': {'title': 'Panels', 'links': ['config.max_undo']}},
                              'links to unknown help ID "config.max_undo"')

    def test_rejects_invalid_ids(self) -> None:
        """An ID that isn't dotted lowercase words, or that takes the implicit prefix, is rejected."""
        self._assert_rejected({'Panel.Generation': {'title': 'Panels'}}, 'not a valid help ID')
        self._assert_rejected({'config.undo': {'title': 'Undo'}}, 'which only implicit IDs may use')

    def test_rejects_key_in_two_definition_files(self) -> None:
        """A config key defined in two definition files is rejected, since its implicit ID would be ambiguous."""
        config_definitions = {**CONFIG_DEFINITIONS,
                              'key_config_definitions.json': {'max_undo': {'label': 'Undo', 'description': ''}}}
        self._assert_rejected({}, 'Config key "max_undo" is defined in more than one definition file',
                              config_definitions)
