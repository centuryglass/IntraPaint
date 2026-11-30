"""Manages an edited image composed of multiple layers."""
import datetime
import logging
import os
import re
from contextlib import contextmanager
from enum import Enum
from typing import Optional, cast, Callable, TypeAlias, Generator, Iterable

import numpy as np
from PIL import Image
from PySide6.QtCore import QObject, QSize, QPoint, QRect, Signal, QTimer, QRectF, QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap, QImage, QTransform, QPolygonF, QColor, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

from src.config.application_config import AppConfig
from src.config.cache import Cache
from src.image.composite_mode import CompositeMode
from src.image.layers.image_layer import ImageLayer
from src.image.layers.layer import Layer, LayerParent
from src.image.layers.layer_group import LayerGroup
from src.image.layers.layer_resize_mode import LayerResizeMode
from src.image.layers.selection_layer import SelectionLayer
from src.image.layers.non_destructive_layer import NonDestructiveLayer
from src.image.layers.text_layer import TextLayer
from src.image.layers.transform_layer import TransformLayer
from src.image.ora_foreign_data import OraForeignDocumentData
from src.image.text_rect import TextRect
from src.ui.modal.modal_utils import show_error_dialog, show_warning_dialog, request_confirmation
from src.undo_stack import UndoStack, UndoStackRef
from src.util.rich_text import escape_rich_text, rich_text_format
from src.util.visual.geometry_utils import adjusted_placement_in_bounds, map_rect_precise, \
    transform_needs_smooth_sampling
from src.util.visual.image_utils import create_transparent_image, image_content_bounds, \
    image_is_fully_transparent, image_data_as_numpy_8bit, image_data_as_numpy_8bit_readonly, ARGB32_ALPHA, ARGB32_COLOR
from src.util.visual.pil_image_utils import pil_image_to_qimage

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.image_stack'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


NEW_IMAGE_LAYER_GROUP_NAME = _tr('new image')
ACTION_NAME_MERGE_LAYERS = _tr('merge layers')
ACTION_NAME_MERGE_VISIBLE = _tr('merge visible layers')
ACTION_NAME_LAYER_TO_IMAGE_SIZE = _tr('resize layer to image')
ACTION_NAME_CLEAR_SELECTED = _tr('cut/clear selection')
ACTION_NAME_FILL_SELECTION = _tr('fill selection')
ACTION_NAME_STROKE_SELECTION = _tr('stroke selection')
ACTION_NAME_RESIZE_IMAGE_CANVAS = _tr('resize image canvas')
ACTION_NAME_CROP_LAYER_TO_SELECTION = _tr('crop layer to selection')
MERGED_LAYER_NAME = _tr('Merged')
# Alpha values tried either side of the estimate when flattening over partially transparent content:
FLATTEN_ALPHA_SEARCH = 4
FLATTEN_NEAR_OPAQUE_ALPHA = 250
PASTE_LAYER_NAME = _tr('Paste layer')

# `DEFAULT_LAYER_NAME_PATTERN` must match every name `DEFAULT_LAYER_NAME` formats:
DEFAULT_LAYER_NAME = 'layer {number}'
DEFAULT_LAYER_NAME_PATTERN = r'^layer (\d+)'
FIRST_DEFAULT_LAYER_NUMBER = 1

ERROR_TITLE_RESIZE_FAILED = _tr('Resizing image canvas failed')
ERROR_TITLE_IMAGE_SCALE_FAILED = _tr('Image scaling failed')
ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR = _tr('Locked layer {layer_name} would be affected, unlock the layer '
                                           'before retrying')
ERROR_MESSAGE_LOCK_CONFLICT_PLURAL = _tr('Locked layers {comma_separated_layer_names} would be affected, unlock these'
                                         ' layers before retrying.')

ERROR_TITLE_CROP_FAILED = _tr('Crop to selection bounds failed')
ERROR_MESSAGE_CROP_FAILED_NO_SELECTION = _tr('Nothing is selected, select an area in the image first.')
ERROR_MESSAGE_CROP_FAILED_NO_OVERLAP = _tr('The selection does not cover any part of the layer.')
ERROR_MESSAGE_CROP_FAILED_FULLY_CONTAINED = _tr('The selection does not cut out any part of the layer.')
ERROR_MESSAGE_CROP_FAILED_MULTI = _tr('All selected layers are either fully covered by the selection or do not '
                                      'intersect with it at all.')

ERROR_TITLE_LOCKED_LAYER = _tr('Error: tried to change a locked layer')
ERROR_MESSAGE_LOCKED_LAYER = _tr('Unlock the layer before attempting any changes.')

ERROR_TITLE_MERGE_FAILED = _tr('Merging layers failed')
ERROR_MESSAGE_HIDDEN_LAYER_MERGE = _tr('Only visible layers can be merged.')
ERROR_TITLE_FLATTEN_FAILED = _tr('Flattening layer failed')
ERROR_MESSAGE_HIDDEN_LAYER_FLATTEN = _tr('Only visible layers can be flattened.')
ERROR_MESSAGE_GROUP_MERGE_BLOCKED = _tr('The layer below is a layer group, flatten the group into a single image layer'
                                        ' first.')

ERROR_TITLE_LOCKED_GROUP = _tr('Layer "{layer_name}" is in a locked group')
ERROR_MESSAGE_LOCKED_GROUP = _tr('Unlock the layer group before trying to change layers within the group.')

ERROR_TITLE_TOP_GROUP_CHANGE = _tr('Blocked action on main layer group')
ERROR_MESSAGE_TOP_GROUP_CHANGE = _tr('To edit the main layer group, edit its layers individually or use the options'
                                     ' under the Image menu.')

WARNING_TITLE_CROP_DELETED_LAYERS = _tr('Warning: cropping deleted layer(s)')
WARNING_MESSAGE_CROP_DELETED_LAYERS = _tr('<p>Cropping the image deleted the following layers:</p><ul>'
                                          '{layer_names}</ul>')
WARNING_TITLE_HIDDEN_LAYERS_LOST = _tr('Hidden layers will be deleted')
WARNING_MESSAGE_HIDDEN_LAYERS_LOST = _tr(
    'Merging will delete the following hidden layers: {layer_names}. Continue?')

RenderAdjustFn: TypeAlias = Callable[[int, QImage, QRect, QPainter], Optional[QImage]]

RENDER_DELAY_MS = 50
SELECTION_UPDATE_DELAY_MS = 50


class StrokePosition(Enum):
    """Where `ImageStack.stroke_selection` draws its outline relative to the selection edge.

    Values are the strings `Cache.STROKE_SELECTION_POSITION` stores.
    """
    INSIDE = 'inside'
    CENTER = 'center'
    OUTSIDE = 'outside'


