"""Owns the settings window: fills it from the config classes and the attached generator, and applies saved changes.

The active image generator attaches to the controller, which passes each refresh and save on to it, so the window
always shows the generator's settings tabs beside the application's.
"""
import sys
from typing import Callable, Optional

from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.ui.input_fields.pressure_curve_input import PressureCurveInput
from intrapaint.ui.modal.modal_utils import show_warning_dialog
from intrapaint.ui.modal.settings_modal import SettingsModal

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.settings_controller'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


UNDO_LIMIT_RESTART_TITLE = _tr('Restart required')
UNDO_LIMIT_RESTART_MESSAGE = _tr('The new maximum undo count will apply after IntraPaint is restarted.')

# Generators add these AppConfig categories themselves, while they are attached:
IGNORED_APPCONFIG_CATEGORIES = (QApplication.translate('config.application_config', 'Stable Diffusion'),
                                QApplication.translate('config.application_config', 'GLID-3-XL'))
DEV_APPCONFIG_CATEGORY = QApplication.translate('config.application_config', 'Developer')


def _get_config_categories(app_config: AppConfig) -> list[str]:
    """Returns the `app_config` categories the settings window shows without a generator."""
    categories = app_config.get_categories()
    for ignored in IGNORED_APPCONFIG_CATEGORIES:
        if ignored in categories:
            categories.remove(ignored)
    if DEV_APPCONFIG_CATEGORY in categories and '--dev' not in sys.argv:
        categories.remove(DEV_APPCONFIG_CATEGORY)
    return categories


class SettingsController:
    """Builds the settings window, shows it on request, and applies the changes it saves."""

    def __init__(self, window: QWidget, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 place_window: Callable[[QWidget], None]) -> None:
        """Builds the settings window as a child of `window`, editing `app_config` and `key_config`. `place_window`
        sets its geometry each time it is shown."""
        self._window = window
        self._app_config = app_config
        self._key_config = key_config
        self._place_window = place_window
        self._generator: Optional[ImageGenerator] = None
        self._modal = SettingsModal(window, app_config, cache, key_config)
        self._init_settings()
        self._modal.changes_saved.connect(self.update_settings)

    @property
    def modal(self) -> SettingsModal:
        """The settings window."""
        return self._modal

    def attach_generator(self, generator: ImageGenerator) -> None:
        """Adds `generator`'s settings to the window, and passes later refreshes and saves on to it. Detach the
        previous generator first."""
        assert self._generator is None, 'Detach the previous generator before attaching another'
        self._generator = generator
        generator.init_settings(self._modal)

    def detach_generator(self) -> None:
        """Removes the attached generator's settings from the window, if a generator is attached."""
        if self._generator is not None:
            self._generator.unload_settings(self._modal)
            self._generator = None

    def show(self, category: Optional[str] = None) -> None:
        """Show the settings window, on the tab named `category` if one is given."""
        self.refresh_settings()
        self._place_window(self._modal)
        self._modal.show_modal(category)

    def refresh_settings(self) -> None:
        """Updates the window to show current config values."""
        config = self._app_config
        settings = {}
        for category in _get_config_categories(config):
            for key in config.get_category_keys(category):
                settings[key] = config.get(key)
        self._modal.update_settings(settings)
        if self._generator is not None:
            self._generator.refresh_settings(self._modal)

    def update_settings(self, changed_settings: dict) -> None:
        """Applies changes saved in the settings window to AppConfig, KeyConfig and the attached generator."""
        app_config = self._app_config
        base_keys = [key for cat in _get_config_categories(app_config) for key in app_config.get_category_keys(cat)]
        key_keys = self._key_config.get_keys()
        undo_limit_changed = AppConfig.MAX_UNDO in changed_settings \
            and changed_settings[AppConfig.MAX_UNDO] != app_config.get(AppConfig.MAX_UNDO)
        for key, value in changed_settings.items():
            if key in base_keys:
                app_config.set(key, value)
            elif key in key_keys:
                self._key_config.set(key, value)
        if undo_limit_changed:
            show_warning_dialog(self._window, UNDO_LIMIT_RESTART_TITLE, UNDO_LIMIT_RESTART_MESSAGE, None)
        if self._generator is not None:
            self._generator.update_settings(changed_settings)

    def _init_settings(self) -> None:
        """Loads the application's settings into the window."""
        app_config = self._app_config
        self._modal.load_from_config(app_config, _get_config_categories(app_config))
        self._modal.load_from_config(self._key_config)
        pressure_curve_input = PressureCurveInput()
        curve_values = app_config.get(AppConfig.TABLET_PRESSURE_CURVE)
        try:
            pressure_curve_input.setValue(curve_values)
        except ValueError:
            app_config.set(AppConfig.TABLET_PRESSURE_CURVE, pressure_curve_input.value())
        self._modal.add_custom_control(pressure_curve_input, app_config, AppConfig.TABLET_PRESSURE_CURVE)
