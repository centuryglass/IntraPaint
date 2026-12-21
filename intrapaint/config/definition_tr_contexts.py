"""The translation context of each definition file's labels, descriptions, categories, options and help text.

`Config` translates a config definition file's text in its context, `intrapaint/help/help_definitions.py` translates
the help definitions in theirs, and `scripts/build_translations.py` extracts the text to each. This module imports
nothing, so scripts can read it without loading Qt.
"""

# The help definitions file, whose entries are help text rather than config options:
HELP_DEFINITIONS_FILE = 'help_definitions.json'

DEFINITION_TR_CONTEXTS = {
    'a1111_setting_definitions.json': 'config.a1111_config',
    'application_config_definitions.json': 'config.application_config',
    'cache_value_definitions.json': 'config.cache',
    HELP_DEFINITIONS_FILE: 'help.help_definitions',
    'key_config_definitions.json': 'config.key_config',
}

# The config definition files, which `Config` loads:
CONFIG_DEFINITION_FILES = tuple(file_name for file_name in DEFINITION_TR_CONTEXTS
                                if file_name != HELP_DEFINITIONS_FILE)
