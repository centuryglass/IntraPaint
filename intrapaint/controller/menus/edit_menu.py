"""The Edit menu: undo, redo, clipboard actions, fills, stroking, settings, and the text-field-aware enable checks."""
from functools import partial
from typing import Callable, Optional

from PySide6.QtGui import QImage, QTransform
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.controller.menu_requirements import SELECTION, UNLOCKED_LAYER, PAINTABLE_LAYER
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers import layer_content_ops
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.modal.stroke_selection_modal import StrokeSelectionModal
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.active_text_field_tracker import ActiveTextFieldTracker
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE
from intrapaint.util.command import CommandEffect, CommandSet, MenuPath, menu_action
from intrapaint.util.system_clipboard import clipboard_has_image, clipboard_image_is_own_copy, get_clipboard_image, \
    set_clipboard_image

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.edit_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_EDIT = MenuPath('edit', _tr('&Edit'))
KEYBINDINGS_CATEGORY = QApplication.translate('config.key_config', 'Keybindings')


class EditMenu(CommandSet):
    """Holds the Edit menu's commands.

    Undo, redo, cut, copy, paste and clear act on the focused text field when it can take the action, and on the image
    otherwise. Their enabled state depends on both, so the menu is evaluated again whenever the text field status or the
    clipboard changes.
    """

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_stack: ImageStack,
                 image_viewer: ImageViewer, hotkey_filter: HotkeyFilter, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig, show_settings: Callable[[Optional[str]], None],
                 center_alt_window: Callable[[QWidget], None]) -> None:
        """Prepares the menu to edit `image_stack`, and binds the Edit shortcuts that text fields would otherwise take.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        window: MainWindow
            The main window. The menu's text field tracker and clipboard connection end when it is deleted.
        image_stack: ImageStack
            The image the actions edit.
        image_viewer: ImageViewer
            The view that pasted images from other programs are centered in when no generator is in use.
        hotkey_filter: HotkeyFilter
            Gets the Edit shortcuts. Qt binds cut, copy, clear, paste, undo and redo for text fields itself, and
            the filter makes these handlers run first, so the image gets the action when a text field can't use it.
        app_config: AppConfig
            Holds the stroke selection modal's settings.
        cache: Cache
            Holds the colors the fill and color actions use, and whether image generation is available.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        show_settings: Callable[[Optional[str]], None]
            Opens the settings window on the named category, or its first one if the category is None. The
            application's settings handler, which other code also reaches.
        center_alt_window: Callable[[QWidget], None]
            Sizes and centers a window opened from the menu.
        """
        super().__init__(app_state, key_config)
        self._window = window
        self._image_stack = image_stack
        self._image_viewer = image_viewer
        self._app_config = app_config
        self._cache = cache
        self._show_settings = show_settings
        self._center_alt_window = center_alt_window
        self._can_paste_image = clipboard_has_image()

        for binding_key, method in ((KeyConfig.UNDO_SHORTCUT, self.undo),
                                    (KeyConfig.REDO_SHORTCUT, self.redo),
                                    (KeyConfig.CUT_SHORTCUT, self.cut),
                                    (KeyConfig.COPY_SHORTCUT, self.copy),
                                    (KeyConfig.COPY_MERGED_SHORTCUT, self.copy_merged),
                                    (KeyConfig.PASTE_SHORTCUT, self.paste),
                                    (KeyConfig.CLEAR_SHORTCUT, self.clear)):
            hotkey_filter.register_config_keybinding(f'EditMenu_{binding_key}', partial(self._run_shortcut, method),
                                                     binding_key)
        # Swap and reset colors have no menu entries, so this is their only binding:
        for binding_key, handler in ((KeyConfig.SWAP_COLORS_SHORTCUT, self.swap_colors),
                                     (KeyConfig.RESET_COLORS_SHORTCUT, self.reset_colors)):
            hotkey_filter.register_config_keybinding(f'EditMenu_{binding_key}', handler, binding_key)

        # The tracker's focus and clipboard connections end with the window:
        self._active_text_field_tracker = ActiveTextFieldTracker(window)
        self._active_text_field_tracker.status_changed.connect(self.evaluate)
        clipboard = QApplication.clipboard()
        clipboard.dataChanged.connect(self._update_clipboard_paste_availability)
        # The clipboard outlives the menu, so the connection ends with the window.
        window.destroyed.connect(lambda: clipboard.dataChanged.disconnect(self._update_clipboard_paste_availability))

    @property
    def active_text_field_tracker(self) -> ActiveTextFieldTracker:
        """The tracker for the text field that has focus."""
        return self._active_text_field_tracker

    def _run_shortcut(self, method: Callable[[], None]) -> bool:
        """Runs a command from its key binding, and returns whether it used the key.

        The hotkey filter doesn't check a command's state, so this leaves the key unused when the application state
        rules the command out and the focused text field can't take it.
        """
        command = self.command_for_method(method)
        if not self.app_state_allows(command) and not command.enabled:
            return False
        method()
        return True

    def refine_commands(self) -> None:
        """Sets the undo, redo, cut, copy, paste and clear commands' enabled state.

        Each is enabled when it applies to the image in the current application state, or in any state when the focused
        text field can take it.
        """
        selection_is_empty = self._image_stack.selection_layer.empty
        active_layer = self._image_stack.active_layer
        is_locked = active_layer.locked or active_layer.parent_locked
        can_clear_or_cut_image = not is_locked and not selection_is_empty
        tracker = self._active_text_field_tracker
        undo_stack = self._image_stack.undo_stack
        for method, valid_for_image, valid_for_text in (
                (self.undo, undo_stack.undo_count() > 0, tracker.focused_can_undo()),
                (self.redo, undo_stack.redo_count() > 0, tracker.focused_can_redo()),
                (self.copy, not selection_is_empty, tracker.focused_can_copy()),
                (self.paste, self._can_paste_image, tracker.focused_can_paste()),
                (self.cut, can_clear_or_cut_image, tracker.focused_can_cut_or_clear()),
                (self.clear, can_clear_or_cut_image, tracker.focused_can_cut_or_clear())):
            command = self.command_for_method(method)
            command.enabled = (valid_for_image and self.app_state_allows(command)) or valid_for_text

    def _update_clipboard_paste_availability(self) -> None:
        """Marks image paste available when the system clipboard gains image content, from any program.

        The flag never reverts to False on clipboard changes: content kept in the copy buffer stays pasteable even
        when the clipboard holds no image.
        """
        if clipboard_has_image() and not self._can_paste_image:
            self._can_paste_image = True
            self.evaluate()

    def _after_copy(self, copied_image: Optional[QImage]) -> None:
        """Publishes a copied image to the system clipboard, and makes paste available."""
        if copied_image is not None and not copied_image.isNull():
            set_clipboard_image(copied_image)
        if not self._can_paste_image:
            self._can_paste_image = True
            self.evaluate()

    @menu_action(MENU_EDIT, 'undo_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE], effects=[CommandEffect.CHANGES_IMAGE])
    def undo(self) -> None:
        """Revert the most recent significant change made."""
        if self._active_text_field_tracker.focused_can_undo():
            text_field = self._active_text_field_tracker.focused_text_input
            assert text_field is not None
            text_field.undo()
        else:
            self._image_stack.undo_stack.undo()

    @menu_action(MENU_EDIT, 'redo_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE], effects=[CommandEffect.CHANGES_IMAGE])
    def redo(self) -> None:
        """Restore the most recent reverted change."""
        if self._active_text_field_tracker.focused_can_redo():
            text_field = self._active_text_field_tracker.focused_text_input
            assert text_field is not None
            text_field.redo()
        else:
            self._image_stack.undo_stack.redo()

    @menu_action(MENU_EDIT, 'cut_shortcut', valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def cut(self) -> None:
        """Cut selected content from the active image layer, or selected text in an active text field."""
        if self._active_text_field_tracker.focused_can_cut_or_clear():
            text_field = self._active_text_field_tracker.focused_text_input
            assert text_field is not None
            text_field.cut()
        else:
            self._after_copy(self._image_stack.clipboard.cut_selected())

    @menu_action(MENU_EDIT, 'copy_shortcut', valid_app_states=[APP_STATE_EDITING], effects=[])
    def copy(self) -> None:
        """Copy selected content from the active image layer, or selected text in an active text field."""
        if self._active_text_field_tracker.focused_can_copy():
            text_field = self._active_text_field_tracker.focused_text_input
            assert text_field is not None
            text_field.copy()
        else:
            self._after_copy(self._image_stack.clipboard.copy_selected())

    @menu_action(MENU_EDIT, 'copy_merged_shortcut', valid_app_states=[APP_STATE_EDITING], effects=[])
    def copy_merged(self) -> None:
        """Copy the selected region of all visible layers combined, as one image."""
        self._after_copy(self._image_stack.clipboard.copy_merged())

    @menu_action(MENU_EDIT, 'paste_shortcut', valid_app_states=[APP_STATE_EDITING, APP_STATE_NO_IMAGE],
                 effects=[CommandEffect.CHANGES_IMAGE])
    def paste(self) -> None:
        """Paste copied image content into a new layer, or copied text in an active text field."""
        if self._active_text_field_tracker.focused_can_paste():
            text_field = self._active_text_field_tracker.focused_text_input
            assert text_field is not None
            text_field.paste()
            return
        clipboard_image = get_clipboard_image()
        if clipboard_image is not None and not clipboard_image_is_own_copy():
            self._paste_image_from_system_clipboard(clipboard_image)
        else:
            self._image_stack.clipboard.paste()

    def _paste_image_from_system_clipboard(self, image: QImage) -> None:
        """Pastes an image copied in another program into a new layer, centered on the generation area when a
        generator is active, or centered in the visible view otherwise."""
        if self._cache.get(Cache.IMAGE_GENERATION_AVAILABLE):
            center = self._image_stack.generation_area.center()
        else:
            center = self._image_viewer.visible_scene_bounds.center().toPoint()
        offset = QTransform.fromTranslate(center.x() - (image.width() - 1) // 2,
                                          center.y() - (image.height() - 1) // 2)
        self._image_stack.clipboard.paste_image(image, offset)

    @menu_action(MENU_EDIT, 'clear_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def clear(self) -> None:
        """Clear selected content from the active image layer, or selected text in an active text field."""
        if self._active_text_field_tracker.focused_can_cut_or_clear():
            self._active_text_field_tracker.clear_selected_in_focused()
        else:
            layer_content_ops.clear_selected(self._image_stack)

    @menu_action(MENU_EDIT, 'fill_foreground_shortcut', valid_app_states=[APP_STATE_EDITING],
                 separator_before=True, requires={SELECTION, UNLOCKED_LAYER, PAINTABLE_LAYER},
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def fill_with_foreground(self) -> None:
        """Fill the selected area of the active layer with the foreground color."""
        layer_content_ops.fill_selected(self._image_stack, color_controller.foreground(self._cache))

    @menu_action(MENU_EDIT, 'fill_background_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={SELECTION, UNLOCKED_LAYER, PAINTABLE_LAYER},
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def fill_with_background(self) -> None:
        """Fill the selected area of the active layer with the background color."""
        layer_content_ops.fill_selected(self._image_stack, color_controller.background(self._cache))

    @menu_action(MENU_EDIT, 'stroke_selection_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={SELECTION, UNLOCKED_LAYER, PAINTABLE_LAYER},
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE])
    def stroke_selection(self) -> None:
        """Draw a line along the selection outline on the active layer, with options from a popup modal."""
        stroke_modal = StrokeSelectionModal(self._app_config, self._cache, self._window)
        self._center_alt_window(stroke_modal)
        options = stroke_modal.show_stroke_modal()
        if options is not None:
            color, width, position = options
            layer_content_ops.stroke_selection(self._image_stack, color, width, position)

    def swap_colors(self) -> None:
        """Swap the foreground and background colors."""
        color_controller.swap(self._cache)

    def reset_colors(self) -> None:
        """Set the foreground color to black and the background color to white."""
        color_controller.reset(self._cache)

    @menu_action(MENU_EDIT, 'keyboard_shortcuts_shortcut', separator_before=True,
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_CONFIG])
    def show_keyboard_shortcuts(self) -> None:
        """Show the settings window at the keybinding settings."""
        self._show_settings(KEYBINDINGS_CATEGORY)

    @menu_action(MENU_EDIT, 'settings_shortcut', effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_CONFIG])
    def show_settings(self) -> None:
        """Show the settings window."""
        self._show_settings(None)
