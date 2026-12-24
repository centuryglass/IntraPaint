"""The layer tree: a root group, its active and selected layers, and the undoable edits that change the tree.

`ImageStack` extends it with what only the edited image needs. A stack of other layers, such as masks, extends it
directly.
"""
import datetime
import logging
import re
from contextlib import contextmanager
from typing import Optional, cast, Callable, Generator, Iterable

from PySide6.QtCore import QObject, QRect, Signal, QTimer
from PySide6.QtWidgets import QApplication

from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer, LayerParent
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.modal_utils import show_error_dialog
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack, UndoStackRef
from intrapaint.util.rich_text import rich_text_format
from intrapaint.util.shared_text import join_display_list

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.layer_stack'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


# `DEFAULT_LAYER_NAME_PATTERN` must match every name `DEFAULT_LAYER_NAME` formats:
DEFAULT_LAYER_NAME = 'layer {number}'
DEFAULT_LAYER_NAME_PATTERN = r'^layer (\d+)'
FIRST_DEFAULT_LAYER_NUMBER = 1

ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR = _tr('Locked layer "{layer_name}" would be affected, unlock the layer '
                                           'before retrying')
ERROR_MESSAGE_LOCK_CONFLICT_PLURAL = _tr('Locked layers {comma_separated_layer_names} would be affected, unlock these'
                                         ' layers before retrying.')


def layer_name_list(layers: Iterable[Layer]) -> str:
    """Returns layer names quoted and joined for a message, in the active translation's list style."""
    return join_display_list(_tr('"{layer_name}"', 'A layer name quoted in a list of layer names')
                             .format(layer_name=layer.name) for layer in layers)


ERROR_MESSAGE_LOCKED_LAYER = _tr('Unlock the layer before attempting any changes.')

ERROR_TITLE_MERGE_FAILED = _tr('Merging layers failed')

ERROR_TITLE_LOCKED_GROUP = _tr('Layer "{layer_name}" is in a locked group')
ERROR_MESSAGE_LOCKED_GROUP = _tr('Unlock the layer group before trying to change layers within the group.')

ERROR_TITLE_TOP_GROUP_CHANGE = _tr('Blocked action on main layer group')
ERROR_MESSAGE_TOP_GROUP_CHANGE = _tr('To edit the main layer group, edit its layers individually or use the options'
                                     ' under the Image menu.')

CONTENT_CHANGE_DELAY_MS = 50


