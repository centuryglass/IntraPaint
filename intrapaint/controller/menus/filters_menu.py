"""The Filters menu: a Repeat action followed by one entry per image filter, each opening the filter's dialog."""
from typing import Any, Callable, Optional

from PySide6.QtGui import QAction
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
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.menu_builder import MenuBuilder, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.filters_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_FILTERS = MenuPath('filters', _tr('Fil&ters'))
REPEAT_FILTER_TITLE = _tr('Repeat {filter_name}')


class FiltersMenu(MenuBuilder):
    """Builds the Filters menu in a window's menu bar.

    Only the Repeat action is an `@menu_action`. The filter entries follow one pattern, so `build_menus` adds them
    from a list of filter classes and lists their names as the filter tool's options.
    """

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_stack: ImageStack,
                 cache: Cache, key_config: KeyConfig, center_window: Callable[[QWidget], None]) -> None:
        """Prepares the menu to apply filters to `image_stack`.

        Parameters
        ----------
        app_state: AppStateTracker
            Enables and disables the actions.
        window: MainWindow
            The window whose menu bar holds the menu.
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
        self.menu_window = window
        self._image_stack = image_stack
        self._cache = cache
        self._center_window = center_window
        self._last_filter: Optional[tuple[ImageFilter, list[Any], bool]] = None
        self._repeat_filter_action: Optional[QAction] = None

    @menu_action(MENU_FILTERS, 'repeat_filter_shortcut')
    def repeat_last_filter(self) -> None:
        """Applies the last filter applied from the Filters menu again, with the same values and no dialog."""
        if self._last_filter is None:
            return
        image_filter, param_values, active_layer_only = self._last_filter
        image_filter.active_layer_only = active_layer_only
        image_filter.selection_only = not self._image_stack.selection_layer.empty
        image_filter.apply_filter(param_values, self._app_state)

    @property
    def repeat_filter_action(self) -> QAction:
        """Returns the Repeat action, which is disabled until a filter has been applied from its dialog."""
        assert self._repeat_filter_action is not None, 'Build the menus first'
        return self._repeat_filter_action

    def build_menus(self, insert_before: Optional[QAction] = None) -> None:
        """Adds the Repeat action, then an entry for each filter, and sets the filter tool's filter options."""
        super().build_menus(insert_before)
        self._repeat_filter_action = self.get_action_for_method(self.repeat_last_filter)
        self._repeat_filter_action.setEnabled(False)
        menu = self.get_menu(MENU_FILTERS)
        menu.addSeparator()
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

            def _open_filter_modal(filter_instance=image_filter) -> None:
                modal = filter_instance.get_filter_modal(self._app_state, self._key_config())
                modal.filter_applied.connect(lambda values: self._record_applied_filter(filter_instance, values))
                self._center_window(modal)
                modal.exec()
                modal.deleteLater()

            action = self.add_menu_action(MENU_FILTERS, _open_filter_modal, image_filter.get_config_key())
            assert action is not None
            self._app_state.set_enabled_states(action, [APP_STATE_EDITING])
            if filter_class is BlurFilter:
                menu.insertSeparator(action)
        self._cache.update_options(Cache.FILTER_TOOL_SELECTED_FILTER, filter_class_names)  # type: ignore

    def _record_applied_filter(self, image_filter: ImageFilter, param_values: list[Any]) -> None:
        """Saves a filter applied from its dialog for `repeat_last_filter`, and names it in the repeat action."""
        if self._last_filter is None:
            self._app_state.set_enabled_states(self.repeat_filter_action, [APP_STATE_EDITING])
        self._last_filter = (image_filter, list(param_values), image_filter.active_layer_only)
        self.repeat_filter_action.setText(REPEAT_FILTER_TITLE.format(filter_name=image_filter.get_name()))
