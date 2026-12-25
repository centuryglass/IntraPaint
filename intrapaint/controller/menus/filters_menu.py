"""The Filters menu: a Repeat action followed by one entry per image filter, each opening the filter's dialog."""
from functools import partial
from typing import Any, Callable, Optional

from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.image.filter.blur import BlurFilter
from intrapaint.image.filter.brightness_contrast import BrightnessContrastFilter
from intrapaint.image.filter.filter import ImageFilter
from intrapaint.image.filter.invert import InvertFilter
from intrapaint.image.filter.posterize import PosterizeFilter
from intrapaint.image.filter.rgb_color_balance import RGBColorBalanceFilter
from intrapaint.image.filter.saturation import SaturationFilter
from intrapaint.image.filter.sharpen import SharpenFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.command import CommandEffect, CommandSet, MenuData, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.filters_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_FILTERS = MenuPath('filters', _tr('Fil&ters'))
FILTER_EFFECTS = frozenset({CommandEffect.OPENS_MODAL, CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE})
REPEAT_FILTER_TITLE = _tr('Repeat {filter_name}')


class FiltersMenu(CommandSet):
    """Holds the Filters menu's commands.

    Only the Repeat command is an `@menu_action`. The filter commands follow one pattern, so they are added from a list
    of filter classes, whose names become the filter tool's options.
    """

    def __init__(self, app_state: AppStateTracker, image_stack: ImageStack, cache: Cache, key_config: KeyConfig,
                 center_window: Callable[[QWidget], None]) -> None:
        """Prepares the menu to apply filters to `image_stack`.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        image_stack: ImageStack
            The image the filters edit.
        cache: Cache
            Holds the filter tool's filter options, which the menu sets.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts, and the filter dialogs' key bindings.
        center_window: Callable[[QWidget], None]
            Places a filter dialog over the main window before it opens.
        """
        super().__init__(app_state, key_config)
        self._image_stack = image_stack
        self._cache = cache
        self._center_window = center_window
        self._last_filter: Optional[tuple[ImageFilter, list[Any], bool]] = None
        self._add_filter_commands()

    @menu_action(MENU_FILTERS, 'repeat_filter_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def repeat_last_filter(self) -> None:
        """Applies the last filter applied from the Filters menu again, with the same values and no dialog."""
        if self._last_filter is None:
            return
        image_filter, param_values, active_layer_only = self._last_filter
        image_filter.active_layer_only = active_layer_only
        image_filter.selection_only = not self._image_stack.selection_layer.empty
        image_filter.apply_filter(param_values, self._app_state)

    def refine_commands(self) -> None:
        """Names the last applied filter in the Repeat command, which is disabled until there is one."""
        repeat = self.command_for_method(self.repeat_last_filter)
        if self._last_filter is None:
            repeat.enabled = False
        else:
            repeat.label = REPEAT_FILTER_TITLE.format(filter_name=self._last_filter[0].get_name())

    def _add_filter_commands(self) -> None:
        """Adds a command for each filter, and sets the filter tool's filter options."""
        filter_class_names: list[str] = []
        for filter_class in (RGBColorBalanceFilter,
                             BrightnessContrastFilter,
                             SaturationFilter,
                             PosterizeFilter,
                             InvertFilter,
                             BlurFilter,
                             SharpenFilter):
            image_filter = filter_class(self._image_stack)
            filter_class_names.append(image_filter.get_name())
            menu_data = MenuData(MENU_FILTERS, image_filter.get_config_key(), FILTER_EFFECTS,
                                 valid_app_states=[APP_STATE_EDITING],
                                 separator_before=filter_class in (RGBColorBalanceFilter, BlurFilter))
            self._add_command(menu_data, held_weakly(partial(self._open_filter_modal, image_filter)))
        self._cache.update_options(Cache.FILTER_TOOL_SELECTED_FILTER, filter_class_names)  # type: ignore

    def _open_filter_modal(self, image_filter: ImageFilter) -> None:
        """Opens a filter's dialog, and records the filter if it is applied."""
        modal = image_filter.get_filter_modal(self._app_state, self._key_config())
        modal.filter_applied.connect(lambda values: self._record_applied_filter(image_filter, values))
        self._center_window(modal)
        modal.exec()
        modal.deleteLater()

    def _record_applied_filter(self, image_filter: ImageFilter, param_values: list[Any]) -> None:
        """Saves a filter applied from its dialog for `repeat_last_filter`."""
        self._last_filter = (image_filter, list(param_values), image_filter.active_layer_only)
        self.evaluate()
