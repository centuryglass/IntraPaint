"""The Select menu: whole-image, layer-content and inverted selections, selection resizing and context pins."""
from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menu_requirements import SELECTION
from intrapaint.image.layers import layer_content_ops, layer_selection_ops
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command import CommandEffect, CommandSet, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.select_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_SELECT = MenuPath('select', _tr('&Select'))


class SelectMenu(CommandSet):
    """Holds the Select menu's commands."""

    def __init__(self, app_state: AppStateTracker, image_stack: ImageStack, cache: Cache,
                 key_config: KeyConfig) -> None:
        """Prepares the menu to edit `image_stack`'s selection.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        image_stack: ImageStack
            The image whose selection the actions edit.
        cache: Cache
            Holds whether image generation is available, which context pins need.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        """
        super().__init__(app_state, key_config)
        self._image_stack = image_stack
        self._cache = cache

    def refine_commands(self) -> None:
        """Shows "Clear context pins" only while an image generator is loaded, since pins only apply to generation."""
        self.command_for_method(self.clear_context_pins).visible = self._cache.get(Cache.IMAGE_GENERATION_AVAILABLE)

    @menu_action(MENU_SELECT, 'select_all_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE])
    def select_all(self) -> None:
        """Selects the entire image."""
        self._image_stack.selection_layer.image = self._image_stack.qimage(crop_to_image=False)

    @menu_action(MENU_SELECT, 'select_none_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE])
    def select_none(self) -> None:
        """Clears the selection."""
        self._image_stack.selection_layer.clear()

    @menu_action(MENU_SELECT, 'invert_selection_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def invert_selection(self) -> None:
        """Swaps selected and unselected areas."""
        self._image_stack.selection_layer.invert_selection()

    @menu_action(MENU_SELECT, 'select_layer_content_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True, effects=[CommandEffect.CHANGES_IMAGE])
    def select_active_layer_content(self) -> None:
        """Selects all pixels in the active layer that are not fully transparent."""
        layer_content_ops.select_layer_content(self._image_stack)

    @menu_action(MENU_SELECT, 'select_all_layers_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE])
    def select_all_layers(self) -> None:
        """Selects every layer in the layer panel."""
        layer_selection_ops.select_all_layers(self._image_stack)

    @menu_action(MENU_SELECT, 'grow_selection_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True, requires={SELECTION},
                 effects=[CommandEffect.CHANGES_IMAGE])
    def grow_selection(self, num_pixels=1) -> None:
        """Expand the selection by a given pixel count, 1 by default."""
        self._image_stack.selection_layer.grow_or_shrink_selection(num_pixels)

    @menu_action(MENU_SELECT, 'shrink_selection_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={SELECTION}, effects=[CommandEffect.CHANGES_IMAGE])
    def shrink_selection(self, num_pixels=1) -> None:
        """Contract the selection by a given pixel count, 1 by default."""
        self._image_stack.selection_layer.grow_or_shrink_selection(-num_pixels)

    @menu_action(MENU_SELECT, 'clear_context_pins_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True, effects=[CommandEffect.CHANGES_IMAGE])
    def clear_context_pins(self) -> None:
        """Removes all context pins, if an image generator is loaded."""
        if self._cache.get(Cache.IMAGE_GENERATION_AVAILABLE):
            self._image_stack.context_pins.clear()
