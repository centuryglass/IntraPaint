"""Guards the rule that stored config options are identifiers, shown through labels that are translated.

An option IntraPaint owns is stored as an identifier such as `image_to_image`, and widgets show its translated
`option_labels` text (`Config.get_option_display`). A translated constant compared with a stored identifier then fails
in English too, where the tests run.
"""
import json
import os
import re
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.input_fields.field_factory import create_control_widget
from intrapaint.util.shared_text import PIL_SCALING_MODES, scaling_mode_display
from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

DEFINITION_FILES = ('a1111_setting', 'application_config', 'cache_value', 'key_config')

# Entries whose options are names something outside IntraPaint defines or reads, so they can't be identifiers:
EXTERNAL_OPTION_ENTRIES = frozenset({
    'application_config.language',  # A language code, or the "System language" choice.
    'application_config.style',  # Qt style names.
    'application_config.theme',  # Theme module names.
    'cache_value.scheduler',  # Backend scheduler names.
    'cache_value.masked_content',  # WebUI's names, sent by index, so their order is fixed.
})

# A lowercase or uppercase identifier:
_IDENTIFIER = re.compile(r'^(?:[a-z0-9_]+|[A-Z0-9_]+)$')


def _load_definitions() -> dict[str, dict]:
    entries = {}
    for name in DEFINITION_FILES:
        path = os.path.join(PROJECT_ROOT, 'intrapaint', 'resources', 'config', f'{name}_definitions.json')
        with open(path, encoding='utf-8') as definition_file:
            for key, entry in json.load(definition_file).items():
                entries[f'{name}.{key}'] = entry
    return entries


class TranslationSafetyTest(IntraPaintTestCase):
    """Config options stay out of `_tr` comparisons by being identifiers with separate display labels."""

    def test_option_entries_are_not_translated(self) -> None:
        """Every entry with options carries `"translate": false`."""
        missing = [key for key, entry in _load_definitions().items()
                   if entry.get('options') and entry.get('translate') is not False]
        self.assertEqual([], missing, 'Entries with options need "translate": false')

    def test_owned_options_are_identifiers(self) -> None:
        """Every option of an entry IntraPaint owns is an identifier, so it never matches translated text."""
        offenders = [f'{key}: {option!r}' for key, entry in _load_definitions().items()
                     if key not in EXTERNAL_OPTION_ENTRIES
                     for option in entry.get('options', []) if not _IDENTIFIER.match(str(option))]
        self.assertEqual([], offenders, 'Store options as identifiers, with display text in "option_labels"')

    def test_external_entries_exist(self) -> None:
        """Every exempt entry is still defined and still has options."""
        definitions = _load_definitions()
        self.assertEqual([], [key for key in EXTERNAL_OPTION_ENTRIES if 'options' not in definitions.get(key, {})])

    def test_option_labels_match_options(self) -> None:
        """An entry's `option_labels` gives a non-empty label for each of its options, and nothing else."""
        mismatched = [key for key, entry in _load_definitions().items() if 'option_labels' in entry
                      and (list(entry['option_labels']) != entry.get('options')
                           or not all(isinstance(label, str) and label for label in entry['option_labels'].values()))]
        self.assertEqual([], mismatched)


class OptionDisplayTest(IntraPaintTestCase):
    """Config widgets show an option's translated label while the stored value stays the identifier."""

    def setUp(self) -> None:
        super().setUp()
        self._translate = QApplication.translate
        labels = {'Inpaint', 'Image to Image', 'Text to Image'}

        def _shout(context: str, text: str, *args, **kwargs) -> str:
            if context == 'config.cache' and text in labels:
                return text.upper()
            return self._translate(context, text, *args, **kwargs)
        patcher = patch.object(QApplication, 'translate', side_effect=_shout)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_combo_box_displays_translated_label_and_keeps_stored_value(self) -> None:
        """The dropdown text is the translated label, and its value and the saved config stay the identifier."""
        cache = self.cache
        combo_box = create_control_widget(cache, Cache.EDIT_MODE)
        self.assertEqual(['INPAINT', 'IMAGE TO IMAGE', 'TEXT TO IMAGE'],
                         [combo_box.itemText(i) for i in range(combo_box.count())])
        self.assertEqual('inpaint', combo_box.value())
        combo_box.setCurrentIndex(2)
        self.assertEqual('text_to_image', cache.get(Cache.EDIT_MODE))
        cache.set(Cache.EDIT_MODE, 'image_to_image')
        self.assertEqual('IMAGE TO IMAGE', combo_box.currentText())

    def test_option_display_reads_the_key_labels(self) -> None:
        """A key's own label is shown. An option without a label shows its own translation, and a non-string option
        shows as text."""
        cache = self.cache
        self.assertEqual('IMAGE TO IMAGE', cache.get_option_display(Cache.EDIT_MODE, 'image_to_image'))
        self.assertEqual('Custom color', cache.get_option_display(Cache.SHAPE_TOOL_FILL_SOURCE, 'custom_color'))
        self.assertEqual('latent noise', cache.get_option_display(Cache.MASKED_CONTENT, 'latent noise'))
        self.assertEqual('3', cache.get_option_display(Cache.EDIT_MODE, 3))

    def test_segmented_control_displays_translation(self) -> None:
        """A segmented control shows the display names but reports the option strings."""
        control = SegmentedControl([Segment('add', 'AGREGAR'), Segment('subtract', 'RESTAR')], DisplayMode.LABEL)
        control.setValue('subtract')
        self.assertEqual('subtract', control.value())
        self.assertEqual(['AGREGAR', 'RESTAR'], [segment.label for segment in control.segments])


class ScalingModeOptionTest(IntraPaintTestCase):
    """PIL scaling modes are stored by their untranslated names, whatever the interface language."""

    def test_scaling_mode_options_are_untranslated(self) -> None:
        """The upscale and downscale options are the English mode names, so a saved choice survives a language
        change."""
        config = self.app_config
        for key in (AppConfig.PIL_UPSCALE_MODE, AppConfig.PIL_DOWNSCALE_MODE):
            self.assertEqual(['Bilinear', 'Nearest', 'Hamming', 'Bicubic', 'Lanczos', 'Box'], config.get_options(key))
        self.assertEqual(list(PIL_SCALING_MODES), config.get_options(AppConfig.PIL_UPSCALE_MODE))

    def test_settings_dropdown_displays_translation_and_keeps_stored_value(self) -> None:
        """The settings dropdown shows `scaling_mode_display` text and saves the untranslated name."""
        config = self.app_config
        config.set(AppConfig.PIL_UPSCALE_MODE, 'Bicubic')
        with patch('intrapaint.config.application_config.scaling_mode_display', side_effect=str.upper):
            combo_box = create_control_widget(config, AppConfig.PIL_UPSCALE_MODE)
        self.assertEqual('BICUBIC', combo_box.currentText())
        self.assertEqual('Bicubic', combo_box.value())
        combo_box.setCurrentIndex(combo_box.findData('Box'))
        self.assertEqual('Box', config.get(AppConfig.PIL_UPSCALE_MODE))

    def test_backend_names_display_as_written(self) -> None:
        """A scaling mode name `scaling_mode_display` doesn't know is shown unchanged."""
        self.assertEqual('R-ESRGAN 4x+', scaling_mode_display('R-ESRGAN 4x+'))
