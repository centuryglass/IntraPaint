"""The View menu: zoom, view rotation, rulers, control hints, selection overlay, canvas markers and full screen."""
from typing import Callable, Optional
from weakref import ref

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import Config, ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.widget.image_graphics_view import VIEW_ROTATION_STEP
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE
from intrapaint.util.menu_builder import MenuBuilder, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.view_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_VIEW = MenuPath('view', _tr('&View'))


class ViewMenu(MenuBuilder):
    """Builds the View menu in a window's menu bar, and keeps its checkable entries in sync with their settings."""

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_viewer: ImageViewer,
                 app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        """Prepares the menu for `window`, whose view settings and `image_viewer` its actions change.

        The toggles read and write `app_config` and `cache`, which the menu connects to. `key_config` defines the
        actions' labels and shortcuts.
        """
        super().__init__(app_state, key_config)
        self.menu_window = window
        self._window = window
        self._image_viewer = image_viewer
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        cache.connect(self, Cache.SHOW_CANVAS_EXTRAS, self._set_canvas_extras_shown)
        self._set_canvas_extras_shown(cache.get(Cache.SHOW_CANVAS_EXTRAS))

    def build_menus(self, insert_before: Optional[QAction] = None) -> None:
        """Builds the menu, then shows each toggle's current state as its check mark."""
        super().build_menus(insert_before)
        app_config = self._app_config()
        self._make_menu_action_checkable(self.toggle_rulers, AppConfig.SHOW_RULERS, app_config)
        self._make_menu_action_checkable(self.toggle_control_hints, AppConfig.SHOW_TOOL_CONTROL_HINTS, app_config)
        self._make_menu_action_checkable(self.toggle_selection_overlay, AppConfig.SHOW_SELECTION_OVERLAY, app_config)
        self._make_menu_action_checkable(self.toggle_canvas_extras, Cache.SHOW_CANVAS_EXTRAS, self._cache())
        self.get_action_for_method(self.flip_view_horizontally).setCheckable(True)
        self._sync_flip_check()
        # A weak reference, so the viewer's connection doesn't keep the menu alive:
        menu_ref = ref(self)

        def _rotation_changed() -> None:
            menu = menu_ref()
            if menu is not None:
                menu._sync_flip_check()  # pylint: disable=protected-access
        self._image_viewer.rotation_changed.connect(_rotation_changed)
        full_screen_action = self.get_action_for_method(self.toggle_full_screen)
        full_screen_action.setCheckable(True)
        full_screen_action.setChecked(self._window.isFullScreen())
        self._window.full_screen_changed.connect(full_screen_action.setChecked)

    @menu_action(MENU_VIEW, 'zoom_in_shortcut', valid_app_states=[APP_STATE_EDITING])
    def zoom_in(self) -> None:
        """Zoom in on the image view by one step."""
        self._image_viewer.zoom_in()

    @menu_action(MENU_VIEW, 'zoom_out_shortcut', valid_app_states=[APP_STATE_EDITING])
    def zoom_out(self) -> None:
        """Zoom out from the image view by one step."""
        self._image_viewer.zoom_out()

    @menu_action(MENU_VIEW, 'reset_view_shortcut', valid_app_states=[APP_STATE_EDITING])
    def reset_view(self) -> None:
        """Fit the whole image in the view."""
        self._image_viewer.follow_generation_area = False
        self._image_viewer.reset_scale()

    @menu_action(MENU_VIEW, 'zoom_actual_size_shortcut', valid_app_states=[APP_STATE_EDITING])
    def zoom_to_actual_size(self) -> None:
        """Show the image at 100% scale."""
        self._image_viewer.zoom_to_actual_size()

    @menu_action(MENU_VIEW, 'zoom_to_gen_area_shortcut', valid_app_states=[APP_STATE_EDITING])
    def zoom_to_generation_area(self) -> None:
        """Center the view on the generation area."""
        self._image_viewer.zoom_to_generation_area()

    @menu_action(MENU_VIEW, 'rotate_view_left_shortcut', valid_app_states=[APP_STATE_EDITING],
                 separator_before=True)
    def rotate_view_left(self) -> None:
        """Turn the view counterclockwise by one step, leaving the image unchanged."""
        self._image_viewer.rotate_view(-VIEW_ROTATION_STEP)

    @menu_action(MENU_VIEW, 'rotate_view_right_shortcut', valid_app_states=[APP_STATE_EDITING])
    def rotate_view_right(self) -> None:
        """Turn the view clockwise by one step, leaving the image unchanged."""
        self._image_viewer.rotate_view(VIEW_ROTATION_STEP)

    @menu_action(MENU_VIEW, 'reset_view_rotation_shortcut', valid_app_states=[APP_STATE_EDITING])
    def reset_view_rotation(self) -> None:
        """Clear the view rotation and flip."""
        self._image_viewer.reset_rotation()

    @menu_action(MENU_VIEW, 'flip_view_horizontal_shortcut', valid_app_states=[APP_STATE_EDITING])
    def flip_view_horizontally(self) -> None:
        """Mirror the view horizontally or restore it, leaving the image unchanged."""
        self._image_viewer.view_flipped = not self._image_viewer.view_flipped

    @menu_action(MENU_VIEW, 'toggle_rulers_shortcut', separator_before=True)
    def toggle_rulers(self) -> None:
        """Show or hide the rulers beside the image."""
        config = self._app_config()
        config.set(AppConfig.SHOW_RULERS, not config.get(AppConfig.SHOW_RULERS))

    @menu_action(MENU_VIEW, 'toggle_control_hints_shortcut', valid_app_states=[APP_STATE_EDITING])
    def toggle_control_hints(self) -> None:
        """Show or hide the active tool's control hints below the image."""
        config = self._app_config()
        config.set(AppConfig.SHOW_TOOL_CONTROL_HINTS, not config.get(AppConfig.SHOW_TOOL_CONTROL_HINTS))

    @menu_action(MENU_VIEW, 'toggle_selection_overlay_shortcut', valid_app_states=[APP_STATE_EDITING])
    def toggle_selection_overlay(self) -> None:
        """Show or hide the selection overlay fill, leaving the selection outline in place."""
        config = self._app_config()
        config.set(AppConfig.SHOW_SELECTION_OVERLAY, not config.get(AppConfig.SHOW_SELECTION_OVERLAY))

    @menu_action(MENU_VIEW, 'toggle_canvas_extras_shortcut', valid_app_states=[APP_STATE_EDITING])
    def toggle_canvas_extras(self) -> None:
        """Show or hide the markers drawn over the image. While hidden, the active tool's still show while the cursor is
        over the image."""
        cache = self._cache()
        cache.set(Cache.SHOW_CANVAS_EXTRAS, not cache.get(Cache.SHOW_CANVAS_EXTRAS))

    @menu_action(MENU_VIEW, 'toggle_full_screen_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE])
    def toggle_full_screen(self) -> None:
        """Switch the main window between full screen and its previous size, keeping a maximized state."""
        self._window.setWindowState(self._window.windowState() ^ Qt.WindowState.WindowFullScreen)

    def _sync_flip_check(self) -> None:
        """Shows whether the viewer is flipped as the flip action's check mark."""
        self.get_action_for_method(self.flip_view_horizontally).setChecked(self._image_viewer.view_flipped)

    def _set_canvas_extras_shown(self, shown: bool) -> None:
        self._image_viewer.canvas_extras.hide_mode = not shown

    def _make_menu_action_checkable(self, method: Callable[..., None], config_key: str, config: Config) -> None:
        """Shows a boolean config value as the checked state of the menu action that toggles it."""
        action = self.get_action_for_method(method)
        action.setCheckable(True)
        action.setChecked(config.get(config_key))
        config.connect(action, config_key, action.setChecked)