class ImageStack(QObject):
    """Manages an edited image composed of multiple layers."""
    generation_area_bounds_changed = Signal(QRect)
    content_changed = Signal()
    size_changed = Signal(QSize)
    document_changed = Signal()
    """Emitted after `load_image` or `load_layer_stack` replaces the document, even at the same size.

    State that belongs to one document, outside the image stack, clears itself here."""
    layer_added = Signal(Layer)
    # Emitted with True when the root group gains its first layer, and with False when it loses its last one:
    has_layers_changed = Signal(bool)
    layer_removed = Signal(Layer)
    active_layer_changed = Signal(Layer)
    selected_layers_changed = Signal()
    """Emitted when the set of selected layers changes, after any `active_layer_changed` the same change causes."""
    layer_order_changed = Signal()

    def __init__(self,
                 image_size: QSize,
                 generation_area_size: QSize,
                 min_generation_area_size: QSize,
                 max_generation_area_size: QSize,
                 undo_stack: UndoStack) -> None:
        """Initializes the image stack with an empty initial layer, recording its edits in `undo_stack`."""
        super().__init__()
        self._undo_stack_ref = UndoStackRef(undo_stack)
        self._has_layers = False
        self._size = image_size
        # Another program's data from the loaded .ora file. Only `open_raster` uses it, and every load clears it.
        self.ora_foreign_data: Optional[OraForeignDocumentData] = None
        self._min_generation_area_size = min_generation_area_size
        self._max_generation_area_size = max_generation_area_size
        self._generation_area = QRect(0, 0, generation_area_size.width(), generation_area_size.height())
        self._copy_buffer: Optional[QImage] = None
        self._copy_buffer_transform: Optional[QTransform] = None
        # Opacity and mode for the pasted layer. Group copies hold rendered pixels, so theirs are already applied.
        self._copy_buffer_layer_properties: tuple[float, CompositeMode] = (1.0, CompositeMode.NORMAL)
        self._content_change_signal_enabled = True
        self.generation_area = self._generation_area
        self._last_change_timestamp = 0.0
        self._connected_layers: list[Layer] = []  # Track which layers have signals connected

        def _update_gen_area_size(size: QSize) -> None:
            if size != self._generation_area.size():
                self.generation_area = QRect(self._generation_area.topLeft(), size)

        Cache().connect(self, Cache.EDIT_SIZE, _update_gen_area_size)

        self._layer_stack = LayerGroup(NEW_IMAGE_LAYER_GROUP_NAME, undo_stack)
        self._render_timer = QTimer()
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_DELAY_MS)
        self._render_timer.timeout.connect(self.emit_content_changed)
        self._active_layer_id = self._layer_stack.id
        # IDs of the selected layers. See `selected_layers` for the rules the set follows.
        self._selected_layer_ids: set[int] = {self._active_layer_id}

        # Create selection layer:
        self._selection_layer = SelectionLayer(image_size, self.generation_area_bounds_changed, undo_stack)
        self._selection_layer.update_generation_area(self._generation_area)

        self._selection_update_timer = QTimer()
        self._selection_update_timer.setInterval(SELECTION_UPDATE_DELAY_MS)
        self._selection_update_timer.setSingleShot(True)
        # Signals of objects the stack owns connect to its bound methods, which Qt holds weakly. Qt holds a closure
        # where the garbage collector can't see it, so a closure that captures `self` keeps the stack alive.
        self._selection_update_timer.timeout.connect(self._refresh_selection_bounds)

        # Layer stack update handling:
        def _set_name(name: str) -> None:
            self._layer_stack.set_name(os.path.basename(name))

        Cache().connect(self._layer_stack, Cache.LAST_FILE_PATH, _set_name)
        self._connect_layer(self._layer_stack)

        self._layer_stack.content_changed.connect(self._layer_stack_changed)
        self._layer_stack.visibility_changed.connect(self._layer_stack_changed)
        self._layer_stack.opacity_changed.connect(self._layer_stack_changed)
        self._layer_stack.composition_mode_changed.connect(self._layer_stack_changed)
        self._layer_stack.layer_added.connect(self._layer_added_slot)
        self._layer_stack.layer_removed.connect(self._layer_removed_slot)

        # Selection update handling:

        self._selection_layer.content_changed.connect(self._selection_layer_updated)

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

        self.undo_stack.commit_action(_set_active, _undo_set_active, 'ImageStack.active_layer')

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
    def text_layers(self) -> list[TextLayer]:
        """Returns the list of all child text layers, including nested layers"""
        return [layer for layer in self.layers if isinstance(layer, TextLayer)]

    @property
    def non_destructive_layers(self) -> list[NonDestructiveLayer]:
        """Returns the list of all child non-destructive layers, including nested layers"""
        return [layer for layer in self.layers if isinstance(layer, NonDestructiveLayer)]

    @property
    def selection_layer(self) -> SelectionLayer:
        """Returns the unique SelectionLayer used for highlighting image regions."""
        return self._selection_layer

    @property
    def has_image(self) -> bool:
        """Returns whether any image layers are present."""
        return self._layer_stack.has_image

    @property
    def bounds(self) -> QRect:
        """Gets image geometry as a QRect. Image position will always be 0,0, so this is mostly a convenience function
           for assorted rectangle calculations."""
        return QRect(QPoint(0, 0), self._size)

    @property
    def merged_layer_bounds(self) -> QRect:
        """Gets the bounding box containing all image layers."""
        return self._layer_stack.bounds

    @property
    def size(self) -> QSize:
        """Gets the size of the edited image."""
        return QSize(self._size.width(), self._size.height())

    @size.setter
    def size(self, new_size) -> None:
        """Updates the full image size, scaling the mask layer."""
        assert isinstance(new_size, QSize)
        if new_size == self._size:
            return
        self._size = QSize(new_size)
        # Re-apply bounds to make sure they still fit:
        if not QRect(QPoint(0, 0), new_size).contains(self._generation_area):
            self.set_generation_area_without_undo(self._generation_area)
        self.size_changed.emit(self.size)

    @property
    def width(self) -> int:
        """Gets the width of the edited image."""
        return self._size.width()

    @property
    def height(self) -> int:
        """Gets the height of the edited image."""
        return self._size.height()

    @property
    def min_generation_area_size(self) -> QSize:
        """Gets the minimum size allowed for the selected editing region."""
        return self._min_generation_area_size

    @min_generation_area_size.setter
    def min_generation_area_size(self, new_min: QSize):
        """Sets the minimum size allowed for the selected editing region."""
        assert isinstance(new_min, QSize)
        self._min_generation_area_size = new_min
        if new_min.width() > self._generation_area.width() or new_min.height() > self._generation_area.height():
            self.set_generation_area_without_undo(self._generation_area)

    @property
    def max_generation_area_size(self) -> QSize:
        """Gets the maximum size allowed for the selected editing region."""
        return self._max_generation_area_size

    @max_generation_area_size.setter
    def max_generation_area_size(self, new_max: QSize):
        """Sets the maximum size allowed for the selected editing region."""
        assert isinstance(new_max, QSize)
        self._max_generation_area_size = new_max
        if new_max.width() < self._generation_area.width() or new_max.height() < self._generation_area.height():
            self.set_generation_area_without_undo(self._generation_area)

    @property
    def generation_area(self) -> QRect:
        """Returns the bounds of the generation area within the image."""
        return QRect(self._generation_area.topLeft(), self._generation_area.size())

    @generation_area.setter
    def generation_area(self, bounds_rect: QRect) -> None:
        """
        Updates the bounds of the generation area within the image. If `bounds_rect` exceeds the maximum  size
        or doesn't fit fully within the image bounds, the closest valid region will be selected.
        """
        self.set_generation_area(bounds_rect)

    def set_generation_area(self, bounds_rect: QRect) -> None:
        """Updates the bounds of the generation area, adjusted to fit like the `generation_area` setter.

        Consecutive changes inside an open undo group, like a drag bracketed by `UndoStack.begin_gesture`, coalesce into
        one undo step.
        """
        assert isinstance(bounds_rect, QRect)
        bounds_rect = self._get_closest_valid_generation_area(bounds_rect)
        if bounds_rect != self._generation_area:
            last_bounds = self._generation_area

            def update_fn(next_bounds: QRect) -> None:
                """Apply an arbitrary generation area change."""
                if self._generation_area != next_bounds:
                    self._generation_area = next_bounds
                    self.generation_area_bounds_changed.emit(next_bounds)
                    if next_bounds.size() != Cache().get(Cache.EDIT_SIZE):
                        Cache().set(Cache.EDIT_SIZE, QSize(self._generation_area.size()))

            action_type = 'ImageStack.generation_area'
            self.undo_stack.commit_action(lambda: update_fn(bounds_rect),
                                      lambda: update_fn(last_bounds),
                                      action_type, merge_target=self)

    # IMAGE ACCESS / MANIPULATION FUNCTIONS:

    def resize_canvas(self, new_size: QSize, x_offset: int, y_offset: int,
                      resize_mode: Optional[LayerResizeMode] = None,
                      crop_layers: Optional[bool] = None) -> None:
        """
        Changes image size, possibly resizing, translating, or cropping layers to match.

        Parameters
        ----------
        new_size: QSize
            New layer size in pixels.
        x_offset: int
            X offset where existing image content will be placed in the adjusted image
        y_offset: int
            Y offset where existing image content will be placed in the adjusted layer
        resize_mode: LayerResizeMode, optional, default=None
            Sets which layers will be expanded to the new image bounds. If None, the value stored in
            Cache.CANVAS_RESIZE_LAYER_MODE is used.
        crop_layers: bool, optional, default=None
            Sets whether layers should be cropped to fit the new bounds. if None, the value stored in
            Cache.CANVAS_RESIZE_CROP_LAYERS is used.
        """
        assert isinstance(new_size, QSize)
        last_size = self.size
        selection_state = self.selection_layer.save_state()
        transform = QTransform.fromTranslate(x_offset, y_offset)
        canvas_image_bounds = QRect(QPoint(), new_size)
        expand_mode = resize_mode if resize_mode is not None \
            else LayerResizeMode.get_from_text(Cache().get(Cache.CANVAS_RESIZE_LAYER_MODE))
        should_crop_layers = crop_layers if crop_layers is not None else Cache().get(Cache.CANVAS_RESIZE_CROP_LAYERS)

        intersect_bounds = canvas_image_bounds.translated(-x_offset, -y_offset)
        interfering_locked_layers = []
        affected_layers = []

        # Exit with an appropriate error message if the resize would need to crop a locked layer:

        def _layer_within_bounds(locked_layer) -> bool:
            if isinstance(locked_layer, LayerGroup):
                return True
            if isinstance(locked_layer, TransformLayer):
                locked_layer_bounds = locked_layer.transformed_bounds
            else:
                locked_layer_bounds = locked_layer.bounds
            return intersect_bounds.contains(locked_layer_bounds)

        if should_crop_layers and not self.confirm_no_locked_layers(ERROR_TITLE_RESIZE_FAILED, _layer_within_bounds):
            return

        for tested_layer in self.all_layers():
            if not isinstance(tested_layer, NonDestructiveLayer):
                continue
            layer_bounds = tested_layer.transformed_bounds
            if not intersect_bounds.contains(layer_bounds):
                if tested_layer.locked or tested_layer.parent_locked:
                    interfering_locked_layers.append(tested_layer)
                affected_layers.append(tested_layer)
        with self.undo_stack.combining_actions('ImageStack.resize_canvas'):
            if len(affected_layers) > 0:
                layer_names = [layer.name for layer in affected_layers]
                if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names,
                                                                             ACTION_NAME_RESIZE_IMAGE_CANVAS):
                    return
                for non_destructive_layer in affected_layers:
                    self.replace_layer_with_image(non_destructive_layer)

            layer_state = self._layer_stack.save_state()

            def _resize(bounds=canvas_image_bounds, translate=transform):
                with self.batching_content_updates():
                    self.size = bounds.size()
                    self.selection_layer.set_transform(self.selection_layer.transform * translate)
                    moved_pins = [translate.map(pin) for pin in self.selection_layer.context_pins]
                    self.selection_layer.set_context_pins([pin for pin in moved_pins if bounds.contains(pin)], False)
                    deleted_layer_names = []
                    mapped_bounds = self.selection_layer.map_rect_from_image(bounds)
                    self.selection_layer.adjust_local_bounds(mapped_bounds, False)
                    for layer in self.image_layers:
                        with layer.with_alpha_lock_disabled(), layer.with_lock_disabled():
                            if expand_mode == LayerResizeMode.FULL_IMAGE_LAYERS_ONLY:
                                transformed_bounds = layer.transformed_bounds
                                expand_bounds = transformed_bounds.topLeft() == QPoint(0, 0) \
                                        and transformed_bounds.size() == last_size
                            else:
                                expand_bounds = expand_mode == LayerResizeMode.RESIZE_ALL
                            layer.set_transform(layer.transform * translate)
                            if layer.locked or layer.parent_locked:
                                continue
                            if transform_needs_smooth_sampling(layer.transform):
                                # Expanding a smoothly sampled layer either softens its edge pixels or bakes in its
                                # transformation, so it keeps its bounds.
                                expand_bounds = False
                                # Flatten the transformation when the cropped canvas would cut off part of the layer:
                                if should_crop_layers:
                                    layer_transform_poly = layer.transform.map(QRectF(layer.bounds))
                                    assert isinstance(layer_transform_poly, QPolygonF)
                                    if not bounds.contains(layer_transform_poly.boundingRect().toAlignedRect()):
                                        layer.apply_transform()
                            new_bounds = layer.transformed_bounds
                            final_bounds = QRect(new_bounds)
                            if expand_bounds:
                                final_bounds = final_bounds.united(bounds)
                            if should_crop_layers:
                                final_bounds = final_bounds.intersected(bounds)
                            if final_bounds.isEmpty():
                                deleted_layer_names.append(layer.name)
                                self.remove_layer_without_undo(layer)
                            elif final_bounds != new_bounds:
                                mapped_bounds = layer.map_rect_from_image(final_bounds)
                                layer.adjust_local_bounds(mapped_bounds, False)
                    for layer in self.non_destructive_layers:
                        with layer.with_lock_disabled():
                            layer.set_transform(layer.transform * translate)

                    if len(deleted_layer_names) > 0:
                        warning_message = WARNING_MESSAGE_CROP_DELETED_LAYERS.format(
                            layer_names=''.join(f'<li>{escape_rich_text(name)}</li>' for name in deleted_layer_names))
                        show_warning_dialog(None, WARNING_TITLE_CROP_DELETED_LAYERS, warning_message,
                                            AppConfig.WARN_WHEN_CROP_DELETES_LAYERS)

            def _undo_resize(size=last_size, sel_state=selection_state, stack_state=layer_state):
                with self.batching_content_updates():
                    self.size = size
                    self._layer_stack.restore_state(stack_state)
                    # restore_state reinserts deleted layers without updating z-values.
                    self.update_z_values()
                    self._selection_layer.restore_state(sel_state)

            self.undo_stack.commit_action(_resize, _undo_resize, 'ImageStack.resize_canvas')

    def flip_image(self, horizontal: bool) -> None:
        """Mirrors the whole image horizontally or vertically, as one undo step. See `transform_image`."""
        width, height = self.width, self.height
        if horizontal:
            self.transform_image(QTransform(-1, 0, 0, 1, width, 0))
        else:
            self.transform_image(QTransform(1, 0, 0, -1, 0, height))

    def rotate_image(self, degrees: int) -> None:
        """Rotates the whole image clockwise by a multiple of 90 degrees, as one undo step. See `transform_image`."""
        if degrees % 90 != 0:
            raise ValueError(f'Image rotation must be a multiple of 90 degrees, got {degrees}')
        width, height = self.width, self.height
        degrees %= 360
        if degrees == 90:
            self.transform_image(QTransform(0, 1, -1, 0, height, 0))
        elif degrees == 180:
            self.transform_image(QTransform(-1, 0, 0, -1, width, height))
        elif degrees == 270:
            self.transform_image(QTransform(0, -1, 1, 0, 0, width))

    def transform_image(self, transform: QTransform) -> None:
        """Applies an image-space transformation to every layer, the selection, the context pins and the generation
        area, as one undo step.

        The transformation must map the canvas onto a rectangle at the origin, which becomes the new canvas. Locked
        and hidden layers are transformed too. Layer transforms absorb the change, so layer pixels are untouched. The
        selection layer only supports translation, so its mask is redrawn under the transformation; exact results
        need a transformation that only mirrors or rotates by multiples of 90 degrees.
        """
        new_bounds = map_rect_precise(self.bounds, transform).toAlignedRect()
        if new_bounds.topLeft() != QPoint():
            raise ValueError(f'Image transformation must map the canvas to the origin, got {new_bounds}')
        layers = [layer for layer in self.all_layers() if isinstance(layer, TransformLayer)]
        last_transforms = [layer.transform for layer in layers]
        last_size = self.size
        last_generation_area = QRect(self._generation_area)
        new_generation_area = map_rect_precise(last_generation_area, transform).toAlignedRect()
        selection_state = self.selection_layer.save_state()
        last_selection_transform = self.selection_layer.transform
        # Pins are pixel coordinates, so each pin's pixel center is transformed:
        pixel_center = QPointF(0.5, 0.5)
        new_pins = [(transform.map(QPointF(pin) + pixel_center) - pixel_center).toPoint()
                    for pin in self.selection_layer.context_pins]

        def _apply() -> None:
            with self.batching_content_updates():
                self.size = new_bounds.size()
                for layer, last_transform in zip(layers, last_transforms):
                    layer.set_transform(last_transform * transform)
                selection_layer = self.selection_layer
                selection_layer.set_transform(last_selection_transform * transform)
                selection_layer.apply_transform()
                selection_layer.set_context_pins(new_pins, False)
                self.set_generation_area_without_undo(new_generation_area)

        def _undo() -> None:
            with self.batching_content_updates():
                self.size = last_size
                for layer, last_transform in zip(layers, last_transforms):
                    layer.set_transform(last_transform)
                self.selection_layer.restore_state(selection_state)
                self.set_generation_area_without_undo(last_generation_area)

        self.undo_stack.commit_action(_apply, _undo, 'ImageStack.transform_image')

    def qimage(self, crop_to_image: bool = True) -> QImage:
        """Returns the visible layers' combined content, read from the layer stack's tile cache.

        The image covers the image bounds when crop_to_image is set, and the layer stack's bounds otherwise. Scheduled
        renders run first, so content changes are included even before their render timers fire. Changes made while
        layer signals are blocked (`LayerGroup.all_signals_delayed`) are missing until those signals are sent.

        The result may share data with the cache. Painting on it or writing through `QImage.bits` detaches it, so
        neither changes the cache.
        """
        self._layer_stack.flush_render()
        if not self._layer_stack.visible:
            size = QSize(self.size if crop_to_image else self._layer_stack.bounds.size())
            size.setWidth(max(self.width, size.width()))
            size.setHeight(max(self.height, size.height()))
            return create_transparent_image(size)
        if crop_to_image:
            return self._layer_stack.cached_image(self.bounds)
        return self._layer_stack.get_qimage()

    def qimage_area(self, area: QRect) -> QImage:
        """Returns the visible layers' combined content within area, rendering only the cached tiles it covers.

        area is in image coordinates. Pixels outside the image bounds are transparent, as in `qimage().copy(area)`.
        Pending renders run first and the result shares data with the cache, as in `qimage`.
        """
        self._layer_stack.flush_render()
        if not self._layer_stack.visible:
            return create_transparent_image(area.size())
        return self._layer_stack.cached_image(area, self.bounds)

    def render(self, base_image: QImage, transform: Optional[QTransform] = None,
               image_bounds: Optional[QRect] = None, z_max: Optional[int] = None,
               image_adjuster: Optional[Callable[['Layer', QImage], QImage]] = None) -> None:
        """Renders all layers to QImage, optionally specifying render bounds, transformation, a z-level cutoff, and/or
           a final image transformation function.

        Parameters
        ----------
        base_image: QImage, optional, default=None.
            The base image that all layer content will be painted onto.
        transform: QTransform, optional, default=None
            Optional transformation to apply to image content before rendering.
        image_bounds: QRect, optional, default=None.
            Optional bounds that should be rendered within the base image. If None, the intersection of the base and the
            all layers will be used.
        z_max: int, optional, default=None
            If not None, rendering will be blocked at z-levels above this number.
        image_adjuster: Callable[[Layer, QImage], QImage], optional, default=None
            Image adjusting function to pass on to child layers when rendering, to run on each non-group layer and
            potentially return a transformed image for each.
        """
        self._layer_stack.render(base_image, transform, image_bounds, z_max, image_adjuster)

    def qimage_generation_area_content(self) -> QImage:
        """Returns the contents of the generation area as a QImage."""
        return self.qimage_area(self.generation_area)

    # LAYER ACCESS / MANIPULATION FUNCTIONS:

    def get_layer_by_id(self, layer_id: Optional[int]) -> Optional[Layer]:
        """Returns a layer from the stack, or None if no matching layer was found."""
        return self._layer_stack.get_layer_by_id(layer_id)

    def create_layer(self,
                     layer_name: Optional[str] = None,
                     image_data: Optional[Image.Image | QImage | QPixmap] = None,
                     layer_parent: Optional[LayerGroup] = None,
                     layer_index: Optional[int] = None,
                     transform: Optional[QTransform] = None) -> ImageLayer:
        """
        Creates a new image layer and adds it to the stack.

        - After the layer is created, the 'layer_added' signal is triggered.
        - If no layer was active, the new layer becomes active and the 'active_layer_index_changed' signal is triggered.
        - If the new layer is visible and non-empty, the 'content_changed' signal is triggered.

        Parameters
        ----------
        layer_name: str or None, default=None
            Layer name string. If None, a placeholder name will be assigned.
        image_data: QImage or PIL Image or QPixmap or None, default=None
            Initial layer image data. If None, the initial image will be transparent and size will match image stack
            size.
        layer_parent: optional LayerStack, default = None:
            Layer group where the layer will be inserted. If None, the main layer stack will be used.
        layer_index: int or None, default = None
            Index where the layer will be inserted into the stack. If None, it will be inserted above the active layer,
            or at the last index if the active layer isn't in the same group.
        transform: QTransform | None, default = None
            Optional initial transform to apply to the new layer.
        """
        if layer_parent is None or layer_index is None:
            layer_parent, layer_index = self.new_layer_placement(layer_parent)
        if image_data is None:
            image_data = create_transparent_image(self.size)
        if isinstance(image_data, QPixmap):
            image_data = image_data.toImage()
        if isinstance(image_data, Image.Image):
            image_data = pil_image_to_qimage(image_data)
        if layer_name is None:
            layer_name = self.default_new_layer_name()
        layer = ImageLayer(image_data, layer_name, self.undo_stack)
        if transform is not None:
            layer.set_transform(transform)

        def _create_new(parent=layer_parent, new_layer=layer, i=layer_index) -> None:
            with self.batching_content_updates():
                self.insert_layer_without_undo(new_layer, parent, i)

        def _remove_new(new_layer=layer):
            with self.batching_content_updates():
                self.remove_layer_without_undo(new_layer)

        self.undo_stack.commit_action(_create_new, _remove_new, 'ImageStack.create_layer')
        return layer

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

        self.undo_stack.commit_action(_create_new, _remove_new, 'ImageStack.create_layer_group')
        return layer

    def create_text_layer(self,
                          layer_data: Optional[TextRect] = None,
                          layer_parent: Optional[LayerGroup] = None,
                          layer_index: Optional[int] = None) -> TextLayer:
        """Creates and inserts a new text layer.

        Parameters
        ----------
        layer_data: TextRect or None, default=None
            Optional initial text data.
        layer_parent: optional LayerStack, default = None:
            Layer group where the layer will be inserted. If None, the main layer stack will be used.
        layer_index: int or None, default = None
            Index where the layer will be inserted into the stack. If None, it will be inserted above the active layer,
            or at the last index if the active layer isn't in the same group."""
        if layer_parent is None or layer_index is None:
            layer_parent, layer_index = self.new_layer_placement(layer_parent)
        layer = TextLayer(layer_data, self.undo_stack)

        def _create_new(group=layer, parent=layer_parent, idx=layer_index) -> None:
            self.insert_layer_without_undo(group, parent, idx)

        def _remove_new(group=layer) -> None:
            self.remove_layer_without_undo(group)

        self.undo_stack.commit_action(_create_new, _remove_new, 'ImageStack.create_text_layer')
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

        self.undo_stack.commit_action(_add_copy, _remove_copy, 'ImageStack.copy_layer')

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

        self.undo_stack.commit_action(_remove, _undo_remove, 'ImageStack.remove_layer')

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

        self.undo_stack.commit_action(_install_replacement, _revert_replacement, 'ImageStack.replace_layer')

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

        self.undo_stack.commit_action(_move, _move_back, 'ImageStack.move_layer')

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

    @staticmethod
    def layer_is_flat(layer: Layer) -> bool:
        """Returns true if calling flatten_layer on a layer would do nothing."""
        if isinstance(layer, ImageLayer):
            transform = layer.transform
            return layer.composition_mode == CompositeMode.NORMAL and layer.opacity == 1.0 \
                and transform == QTransform.fromTranslate(round(transform.dx()), round(transform.dy()))
        if isinstance(layer, LayerGroup):
            return layer.count == 0
        return False

    def flatten_layer(self, layer: Optional[Layer] = None) -> None:
        """Flatten a layer within the layer stack.

        Flattening a layer does the following:
        - Converts all other layer types to ImageLayer
        - Removes all transformations other than offset by applying them directly to image data
        - Sets opacity to 100%, recalculating color alpha levels accordingly.

        The goal is to simplify a layer's properties while leaving the final image as close to unchanged as possible.
        Note that this isn't totally possible in some cases, it doesn't work with some composition modes.
        Hidden layers can't be flattened.

        Where both the top and base are partially transparent, the composite is reproduced to within 8-bit rounding.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer):
            return
        # The replacement layer is rendered from the parent, which leaves out hidden layers.
        if not layer.shown:
            show_error_dialog(None, ERROR_TITLE_FLATTEN_FAILED, ERROR_MESSAGE_HIDDEN_LAYER_FLATTEN)
            return
        parent = layer.layer_parent
        assert isinstance(parent, LayerGroup)

        if self.layer_is_flat(layer):
            logger.warning(f'Skipping flatten, layer {layer.name} cannot be simplified further.')
            return

        if isinstance(layer, LayerGroup):
            base_z = layer.z_value - 1
            for child_layer in layer.recursive_child_layers:
                base_z = min(base_z, child_layer.z_value - 1)
        else:
            base_z = layer.z_value - 1

        base_render = parent.render_to_new_image(z_max=base_z)
        top_render = parent.render_to_new_image(z_max=layer.z_value)
        # Subtract out base from top:
        np_base = image_data_as_numpy_8bit(base_render)
        np_combined = image_data_as_numpy_8bit(top_render)
        np_top = np_combined
        identical_regions = (np_base == np_combined).all(axis=2)
        np_combined[identical_regions, :] = 0

        # Attempt a reversed SourceOver composition to calculate color values for the final top layer in areas where
        # both top and base are partially transparent:
        base_alpha8 = np_base[:, :, ARGB32_ALPHA]
        combined_alpha8 = np_combined[:, :, ARGB32_ALPHA]
        blended_px = (~identical_regions & (base_alpha8 < 255) & (base_alpha8 > 0)
                      & (combined_alpha8 < 255) & (combined_alpha8 > 0))
        alpha_combined = combined_alpha8 / 255.0
        alpha_base = base_alpha8 / 255.0
        alpha_top = alpha_combined - alpha_base
        alpha_top[blended_px] /= (1 - alpha_base[blended_px])
        alpha_top[blended_px] = np.clip(alpha_top[blended_px], .00001, 1.0)

        # The renders are premultiplied, so SourceOver is C = T + B * (1 - alpha_top) per channel, with C, T and B the
        # premultiplied combined, top and base values. Solving for the top layer:
        #   T = C - B * (1 - alpha_top)
        # The result stays premultiplied, so it can't exceed its own alpha. 8-bit alpha can't be recovered exactly,
        # so nearby alpha values are tried and the one that best reproduces the combined pixel is kept. Where the base
        # is nearly opaque the estimate is unreliable, so every alpha value is tried.
        est_alpha = np.round(alpha_top[blended_px] * 255)
        comb_px = np_combined[blended_px].astype(np.float64)
        base_px = np_base[blended_px].astype(np.float64)
        wide_search = base_px[:, ARGB32_ALPHA] >= FLATTEN_NEAR_OPAQUE_ALPHA
        best_alpha = est_alpha
        best_color = np.zeros((est_alpha.shape[0], 3))
        best_error = np.full(est_alpha.shape, np.inf)
        candidates = [np.clip(est_alpha + offset, 1, 255) for offset in range(-FLATTEN_ALPHA_SEARCH,
                                                                              FLATTEN_ALPHA_SEARCH + 1)]
        if wide_search.any():
            candidates.extend(np.where(wide_search, alpha_value, est_alpha) for alpha_value in range(1, 256))
        for candidate_alpha in candidates:
            inv_alpha = 1 - candidate_alpha / 255.0
            candidate_color = np.clip(np.round(comb_px[:, ARGB32_COLOR]
                                               - base_px[:, ARGB32_COLOR] * inv_alpha[:, None]),
                                      0, candidate_alpha[:, None])
            candidate_px = np.empty_like(comb_px)
            candidate_px[:, ARGB32_COLOR] = candidate_color
            candidate_px[:, ARGB32_ALPHA] = candidate_alpha
            recomposed = candidate_px + np.round(base_px * inv_alpha[:, None])
            error = np.abs(recomposed - comb_px).max(axis=1)
            better = error < best_error
            best_error[better] = error[better]
            best_alpha = np.where(better, candidate_alpha, best_alpha)
            best_color[better] = candidate_color[better]
        np_top[blended_px, ARGB32_COLOR] = best_color
        np_top[blended_px, ARGB32_ALPHA] = best_alpha

        layer_offset = parent.bounds.topLeft()
        replacement_layer = ImageLayer(top_render, layer.name, self.undo_stack)
        replacement_layer.set_transform(QTransform.fromTranslate(layer_offset.x(), layer_offset.y()))
        self.replace_layer(layer, replacement_layer)

    def merge_group(self, layer: Optional[Layer] = None) -> None:
        """Merge a layer group into a single image layer.

        Parameters
        ----------
            layer: Layer | None, default=None
                The layer group to merge. If None, the active layer will be used.
        """
        if layer is None:
            layer = self.active_layer
        if not isinstance(layer, LayerGroup) or layer == self._layer_stack:
            return
        self.flatten_layer(layer)

    def merge_all_visible(self) -> None:
        """Merge all visible top-level layers into a single image layer.

        Hidden top-level layers are preserved. Hidden layers within visible groups are
        deleted. The merged layer is placed at the former position of the bottommost
        visible layer.
        """
        visible_layers = [layer for layer in self._layer_stack.child_layers if layer.shown]
        if len(visible_layers) == 0:
            return
        if len(visible_layers) == 1 and isinstance(visible_layers[0], ImageLayer):
            return  # Already a single image layer; nothing to merge.

        locked_layers = []
        layer_names = []
        for layer in visible_layers:
            if layer.locked:
                locked_layers.append(layer)
            if isinstance(layer, NonDestructiveLayer):
                layer_names.append(layer.name)
            elif isinstance(layer, LayerGroup):
                for child in layer.recursive_child_layers:
                    if child.locked:
                        locked_layers.append(child)
                    if isinstance(child, NonDestructiveLayer) and child.shown:
                        layer_names.append(child.name)
        if len(locked_layers) > 0:
            if len(locked_layers) > 1:
                layer_names = ', '.join([f'"{layer.name}"' for layer in locked_layers])
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_PLURAL,
                                                 comma_separated_layer_names=layer_names)
            else:
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR,
                                                 layer_name=f'"{locked_layers[0].name}"')
            show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, error_message)
            return
        if len(layer_names) > 0:
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names, ACTION_NAME_MERGE_VISIBLE):
                return

        # Check for hidden layers within visible groups that would be deleted:
        hidden_in_groups: list[Layer] = []
        for layer in visible_layers:
            if isinstance(layer, LayerGroup):
                for child in layer.recursive_child_layers:
                    if not child.shown:
                        hidden_in_groups.append(child)
        if len(hidden_in_groups) > 0:
            hidden_names = ', '.join([f'"{layer.name}"' for layer in hidden_in_groups])
            warning_message = rich_text_format(WARNING_MESSAGE_HIDDEN_LAYERS_LOST, layer_names=hidden_names)
            if not request_confirmation(None, WARNING_TITLE_HIDDEN_LAYERS_LOST, warning_message, discards_work=True):
                return

        bottom_layer = visible_layers[-1]
        bottom_index = self._layer_stack.get_layer_index(bottom_layer)
        assert bottom_index is not None
        insert_index = sum(1 for i in range(bottom_index)
                           if not self._layer_stack.get_layer_by_index(i).shown)

        stack_bounds = self.merged_layer_bounds
        if stack_bounds.isEmpty():
            return
        merged_image = self.qimage(crop_to_image=False)
        new_layer = ImageLayer(merged_image, MERGED_LAYER_NAME, self.undo_stack)
        new_layer.set_transform(QTransform.fromTranslate(stack_bounds.x(), stack_bounds.y()))

        removed_layers = tuple(visible_layers)
        removed_indices = tuple(self._layer_stack.get_layer_index(layer) for layer in removed_layers)
        assert all(idx is not None for idx in removed_indices)
        last_active_id = self.active_layer_id

        def _do_merge(to_remove=removed_layers, replacement=new_layer, idx=insert_index) -> None:
            with self.batching_content_updates():
                for layer in to_remove:
                    self.remove_layer_without_undo(layer)
                self.insert_layer_without_undo(replacement, self._layer_stack, idx)
                self.set_active_layer_without_undo(replacement)

        def _undo_merge(to_restore=removed_layers, indices=removed_indices, replacement=new_layer,
                        active_id=last_active_id) -> None:
            with self.batching_content_updates():
                self.remove_layer_without_undo(replacement)
                for layer, idx in sorted(zip(to_restore, indices), key=lambda item: cast(int, item[1])):
                    self.insert_layer_without_undo(layer, self._layer_stack, cast(int, idx))
                self.set_active_layer_without_undo(active_id)

        self.undo_stack.commit_action(_do_merge, _undo_merge, 'ImageStack.merge_all_visible')

    def merge_layer_down(self, top_layer: Optional[Layer] = None) -> None:
        """Merges a layer with the one beneath it on the stack.

        - If this layer is on the bottom of the stack, the function will fail silently.
        - This will trigger the 'layer_removed' signal first as the top layer is removed.
        - If either layer is hidden, the merge fails with an error dialog.
        - If the active layer layer_index was greater than or equal to the layer_index of the removed layer, the active
          layer index will be decreased by one.

        Parameters
        ----------
            top_layer: Layer | None, default=None
                The layer object to merge down. If None, the active layer will be used.
        """
        if top_layer is None:
            top_layer = self.active_layer
        if not self.validate_layer_showing_errors(top_layer):
            return
        layer_parent = top_layer.layer_parent
        assert layer_parent is not None and layer_parent.contains(top_layer), \
            f'invalid layer: {top_layer.name}:{top_layer.id}'
        if not isinstance(top_layer, TransformLayer):
            logger.error('merge_layer_down should be blocked on non-transform layers but was called on'
                         f' {top_layer.name}:{top_layer.id}')
            return
        layer_index = layer_parent.get_layer_index(top_layer)
        assert layer_index is not None
        if layer_index == layer_parent.count - 1:
            return
        base_layer = layer_parent.get_layer_by_index(layer_index + 1)
        if isinstance(base_layer, LayerGroup):
            show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_GROUP_MERGE_BLOCKED)
            return
        if not isinstance(base_layer, TransformLayer) or base_layer.locked or base_layer.parent_locked:
            show_error_dialog(None, ERROR_TITLE_LOCKED_LAYER, ERROR_MESSAGE_LOCKED_LAYER, signal=True)
            return
        if not top_layer.shown or not base_layer.shown:
            show_error_dialog(None, ERROR_TITLE_MERGE_FAILED, ERROR_MESSAGE_HIDDEN_LAYER_MERGE)
            return

        with self.undo_stack.combining_actions('ImageStack.merge_layer_down'):
            layer_names = []
            if isinstance(base_layer, NonDestructiveLayer):
                layer_names.append(base_layer.name)
            if isinstance(top_layer, NonDestructiveLayer):
                layer_names.append(top_layer.name)
            if len(layer_names) > 0:
                if not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names, ACTION_NAME_MERGE_LAYERS):
                    return
                if isinstance(base_layer, NonDestructiveLayer):
                    base_layer = self.replace_layer_with_image(base_layer)
                if isinstance(top_layer, NonDestructiveLayer):
                    top_layer = self.replace_layer_with_image(top_layer)
            assert isinstance(base_layer, ImageLayer)
            assert isinstance(top_layer, ImageLayer)

            base_layer_state = base_layer.save_state()
            is_active_layer = bool(top_layer.id == self.active_layer_id)

            top_to_base_transform = top_layer.transform * base_layer.transform.inverted()[0]
            base_bounds = base_layer.bounds
            top_bounds = map_rect_precise(top_layer.bounds, top_to_base_transform).toAlignedRect()
            merged_bounds = base_bounds.united(top_bounds)
            merged_image = create_transparent_image(merged_bounds.size())
            painter = QPainter(merged_image)
            painter.setRenderHint(QPainter.RenderHint.LosslessImageRendering)

            offset = base_bounds.topLeft() - merged_bounds.topLeft()
            base_paint_transform = QTransform.fromTranslate(offset.x(), offset.y())
            painter.setTransform(base_paint_transform, False)
            # The base layer's opacity is baked into its pixels, and the merged layer is set to full opacity, so the
            # base opacity doesn't also apply to the merged top content.
            painter.setOpacity(base_layer.opacity)
            painter.drawImage(QRect(QPoint(), base_layer.size), base_layer.image)
            if base_layer.alpha_locked:
                painter.end()
                locked_alpha = image_data_as_numpy_8bit_readonly(merged_image)[:, :, ARGB32_ALPHA].copy()
                painter.begin(merged_image)
                painter.setRenderHint(QPainter.RenderHint.LosslessImageRendering)

            painter.setTransform(top_to_base_transform * base_paint_transform)
            painter.setOpacity(top_layer.opacity)
            top_image = top_layer.image
            qt_composite_mode = top_layer.composition_mode.qt_composite_mode()
            if qt_composite_mode is not None:
                painter.setCompositionMode(qt_composite_mode)
                painter.drawImage(top_layer.bounds, top_image)
            else:
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                composite_op = top_layer.composition_mode.custom_composite_op()
                composite_op(top_image, merged_image, top_layer.opacity, painter.transform(),
                             map_rect_precise(top_layer.bounds, painter.transform()).toAlignedRect())
            painter.end()
            if base_layer.alpha_locked:
                # Alpha is copied rather than composited: the base's alpha at its opacity inside its old bounds,
                # transparent outside.
                straight_image = merged_image.convertToFormat(QImage.Format.Format_ARGB32)
                image_data_as_numpy_8bit(straight_image)[:, :, ARGB32_ALPHA] = locked_alpha
                merged_image = straight_image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

            final_transform = QTransform.fromTranslate(-offset.x(), -offset.y()) * base_layer.transform

            def _do_merge(removed=top_layer, base=base_layer, matrix=final_transform,
                          img=merged_image, update_active=is_active_layer) -> None:
                self.remove_layer_without_undo(removed)
                with base.with_alpha_lock_disabled():
                    base.set_image(img)
                base.set_transform(matrix)
                base.set_opacity(1.0)
                if removed.shown != base.shown:
                    self.emit_content_changed()
                if update_active:
                    self.set_active_layer_without_undo(base)

            assert layer_index is not None
            def _undo_merge(parent=layer_parent, restored=top_layer, base=base_layer, state=base_layer_state,
                            idx=layer_index, update_active=is_active_layer) -> None:
                base.restore_state(state)
                self.insert_layer_without_undo(restored, parent, idx)
                if update_active:
                    self.set_active_layer_without_undo(restored)
                if restored.shown != base.shown:
                    self.emit_content_changed()

            self.undo_stack.commit_action(_do_merge, _undo_merge, 'ImageStack.merge_layer_down')

    def layer_to_image_size(self, layer: Optional[Layer] = None) -> None:
        """Resizes a layer to match the image size. Out-of-bounds content is cropped, new content is transparent.

        A layer group resizes each unlocked image layer it contains, as one undo step.

        Parameters
        ----------
            layer: Layer | None, default=None
                The layer or group to resize. If None, the active layer will be used.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer):
            return
        with self.undo_stack.combining_actions('ImageStack.layer_to_image_size'):
            if isinstance(layer, LayerGroup):
                for child_layer in layer.recursive_child_layers:
                    if child_layer.locked or child_layer.parent_locked or not isinstance(child_layer, ImageLayer):
                        continue
                    self._layer_to_image_size_internal(child_layer)
            else:
                self._layer_to_image_size_internal(layer)

    def _layer_to_image_size_internal(self, layer: Layer) -> None:
        """Resizes one unlocked image or non-destructive layer to match the image size, committing to the open undo
        group. Non-destructive layers outside the image bounds are converted to image layers if the user confirms."""
        if isinstance(layer, NonDestructiveLayer):
            if self.bounds.contains(layer.transformed_bounds):
                return  # No need to alter non-destructive layers that are already fully in the image bounds.
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image([layer.name],
                                                                         ACTION_NAME_LAYER_TO_IMAGE_SIZE):
                return
            layer = self.replace_layer_with_image(layer)
        assert isinstance(layer, ImageLayer)
        if layer.transformed_bounds == self.bounds:
            return
        base_state = layer.save_state()
        layer_image, offset_transform = layer.transformed_image()
        layer_position = QPoint(int(offset_transform.dx()), int(offset_transform.dy()))
        resized_image = create_transparent_image(self.size)
        painter = QPainter(resized_image)
        painter.drawImage(QRect(layer_position, layer_image.size()), layer_image)
        painter.end()
        content_changed = layer.shown and not layer.empty

        def _resize(resized=layer, img=resized_image, changed=content_changed) -> None:
            with resized.with_alpha_lock_disabled():
                resized.set_image(img)
                resized.set_transform(QTransform())
            if changed:
                self.emit_content_changed()

        def _undo_resize(restored=layer, state=base_state, changed=content_changed) -> None:
            restored.restore_state(state)
            if changed:
                self.emit_content_changed()

        self.undo_stack.commit_action(_resize, _undo_resize, 'ImageStack.layer_to_image_size')

    def get_layer_selection_mask(self, layer: Layer) -> QImage:
        """Transform the selection layer to another layer's local coordinates, crop to bounds, and return the
        resulting image mask."""
        return self._selection_space_to_layer(self.selection_layer.image, layer)

    def _selection_space_to_layer(self, selection_mask: QImage, layer: Layer) -> QImage:
        """Maps an image in the selection layer's local coordinates to a layer's local coordinates, cropped to the
        layer's bounds."""
        transformed_mask = create_transparent_image(layer.size)
        # mask image coordinates to image coordinates:
        painter_transform = self.selection_layer.transform
        # Image coordinates to local layer coordinates:
        if isinstance(layer, TransformLayer):
            painter_transform = painter_transform * layer.transform.inverted()[0]
        else:
            layer_pos = layer.bounds.topLeft()
            painter_transform = painter_transform * QTransform.fromTranslate(-layer_pos.x(), -layer_pos.y())
        painter = QPainter(transformed_mask)
        painter.setTransform(painter_transform)
        painter.drawImage(QRect(0, 0, selection_mask.width(), selection_mask.height()), selection_mask)
        painter.end()
        return transformed_mask

    def select_layer_content(self, layer: Optional[Layer] = None) -> None:
        """Selects all pixels in a layer that are not fully transparent.  Defaults to the active layer if the layer
        parameter is None."""
        self.select_layers_content([self.active_layer if layer is None else layer])

    def select_layers_content(self, layers: list[Layer]) -> None:
        """Replaces the selection with every pixel that is not fully transparent in any of a list of layers."""
        selection_image = create_transparent_image(self.selection_layer.size)
        painter = QPainter(selection_image)
        for layer in layers:
            assert layer != self.selection_layer
            if isinstance(layer, TransformLayer):
                painter.setTransform(layer.transform * self.selection_layer.transform.inverted()[0])
            else:
                offset = layer.bounds.topLeft()
                painter.setTransform(self.selection_layer.transform.inverted()[0]
                                     * QTransform.fromTranslate(offset.x(), offset.y()))
            painter.drawImage(0, 0, layer.image)
        painter.end()
        self.selection_layer.image = selection_image

    def copy_selected(self, layer: Optional[Layer] = None, mask: Optional[QImage] = None) -> Optional[QImage]:
        """Returns the image content within a layer that's covered by the mask, saving it in the copy buffer.

        The copy buffer also keeps the layer's opacity and composite mode for paste to apply. A layer group's image is
        its rendered content, so a group copy keeps neither.

        Parameters
        ----------
            layer: Layer | None, default=None
                The layer object to copy. If None, the active layer will be used, and the method will fail
                silently if no layer is active.
            mask: QImage | None, default=None
                The mask image to apply to the un-transformed layer image. If None, use selection layer content
                transformed to local layer coordinates
        """
        if layer is None:
            layer = self.active_layer
        if mask is None:
            mask = self.get_layer_selection_mask(layer)
        image = layer.image
        painter = QPainter(image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(QRect(0, 0, image.width(), image.height()), mask)
        painter.end()
        self._copy_buffer = image
        if isinstance(layer, TransformLayer):
            transform = layer.transform
        else:
            offset = layer.bounds.topLeft()
            transform = QTransform.fromTranslate(offset.x(), offset.y())
        content_bounds = image_content_bounds(image)
        if content_bounds.size() != image.size():
            image = image.copy(content_bounds)
            transform = QTransform.fromTranslate(content_bounds.x(), content_bounds.y()) * transform
        self._copy_buffer = image
        self._copy_buffer_transform = transform
        if isinstance(layer, LayerGroup):
            self._copy_buffer_layer_properties = (1.0, CompositeMode.NORMAL)
        else:
            self._copy_buffer_layer_properties = (layer.opacity, layer.composition_mode)
        return image

    def copy_merged(self) -> Optional[QImage]:
        """Returns the visible layers' combined content within the selection, saving it in the copy buffer.

        With nothing selected, the whole image is copied. Hidden layers are left out. Paste applies the default
        opacity and composite mode. Returns None when the copied region has no visible content.
        """
        if self.selection_layer.is_empty():
            image = self.qimage().copy()
            origin = QPoint(0, 0)
        else:
            stack_bounds = self._layer_stack.bounds
            origin = stack_bounds.topLeft()
            image = self.qimage(crop_to_image=False).copy()
            mask = create_transparent_image(image.size())
            painter = QPainter(mask)
            painter.setTransform(self.selection_layer.transform * QTransform.fromTranslate(-origin.x(), -origin.y()))
            painter.drawImage(0, 0, self.selection_layer.image)
            painter.end()
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.drawImage(0, 0, mask)
            painter.end()
        if image_is_fully_transparent(image):
            return None
        content_bounds = image_content_bounds(image)
        if content_bounds.size() != image.size():
            image = image.copy(content_bounds)
        self._copy_buffer = image
        self._copy_buffer_transform = QTransform.fromTranslate(origin.x() + content_bounds.x(),
                                                               origin.y() + content_bounds.y())
        self._copy_buffer_layer_properties = (1.0, CompositeMode.NORMAL)
        return image

    def clear_selected(self, layer: Optional[Layer] = None, save_to_copy_buffer=False) -> Optional[QImage]:
        """Replaces all masked image content in a layer with transparency, returning the content the operation copied.

        Returns None when nothing was copied: the layer is locked or hidden, the masked content is empty, a text
        layer's render-to-image confirmation was declined, or the content wasn't saved to the copy buffer.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer, allow_layer_stack=True):
            return None
        transformed_mask = self.get_layer_selection_mask(layer)
        if isinstance(layer, NonDestructiveLayer):
            copy_buffer_backup = (self._copy_buffer, self._copy_buffer_transform, self._copy_buffer_layer_properties)
            selected = self.copy_selected(layer, transformed_mask)
            if not save_to_copy_buffer:
                self._copy_buffer, self._copy_buffer_transform, self._copy_buffer_layer_properties = copy_buffer_backup
            if selected is None or image_is_fully_transparent(selected):
                return None  # cutting selection changes nothing, no need to render to image.
            if not NonDestructiveLayer.confirm_or_cancel_render_to_image([layer.name], ACTION_NAME_CLEAR_SELECTED):
                self._copy_buffer, self._copy_buffer_transform, self._copy_buffer_layer_properties = copy_buffer_backup
                return None
            with self.undo_stack.combining_actions('ImageStack.clear_selected'):
                layer = self.replace_layer_with_image(layer)
                layer.cut_masked(transformed_mask)
            return selected if save_to_copy_buffer else None
        copied = self.copy_selected(layer, transformed_mask) if save_to_copy_buffer else None
        layer.cut_masked(transformed_mask)
        return copied

    def fill_selected(self, color: QColor, layer: Optional[Layer] = None) -> None:
        """Paints a color over the selected region of a layer, defaulting to the active layer, as one undo step.

        The color is drawn over existing content, and an alpha-locked layer keeps its alpha.
        """
        fill = self.selection_layer.image
        painter = QPainter(fill)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(fill.rect(), color)
        painter.end()
        self._paint_selection_space_content(fill, layer, ACTION_NAME_FILL_SELECTION, 'ImageStack.fill_selected')

    def stroke_selection(self, color: QColor, width: int, position: StrokePosition,
                         layer: Optional[Layer] = None) -> None:
        """Draws a line along the selection outline onto a layer, defaulting to the active layer, as one undo step.

        The line is `width` image pixels wide. INSIDE and OUTSIDE keep the whole width on one side of the selection
        edge, and CENTER straddles it. Like `fill_selected`, it draws over existing content and keeps an alpha lock.
        """
        assert width > 0
        selection_pos = self.selection_layer.position
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for polygon in self.selection_layer.outline:
            # Outline polygons can repeat a point, and a zero-length segment gives a miter join no direction:
            points = [point for i, point in enumerate(polygon) if point != polygon[i - 1]]
            if len(points) < 2:
                continue
            path.addPolygon(QPolygonF(points).translated(-selection_pos.x(), -selection_pos.y()))
            path.closeSubpath()
        stroke = create_transparent_image(self.selection_layer.size)
        painter = QPainter(stroke)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # One side of a doubled line is clipped away for INSIDE and OUTSIDE, leaving `width` pixels:
        pen_width = width if position == StrokePosition.CENTER else width * 2
        painter.strokePath(path, QPen(color, pen_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap,
                                      Qt.PenJoinStyle.MiterJoin))
        if position == StrokePosition.INSIDE:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.drawImage(0, 0, self.selection_layer.image)
        elif position == StrokePosition.OUTSIDE:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(0, 0, self.selection_layer.image)
        painter.end()
        self._paint_selection_space_content(stroke, layer, ACTION_NAME_STROKE_SELECTION,
                                            'ImageStack.stroke_selection')

    def _paint_selection_space_content(self, content: QImage, layer: Optional[Layer], action_name: str,
                                       undo_name: str) -> None:
        """Draws an image in selection layer coordinates over a layer's content as one undo step.

        Groups are skipped. A non-destructive layer is rendered to an image layer first, if the user confirms.
        """
        if layer is None:
            layer = self.active_layer
        if not isinstance(layer, (ImageLayer, NonDestructiveLayer)) or not self.validate_layer_showing_errors(layer):
            return
        local_content = self._selection_space_to_layer(content, layer)
        if image_is_fully_transparent(local_content):
            return
        if isinstance(layer, NonDestructiveLayer) \
                and not NonDestructiveLayer.confirm_or_cancel_render_to_image([layer.name], action_name):
            return
        with self.undo_stack.combining_actions(undo_name):
            if isinstance(layer, NonDestructiveLayer):
                layer = self.replace_layer_with_image(layer)
            assert isinstance(layer, ImageLayer)
            with layer.borrow_image() as layer_image:
                assert layer_image is not None
                painter = QPainter(layer_image)
                painter.drawImage(0, 0, local_content)
                painter.end()

    def cut_selected(self, layer: Optional[Layer] = None) -> Optional[QImage]:
        """Replaces all masked image content in a layer with transparency, saving it in the copy buffer.

        Returns the image content the cut removed, or None when the cut removed nothing or was cancelled.
        """
        return self.clear_selected(layer, True)

    def paste(self) -> None:
        """If the copy buffer contains image data, paste it into a new layer with the copied layer's opacity and
        composite mode."""
        if self._copy_buffer is not None:
            with self.undo_stack.combining_actions('ImageStack.paste'):
                new_layer = self.create_layer(PASTE_LAYER_NAME, self._copy_buffer.copy(),
                                              transform=self._copy_buffer_transform)
                opacity, mode = self._copy_buffer_layer_properties
                new_layer.set_opacity(opacity)
                new_layer.set_composition_mode(mode)
                self.activate_layer_as_undo_step(new_layer)

    def paste_image(self, image: QImage, transform: Optional[QTransform] = None) -> None:
        """Creates a new layer from image content that didn't come from the copy buffer, and makes it active.

        The layer keeps the default opacity and composite mode; `transform` decides where the image sits.
        """
        with self.undo_stack.combining_actions('ImageStack.paste'):
            new_layer = self.create_layer(PASTE_LAYER_NAME, image, transform=transform)
            self.activate_layer_as_undo_step(new_layer)

    def set_generation_area_content(self,
                                    image_data: QImage,
                                    layer: Optional[Layer] = None,
                                    composition_mode: QPainter.CompositionMode
                                    = QPainter.CompositionMode.CompositionMode_SourceOver):
        """Updates generation area content within a layer.
        Parameters
        ----------
        image_data: QImage
            Image data to draw into the generation area. If the size of the image doesn't match the size of the
            bounds_rect, it will be scaled to fit.
        layer: Layer | None, default=None
            The layer object to copy, or its id. If None, the active layer will be used
        composition_mode: QPainter.CompositionMode, default=Source
            Mode used to insert image content.
        """
        if layer is None:
            layer = self.active_layer
        if not self.validate_layer_showing_errors(layer, allow_layer_stack=True):
            return
        scale = QTransform.fromScale(self._generation_area.width() / image_data.width(),
                                     self._generation_area.height() / image_data.height())
        offset = QTransform.fromTranslate(self._generation_area.x(), self.generation_area.y())
        data_transform = scale * offset
        if not isinstance(layer, ImageLayer):
            new_layer = ImageLayer(image_data, self.default_new_layer_name(), self.undo_stack)
            new_layer.set_transform(data_transform)
            if isinstance(layer, LayerGroup):
                parent: Optional[LayerParent] = layer
                insert_index = 0
            else:
                parent = layer.layer_parent
                assert parent is not None
                layer_index = parent.get_layer_index(layer)
                assert layer_index is not None and layer_index >= 0
                insert_index = layer_index

            assert isinstance(parent, LayerGroup)
            def _insert(added=new_layer, layer_parent=parent, index=insert_index):
                self.insert_layer_without_undo(added, layer_parent, index)

            def _remove(removed=new_layer):
                self.remove_layer_without_undo(removed)

            self.undo_stack.commit_action(_insert, _remove, 'ImageStack.set_generation_area_content')
        else:
            assert isinstance(layer, ImageLayer)
            data_transform = data_transform * layer.transform.inverted()[0]
            target_bounds = layer.map_rect_from_image(self._generation_area)
            if not data_transform.isIdentity():
                transformed_image = create_transparent_image(target_bounds.size())
                painter = QPainter(transformed_image)
                painter.setTransform(data_transform * QTransform.fromTranslate(-target_bounds.x(), -target_bounds.y()))
                painter.drawImage(QPoint(), image_data)
                painter.end()
                image_data = transformed_image
            layer.insert_image_content(image_data, target_bounds, composition_mode)

    def load_layer_stack(self, layer_stack: LayerGroup, new_size: QSize,
                         new_active_layer: Optional[Layer] = None) -> None:
        """Replaces the document with new layer data, clearing the undo history and emitting `document_changed`."""
        assert not self._layer_stack.contains_recursive(layer_stack)
        new_layers: list[Layer] = []
        while layer_stack.count > 0:
            new_layers.append(layer_stack.get_layer_by_index(0))
            layer_stack.remove_layer(new_layers[-1])
        if new_active_layer is not None:
            new_active_id = new_active_layer.id
        elif len(new_layers) > 0:
            new_active_id = new_layers[0].id
        else:
            new_active_id = self._layer_stack.id

        def _load():
            with self.batching_content_updates():
                self._clear_for_load(new_size)
                self._layer_stack.set_name(layer_stack.name)
                self._layer_stack.set_visible(layer_stack.visible)
                self._layer_stack.set_composition_mode(layer_stack.composition_mode)
                self._layer_stack.set_opacity(layer_stack.opacity)
                self._layer_stack.set_isolate(layer_stack.isolate)
                self.size = new_size
                for new_layer in new_layers:
                    self.insert_layer_without_undo(new_layer, self._layer_stack, self._layer_stack.count)
                active_layer = self._layer_stack.get_layer_by_id(new_active_id)
                assert active_layer is not None, f'failed to find layer {new_active_id}'
                self._active_layer_id = new_active_id
                self.active_layer_changed.emit(active_layer)
                self._set_selected_ids({new_active_id})

        _load()
        self._finish_load()

    def load_image(self, image_data: QImage):
        """
        Replaces the document with a single image layer, clearing the undo history and emitting `document_changed`.

        Parameters
        ----------
        image_data: QImage
            Layer stack size will be adjusted to match image data size.
        """
        # The replaced document's layers are still in the stack, so the default name would count past them:
        new_layer = ImageLayer(image_data, DEFAULT_LAYER_NAME.format(number=FIRST_DEFAULT_LAYER_NUMBER),
                               self.undo_stack)
        new_size = new_layer.size
        new_gen_area = self._get_closest_valid_generation_area(QRect(self._generation_area),
                                                               new_layer.transformed_bounds)

        def _load():
            with self.batching_content_updates():
                self._clear_for_load(new_size)
                self._layer_stack.set_visible(True)
                self._layer_stack.set_opacity(1.0)
                self._layer_stack.set_composition_mode(CompositeMode.NORMAL)
                self.insert_layer_without_undo(new_layer, self._layer_stack, 0)
                assert self.has_image
                self.set_generation_area_without_undo(new_gen_area)
                self.set_active_layer_without_undo(new_layer)
                self.size = new_size

        _load()
        self._finish_load()

    def _clear_for_load(self, new_size: QSize) -> None:
        """Removes every layer and resets the selection layer to cover `new_size`."""
        self.ora_foreign_data = None
        self.selection_layer.clear(False)
        self.selection_layer.clear_context_pins(False)
        self.selection_layer.adjust_local_bounds(QRect(QPoint(), new_size), False)
        self.selection_layer.set_transform(QTransform())
        assert self.selection_layer.transformed_bounds.size() == new_size
        self._active_layer_id = self._layer_stack.id
        self._set_selected_ids({self._active_layer_id})
        while self._layer_stack.count > 0:
            self.remove_layer_without_undo(self._layer_stack.child_layers[0])

    def _finish_load(self) -> None:
        """Clears the undo history, which holds actions on the replaced document, and emits `document_changed`.

        `UndoStack.clear` asserts that no undo group is open, so a load can't run inside `UndoStack.combining_actions`.
        """
        self.undo_stack.clear()
        self.document_changed.emit()

    def flush_render(self) -> None:
        """Runs every scheduled layer group render and content_changed emission now, without waiting on the event
           loop."""
        self._layer_stack.flush_render()
        if self._render_timer.isActive():
            self._render_timer.stop()
            self.emit_content_changed()

    # INTERNAL:

    def _trigger_content_render(self) -> None:
        if not self._render_timer.isActive():
            self._render_timer.start()

    def _layer_content_change_slot(self, layer: Layer, _=None) -> None:
        if layer.shown and (layer == self._layer_stack or layer == self.selection_layer
                              or self._layer_stack.contains_recursive(layer)):
            if layer != self.selection_layer and layer.content_change_timestamp > self._last_change_timestamp:
                self._last_change_timestamp = layer.content_change_timestamp
                self._trigger_content_render()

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

    def _refresh_selection_bounds(self) -> None:
        """Grows or shrinks the selection layer to cover both the canvas and all layer content."""
        selection_bounds = self._selection_layer.transformed_bounds
        content_bounds = self._layer_stack.bounds.united(self.bounds)
        if not selection_bounds == content_bounds:
            self._selection_layer.adjust_local_bounds(self._selection_layer.map_rect_from_image(content_bounds), False)

    def _layer_stack_changed(self, *_args) -> None:
        """Schedules a render and a selection bounds refresh after the layer stack changes."""
        if not self._render_timer.isActive():
            self._render_timer.start()
        if not self._selection_update_timer.isActive():
            self._selection_update_timer.start()

    def _selection_layer_updated(self, *_args) -> None:
        """Refresh appropriate caches and send on signals if the selection layer changes."""
        if self._selection_layer.visible:
            self.emit_content_changed()

    def _connect_layer(self, layer: Layer) -> None:
        assert layer == self._layer_stack or self._layer_stack.contains_recursive(layer), (f'layer {layer.name}:'
                                                                                           f'{layer.id} is not in the'
                                                                                           ' image stack.')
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
            self._trigger_content_render()

    def remove_layer_without_undo(self, layer: Layer) -> None:
        """Removes a layer from the stack and emits the required image stack signals.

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
            self._trigger_content_render()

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

    def _get_closest_valid_generation_area(self, initial_area: QRect, image_bounds: Optional[QRect] = None) -> QRect:
        if image_bounds is None:
            image_bounds = self.bounds
        adjusted_area = QRect(initial_area)
        # Make sure that the generation area fits within allowed size limits:
        min_size = self.min_generation_area_size
        adjusted_area = adjusted_area.united(QRect(adjusted_area.topLeft(), min_size))
        max_size = self.max_generation_area_size
        adjusted_area = adjusted_area.intersected(QRect(adjusted_area.topLeft(), max_size))
        return adjusted_placement_in_bounds(adjusted_area, image_bounds)

    def set_generation_area_without_undo(self, bounds_rect: QRect) -> None:
        """Updates the generation area, adjusting it to fit the image bounds and emitting
        `generation_area_bounds_changed` on a change.

        It records no undo step, so the caller runs it inside the do and undo functions of an
        `UndoStack.commit_action`."""
        assert isinstance(bounds_rect, QRect)
        bounds_rect = self._get_closest_valid_generation_area(bounds_rect)
        if bounds_rect != self._generation_area:
            last_bounds = self._generation_area
            self._generation_area = bounds_rect
            if bounds_rect.size() != last_bounds.size():
                Cache().set(Cache.EDIT_SIZE, QSize(bounds_rect.size()))
            self.generation_area_bounds_changed.emit(bounds_rect)

    def update_z_values(self) -> None:
        """Reassigns every layer's z-value from its position in the flattened stack."""
        changed_values = False
        visible_changes = False
        flattened_stack = self.all_layers()
        self.selection_layer.z_value = 1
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
            self._trigger_content_render()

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

    def emit_content_changed(self) -> None:
        """Emits `content_changed`. Does nothing inside a `batching_content_updates` block, whose exit emits once."""
        if self._content_change_signal_enabled:
            self.content_changed.emit()

    def confirm_no_locked_layers(self, error_title: Optional[str] = None,
                                 locked_layer_validator: Optional[Callable[[Layer], bool]] = None) -> bool:
        """Check if any locked layers across the entire image stack might interfere with an operation, optionally
           showing an error dialog if issues are discovered."""
        interfering_locked_layers = []

        for tested_layer in self.all_layers():
            if not (tested_layer.locked or tested_layer.parent_locked) or (locked_layer_validator is not None
                                                                           and locked_layer_validator(tested_layer)):
                continue
            interfering_locked_layers.append(tested_layer)
        if len(interfering_locked_layers) > 0 and error_title is not None:
            if len(interfering_locked_layers) > 1:
                layer_names = ', '.join([f'"{layer.name}"' for layer in interfering_locked_layers])
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_PLURAL,
                                                 comma_separated_layer_names=layer_names)
            else:
                layer_name = f'"{interfering_locked_layers[0].name}"'
                error_message = rich_text_format(ERROR_MESSAGE_LOCK_CONFLICT_SINGULAR, layer_name=layer_name)
            show_error_dialog(None, error_title, error_message)
        return len(interfering_locked_layers) == 0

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
