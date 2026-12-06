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
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_SELECTION
from intrapaint.util.menu_builder import MenuBuilder, MenuPath, menu_action, MENU_DATA_ATTR, MenuData

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.menus.layer_menu'


def _tr(key: str) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key)


MENU_LAYER = MenuPath('layer', _tr('&Layer'))
MENU_LAYER_STACK = MENU_LAYER.submenu('stack', _tr('Stack'))
MENU_LAYER_TRANSFORM = MENU_LAYER.submenu('transform', _tr('Transform'))


class LayerMenu(MenuBuilder):
    """Builds the Layer menu in a window's menu bar.

    `refresh_actions` adds the enable checks and labels that `requires` can't express. Run it after
    `update_required_actions`, which it builds on.
    """

    def __init__(self, app_state: AppStateTracker, window: MainWindow, image_stack: ImageStack,
                 key_config: KeyConfig) -> None:
        """Prepares the menu to edit the layers of `image_stack`.

        Parameters
        ----------
        app_state: AppStateTracker
            Enables and disables the actions.
        window: MainWindow
            The window whose menu bar holds the menu, and whose Layers dock holds the panel the rename action edits
            in.
        image_stack: ImageStack
            The image whose layers the actions edit.
        key_config: KeyConfig
            Defines the actions' labels and shortcuts.
        """
        super().__init__(app_state, key_config)
        self.menu_window = window
        self._image_stack = image_stack

    def refresh_actions(self) -> None:
        """Applies the enable checks and labels that depend on the layer selection and the layer stack.

        Duplicate, merge and delete act on every selected layer, and show the count when more than one is selected.
        Merge and delete refuse a selection with any locked layer.
        """
        active_layer = self._image_stack.active_layer
        selected_count = self._image_stack.selected_layer_count
        copy_action = self.get_action_for_method(self.copy_layer)
        merge_down_action = self.get_action_for_method(self.merge_layer_down)
        delete_action = self.get_action_for_method(self.delete_layer)
        if selected_count > 1:
            selection_editable = all(not layer.locked and not layer.parent_locked
                                     for layer in self._image_stack.effective_selected_layers())
            copy_action.setText(duplicate_layers_text(selected_count))
            merge_down_action.setText(merge_layers_text(selected_count))
            merge_down_action.setEnabled(self._state_is_valid(self.merge_layer_down) and selection_editable)
            delete_action.setText(delete_layers_text(selected_count))
            delete_action.setEnabled(self._state_is_valid(self.delete_layer) and selection_editable)
        else:
            key_config = self._key_config()
            copy_action.setText(key_config.get_label(KeyConfig.COPY_LAYER_SHORTCUT))
            merge_down_action.setText(key_config.get_label(KeyConfig.MERGE_LAYER_DOWN_SHORTCUT))
            delete_action.setText(key_config.get_label(KeyConfig.DELETE_LAYER_SHORTCUT))
            # "Merge down" should also check the next layer:
            if merge_down_action.isEnabled():
                next_layer = self._image_stack.next_layer(active_layer)
                if next_layer is None or next_layer.locked or next_layer.parent_locked or not next_layer.shown \
                        or not isinstance(next_layer, TransformLayer) \
                        or next_layer.layer_parent != active_layer.layer_parent:
                    merge_down_action.setEnabled(False)

        # "Merge group" should also be disabled for empty/flat groups:
        merge_group_action = self.get_action_for_method(self.merge_group)
        if merge_group_action.isEnabled() and merge_ops.layer_is_flat(active_layer):
            merge_group_action.setEnabled(False)

        # "Merge all visible" needs at least one mergeable visible top-level layer:
        merge_visible_action = self.get_action_for_method(self.merge_all_visible)
        if self._state_is_valid(self.merge_all_visible):
            visible_top_layers = [layer for layer in self._image_stack.layer_stack.child_layers if layer.shown]
            can_merge_visible = len(visible_top_layers) > 1 or (len(visible_top_layers) == 1
                                                                and isinstance(visible_top_layers[0], LayerGroup)
                                                                and visible_top_layers[0].count > 0)
            merge_visible_action.setEnabled(can_merge_visible)
        else:
            merge_visible_action.setEnabled(False)

    def _state_is_valid(self, menu_action_method: Callable[..., None]) -> bool:
        """Returns whether the application's current state is one of the action's `valid_app_states`."""
        data = getattr(menu_action_method, MENU_DATA_ATTR, None)
        assert isinstance(data, MenuData)
        return data.valid_app_states is None or self._app_state.app_state() in data.valid_app_states

    @menu_action(MENU_LAYER, 'new_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION])
    def new_layer(self) -> None:
        """Create a new image layer above the active layer."""
        self._image_stack.create_layer()

    @menu_action(MENU_LAYER, 'new_layer_group_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION])
    def new_layer_group(self) -> None:
        """Create a new layer group above the active layer."""
        self._image_stack.create_layer_group()

    @menu_action(MENU_LAYER, 'copy_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], requires={NOT_LAYER_STACK})
    def copy_layer(self) -> None:
        """Duplicate the selected layers."""
        layer_selection_ops.duplicate_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'delete_layer_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK})
    def delete_layer(self) -> None:
        """Delete the selected layers."""
        layer_selection_ops.delete_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'group_layers_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION])
    def group_selected_layers(self) -> None:
        """Move the selected layers into a new layer group."""
        layer_selection_ops.group_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'rename_layer_shortcut', valid_app_states=[APP_STATE_EDITING], separator_before=True)
    def rename_layer(self) -> None:
        """Edit the active layer's name in the layer panel, opening its dock if it is closed."""
        dock = self.menu_window.dock(DockID.LAYERS)
        panel = dock.content
        if isinstance(panel, LayerPanel):
            dock.open_in_group()
            panel.start_rename()

    @menu_action(MENU_LAYER_STACK, 'select_previous_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION],
                 requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK})
    def select_previous_layer(self) -> None:
        """Select the layer above the current active layer."""
        self._image_stack.offset_active_selection(-1)

    @menu_action(MENU_LAYER_STACK, 'select_next_layer_shortcut',
                 valid_app_states=[APP_STATE_EDITING, APP_STATE_SELECTION], requires={HAS_NEXT_LAYER})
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
                 valid_app_states=[APP_STATE_EDITING])
    def extend_layer_selection_up(self) -> None:
        """Add the layer above the active layer to the selected layers, and make it active."""
        layer_selection_ops.extend_layer_selection(self._image_stack, -1)

    @menu_action(MENU_LAYER_STACK, 'extend_layer_selection_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING])
    def extend_layer_selection_down(self) -> None:
        """Add the layer below the active layer to the selected layers, and make it active."""
        layer_selection_ops.extend_layer_selection(self._image_stack, 1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_up_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK})
    def move_layer_up(self) -> None:
        """Move the active layer up in the image."""
        self._image_stack.move_layer_by_offset(-1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={HAS_NEXT_LAYER, NOT_LAYER_STACK})
    def move_layer_down(self) -> None:
        """Move the active layer down in the image."""
        self._image_stack.move_layer_by_offset(1)

    @menu_action(MENU_LAYER_STACK, 'move_layer_to_top_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={HAS_PREVIOUS_LAYER, NOT_LAYER_STACK})
    def move_layer_to_top(self) -> None:
        """Move the active layer to the top of the layer stack."""
        self._image_stack.move_layer(self._image_stack.active_layer, self._image_stack.layer_stack, 0)

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_mirror_horizontal_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER})
    def layer_mirror_horizontal(self) -> None:
        """Flip the active layer horizontally."""
        self._transform_active_layer(lambda layer: layer.flip_horizontal())

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_mirror_vertical_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER})
    def layer_mirror_vertical(self) -> None:
        """Flip the active layer vertically."""
        self._transform_active_layer(lambda layer: layer.flip_vertical())

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_rotate_cw_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER})
    def layer_rotate_cw(self) -> None:
        """Rotate the active layer 90 degrees clockwise."""
        self._transform_active_layer(lambda layer: layer.rotate(90))

    @menu_action(MENU_LAYER_TRANSFORM, 'layer_rotate_ccw_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER})
    def layer_rotate_ccw(self) -> None:
        """Rotate the active layer 90 degrees counter-clockwise."""
        self._transform_active_layer(lambda layer: layer.rotate(-90))

    @menu_action(MENU_LAYER, 'merge_layer_down_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={UNLOCKED_LAYER, HAS_NEXT_LAYER, NOT_LAYER_GROUP})
    def merge_layer_down(self) -> None:
        """Merge the selected layers, or with one layer selected, merge it with the one beneath it."""
        layer_selection_ops.merge_selected_layers(self._image_stack)

    @menu_action(MENU_LAYER, 'merge_group_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK, LAYER_GROUP})
    def merge_group(self) -> None:
        """Merge the active layer group into a single image layer."""
        merge_ops.merge_group(self._image_stack)

    @menu_action(MENU_LAYER, 'merge_all_visible_shortcut', valid_app_states=[APP_STATE_EDITING])
    def merge_all_visible(self) -> None:
        """Merge all visible layers into a single image layer."""
        merge_ops.merge_all_visible(self._image_stack)

    @menu_action(MENU_LAYER, 'flatten_layer_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={UNLOCKED_LAYER, NOT_LAYER_STACK, NOT_FLAT})
    def flatten_layer(self) -> None:
        """Simplifies the active layer."""
        merge_ops.flatten_layer(self._image_stack)

    @menu_action(MENU_LAYER, 'layer_to_image_size_shortcut',
                 valid_app_states=[APP_STATE_EDITING], separator_before=True,
                 requires={UNLOCKED_LAYER, NOT_LAYER_GROUP})
    def layer_to_image_size(self) -> None:
        """Crop or expand the active layer to match the image size."""
        merge_ops.layer_to_image_size(self._image_stack)

    @menu_action(MENU_LAYER, 'crop_layer_to_selection_shortcut', valid_app_states=[APP_STATE_EDITING],
                 requires={SELECTION, UNLOCKED_LAYER})
    def crop_layer_to_selection(self) -> None:
        """Crop the active layer to fit overlapping selection bounds."""
        layer_content_ops.crop_layer_to_selection(self._image_stack)

    @menu_action(MENU_LAYER, 'crop_to_content_shortcut',
                 valid_app_states=[APP_STATE_EDITING], requires={UNLOCKED_LAYER, NOT_TEXT_LAYER})
    def crop_layer_to_content(self) -> None:
        """Crop the active layer to remove fully transparent border pixels."""
        layer = self._image_stack.active_layer
        assert isinstance(layer, (ImageLayer, LayerGroup))
        layer.crop_to_content()
