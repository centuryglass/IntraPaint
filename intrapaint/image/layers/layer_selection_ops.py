"""Commands that act on every selected layer: duplicate, delete, group, merge, move, opacity, mode and selection.

The selection is `LayerStack.selected_layers`. Each bulk command is one undo step. Undoing it restores the selection it
acted on, although changing the selection is not an undo step by itself. Most commands act on
`LayerStack.effective_selected_layers`. Opacity and mode act on every selected layer, so a selected group and a
selected layer inside it both change. With one layer selected, each command calls the single-layer operation (a
`LayerStack` method, a `Layer` property or a `merge_ops` function), so it behaves as that operation does.
`merge_selected_layers` creates an image layer, so it alone takes an `ImageStack`.
"""
from typing import Any, Callable, Optional

from PySide6.QtCore import QRect
from PySide6.QtGui import QTransform

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_stack import LayerStack, layer_name_list
from intrapaint.image.layers.merge_ops import ACTION_NAME_MERGE_LAYERS, WARNING_MESSAGE_HIDDEN_LAYERS_LOST, \
    WARNING_TITLE_HIDDEN_LAYERS_LOST, merge_layer_down
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.ui.modal.modal_utils import request_confirmation
from intrapaint.util.rich_text import rich_text_format
from intrapaint.util.visual.image_utils import create_transparent_image


def _restore_selection_on_undo(image_stack: LayerStack, action_type: str) -> None:
    """Commits a step whose undo restores the current selection. A bulk command commits it before its first change, so
    its undo runs after every other step's undo, once the selected layers are back in the stack."""
    selected = image_stack.selected_layers_in_order()
    active = image_stack.active_layer
    image_stack.undo_stack.commit_action(lambda: None, lambda: image_stack.select_layers(selected, active),
                                         action_type)


def _apply_selection(image_stack: LayerStack, layers: list[Layer], active: Layer, action_type: str) -> None:
    """Commits a step that selects layers, and does nothing on undo. A bulk command commits it after its last change."""
    image_stack.undo_stack.commit_action(lambda: image_stack.select_layers(layers, active), lambda: None,
                                         action_type)


def duplicate_selected_layers(image_stack: LayerStack) -> None:
    """Copies each selected layer just above its original. The copies become the selection, with the topmost copy
    active."""
    layers = image_stack.effective_selected_layers()
    if len(layers) == 1:
        image_stack.copy_layer(layers[0])
        return
    action_type = 'layer_selection_ops.duplicate_selected_layers'
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        copies: list[Layer] = []
        for layer in layers:
            parent = layer.layer_parent
            assert isinstance(parent, LayerGroup)
            index = parent.get_layer_index(layer)
            image_stack.copy_layer(layer)
            copy = parent.get_layer_by_index(index)
            assert copy is not layer
            copies.append(copy)
        _apply_selection(image_stack, copies, copies[0], action_type)


def set_selected_layers_opacity(image_stack: LayerStack, opacity: float) -> None:
    """Sets every selected layer's opacity, leaving their other properties alone. No selected layer may be locked."""
    _set_selected_layers_property(image_stack, opacity, lambda layer: layer.opacity,
                                  lambda layer, value: setattr(layer, 'opacity', value),
                                  'layer_selection_ops.set_selected_layers_opacity')


def set_selected_layers_composition_mode(image_stack: LayerStack, mode: CompositeMode) -> None:
    """Sets every selected layer's blend mode, leaving their other properties alone. No selected layer may be
    locked."""
    _set_selected_layers_property(image_stack, mode, lambda layer: layer.composition_mode,
                                  lambda layer, value: setattr(layer, 'composition_mode', value),
                                  'layer_selection_ops.set_selected_layers_composition_mode')


def _set_selected_layers_property(image_stack: LayerStack, value: Any, getter: Callable[[Layer], Any],
                                  setter: Callable[[Layer, Any], None], action_type: str) -> None:
    """Sets one property on every selected layer that doesn't already hold the value, as one undo step."""
    layers = [layer for layer in image_stack.selected_layers_in_order() if getter(layer) != value]
    if len(layers) == 0:
        return
    if image_stack.selected_layer_count == 1:
        setter(layers[0], value)
        return
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        for layer in layers:
            setter(layer, value)


