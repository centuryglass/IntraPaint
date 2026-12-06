"""The Generation menu: generate, reopen the last options and select a generator, plus the generator action anchor."""
from typing import Callable, Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.menu_builder import MenuBuilder, MenuPath, menu_action, MENU_DATA_ATTR, MenuData

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.generation_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_GENERATION = MenuPath('generation', _tr('&Generation'))


class GenerationMenu(MenuBuilder):
    """Builds the Generation menu in a window's menu bar.

    Generate and Select generator call back to their owner, which also reaches them from other paths. Generators add
    their actions to this menu through `generator_anchor`.
    """

    def __init__(self, app_state: AppStateTracker, window: MainWindow, key_config: KeyConfig,
                 generate: Callable[[], None],
                 select_generator: Callable[[], None],
                 current_generator: Callable[[], Optional[ImageGenerator]]) -> None:
        """Prepares the menu for `window`.

        Parameters
        ----------
        app_state: AppStateTracker
            Enables and disables the actions.
        window: MainWindow
            The window whose menu bar holds the menu, and whose stored generated options "Reopen last generated
            options" restores.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        generate: Callable[[], None]
            Starts generation with the active generator.
        select_generator: Callable[[], None]
            Opens the generator selection window.
        current_generator: Callable[[], Optional[ImageGenerator]]
            Returns the active generator. Generate is disabled while it is None or the null generator.
        """
        super().__init__(app_state, key_config)
        self.menu_window = window
        self._window = window
        self._generate = generate
        self._select_generator = select_generator
        self._current_generator = current_generator
        self._generator_anchor: Optional[QAction] = None

    @property
    def generator_anchor(self) -> Optional[QAction]:
        """Returns the separator that generator actions are inserted before, or None before the menu is built."""
        return self._generator_anchor

    def build_menus(self, insert_before: Optional[QAction] = None) -> None:
        """Builds the menu, then adds two separators above "Select generator" with the generator actions between."""
        super().build_menus(insert_before)
        menu = self.get_menu(MENU_GENERATION)
        select_action = self.get_action_for_method(self.show_generator_window)
        menu.insertSeparator(select_action)
        self._generator_anchor = menu.insertSeparator(select_action)
        # Generate also needs a generator, and "Reopen last generated options" a stored batch, so `refresh_actions`
        # alone sets their enabled states:
        for method in (self.generate, self.restore_previous_image_choices):
            self._app_state.disconnect_from_state(self.get_action_for_method(method))

    def refresh_actions(self) -> None:
        """Enables Generate when the app state allows it and a generator other than the null generator is active, and
        "Reopen last generated options" when the app state allows it and a stored batch still fits the image."""
        generator = self._current_generator()
        has_generator = generator is not None and not isinstance(generator, NullGenerator)
        self.get_action_for_method(self.generate).setEnabled(self._state_allows(self.generate) and has_generator)
        method = self.restore_previous_image_choices
        self.get_action_for_method(method).setEnabled(self._state_allows(method)
                                                      and self._window.can_restore_previous_options())

    def _state_allows(self, method: Callable[[], None]) -> bool:
        """Returns whether the current app state is one of the states `method`'s @menu_action declares valid."""
        data = getattr(method, MENU_DATA_ATTR, None)
        assert isinstance(data, MenuData)
        return data.valid_app_states is None or self._app_state.app_state() in data.valid_app_states

    @menu_action(MENU_GENERATION, 'generate_shortcut', valid_app_states=[APP_STATE_EDITING])
    def generate(self) -> None:
        """Start inpainting/image editing based on the current state of the UI."""
        self._generate()

    @menu_action(MENU_GENERATION, 'restore_choices_shortcut', valid_app_states=[APP_STATE_EDITING])
    def restore_previous_image_choices(self) -> None:
        """Re-open the last batch of generated image options."""
        if self._window.can_restore_previous_options():
            self._window.restore_previous_image_selection_options()

    @menu_action(MENU_GENERATION, 'generator_select_shortcut')
    def show_generator_window(self) -> None:
        """Show the generator selection window."""
        self._select_generator()
