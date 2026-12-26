"""The Layer menu: layer creation, grouping, merging, cropping, stack order and per-layer transforms."""
from typing import Callable

from PySide6.QtWidgets import QApplication

from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.menu_requirements import (UNLOCKED_LAYER, HAS_PREVIOUS_LAYER, HAS_NEXT_LAYER,
                                                     NOT_LAYER_STACK, NOT_FLAT, LAYER_GROUP, NOT_LAYER_GROUP,
                                                     NOT_TEXT_LAYER, SELECTION)
from intrapaint.image.layers import layer_content_ops, layer_selection_ops, merge_ops
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.transform_group import TransformGroup
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.ui.panel.layer_ui.layer_menu import delete_layers_text, duplicate_layers_text, merge_layers_text
from intrapaint.ui.panel.layer_ui.layer_panel import LayerPanel
from intrapaint.ui.dock.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_SELECTION
from intrapaint.util.command import CommandEffect, CommandSet, MenuPath, menu_action

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.layer_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_LAYER = MenuPath('layer', _tr('&Layer'))
MENU_LAYER_STACK = MENU_LAYER.submenu('stack', _tr('Stack'))
MENU_LAYER_TRANSFORM = MENU_LAYER.submenu('transform', _tr('Transform'))


class LayerMenu(CommandSet):
    """Holds the Layer menu's commands."""

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_stack: ImageStack,
                 key_config: KeyConfig) -> None:
        """Prepares the menu to edit the layers of `image_stack`.

        Parameters
        ----------
        app_state: AppStateTracker
            Decides which actions are enabled.
        window: MainWindow
            The window whose Layers dock holds the panel the rename action edits in.
        image_stack: ImageStack
            The image whose layers the actions edit.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        """
        super().__init__(app_state, key_config)
        self._window = window
        self._image_stack = image_stack

    def refine_commands(self) -> None:
        """Applies the enable checks and labels that depend on the layer selection and the layer stack.

        Duplicate, merge and delete act on every selected layer, and show the count when more than one is selected.
        Merge and delete refuse a selection with any locked layer.
        """
        active_layer = self._image_stack.active_layer
        selected_count = self._image_stack.selected_layer_count
        merge_down = self.command_for_method(self.merge_layer_down)
        if selected_count > 1:
            copy = self.command_for_method(self.copy_layer)
            delete = self.command_for_method(self.delete_layer)
            selection_editable = all(not layer.locked and not layer.parent_locked
                                     for layer in self._image_stack.effective_selected_layers())
            copy.label = duplicate_layers_text(selected_count)
            merge_down.label = merge_layers_text(selected_count)
            delete.label = delete_layers_text(selected_count)
            # The declared requirements only describe the active layer:
            merge_down.enabled = self.app_state_allows(merge_down) and selection_editable
            delete.enabled = self.app_state_allows(delete) and selection_editable
        elif merge_down.enabled:
            # "Merge down" should also check the next layer:
            next_layer = self._image_stack.next_layer(active_layer)
            if next_layer is None or next_layer.locked or next_layer.parent_locked or not next_layer.shown \
                    or not isinstance(next_layer, TransformLayer) \
                    or next_layer.layer_parent != active_layer.layer_parent:
                merge_down.enabled = False

        # "Merge group" should also be disabled for empty/flat groups:
        merge_group = self.command_for_method(self.merge_group)
        if merge_group.enabled and merge_ops.layer_is_flat(active_layer):
            merge_group.enabled = False

        # "Merge all visible" needs at least one mergeable visible top-level layer:
        merge_visible = self.command_for_method(self.merge_all_visible)
        if merge_visible.enabled:
            visible_top_layers = [layer for layer in self._image_stack.layer_stack.child_layers if layer.shown]
            merge_visible.enabled = len(visible_top_layers) > 1 or (len(visible_top_layers) == 1
                                                                    and isinstance(visible_top_layers[0], LayerGroup)
                                                                    and visible_top_layers[0].count > 0)

    @menu_action(MENU_LAYER, 'new_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], effects=[CommandEffect.CHANGES_IMAGE])
    def new_layer(self) -> None:
        """Create a new image layer above the active layer."""
        self._image_stack.create_layer()

    @menu_action(MENU_LAYER, 'new_layer_group_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], effects=[CommandEffect.CHANGES_IMAGE])
    def new_layer_group(self) -> None:
        """Create a new layer group above the active layer."""
        self._image_stack.create_layer_group()

    @menu_action(MENU_LAYER, 'copy_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], requires={NOT_LAYER_STACK},
                 effects=[CommandEffect.CHANGES_IMAGE])
    def copy_layer(self) -> None:
        """Duplicate the selected layers."""
        layer_selection_ops.duplicate_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'delete_layer_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK}, effects=[CommandEffect.CHANGES_IMAGE])
    def delete_layer(self) -> None:
        """Delete the selected layers."""
        layer_selection_ops.delete_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'group_layers_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], effects=[CommandEffect.CHANGES_IMAGE])
    def group_selected_layers(self) -> None:
        """Move the selected layers into a new layer group."""
        layer_selection_ops.group_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'rename_layer_shortcut', valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 effects=[CommandEffect.CHANGES_VIEW])
    def rename_layer(self) -> None:
        """Edit the active layer's name in the layer panel, opening its dock if it is closed."""
        dock = self._window.dock(DockID.LAYERS)
        panel = dock.content
        if isinstance(panel, LayerPanel):
            dock.open_in_group()
            panel.start_rename()

    @menu_action(MENU_LAYER_STACK, 'select_previous_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION],
                 requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK}, effects=[CommandEffect.CHANGES_IMAGE])
    def select_previous_layer(self) -> None:
        """Select the layer above the current active layer."""
        self._image_stack.offset_active_selection(-1)

    @menu_action(MENU_LAYER_STACK, 'select_next_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], requires={HAS_NEXT_LAYER},
                 effects=[CommandEffect.CHANGES_IMAGE])
    def select_next_layer(self) -> None:
        """Select the layer below the current active layer."""
        self._image_stack.offset_active_selection(1)

    def _transform_active_layer(self, change: Callable[[TransformLayer], None]) -> None:
        """Applies a transformation to the active layer, or to every layer in the active layer group."""
        active_layer = self._image_stack.active_layer
        if isinstance(active_layer, TransformLayer):
            change(active_layer)
            return
        assert isinstance(active_layer, LayerGroup)
        transform_group = TransformGroup(active_layer)
        try:
            change(transform_group)
        finally:
            transform_group.remove_all()

    @menu_action(MENU_LAYER_STACK, 'extend_layer_selection_up_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def extend_layer_selection_up(self) -> None:
        """Add the layer above the active layer to the selected layers, and make it active."""
        layer_selection_ops.extend_layer_selection(self._image_stack, -1)

    @menu_action(MENU_LAYER_STACK, 'extend_layer_selection_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING], effects=[CommandEffect.CHANGES_IMAGE])
    def extend_layer_selection_down(self) -> None:
        """Add the layer below the active layer to the selected layers, and make it active."""
        layer_selection_ops.extend_layer_selection(self._image_stack, 1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_up_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK}, effects=[CommandEffect.CHANGES_IMAGE])
    def move_layer_up(self) -> None:
        """Move the active layer up in the image."""
        self._image_stack.move_layer_by_offset(-1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={HAS_NEXT_LAYER, NOT_LAYER_STACK},
                 effects=[CommandEffect.CHANGES_IMAGE])
    def move_layer_down(self) -> None:
        """Move the active layer down in the image."""
        self._image_stack.move_layer_by_offset(1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_to_top_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK},
                 effects=[CommandEffect.CHANGES_IMAGE])
    def move_layer_to_top(self) -> None:
        """Move the active layer to the top of the layer stack."""
        self._image_stack.move_layer(self._image_stack.active_layer, self._image_stack.layer_stack, 0)

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_mirror_horizontal_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER}, effects=[CommandEffect.CHANGES_IMAGE])
    def layer_mirror_horizontal(self) -> None:
        """Flip the active layer horizontally."""
        self._transform_active_layer(lambda layer: layer.flip_horizontal())

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_mirror_vertical_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER}, effects=[CommandEffect.CHANGES_IMAGE])
    def layer_mirror_vertical(self) -> None:
        """Flip the active layer vertically."""
        self._transform_active_layer(lambda layer: layer.flip_vertical())

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_rotate_cw_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER}, effects=[CommandEffect.CHANGES_IMAGE])
    def layer_rotate_cw(self) -> None:
        """Rotate the active layer 90 degrees clockwise."""
        self._transform_active_layer(lambda layer: layer.rotate(90))

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_rotate_ccw_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER}, effects=[CommandEffect.CHANGES_IMAGE])
    def layer_rotate_ccw(self) -> None:
        """Rotate the active layer 90 degrees counter-clockwise."""
        self._transform_active_layer(lambda layer: layer.rotate(-90))

    @menu_action(MENU_LAYER, 'merge_layer_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={UNLOCKED_LAYER, HAS_NEXT_LAYER, NOT_LAYER_GROUP},
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def merge_layer_down(self) -> None:
        """Merge the selected layers, or with one layer selected, merge it with the one beneath it."""
        layer_selection_ops.merge_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'merge_group_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK, LAYER_GROUP}, effects=[CommandEffect.CHANGES_IMAGE])
    def merge_group(self) -> None:
        """Merge the active layer group into a single image layer."""
        merge_ops.merge_group(self._image_stack)

    @menu_action(MENU_LAYER, 'merge_all_visible_shortcut', valid_app_states=[APP_STATE_EDITING],
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def merge_all_visible(self) -> None:
        """Merge all visible layers into a single image layer."""
        merge_ops.merge_all_visible(self._image_stack)

    @menu_action(MENU_LAYER, 'flatten_layer_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK, NOT_FLAT}, effects=[CommandEffect.CHANGES_IMAGE])
    def flatten_layer(self) -> None:
        """Simplifies the active layer."""
        merge_ops.flatten_layer(self._image_stack)

    @menu_action(MENU_LAYER, 'layer_to_image_size_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={UNLOCKED_LAYER, NOT_LAYER_GROUP}, effects=[CommandEffect.CHANGES_IMAGE])
    def layer_to_image_size(self) -> None:
        """Crop or expand the active layer to match the image size."""
        merge_ops.layer_to_image_size(self._image_stack)

    @menu_action(MENU_LAYER, 'crop_layer_to_selection_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={SELECTION, UNLOCKED_LAYER}, effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def crop_layer_to_selection(self) -> None:
        """Crop the active layer to fit overlapping selection bounds."""
        layer_content_ops.crop_layer_to_selection(self._image_stack)

    @menu_action(MENU_LAYER, 'crop_to_content_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER, NOT_TEXT_LAYER},
                 effects=[CommandEffect.MAY_PROMPT, CommandEffect.CHANGES_IMAGE])
    def crop_layer_to_content(self) -> None:
        """Crop the active layer to remove fully transparent border pixels."""
        layer = self._image_stack.active_layer
        assert isinstance(layer, (ImageLayer, LayerGroup))
        layer.crop_to_content()