def group_selected_layers(image_stack: LayerStack) -> Optional[LayerGroup]:
    """Moves the selected layers into a new group, which becomes the only selected layer and is active.

    The group takes the place of the topmost selected layer, in that layer's parent. The layers keep their order,
    whatever groups they came from. Changes nothing, and returns None, if a layer can't move.
    """
    layers = image_stack.effective_selected_layers()
    if image_stack.layer_stack in layers:
        return None
    if not all(image_stack.validate_layer_showing_errors(layer, allow_lock=True) for layer in layers):
        return None
    parent = layers[0].layer_parent
    assert isinstance(parent, LayerGroup)
    index = parent.get_layer_index(layers[0])
    assert index is not None
    action_type = 'layer_selection_ops.group_selected_layers'
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        group = image_stack.create_layer_group(layer_parent=parent, layer_index=index)
        for layer in layers:
            image_stack.move_layer(layer, group, group.count)
        _apply_selection(image_stack, [group], group, action_type)
    return group


def ungroup_layer(image_stack: LayerStack, group: LayerGroup) -> None:
    """Moves a group's layers into its parent, in the group's place and order, and removes the group.

    - The group's opacity, blend mode and isolation are discarded.
    - Ungrouping a hidden group hides the layers directly inside it, so none of its content appears in the image.
    - If the group is active, its topmost layer becomes active. Other selected layers stay selected.
    - Locked layers move too, and stay locked.

    Changes nothing if the group is empty. Shows an error and changes nothing if it is the root, is locked, or is in a
    locked group.
    """
    children = group.child_layers
    if len(children) == 0 or not image_stack.validate_layer_showing_errors(group):
        return
    parent = group.layer_parent
    assert isinstance(parent, LayerGroup)
    index = parent.get_layer_index(group)
    assert index is not None
    active = children[0] if image_stack.active_layer is group else image_stack.active_layer
    selected = [layer for layer in image_stack.selected_layers_in_order() if layer is not group]
    action_type = 'layer_selection_ops.ungroup_layer'
    with image_stack.batching_content_updates(), image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        if not group.visible:
            for layer in children:
                layer.visible = False
        for offset, layer in enumerate(children):
            image_stack.move_layer(layer, parent, index + offset)
        image_stack.remove_layer(group)
        _apply_selection(image_stack, selected, active, action_type)


def _merged_layers_shown(layers: list[Layer]) -> list[Layer]:
    """Returns the layers, and the layers inside them, whose content a merge draws: those that are shown."""
    shown: list[Layer] = []
    for layer in layers:
        if not layer.shown:
            continue
        shown.append(layer)
        if isinstance(layer, LayerGroup):
            shown.extend(child for child in layer.recursive_child_layers if child.shown)
    return shown


def _merged_layers_hidden(layers: list[Layer]) -> list[Layer]:
    """Returns the layers a merge deletes without drawing: each layer that isn't shown, and each hidden layer inside a
    shown group. A hidden group stands for the layers inside it."""
    hidden: list[Layer] = []
    for layer in layers:
        if not layer.shown:
            hidden.append(layer)
        elif isinstance(layer, LayerGroup):
            for child in layer.recursive_child_layers:
                if not child.visible and not any(isinstance(hidden_layer, LayerGroup)
                                                 and hidden_layer.contains_recursive(child) for hidden_layer in hidden):
                    hidden.append(child)
    return hidden


