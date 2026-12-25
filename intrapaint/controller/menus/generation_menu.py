"""The Generation menu: generate, reopen the last options and select a generator, plus the generator action anchor."""
from typing import Callable, Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_generation.null_generator import NullGenerator
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command import CommandEffect, MenuPath, menu_action
from intrapaint.util.menu_builder import MenuBuilder, MenuCommandSet

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.generation_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_GENERATION = MenuPath('generation', _tr('&Generation'))


class GenerationMenu(MenuCommandSet):
    """Holds the Generation menu's own commands.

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
            Decides which actions are enabled.
        window: MainWindow
            The window whose stored generated options "Reopen last generated options" restores.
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
        self._window = window
        self._generate = generate
        self._select_generator = select_generator
        self._current_generator = current_generator
        self._generator_anchor: Optional[QAction] = None

    @property
    def generator_anchor(self) -> Optional[QAction]:
        """Returns the separator that generator actions are inserted before, or None before the menu is added."""
        return self._generator_anchor

    def add_menu_entries(self, menus: MenuBuilder) -> None:
        """Adds two separators above "Select generator", for the generator actions to go between."""
        menu = menus.get_menu(MENU_GENERATION)
        select_action = menus.get_action_for_method(self.show_generator_window)
        menu.insertSeparator(select_action)
        self._generator_anchor = menu.insertSeparator(select_action)

    def refine_commands(self) -> None:
        """Disables Generate unless a generator other than the null generator is active, and "Reopen last generated
        options" unless a stored batch still fits the image."""
        generator = self._current_generator()
        if generator is None or isinstance(generator, NullGenerator):
            self.command_for_method(self.generate).enabled = False
        if not self._window.can_restore_previous_options():
            self.command_for_method(self.restore_previous_image_choices).enabled = False

    @menu_action(MENU_GENERATION, 'generate_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_VIEW, CommandEffect.CHANGES_CONFIG])
    def generate(self) -> None:
        """Start inpainting/image editing based on the current state of the UI."""
        self._generate()

    @menu_action(MENU_GENERATION, 'restore_choices_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_VIEW])
    def restore_previous_image_choices(self) -> None:
        """Re-open the last batch of generated image options."""
        if self._window.can_restore_previous_options():
            self._window.restore_previous_image_selection_options()

    @menu_action(MENU_GENERATION, 'generator_select_shortcut', effects=[CommandEffect.OPENS_WINDOW])
    def show_generator_window(self) -> None:
        """Show the generator selection window."""
        self._select_generator()