class LayerStack(QObject):
    """A tree of layers under one root group, with an active layer and a layer selection."""
    content_changed = Signal()
    """Emitted after shown layer content changes, at most once per `CONTENT_CHANGE_DELAY_MS`."""
    layer_added = Signal(Layer)
    # Emitted with True when the root group gains its first layer, and with False when it loses its last one:
    has_layers_changed = Signal(bool)
    layer_removed = Signal(Layer)
    active_layer_changed = Signal(Layer)
    selected_layers_changed = Signal()
    """Emitted when the set of selected layers changes, after any `active_layer_changed` the same change causes."""
    layer_order_changed = Signal()

    def __init__(self, root_name: str, undo_stack: UndoStack) -> None:
        """Initializes the stack with an empty root group named `root_name`, recording its edits in `undo_stack`."""
        super().__init__()
        self._undo_stack_ref = UndoStackRef(undo_stack)
        self._has_layers = False
        self._content_change_signal_enabled = True
        self._last_change_timestamp = 0.0
        self._connected_layers: list[Layer] = []  # Track which layers have signals connected

        self._layer_stack = LayerGroup(root_name, undo_stack)
        self._content_change_timer = QTimer()
        self._content_change_timer.setSingleShot(True)
        self._content_change_timer.setInterval(CONTENT_CHANGE_DELAY_MS)
        # Signals of objects the stack owns connect to its bound methods, which Qt holds weakly. Qt holds a closure
        # where the garbage collector can't see it, so a closure that captures `self` keeps the stack alive.
        self._content_change_timer.timeout.connect(self.emit_content_changed)
        self._active_layer_id = self._layer_stack.id
        # IDs of the selected layers. See `selected_layers` for the rules the set follows.
        self._selected_layer_ids: set[int] = {self._active_layer_id}

        self._connect_layer(self._layer_stack)
        self._layer_stack.content_changed.connect(self._layer_stack_changed)
        self._layer_stack.visibility_changed.connect(self._layer_stack_changed)
        self._layer_stack.opacity_changed.connect(self._layer_stack_changed)
        self._layer_stack.composition_mode_changed.connect(self._layer_stack_changed)
        self._layer_stack.layer_added.connect(self._layer_added_slot)
        self._layer_stack.layer_removed.connect(self._layer_removed_slot)

    # PROPERTY DEFINITIONS:

    @property
    def undo_stack(self) -> UndoStack:
        """Returns the history this stack's edits are recorded in. Every layer in the stack records into it too."""
        return self._undo_stack_ref()

    @property
    def count(self) -> int:
        """Returns the number of layers"""
        return self._layer_stack.count

    @property
    def active_layer(self) -> Layer:
        """Returns the active layer object, or None if the image stack is empty."""
        layer = self._layer_stack.get_layer_by_id(self._active_layer_id)
        assert layer is not None, f'Active layer {self._active_layer_id} not found'
        return layer

    @active_layer.setter
    def active_layer(self, new_active_layer: Layer) -> None:
        """Updates the active layer without recording an undo step, collapsing `selected_layers` to it.

        A command that makes a layer active as part of an edit calls `activate_layer_as_undo_step` instead, so undoing
        the edit restores the previous active layer.
        """
        self._assert_in_stack(new_active_layer)
        if new_active_layer == self.active_layer:
            self._set_selected_ids({new_active_layer.id})
            return
        self.set_active_layer_without_undo(new_active_layer)

    def activate_layer_as_undo_step(self, new_active_layer: Layer) -> None:
        """Makes a layer active as an undo step, collapsing `selected_layers` to it.

        For commands that make a layer active as part of an edit, inside the edit's `combining_actions` group. Layer
        panel clicks, tools and other selection changes use the `active_layer` setter, which records nothing.
        """
        self._assert_in_stack(new_active_layer)
        last_active = self.active_layer
        if last_active == new_active_layer:
            self._set_selected_ids({new_active_layer.id})
            return

        def _set_active(layer=new_active_layer):
            self.set_active_layer_without_undo(layer)

        def _undo_set_active(layer=last_active):
            self.set_active_layer_without_undo(layer)

        self.undo_stack.commit_action(_set_active, _undo_set_active, UndoAction.ACTIVATE_LAYER)

    def _assert_in_stack(self, layer: Layer) -> None:
        """Asserts that a layer is the root or one of its descendants."""
        parent_iter: Layer = layer
        next_parent: Optional[LayerParent] = parent_iter.layer_parent
        while next_parent is not None:
            parent_iter = next_parent
            next_parent = parent_iter.layer_parent
        assert parent_iter == self._layer_stack, f'active layer {layer.name}:{layer.id} not found in layer stack.'

    @property
    def active_layer_id(self) -> int:
        """Returns the unique integer ID of the active layer."""
        return self._active_layer_id

    @active_layer_id.setter
    def active_layer_id(self, new_active_id: int) -> None:
        assert new_active_id == self._layer_stack.id or self._layer_stack.get_layer_by_id(new_active_id) is not None
        self._active_layer_id = new_active_id
        self._set_selected_ids({new_active_id})

    @property
    def selected_layers(self) -> set[Layer]:
        """Returns the layers selected in the layer panel, which bulk commands act on. Tools act on the active layer.

        - The set always holds the active layer, so it is never empty.
        - Setting the active layer any other way than `select_layers` collapses the set to the active layer.
        - Removing a layer, including by undo or redo, removes it and its descendants from the set.
        - The root is selected only alone.
        - Changing the set or the active layer is not an undo step. Undoing a command restores the selection it acted
          on.
        """
        return set(self.selected_layers_in_order())

    @property
    def selected_layer_count(self) -> int:
        """Returns the number of selected layers."""
        return len(self._selected_layer_ids)

    def is_layer_selected(self, layer: Layer) -> bool:
        """Returns whether a layer is in `selected_layers`."""
        return layer.id in self._selected_layer_ids

    def selected_layers_in_order(self) -> list[Layer]:
        """Returns `selected_layers` in stack order, top to bottom."""
        return [layer for layer in self.all_layers() if layer.id in self._selected_layer_ids]

    def effective_selected_layers(self) -> list[Layer]:
        """Returns the selected layers bulk commands act on, in stack order: every selected layer with no selected
        ancestor, so a command never acts on a layer twice."""
        effective: list[Layer] = []
        for layer in self.selected_layers_in_order():
            parent = layer.layer_parent
            while parent is not None and parent.id not in self._selected_layer_ids:
                parent = parent.layer_parent
            if parent is None:
                effective.append(layer)
        return effective

    def select_layers(self, layers: Iterable[Layer], active_layer: Optional[Layer] = None) -> None:
        """Selects a set of layers, making one of them active.

        Records no undo step. The root is dropped from a set of more than one layer.

        Parameters
        ----------
        layers: Iterable[Layer]
            The layers to select. `active_layer` joins them if missing.
        active_layer: Layer, optional
            The layer to make active. If None, the active layer stays active if it is in `layers`, and otherwise the
            topmost layer in `layers` becomes active.
        """
        layers, active_layer = self._valid_selection(layers, active_layer)
        if active_layer != self.active_layer:
            self.active_layer = active_layer
        self._set_selected_ids({layer.id for layer in layers})

    def _valid_selection(self, layers: Iterable[Layer],
                         active_layer: Optional[Layer]) -> tuple[list[Layer], Layer]:
        """Returns a selection request with the root dropped from a multi-selection, and the layer to make active."""
        selected = list(dict.fromkeys(layers))
        if active_layer is not None and active_layer not in selected:
            selected.append(active_layer)
        assert len(selected) > 0, 'The layer selection is never empty'
        for layer in selected:
            assert layer == self._layer_stack or self._layer_stack.contains_recursive(layer), \
                f'selected layer {layer.name}:{layer.id} not found in layer stack.'
        if len(selected) > 1 and self._layer_stack in selected:
            assert active_layer != self._layer_stack, 'The root is selected only alone'
            selected.remove(self._layer_stack)
        if active_layer is None:
            if self.active_layer in selected:
                active_layer = self.active_layer
            else:
                active_layer = next(layer for layer in self.all_layers() if layer in selected)
        return selected, active_layer

    def _set_selected_ids(self, layer_ids: set[int]) -> None:
        """Replaces the selected IDs, emitting `selected_layers_changed` if they changed."""
        assert self._active_layer_id in layer_ids
        if layer_ids != self._selected_layer_ids:
            self._selected_layer_ids = set(layer_ids)
            self.selected_layers_changed.emit()

    @property
    def layer_stack(self) -> LayerGroup:
        """Returns the root layer group."""
        return self._layer_stack

    @property
    def top_level_layers(self) -> list[Layer]:
        """Returns the list of all child layers at the top level."""
        return self._layer_stack.child_layers

    @property
    def layers(self):
        """Returns the list of all layers, including nested layers."""
        return [self._layer_stack, *self._layer_stack.recursive_child_layers]

    @property
    def image_layers(self) -> list[ImageLayer]:
        """Returns the list of all child image layers, including nested layers"""
        return [layer for layer in self.layers if isinstance(layer, ImageLayer)]

    @property
    def has_image(self) -> bool:
        """Returns whether any image layers are present."""
        return self._layer_stack.has_image

    @property
    def merged_layer_bounds(self) -> QRect:
        """Gets the bounding box containing all image layers."""
        return self._layer_stack.bounds

    # LAYER ACCESS / MANIPULATION FUNCTIONS:

    def get_layer_by_id(self, layer_id: Optional[int]) -> Optional[Layer]:
        """Returns a layer from the stack, or None if no matching layer was found."""
        return self._layer_stack.get_layer_by_id(layer_id)

    def create_layer_group(self,
                           layer_name: Optional[str] = None,
                           layer_parent: Optional[LayerGroup] = None,
                           layer_index: Optional[int] = None) -> LayerGroup:
        """Creates and inserts a new layer group.

        Parameters
        ----------
        layer_name: str or None, default=None
            Layer name string. If None, a placeholder name will be assigned.
        layer_parent: optional LayerStack, default = None:
            Layer group where the layer will be inserted. If None, the main layer stack will be used.
        layer_index: int or None, default = None
            Index where the layer will be inserted into the stack. If None, it will be inserted above the active layer,
            or at the last index if the active layer isn't in the same group."""
        if layer_parent is None or layer_index is None:
            layer_parent, layer_index = self.new_layer_placement(layer_parent)
        if layer_name is None:
            layer_name = self.default_new_layer_name()
        layer = LayerGroup(layer_name, self.undo_stack)

        def _create_new(group=layer, parent=layer_parent, idx=layer_index) -> None:
            self.insert_layer_without_undo(group, parent, idx)

        def _remove_new(group=layer) -> None:
            self.remove_layer_without_undo(group)

        self.undo_stack.commit_action(_create_new, _remove_new, UndoAction.CREATE_LAYER_GROUP,
                                      undone_buffers=held_buffers(layer))
        return layer

    def copy_layer(self, layer: Optional[Layer] = None) -> None:
        """Copies a layer, inserting the copy above the original.
        Parameters
        ----------
            layer: Layer | None, default=None
                The layer object to copy, or its id. If None, the active layer will be used.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer, allow_lock=True, allow_parent_lock=True):
            return
        assert layer.layer_parent is not None and layer.layer_parent.contains(layer)
        layer_parent = cast(LayerGroup, layer.layer_parent)
        layer_index = layer_parent.get_layer_index(layer)
        assert layer_index is not None
        layer_copy = layer.copy()
        layer_copy.set_name(layer.name + ' copy')

        def _add_copy(parent=layer_parent, new_layer=layer_copy, idx=layer_index):
            self.insert_layer_without_undo(new_layer, parent, idx)

        def _remove_copy(new_layer=layer_copy):
            self.remove_layer_without_undo(new_layer)

        self.undo_stack.commit_action(_add_copy, _remove_copy, UndoAction.DUPLICATE_LAYER,
                                      undone_buffers=held_buffers(layer_copy))

    def remove_layer(self, layer: Optional[Layer] = None) -> None:
        """Removes an image layer from somewhere within the stack.
        Parameters
        ----------
            layer: Layer | None, default=None
                The layer object to remove. If None, the active layer will be used.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer):
            return
        layer_parent = cast(LayerGroup, layer.layer_parent)
        assert layer_parent is not None and layer_parent.contains(layer)
        layer_index = layer_parent.get_layer_index(layer)
        assert layer_index is not None
        last_active_id = self.active_layer_id

        def _remove(removed=layer):
            self.remove_layer_without_undo(removed)

        def _undo_remove(parent=layer_parent, restored=layer, idx=layer_index, active_id=last_active_id):
            self.insert_layer_without_undo(restored, parent, idx)
            if active_id != self.active_layer_id:
                self.set_active_layer_without_undo(active_id)

        self.undo_stack.commit_action(_remove, _undo_remove, UndoAction.DELETE_LAYER,
                                      done_buffers=held_buffers(layer))

    def replace_layer(self, removed_layer: Layer, replacement_layer: Layer) -> None:
        """Removes a layer from the layer stack, replacing it with another that's not in the layer stack."""

        def _replace(to_remove: Layer, to_insert: Layer) -> None:
            assert self._layer_stack.contains_recursive(to_remove), (f'removed layer {to_remove.name} was not in the'
                                                                     f' layer stack. (layer: {to_remove})')
            assert to_insert.layer_parent is None and not self._layer_stack.contains_recursive(to_insert)
            layer_parent = to_remove.layer_parent
            assert isinstance(layer_parent, LayerGroup)
            layer_index = layer_parent.get_layer_index(to_remove)
            assert layer_index is not None
            self.insert_layer_without_undo(to_insert, layer_parent, layer_index)
            assert self._layer_stack.contains_recursive(to_insert)
            if self.active_layer == to_remove or (isinstance(to_remove, LayerGroup) and
                                                  to_remove.contains_recursive(self.active_layer)):
                self.set_active_layer_without_undo(to_insert)
            self.remove_layer_without_undo(to_remove)

        def _install_replacement(old: Layer = removed_layer, new: Layer = replacement_layer) -> None:
            _replace(old, new)

        def _revert_replacement(old: Layer = replacement_layer, new: Layer = removed_layer) -> None:
            _replace(old, new)

        self.undo_stack.commit_action(_install_replacement, _revert_replacement, UndoAction.REPLACE_LAYER,
                                      done_buffers=held_buffers(removed_layer),
                                      undone_buffers=held_buffers(replacement_layer))

    def replace_layer_with_image(self, layer: NonDestructiveLayer) -> ImageLayer:
        """Convert a non-destructive layer into an image layer, replacing it in the layer stack and returning the new
        layer."""
        assert self._layer_stack.contains_recursive(layer)
        image_layer = layer.copy_as_image_layer()
        self.replace_layer(layer, image_layer)
        return image_layer

    def offset_active_selection(self, offset: int) -> None:
        """Picks a new active layer relative to the index of the previous active layer."""
        active_layer = self.active_layer
        layer = active_layer
        while offset > 0:
            next_layer = self.next_layer(layer)
            offset -= 1
            if next_layer is None:
                break
            layer = next_layer
        while offset < 0:
            prev_layer = self.prev_layer(layer)
            offset += 1
            if prev_layer is None:
                break
            layer = prev_layer
        if layer == active_layer:
            return
        self.active_layer = layer

    def move_layer(self, layer: Layer, new_parent: LayerGroup, new_index: int) -> None:
        """Moves a layer to a specific index under a parent group."""
        if not self.validate_layer_showing_errors(layer, allow_lock=True):
            return
        assert self._layer_stack.contains_recursive(layer)
        assert self._layer_stack == new_parent or self._layer_stack.contains_recursive(new_parent)
        layer_parent = layer.layer_parent
        assert layer_parent is not None and isinstance(layer_parent, LayerGroup)
        if layer_parent == new_parent and new_index == new_parent.get_layer_index(layer):
            return
        max_idx = new_parent.count - 1 if layer_parent == new_parent else new_parent.count
        assert 0 <= new_index <= max_idx, (f'insert attempted into {new_parent.name} at {new_index}, expected 0 < i <'
                                           f' {max_idx}')
        layer_index = layer_parent.get_layer_index(layer)
        assert layer_index is not None

        def _move(moving=layer, parent=new_parent, idx=new_index):
            with self.batching_content_updates():
                if parent == moving.layer_parent:
                    parent.move_layer(moving, idx)
                    self.update_z_values()
                else:
                    is_active = layer.id == self.active_layer_id
                    self.remove_layer_without_undo(moving)
                    self.insert_layer_without_undo(moving, parent, idx)
                    if is_active:
                        self.set_active_layer_without_undo(moving)

        def _move_back(moving=layer, parent=layer_parent, idx=layer_index):
            with self.batching_content_updates():
                if parent == moving.layer_parent:
                    assert isinstance(parent, LayerGroup)
                    parent.move_layer(moving, idx)
                    self.update_z_values()
                else:
                    is_active = layer.id == self.active_layer_id
                    self.remove_layer_without_undo(moving)
                    assert isinstance(parent, LayerGroup)
                    self.insert_layer_without_undo(moving, parent, idx)
                    if is_active:
                        self.set_active_layer_without_undo(moving)

        self.undo_stack.commit_action(_move, _move_back, UndoAction.MOVE_LAYER)

    def move_layer_by_offset(self, offset: int, layer: Optional[Layer] = None) -> None:
        """Moves a layer up or down in the stack.

        - The layer will first be removed, triggering all the usual signals you would get from remove_layer.
        - The layer is then inserted at the new layer_index, triggering all the usual signals you would get from
           add_layer.
        - Layer offset is applied as if the entire layer stack is flattened, so this might move the layer into or out
          of a nested group.
        - Both operations will be combined in the undo stack into a single operation.

        Parameters
        ----------
            offset: int
                The amount the layer index should change.
            layer: ImageLayer | None, default=None
                The layer object to copy. If None, the active layer will be used, and the method will fail
                silently if no layer is active.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer, allow_lock=True):
            return
        assert layer.layer_parent is not None and layer.layer_parent.contains(layer)
        assert offset in (1, -1), f'Unexpected offset {offset}'
        if offset == 1:
            new_parent, new_index = self._next_insert_index(layer)
        else:  # -1
            new_parent, new_index = self._prev_insert_index(layer)
        self.move_layer(layer, new_parent, new_index)

    def default_new_layer_name(self) -> str:
        """Returns "layer N", numbered one past the highest default-named layer, starting at
        `FIRST_DEFAULT_LAYER_NUMBER`."""
        next_number = FIRST_DEFAULT_LAYER_NUMBER
        for layer in self.all_layers():
            match = re.match(DEFAULT_LAYER_NAME_PATTERN, layer.name)
            if match:
                next_number = max(next_number, int(match.group(1)) + 1)
        return DEFAULT_LAYER_NAME.format(number=next_number)

    def new_layer_placement(self, layer_parent: Optional[LayerGroup] = None) -> tuple[LayerGroup, int]:
        """Default layer placement:
        1. If no parent is provided, use the active layer if it is a layer group, otherwise use the active layer's
           parent
        2. Within the parent, insert above the active layer if it is under the same parent, otherwise at the start
           of the list.
        3. If the parent is locked, move the new layer up until an unlocked parent is found.
        """
        layer_index: Optional[int] = 0
        if layer_parent is None:
            active_layer = self.active_layer
            if isinstance(active_layer, LayerGroup):
                layer_parent = active_layer
                index_layer: Optional[Layer] = None
            else:
                next_parent = active_layer.layer_parent
                assert next_parent is None or isinstance(next_parent, LayerGroup)
                layer_parent = next_parent
                index_layer = active_layer
            while layer_parent is not None and layer_parent.locked:
                index_layer = layer_parent
                next_parent = layer_parent.layer_parent
                assert next_parent is None or isinstance(next_parent, LayerGroup)
                layer_parent = next_parent
            assert layer_parent is not None, 'root layer stack was locked or layer stack was broken'
            if index_layer is not None:
                layer_index = layer_parent.get_layer_index(index_layer)
        assert layer_index is not None
        assert layer_parent is not None
        return layer_parent, layer_index

    # UNDO-FREE PRIMITIVES:

    def insert_layer_without_undo(self, layer: Layer, parent: LayerParent, index: int):
        """Inserts a layer into the stack. It records no undo step, so the caller runs it inside the do and undo
        functions of an `UndoStack.commit_action`."""
        assert layer is not None and layer.layer_parent is None and not self._layer_stack.contains_recursive(layer)
        assert parent is not None and (parent == self._layer_stack or self._layer_stack.contains_recursive(parent))
        layer.z_value = parent.z_value - (index + 1)
        parent.insert_layer(layer, index)
        self._connect_layer(layer)
        self.update_z_values()
        if self._layer_stack.count == 1:
            if self._active_layer_id is self._layer_stack.id:
                self._active_layer_id = layer.id
                self.active_layer_changed.emit(layer)
                self._set_selected_ids({layer.id})
        if layer.shown and not layer.empty:
            self._last_change_timestamp = datetime.datetime.now().timestamp()
            self._schedule_content_changed()

    def remove_layer_without_undo(self, layer: Layer) -> None:
        """Removes a layer from the stack and emits the required layer stack signals.

        It records no undo step, so the caller runs it inside the do and undo functions of an
        `UndoStack.commit_action`."""
        assert layer is not None
        layer_parent = layer.layer_parent
        assert layer_parent is not None
        assert layer_parent.contains(layer)
        self._disconnect_layer(layer)
        active_layer = self.active_layer
        # Removing a group that contains the active layer also removes the active layer:
        if active_layer == layer or (isinstance(layer, LayerGroup) and layer.contains_recursive(active_layer)):
            next_active_layer = self.next_layer(layer)
            if isinstance(layer, LayerGroup):
                while next_active_layer is not None and layer.contains_recursive(next_active_layer):
                    next_active_layer = self.next_layer(next_active_layer)
            if next_active_layer is None:
                next_active_layer = self.prev_layer(layer)
                if isinstance(layer, LayerGroup):
                    while next_active_layer is not None and layer.contains_recursive(next_active_layer):
                        next_active_layer = self.prev_layer(next_active_layer)
            if next_active_layer is None or (next_active_layer == layer or not
                    self._layer_stack.contains_recursive(next_active_layer)):
                next_active_id = self._layer_stack.id
            else:
                next_active_id = next_active_layer.id
        else:
            next_active_id = self.active_layer_id
        if next_active_id != self.active_layer_id:
            self.set_active_layer_without_undo(next_active_id)
        layer_parent.remove_layer(layer)
        removed_ids = {layer.id}
        if isinstance(layer, LayerGroup):
            removed_ids.update(child.id for child in layer.recursive_child_layers)
        self._set_selected_ids(self._selected_layer_ids - removed_ids)
        self.update_z_values()
        if layer.shown and not layer.empty:
            self._last_change_timestamp = datetime.datetime.now().timestamp()
            self._schedule_content_changed()

    def set_active_layer_without_undo(self, new_active_layer: Layer | int) -> None:
        """Makes a layer active. It records no undo step, so the caller runs it inside the do and undo functions of
        an `UndoStack.commit_action`."""
        if isinstance(new_active_layer, Layer):
            layer = new_active_layer
            layer_id = new_active_layer.id
        else:
            assert isinstance(new_active_layer, int)
            layer_id = new_active_layer
            if layer_id == self._layer_stack.id:
                layer = self._layer_stack
            else:
                layer_from_id = self._layer_stack.get_layer_by_id(layer_id)
                assert layer_from_id is not None
                layer = layer_from_id
        if layer == self.active_layer:
            return
        self._active_layer_id = layer_id
        # The selection collapses first, so `active_layer_changed` slots never see the new layer unselected:
        self._selected_layer_ids = {layer_id}
        self.active_layer_changed.emit(layer)
        self.selected_layers_changed.emit()

    def update_z_values(self) -> None:
        """Reassigns every layer's z-value from its position in the flattened stack."""
        changed_values = False
        visible_changes = False
        flattened_stack = self.all_layers()
        for i, layer in enumerate(flattened_stack):
            if layer.z_value != -i:
                changed_values = True
                start = min(-layer.z_value, i)
                end = max(-layer.z_value, i)
                if any(not offset_layer.empty for offset_layer in flattened_stack[start:end]):
                    visible_changes = True
                layer.z_value = -i
        if changed_values:
            self.layer_order_changed.emit()
        if visible_changes:
            self._last_change_timestamp = datetime.datetime.now().timestamp()
            self._schedule_content_changed()

    # LAYER TRAVERSAL:

    def all_layers(self) -> list[Layer]:
        """Returns every layer within the stack."""
        return [self._layer_stack, *self._layer_stack.recursive_child_layers]

    def _next_insert_index(self, layer: Layer) -> tuple[LayerParent, int]:
        assert layer is not None and self._layer_stack.contains_recursive(layer)
        parent = layer.layer_parent
        assert parent is not None
        current_index = parent.get_layer_index(layer)
        assert current_index is not None
        if current_index == (parent.count - 1):
            outer_parent = parent.layer_parent
            if outer_parent is None:
                return parent, current_index
            parent_index = outer_parent.get_layer_index(parent)
            assert parent_index is not None
            return outer_parent, parent_index + 1
        next_layer = parent.get_layer_by_index(current_index + 1)
        if isinstance(next_layer, LayerGroup) and not (next_layer.locked or next_layer.parent_locked):
            return next_layer, 0
        return parent, current_index + 1

    def next_layer(self, layer: Layer) -> Optional[Layer]:
        """Given a layer in the stack, return the layer directly below it, or None if it's the bottom layer.

        For the root layer group, this is its topmost child, or None if it's empty."""
        assert layer is not None and (layer == self._layer_stack or self._layer_stack.contains_recursive(layer))
        if isinstance(layer, LayerGroup) and layer.count > 0:
            return layer.get_layer_by_index(0)
        if layer == self._layer_stack:
            return None
        parent = cast(LayerGroup, layer.layer_parent)
        current_index = parent.get_layer_index(layer)
        assert current_index is not None
        while current_index == (parent.count - 1):
            outer_parent = cast(LayerGroup, parent.layer_parent)
            if outer_parent is None:
                return None
            current_index = outer_parent.get_layer_index(parent)
            assert current_index is not None
            parent = outer_parent
        return parent.get_layer_by_index(current_index + 1)

    def prev_layer(self, layer: Layer) -> Optional[Layer]:
        """Given a layer in the stack, return the layer directly above it, or None if it's the top layer.

        The root layer group has nothing above it, so it returns None."""
        if layer == self._layer_stack:
            return None
        assert layer is not None and layer.layer_parent is not None and self._layer_stack.contains_recursive(layer)
        parent = cast(LayerGroup, layer.layer_parent)
        current_index = parent.get_layer_index(layer)
        assert current_index is not None
        if current_index == 0:
            return parent
        prev_layer = parent.get_layer_by_index(current_index - 1)
        while isinstance(prev_layer, LayerGroup) and prev_layer.count > 0:
            prev_layer = prev_layer.get_layer_by_index(prev_layer.count - 1)
        return prev_layer

    def _prev_insert_index(self, layer: Layer) -> tuple[LayerGroup, int]:
        assert layer is not None and layer.layer_parent is not None and self._layer_stack.contains_recursive(layer)
        parent = cast(LayerGroup, layer.layer_parent)
        current_index = parent.get_layer_index(layer)
        assert current_index is not None
        if current_index == 0:
            outer_parent = cast(LayerGroup, parent.layer_parent)
            if outer_parent is None:
                return parent, current_index
            parent_index = outer_parent.get_layer_index(parent)
            assert parent_index is not None
            return outer_parent, parent_index
        last_layer = parent.get_layer_by_index(current_index - 1)
        if isinstance(last_layer, LayerGroup) and not (last_layer.locked or last_layer.parent_locked):
            return last_layer, last_layer.count
        return parent, current_index - 1

    # CONTENT CHANGE SIGNALS:

    def emit_content_changed(self) -> None:
        """Emits `content_changed`. Does nothing inside a `batching_content_updates` block, whose exit emits once."""
        if self._content_change_signal_enabled:
            self.content_changed.emit()

    def flush_content_changed(self) -> None:
        """Emits a scheduled `content_changed` now, without waiting on the event loop."""
        if self._content_change_timer.isActive():
            self._content_change_timer.stop()
            self.emit_content_changed()

    @contextmanager
    def batching_content_updates(self) -> Generator[None, None, None]:
        """Combines content change signals within a contextmanager block.

        Nested blocks defer to the outermost one, which emits a single signal when it exits, even on an exception."""
        if not self._content_change_signal_enabled:
            yield
            return
        self._content_change_signal_enabled = False
        try:
            yield
        finally:
            self._content_change_signal_enabled = True
            self.emit_content_changed()

    def _schedule_content_changed(self) -> None:
        if not self._content_change_timer.isActive():
            self._content_change_timer.start()

    def _layer_content_change_slot(self, layer: Layer, _=None) -> None:
        if layer.shown and (layer == self._layer_stack or self._layer_stack.contains_recursive(layer)):
            if layer.content_change_timestamp > self._last_change_timestamp:
                self._last_change_timestamp = layer.content_change_timestamp
                self._schedule_content_changed()

    def _layer_stack_changed(self, *_args) -> None:
        """Schedules `content_changed` after the root group's content or display properties change."""
        self._schedule_content_changed()

    def _connect_layer(self, layer: Layer) -> None:
        assert layer == self._layer_stack or self._layer_stack.contains_recursive(layer), (f'layer {layer.name}:'
                                                                                           f'{layer.id} is not in the'
                                                                                           ' layer stack.')
        if layer not in self._connected_layers:
            self._connected_layers.append(layer)
            layer.content_changed.connect(self._layer_content_change_slot)
            if isinstance(layer, LayerGroup):
                for child_layer in layer.recursive_child_layers:
                    self._connect_layer(child_layer)

    def _disconnect_layer(self, layer: Layer) -> None:
        if layer in self._connected_layers:
            layer.content_changed.disconnect(self._layer_content_change_slot)
            self._connected_layers.remove(layer)
            if isinstance(layer, LayerGroup):
                for child_layer in layer.recursive_child_layers:
                    self._disconnect_layer(child_layer)

    def _layer_added_slot(self, layer: Layer) -> None:
        self._update_has_layers()
        self._connect_layer(layer)
        self.layer_added.emit(layer)

    def _layer_removed_slot(self, layer: Layer) -> None:
        self._update_has_layers()
        self._disconnect_layer(layer)
        self.layer_removed.emit(layer)

    def _update_has_layers(self) -> None:
        """Emits `has_layers_changed` if the root group gained its first layer or lost its last one.

        The root group's signals call this, so it also sees layers that `LayerGroup.restore_state` adds or removes.
        """
        has_layers = self._layer_stack.count > 0
        if has_layers != self._has_layers:
            self._has_layers = has_layers
            self.has_layers_changed.emit(has_layers)

    # LOCK VALIDATION:

    def confirm_no_locked_layers(self, error_title: Optional[str] = None,
                                 locked_layer_validator: Optional[Callable[[Layer], bool]] = None) -> bool:
        """Check if any locked layers across the entire layer stack might interfere with an operation, optionally
           showing an error dialog if issues are discovered."""
        interfering_locked_layers = []

        for tested_layer in self.all_layers():
            if not (tested_layer.locked or tested_layer.parent_locked) or (locked_layer_validator is not None
                                                                           and locked_layer_validator(tested_layer)):
                continue
            interfering_locked_layers.append(tested_layer)
        if len(interfering_locked_layers) > 0 and error_title is not None:
            if len(interfering_locked_layers) > 1:
                layer_names = layer_name_list(interfering_locked_layers)
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_PLURAL,
                                                 comma_separated_layer_names=layer_names)
            else:
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR,
                                                 layer_name=interfering_locked_layers[0].name)
            show_error_dialog(None, error_title, error_message)
        return len(interfering_locked_layers) == 0

    def validate_layer_showing_errors(self, layer: Layer, allow_lock=False, allow_parent_lock=False,
                                      allow_layer_stack=False) -> bool:
        """Return whether a change is appropriate for a given layer, and if not, show a relevant error dialog."""
        assert layer == self._layer_stack or self._layer_stack.contains_recursive(layer)
        if not allow_layer_stack and layer == self._layer_stack:
            show_error_dialog(None, ERROR_TITLE_TOP_GROUP_CHANGE, ERROR_MESSAGE_TOP_GROUP_CHANGE)
            return False
        if not allow_lock and layer.locked:
            show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_LOCKED_LAYER, signal=True)
            return False
        if not allow_parent_lock and layer.parent_locked:
            show_error_dialog(None, ERROR_TITLE_LOCKED_GROUP.format(layer_name=layer.name),
                              ERROR_MESSAGE_LOCKED_GROUP, signal=True)
            return False
        return True