def merge_selected_layers(image_stack: ImageStack) -> Optional[ImageLayer]:
    """Merges the selected layers into one image layer, which becomes the only selected layer and is active.

    The result is the same as grouping the selection (`group_selected_layers`) and drawing that group onto
    transparency:
    - It takes the place and name of the topmost selected layer, at full opacity and normal blend.
    - Unselected layers between selected ones end up below it.
    - Each layer is drawn with its own opacity and blend mode, a selected group with its own as well. The opacity and
      blend mode of the groups the selected layers are in don't apply.
    - Hidden layers, and layers in hidden groups, are removed without being drawn, once the user confirms it.

    With one layer selected, this merges it down (`merge_ops.merge_layer_down`) and returns None. It also changes
    nothing and returns None if a layer is locked or in a locked group, or the user cancels converting non-destructive
    layers or deleting hidden ones.
    """
    layers = image_stack.effective_selected_layers()
    if len(layers) == 1:
        merge_layer_down(image_stack, layers[0])
        return None
    if image_stack.layer_stack in layers:
        return None
    if not all(image_stack.validate_layer_showing_errors(layer) for layer in layers):
        return None
    drawn = _merged_layers_shown(layers)
    non_destructive_names = [layer.name for layer in drawn if isinstance(layer, NonDestructiveLayer)]
    if len(non_destructive_names) > 0 and not NonDestructiveLayer.confirm_or_cancel_render_to_image(
            non_destructive_names, ACTION_NAME_MERGE_LAYERS):
        return None
    hidden = _merged_layers_hidden(layers)
    if len(hidden) > 0:
        hidden_names = layer_name_list(hidden)
        warning_message = rich_text_format(WARNING_MESSAGE_HIDDEN_LAYERS_LOST, layer_names=hidden_names)
        if not request_confirmation(None, WARNING_TITLE_HIDDEN_LAYERS_LOST, warning_message, discards_work=True):
            return None

    bounds = QRect()
    for layer in layers:
        if layer.shown:
            bounds = bounds.united(layer.transformed_bounds if isinstance(layer, TransformLayer) else layer.bounds)
    if bounds.isEmpty():
        bounds = QRect(0, 0, 1, 1)
    merged_image = create_transparent_image(bounds.size())
    offset = QTransform.fromTranslate(-bounds.x(), -bounds.y())
    for layer in reversed(layers):
        if layer.shown:
            layer.render(base_image=merged_image, transform=offset)

    top_layer = layers[0]
    parent = top_layer.layer_parent
    assert isinstance(parent, LayerGroup)
    index = parent.get_layer_index(top_layer)
    assert index is not None
    action_type = 'layer_selection_ops.merge_selected_layers'
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        merged = image_stack.create_layer(top_layer.name, merged_image, parent, index,
                                          QTransform.fromTranslate(bounds.x(), bounds.y()))
        for layer in layers:
            image_stack.remove_layer(layer)
        _apply_selection(image_stack, [merged], merged, action_type)
    return merged


def _next_unselected(image_stack: LayerStack, layer: Layer, removed: list[Layer], below: bool) -> Optional[Layer]:
    """Returns the nearest layer below or above a layer that isn't removed or inside a removed group, or None."""
    candidate: Optional[Layer] = layer
    while candidate is not None:
        candidate = image_stack.next_layer(candidate) if below else image_stack.prev_layer(candidate)
        if candidate is None or candidate is image_stack.layer_stack:
            return None
        if not any(candidate is removed_layer or (isinstance(removed_layer, LayerGroup)
                                                  and removed_layer.contains_recursive(candidate))
                   for removed_layer in removed):
            return candidate
    return None


def delete_selected_layers(image_stack: LayerStack) -> None:
    """Removes the selected layers, or changes nothing and shows the locked-layer error if any of them is locked.

    The new active layer is the one just below the lowest deleted layer, then the one above the topmost, then the
    root.
    """
    layers = image_stack.effective_selected_layers()
    if len(layers) == 1:
        image_stack.remove_layer(layers[0])
        return
    if not all(image_stack.validate_layer_showing_errors(layer) for layer in layers):
        return
    next_active = _next_unselected(image_stack, layers[-1], layers, below=True)
    if next_active is None:
        next_active = _next_unselected(image_stack, layers[0], layers, below=False)
    if next_active is None:
        next_active = image_stack.layer_stack
    action_type = 'layer_selection_ops.delete_selected_layers'
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        for layer in layers:
            image_stack.remove_layer(layer)
        _apply_selection(image_stack, [next_active], next_active, action_type)


