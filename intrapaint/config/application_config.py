"""Provides access to the user-editable application config."""
import os
from typing import Any, Optional

from PySide6.QtWidgets import QStyleFactory

from intrapaint.app_context import AppService
from intrapaint.config.config import Config
from intrapaint.config.generated_keys import AppConfigKeys
from intrapaint.ui.theme import THEME_INK, THEME_SYSTEM
from intrapaint.util.optional_import import optional_import
from intrapaint.util.shared_constants import RESOURCES_DIR, DATA_DIR, APP_CONFIG_PATH
from intrapaint.util.shared_text import PIL_SCALING_MODES, scaling_mode_display
from intrapaint.util.translation import SYSTEM_LANGUAGE, available_languages, language_name

# Optional theme modules:
qdarktheme = optional_import('qdarktheme')
qt_material = optional_import('qt_material')

DEFAULT_CONFIG_PATH = APP_CONFIG_PATH
BACKEND_INSTALL_DIR_NAME = 'backends'
CONFIG_DEFINITIONS = f'{RESOURCES_DIR}/config/application_config_definitions.json'


# System-based theme/style init constants
DEFAULT_THEME_OPTIONS = [THEME_INK, THEME_SYSTEM]
DARK_THEME_OPTIONS = ['qdarktheme_dark', 'qdarktheme_light', 'qdarktheme_auto']


class AppConfig(AppConfigKeys, Config, metaclass=AppService):
    """Provides access to the user-editable application config."""

    # Defaults from released versions, so installs that never changed them follow the current default:
    PREVIOUS_DEFAULTS = {
        'selection_color': ['#55ff0000'],
        'selection_screen_zooms_to_changed': [False],
        'style': ['fusion'],
        'theme': ['None']
    }
    # Every install switches to the Ink theme once, when its unversioned file is migrated:
    RESET_KEYS = ('theme', 'style')

    def __init__(self, json_path: Optional[str] = DEFAULT_CONFIG_PATH) -> None:
        """Load existing config, or initialize from defaults.

        Parameters
        ----------
        json_path: str
            Path where config values will be saved and read. If the file does not exist, it will be created with
            default values. Any expected keys not found in the file load with their current default. Any unexpected
            keys will be discarded.
        """
        # Set by `_adjust_defaults`, which runs during construction:
        self._language_codes: list[str] = []
        super().__init__(CONFIG_DEFINITIONS, json_path)

    def _adjust_defaults(self):
        """Dynamically initialize application style and theme options based on available modules."""
        theme_options = list(DEFAULT_THEME_OPTIONS)
        if qdarktheme is not None:
            theme_options += DARK_THEME_OPTIONS
        if qt_material is not None and hasattr(qt_material, 'list_themes'):
            theme_options += [f'qt_material_{theme}' for theme in qt_material.list_themes()]
        self.update_options(AppConfig.THEME, theme_options)
        self.update_options(AppConfig.STYLE, list(QStyleFactory.keys()))
        self._language_codes = available_languages()
        self.update_options(AppConfig.LANGUAGE, [SYSTEM_LANGUAGE, *self._language_codes])

        # Put default user data directories in the user data dir:
        for config_key, dir_name in ((AppConfig.LIBMYPAINT_LIBRARY_DIR, 'libmypaint-lib-files'),
                                     (AppConfig.ADDED_FONT_DIR, 'fonts'),
                                     (AppConfig.ADDED_MYPAINT_BRUSH_DIR, 'mypaint-brushes')):
            current_path = self.get(config_key)
            if current_path == '':
                dir_path = os.path.join(DATA_DIR, dir_name)
                os.makedirs(dir_path, exist_ok=True)
                if os.path.isdir(dir_path):
                    self.set(config_key, dir_path)
        # Backend installs are created on demand, so their folder isn't created here. The default is never under
        # PROJECT_DIR, which the one-file bundle deletes on exit:
        if self.get(AppConfig.BACKEND_INSTALL_DIR) == '':
            self.set(AppConfig.BACKEND_INSTALL_DIR, os.path.join(DATA_DIR, BACKEND_INSTALL_DIR_NAME))

        scaling_options = list(PIL_SCALING_MODES.keys())
        self.update_options(AppConfig.PIL_UPSCALE_MODE, scaling_options)
        self.update_options(AppConfig.PIL_DOWNSCALE_MODE, scaling_options)

    def get_option_display(self, option: Any) -> str:
        """Shows `AppConfig.LANGUAGE`'s language codes by their own names, PIL scaling modes through
        `scaling_mode_display`, and every other option as `Config` does."""
        if isinstance(option, str) and option in self._language_codes:
            return language_name(option)
        if isinstance(option, str) and option in PIL_SCALING_MODES:
            return scaling_mode_display(option)
        return super().get_option_display(option)
