"""The File menu: new, open, recent files, save, reload and quit, delegating the file work to `ImageIO`."""
import os
from functools import partial
from typing import Optional

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMenu

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.controller.image_io import ImageIO
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.modal.new_image_modal import NewImageModal
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import (AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE,
                                               APP_STATE_SELECTION, APP_STATE_LOADING)
from intrapaint.util.command import CommandEffect, MenuPath, menu_action
from intrapaint.util.menu_builder import MenuBuilder, MenuCommandSet
from intrapaint.util.recent_files import recent_files, clear_recent_files
from intrapaint.util.system_clipboard import get_clipboard_image

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.file_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_FILE = MenuPath('file', _tr('&File'))

SUBMENU_RECENT_FILES = _tr('Open recent')
MENU_ACTION_CLEAR_RECENT = _tr('Clear recent files')
NEW_IMAGE_CONFIRMATION_BUTTON = _tr('Create without saving')


class FileMenu(MenuCommandSet):
    """Holds the File menu's commands and its Open recent submenu."""

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_stack: ImageStack,
                 image_io: ImageIO, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        """Prepares the menu to open and save `image_stack` through `image_io`.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        window: MainWindow
            The window that Quit closes.
        image_stack: ImageStack
            The image New replaces and dropped files are added to.
        image_io: ImageIO
            Loads, saves and reloads the image, and asks about unsaved changes.
        app_config: AppConfig
            Holds the new image modal's settings and default size.
        cache: Cache
            Holds the new image color, the open file's path and the recent files.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        """
        super().__init__(app_state, key_config)
        self._window = window
        self._image_stack = image_stack
        self._image_io = image_io
        self._app_config = app_config
        self._cache = cache
        self._recent_files_menu: Optional[QMenu] = None

    @property
    def recent_files_menu(self) -> Optional[QMenu]:
        """Returns the Open recent submenu, or None before the menu is added."""
        return self._recent_files_menu

    def add_menu_entries(self, menus: MenuBuilder) -> None:
        """Adds the Open recent submenu below File > Open..., filled each time it opens."""
        file_menu = menus.get_menu(MENU_FILE)
        layers_action = menus.get_action_for_method(self.load_image_layers)
        self._recent_files_menu = QMenu(SUBMENU_RECENT_FILES, file_menu)
        file_menu.insertMenu(layers_action, self._recent_files_menu)
        self._recent_files_menu.aboutToShow.connect(self._update_recent_files_menu)

    @menu_action(MENU_FILE, 'new_image_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def new_image(self) -> None:
        """Open a new image creation modal."""
        self._image_io.wait_for_pending_save()
        default_size = self._app_config.get(AppConfig.DEFAULT_IMAGE_SIZE)
        generation_area_size = self._image_stack.generation_area.size() if self._image_stack.has_image else None
        clipboard_image = get_clipboard_image()
        image_modal = NewImageModal(default_size.width(), default_size.height(), self._app_config, self._cache,
                                    generation_area_size, None if clipboard_image is None else clipboard_image.size())
        image_size = image_modal.show_image_modal()
        if image_size and self._image_io.confirm_unsaved_changes(NEW_IMAGE_CONFIRMATION_BUTTON):
            new_image = QImage(image_size, QImage.Format.Format_ARGB32_Premultiplied)
            new_image.fill(color_controller.new_image_color(self._cache))
            self._cache.set(Cache.LAST_FILE_PATH, '')
            self._image_stack.load_image(new_image)
            self._image_io.clear_metadata()
            self._app_state.set_app_state(APP_STATE_EDITING)

    @menu_action(MENU_FILE, 'load_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def load_image(self, file_path: Optional[str | list[str]] = None) -> None:
        """Open a loading dialog, then load the selected image for editing."""
        self._image_io.load(file_path)

    @menu_action(MENU_FILE, 'load_layers_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE])
    def load_image_layers(self) -> None:
        """Open one or more images as layers."""
        self._image_io.load_layers()

    @menu_action(MENU_FILE, 'save_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION, APP_STATE_LOADING], separator_before=True,
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_CONFIG])
    def save_image(self) -> None:
        """Saves the edited image, only opening the save dialog if no previous image path is cached."""
        self._image_io.save()

    @menu_action(MENU_FILE, 'save_as_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION, APP_STATE_LOADING],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_CONFIG])
    def save_image_as(self, file_path: Optional[str] = None) -> None:
        """Open a save dialog, and save the edited image to disk, preserving any metadata."""
        self._image_io.save_as(file_path)

    @menu_action(MENU_FILE, 'reload_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def reload_image(self) -> None:
        """Reload the edited image from disk after getting confirmation from a confirmation dialog."""
        self._image_io.reload()

    @menu_action(MENU_FILE, 'quit_shortcut', separator_before=True,
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_CONFIG, CommandEffect.LEAVES_APP])
    def quit(self, skip_confirmation: bool = False) -> None:
        """Quit the application after getting confirmation from the user."""
        if skip_confirmation:
            self._image_io.wait_for_pending_save()
            self._window.close_without_confirmation()
        else:
            self._window.close()  # MainWindow.closeEvent asks through the window's `confirm_close` callback.

    def open_dropped_files(self, file_paths: list[str]) -> None:
        """Opens image files dropped on the window, adding them as layers if an image is already open."""
        if self._app_state.app_state() not in (APP_STATE_EDITING, APP_STATE_NO_IMAGE) or len(file_paths) == 0:
            return
        if self._image_stack.has_image:
            self._image_io.add_layers_from_files(file_paths)
        else:
            self.load_image(file_paths[0])
            if len(file_paths) > 1:
                self._image_io.add_layers_from_files(file_paths[1:])

    def _update_recent_files_menu(self) -> None:
        """Lists the remembered files, newest first. Entries whose file no longer exists are disabled."""
        menu = self._recent_files_menu
        assert menu is not None
        menu.clear()
        paths = recent_files(self._cache)
        can_open = self._app_state.app_state() in (APP_STATE_EDITING, APP_STATE_NO_IMAGE)
        for path in paths:
            action = menu.addAction(os.path.basename(path).replace('&', '&&'))
            assert action is not None
            action.setToolTip(path)
            action.setEnabled(can_open and os.path.isfile(path))
            action.triggered.connect(held_weakly(partial(self.load_image, path)))
        if len(paths) > 0:
            menu.addSeparator()
        clear_action = menu.addAction(MENU_ACTION_CLEAR_RECENT)
        assert clear_action is not None
        clear_action.setEnabled(len(paths) > 0)
        cache = self._cache
        clear_action.triggered.connect(lambda: clear_recent_files(cache))