def selected_layers_can_move_into(image_stack: LayerStack, layer: Layer, new_parent: LayerGroup) -> bool:
    """Returns whether dragging a layer's row may drop the layers it moves into a group: refused when the group is one
    of them, or inside one."""
    for moved in moved_by_drag(image_stack, layer):
        if new_parent is moved or (isinstance(moved, LayerGroup) and moved.contains_recursive(new_parent)):
            return False
    return True


def moved_by_drag(image_stack: LayerStack, layer: Layer) -> list[Layer]:
    """Returns the layers that dragging a layer's row moves: the effective selection if the layer is selected, and
    otherwise the layer alone."""
    if image_stack.is_layer_selected(layer):
        return image_stack.effective_selected_layers()
    return [layer]


def move_selected_layers(image_stack: LayerStack, new_parent: LayerGroup, index: int) -> None:
    """Moves the selected layers, in order, to an index in a group's layer list as it is before the move. The
    selection and active layer stay as they were."""
    move_layers(image_stack, image_stack.effective_selected_layers(), new_parent, index)


def move_layers(image_stack: LayerStack, layers: list[Layer], new_parent: LayerGroup, index: int) -> None:
    """Moves layers, in stack order, to an index in a group's layer list as it is before the move.

    A list of more than one layer must be `LayerStack.effective_selected_layers`, which stays selected. `moved_by_drag`
    returns a list that qualifies."""
    if len(layers) == 1:
        layer = layers[0]
        if new_parent is layer.layer_parent:
            current_index = new_parent.get_layer_index(layer)
            assert current_index is not None
            if index > current_index:
                index -= 1
            if index == current_index:
                return
        image_stack.move_layer(layer, new_parent, index)
        return
    assert all(selected_layers_can_move_into(image_stack, layer, new_parent) for layer in layers)
    if not all(image_stack.validate_layer_showing_errors(layer, allow_lock=True) for layer in layers):
        return
    # Each layer lands just above the first layer at or after the index that isn't moving, or at the group's end:
    anchor: Optional[Layer] = next((child for child in new_parent.child_layers[index:] if child not in layers), None)
    if all(layer.layer_parent is new_parent for layer in layers):
        # Layers that already sit together just above the anchor stay put:
        children = new_parent.child_layers
        first = children.index(layers[0])
        end = first + len(layers)
        if children[first:end] == layers and (children[end] if end < len(children) else None) is anchor:
            return
    selected = image_stack.selected_layers_in_order()
    active = image_stack.active_layer
    action_type = 'layer_selection_ops.move_selected_layers'
    with image_stack.undo_stack.combining_actions(action_type):
        _restore_selection_on_undo(image_stack, action_type)
        for layer in layers:
            current_index = new_parent.get_layer_index(layer) if layer.layer_parent is new_parent else None
            if anchor is None:
                target = new_parent.count - (1 if current_index is not None else 0)
            else:
                target = new_parent.get_layer_index(anchor)
                assert target is not None
                if current_index is not None and current_index < target:
                    target -= 1
            image_stack.move_layer(layer, new_parent, target)
        _apply_selection(image_stack, selected, active, action_type)


def select_all_layers(image_stack: LayerStack) -> None:
    """Selects every layer under the root. The active layer stays active, unless it is the root."""
    layers = image_stack.layer_stack.recursive_child_layers
    if len(layers) == 0:
        return
    active = image_stack.active_layer
    image_stack.select_layers(layers, None if active is image_stack.layer_stack else active)


def extend_layer_selection(image_stack: LayerStack, offset: int) -> None:
    """Adds the layer above (offset -1) or below (offset 1) the active layer to the selection, and makes it active.
    Does nothing at either end of the stack, since the root can't join a multi-selection."""
    assert offset in (1, -1), f'Unexpected offset {offset}'
    active = image_stack.active_layer
    if active is image_stack.layer_stack:
        return
    layer = image_stack.next_layer(active) if offset == 1 else image_stack.prev_layer(active)
    if layer is None or layer is image_stack.layer_stack:
        return
    image_stack.select_layers([*image_stack.selected_layers_in_order(), layer], layer)
