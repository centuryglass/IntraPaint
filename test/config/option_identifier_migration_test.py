"""Tests that saved English option labels load as the option identifiers that replaced them."""
import json
import os
import tempfile
from typing import Any

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import CONFIG_VERSION_KEY, Config
from test.base_test_case import IntraPaintTestCase

# Every renamed option, by config class, key, then old and new value:
RENAMED_OPTIONS: dict[type[Config], dict[str, dict[str, str]]] = {
    AppConfig: {
        AppConfig.GENERATION_AREA_FOLLOW_SELECTION: {
            'Minimal move': 'minimal_move', 'Center on selection': 'center_on_selection', 'Off': 'off'},
    },
    Cache: {
        Cache.GENERATION_RESOLUTION_RULE: {
            'Match area': 'match_area', 'Match area, upscale small areas': 'match_area_upscale_small',
            'Manual': 'manual'},
        Cache.SELECTION_FILL_AREA: {'Connected': 'connected', 'By color': 'by_color', 'Holes': 'holes'},
        Cache.SELECTION_MODE: {'Add': 'add', 'Subtract': 'subtract', 'Replace': 'replace', 'Intersect': 'intersect'},
        Cache.CLONE_STAMP_TOOL_SOURCE_MODE: {
            'Fixed offset': 'fixed_offset', 'Dynamic offset': 'dynamic_offset', 'Fixed position': 'fixed_position'},
        Cache.SHAPE_TOOL_LINE_SOURCE: {
            'From foreground': 'from_foreground', 'Custom color': 'custom_color', 'From gradient': 'from_gradient'},
        Cache.SHAPE_TOOL_FILL_SOURCE: {
            'From background': 'from_background', 'From foreground': 'from_foreground',
            'Custom color': 'custom_color', 'From gradient': 'from_gradient'},
        Cache.LAYER_THUMBNAIL_SIZE: {'Auto': 'auto', 'Small': 'small', 'Medium': 'medium', 'Large': 'large'},
        Cache.EDIT_MODE: {'Inpaint': 'inpaint', 'Image to Image': 'image_to_image', 'Text to Image': 'text_to_image'},
        Cache.CANVAS_RESIZE_LAYER_MODE: {
            'Expand all unlocked layers': 'expand_all', 'Only expand full-image layers': 'expand_full_image',
            'Do not expand layers': 'expand_none'},
        Cache.IMAGE_LAYER_SCALING_BEHAVIOR: {
            'Independent layer scaling': 'independent', 'Scale merged, keep source layers': 'scale_merged_keep',
            'Scale merged, discard source layers': 'scale_merged_discard'},
    },
}

# The last file version that saved English labels:
LABEL_VERSIONS: dict[type[Config], int] = {AppConfig: 1, Cache: 3}


class OptionIdentifierMigrationTest(IntraPaintTestCase):
    """Files saved with English option labels load with option identifiers."""

    @staticmethod
    def _load(config_class: type[Config], saved: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Loads a config from `saved`, returning the values it holds for `saved`'s keys and the file it writes."""
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, 'config.json')
            with open(path, 'w', encoding='utf-8') as file:
                json.dump(saved, file)
            config = config_class(path)  # type: ignore[call-arg]
            try:
                loaded = {key: config.get(key) for key in saved if key != CONFIG_VERSION_KEY}
                with open(path, encoding='utf-8') as file:
                    written = json.load(file)
            finally:
                config.close()
        return loaded, written

    def test_every_old_label_migrates(self) -> None:
        """Each old label loads as its identifier, from a file of the last labeled version."""
        for config_class, renamed in RENAMED_OPTIONS.items():
            for key, options in renamed.items():
                for old, new in options.items():
                    with self.subTest(key=key, old=old):
                        loaded, _ = self._load(config_class, {CONFIG_VERSION_KEY: LABEL_VERSIONS[config_class],
                                                              key: old})
                        self.assertEqual(new, loaded[key])

    def test_renamed_options_match_the_definitions(self) -> None:
        """The migration covers exactly the identifiers the definitions list, so no option is left unmapped."""
        configs = {AppConfig: self.app_config, Cache: self.cache}
        for config_class, renamed in RENAMED_OPTIONS.items():
            for key, options in renamed.items():
                with self.subTest(key=key):
                    self.assertEqual(list(options.values()), configs[config_class].get_options(key))

    def test_unversioned_file_migrates(self) -> None:
        """A file from before versioning passes through every migration."""
        loaded, written = self._load(Cache, {Cache.SELECTION_MODE: 'Subtract', Cache.EDIT_MODE: 'Text to Image'})
        self.assertEqual({Cache.SELECTION_MODE: 'subtract', Cache.EDIT_MODE: 'text_to_image'}, loaded)
        self.assertEqual('subtract', written[Cache.SELECTION_MODE])

    def test_identifier_files_are_not_migrated_again(self) -> None:
        """A current file's values load unchanged, and an unknown value falls back to the default."""
        loaded, _ = self._load(Cache, {CONFIG_VERSION_KEY: LABEL_VERSIONS[Cache] + 1,
                                       Cache.SELECTION_MODE: 'intersect', Cache.EDIT_MODE: 'Inpaint'})
        self.assertEqual({Cache.SELECTION_MODE: 'intersect', Cache.EDIT_MODE: 'inpaint'}, loaded)
