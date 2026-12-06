"""Tests the settings window's controller, with a plain parent window and no `AppController`."""
from typing import Any
from unittest.mock import patch

from PySide6.QtWidgets import QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.settings_controller import SettingsController, DEV_APPCONFIG_CATEGORY
from intrapaint.ui.modal.settings_modal import SettingsModal
from test.base_test_case import IntraPaintTestCase


class _RecordingGenerator:
    """Records the names of the settings calls a generator receives, without holding the modal."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def init_settings(self, _settings_modal: SettingsModal) -> None:
        self.calls.append('init_settings')

    def refresh_settings(self, _settings_modal: SettingsModal) -> None:
        self.calls.append('refresh_settings')

    def update_settings(self, _changed_settings: dict[str, Any]) -> None:
        self.calls.append('update_settings')

    def unload_settings(self, _settings_modal: SettingsModal) -> None:
        self.calls.append('unload_settings')


class SettingsControllerTest(IntraPaintTestCase):
    """Tests `SettingsController`."""

    def setUp(self) -> None:
        super().setUp()
        self.window = QWidget()
        self.placed: list[QWidget] = []
        self.settings = SettingsController(self.window, self.app_config, self.cache, self.key_config,
                                           self.placed.append)

    def test_loads_app_and_key_settings(self) -> None:
        """The window shows the AppConfig and KeyConfig categories, without the developer category outside --dev."""
        categories = self.settings.modal.categories()
        self.assertIn(self.key_config.get_category(KeyConfig.ZOOM_IN), categories)
        self.assertIn(self.app_config.get_category(AppConfig.MAX_UNDO), categories)
        self.assertNotIn(DEV_APPCONFIG_CATEGORY, categories)

    def test_show_refreshes_and_places_window(self) -> None:
        """Showing the window loads current values, places it and opens it on the requested category."""
        self.app_config.set(AppConfig.MAX_UNDO, 17)
        with patch.object(SettingsModal, 'show_modal') as show_modal, \
                patch.object(SettingsModal, 'update_settings') as update_settings:
            self.settings.show('Keybindings')
        show_modal.assert_called_once_with('Keybindings')
        self.assertEqual(update_settings.call_args.args[0][AppConfig.MAX_UNDO], 17)
        self.assertEqual(self.placed, [self.settings.modal])

    @patch('intrapaint.controller.settings_controller.show_warning_dialog')
    def test_update_settings(self, mock_warning_dialog) -> None:
        """Saved changes reach AppConfig and KeyConfig, unknown keys are ignored, and an undo limit change warns."""
        self.app_config.set(AppConfig.MAX_UNDO, 10)
        self.key_config.set(KeyConfig.ZOOM_IN, ['PgUp'])
        self.settings.update_settings({AppConfig.MAX_UNDO: 50, KeyConfig.ZOOM_IN: ['Home'], 'not_a_key': 'value'})
        mock_warning_dialog.assert_called_once()
        self.assertEqual(self.app_config.get(AppConfig.MAX_UNDO), 50)
        self.assertEqual(self.key_config.get(KeyConfig.ZOOM_IN), ['Home'])
        mock_warning_dialog.reset_mock()  # Its recorded calls hold the window (test/qt_cycles.py).

    @patch('intrapaint.controller.settings_controller.show_warning_dialog')
    def test_unchanged_undo_limit_does_not_warn(self, mock_warning_dialog) -> None:
        """Saving the current undo limit shows no restart warning."""
        self.settings.update_settings({AppConfig.MAX_UNDO: self.app_config.get(AppConfig.MAX_UNDO)})
        mock_warning_dialog.assert_not_called()

    def test_attached_generator_receives_settings_calls(self) -> None:
        """An attached generator adds its settings, and receives each refresh and save."""
        generator = _RecordingGenerator()
        self.settings.attach_generator(generator)  # type: ignore[arg-type]
        self.settings.refresh_settings()
        self.settings.update_settings({})
        self.assertEqual(generator.calls, ['init_settings', 'refresh_settings', 'update_settings'])

    def test_detached_generator_receives_nothing_more(self) -> None:
        """Detaching unloads the generator's settings, and later refreshes and saves skip it."""
        generator = _RecordingGenerator()
        self.settings.attach_generator(generator)  # type: ignore[arg-type]
        self.settings.detach_generator()
        self.settings.refresh_settings()
        self.settings.update_settings({})
        self.assertEqual(generator.calls, ['init_settings', 'unload_settings'])

    def test_detach_without_generator(self) -> None:
        """Detaching with no generator attached does nothing."""
        self.settings.detach_generator()
        replacement = _RecordingGenerator()
        self.settings.attach_generator(replacement)  # type: ignore[arg-type]
        self.assertEqual(replacement.calls, ['init_settings'])
