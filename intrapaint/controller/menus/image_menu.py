"""The Image menu: canvas resizing and scaling, cropping, whole-image transforms and the metadata window."""
from typing import Callable, Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.image_generator import ImageGenerator
from intrapaint.controller.image_io import ImageIO
from intrapaint.controller.menu_requirements import SELECTION
from intrapaint.image.image_metadata import ImageMetadata
from intrapaint.image.layers import canvas_ops
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.modal.image_scale_modal import ImageScaleModal
from intrapaint.ui.modal.resize_canvas_modal import ResizeCanvasModal
from intrapaint.ui.window.metadata_window import MetadataWindow, EditorFileHooks
from intrapaint.ui.window.raise_window import raise_window
from intrapaint.undo_stack import UndoStackRef
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_SELECTION
from intrapaint.util.command import CommandEffect, CommandSet, MenuPath, menu_action
from intrapaint.util.shared_text import PIL_SCALING_MODES

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.image_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_IMAGE = MenuPath('image', _tr('&Image'))
MENU_IMAGE_TRANSFORM = MENU_IMAGE.submenu('transform', _tr('Transform'))


class ImageMenu(CommandSet):
    """Holds the Image menu's commands. The metadata window belongs here, since this menu opens it."""

    def __init__(self, app_state: AppStateTracker, image_stack: ImageStack, image_io: ImageIO,
                 app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 current_generator: Callable[[], Optional[ImageGenerator]],
                 center_window: Callable[[QWidget], None]) -> None:
        """Prepares the menu to edit `image_stack` and the metadata `image_io` saves.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        image_stack: ImageStack
            The image the actions edit.
        image_io: ImageIO
            Holds the metadata the metadata window edits.
        app_config: AppConfig
            Holds the resize and scale modals' settings.
        cache: Cache
            Holds the modals' last values, the scaling mode, the open file's path, and whether image generation is
            available.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        current_generator: Callable[[], Optional[ImageGenerator]]
            Returns the active generator, which may replace the scale action's resampling.
        center_window: Callable[[QWidget], None]
            Places a modal over the main window before it opens.
        """
        super().__init__(app_state, key_config)
        self._image_stack = image_stack
        self._image_io = image_io
        self._app_config = app_config
        self._cache = cache
        self._current_generator = current_generator
        self._center_window = center_window
        self._metadata_window: Optional[MetadataWindow] = None

    def refine_commands(self) -> None:
        """Shows "Crop image to generation area" only while an image generator is loaded, since the generation area
        is hidden without one."""
        self.command_for_method(self.crop_image_to_gen_area).visible = self._cache.get(
            Cache.IMAGE_GENERATION_AVAILABLE)

    @menu_action(MENU_IMAGE, 'resize_canvas_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def resize_canvas(self) -> None:
        """Crop or extend the edited image without scaling its contents based on user input into a popup modal."""
        resize_modal = ResizeCanvasModal(self._image_stack, self._app_config, self._cache)
        self._center_window(resize_modal)
        new_size, offset = resize_modal.show_resize_modal()
        if new_size is None or offset is None:
            return
        canvas_ops.resize_canvas(self._image_stack, new_size, offset.x(), offset.y())

    @menu_action(MENU_IMAGE, 'scale_image_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.OPENS_MODAL, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def scale_image(self) -> None:
        """Scale the edited image based on user input into a popup modal."""
        width = self._image_stack.width
        height = self._image_stack.height
        # TODO: more consideration re. scaling with multiple layers
        is_multi_layer = False  # (len(self._image_stack.image_layers) + len(self._image_stack.text_layers)) > 1
        scale_modal = ImageScaleModal(width, height, self._app_config, self._cache, is_multi_layer)
        self._center_window(scale_modal)
        new_size = scale_modal.show_image_modal()
        if new_size is not None:
            generator = self._current_generator()
            if generator is not None:
                if generator.upscale(new_size):
                    return
            self._scale(new_size)

    @menu_action(MENU_IMAGE_TRANSFORM, 'image_flip_horizontal_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def image_flip_horizontal(self) -> None:
        """Flip the whole image horizontally."""
        canvas_ops.flip_image(self._image_stack, True)

    @menu_action(MENU_IMAGE_TRANSFORM, 'image_flip_vertical_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def image_flip_vertical(self) -> None:
        """Flip the whole image vertically."""
        canvas_ops.flip_image(self._image_stack, False)

    @menu_action(MENU_IMAGE_TRANSFORM, 'image_rotate_cw_shortcut',
                 valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW, CommandEffect.CHANGES_CONFIG])
    def image_rotate_cw(self) -> None:
        """Rotate the whole image 90 degrees clockwise."""
        canvas_ops.rotate_image(self._image_stack, 90)

    @menu_action(MENU_IMAGE_TRANSFORM, 'image_rotate_ccw_shortcut',
                 valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW, CommandEffect.CHANGES_CONFIG])
    def image_rotate_ccw(self) -> None:
        """Rotate the whole image 90 degrees counter-clockwise."""
        canvas_ops.rotate_image(self._image_stack, -90)

    @menu_action(MENU_IMAGE_TRANSFORM, 'image_rotate_180_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def image_rotate_180(self) -> None:
        """Rotate the whole image 180 degrees."""
        canvas_ops.rotate_image(self._image_stack, 180)

    @menu_action(MENU_IMAGE, 'crop_image_shortcut', valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={SELECTION},
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW,
                          CommandEffect.CHANGES_CONFIG])
    def crop_image_to_selection(self) -> None:
        """Crop the image to fit selected content."""
        canvas_ops.crop_image_stack_to_selection(self._image_stack)

    @menu_action(MENU_IMAGE, 'crop_image_to_gen_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE, CommandEffect.CHANGES_VIEW])
    def crop_image_to_gen_area(self) -> None:
        """Crop the image to fit the generation area."""
        canvas_ops.crop_image_stack_to_gen_area(self._image_stack)

    @menu_action(MENU_IMAGE, 'image_to_layers_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.CHANGES_IMAGE])
    def resize_image_to_content(self) -> None:
        """Update the image size to match all layer content."""
        canvas_ops.resize_image_stack_to_content(self._image_stack)

    @menu_action(MENU_IMAGE, 'update_metadata_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], separator_before=True,
                 effects=[CommandEffect.OPENS_WINDOW])
    def show_metadata_window(self) -> None:
        """Opens the window for viewing and editing the image's metadata, or raises it if it is already open."""
        metadata = self._image_io.metadata
        if self._metadata_window is None:
            undo_stack = UndoStackRef(self._image_stack.undo_stack)  # The window is this menu's, so not `self`.
            file_hooks = EditorFileHooks(has_unsaved_edits=lambda: not undo_stack().is_clean(),
                                         wait_for_save=held_weakly(self._image_io.wait_for_pending_save))
            cache = self._cache
            self._metadata_window = MetadataWindow(metadata, cache, lambda: cache.get(Cache.LAST_FILE_PATH),
                                                   file_hooks=file_hooks)
            self._metadata_window.metadata_applied.connect(self._apply_edited_metadata)
            self._image_io.on_metadata_replaced = self._metadata_window.set_metadata
        else:
            self._metadata_window.set_metadata(metadata)
        raise_window(self._metadata_window)

    def _apply_edited_metadata(self, metadata: ImageMetadata) -> None:
        """Makes the metadata window's applied edits the image's metadata, which the next save writes."""
        self._image_io.metadata = metadata

    def _scale(self, new_size: QSize) -> None:
        """Scales every layer to `new_size` with the configured scaling mode."""
        scaling_mode = PIL_SCALING_MODES.get(self._cache.get(Cache.SCALING_MODE), None)
        canvas_ops.scale_all_layers(self._image_stack, new_size.width(), new_size.height(), scaling_mode)
