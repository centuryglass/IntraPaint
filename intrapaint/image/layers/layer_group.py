"""Represents a group of linked image layers that can be manipulated as one in limited ways."""
from contextlib import contextmanager, ExitStack
from typing import Optional, Any, Callable, Generator

from PySide6.QtCore import QRect, Signal, QPoint, QSize, QTimer
from PySide6.QtGui import QPainter, QImage, QTransform, QRegion

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers.image_layer import ImageLayer, ImageLayerState
from intrapaint.image.layers.layer import Layer, LayerParent
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack
from intrapaint.util.signals_blocked import signals_blocked
from intrapaint.util.validation import assert_valid_index
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.image_utils import create_transparent_image, image_is_fully_transparent
from intrapaint.util.visual.tile_cache import TileCache


RENDER_DELAY_MS = 10


class LayerGroup(LayerParent):
    """Represents a group of linked image layers that can be manipulated as one in limited ways."""

    bounds_changed = Signal(Layer, QRect)
    isolate_changed = Signal(Layer, bool)
    layer_added = Signal(Layer)
    layer_removed = Signal(Layer)

    def __init__(self, name: str, undo_stack: UndoStack) -> None:
        """Initialize with no layer data."""
        super().__init__(name, undo_stack)
        self._tiles = TileCache()
        # The full composite assembled from the tiles, the bounds it covers, and the part of it older than the tiles:
        self._image: Optional[QImage] = None
        self._image_bounds = QRect()
        self._stale_area = QRegion()
        self._layers: list[Layer] = []
        self._bounds = QRect()
        self._isolate = False
        self._changed_area = QRect()
        self._render_timer = QTimer()
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(RENDER_DELAY_MS)
        self._render_timer.timeout.connect(self._start_render)

    # PROPERTY DEFINITIONS:

    @property
    def isolate(self) -> bool:
        """Access the isolate flag.  When isolate is true, child layer compositing is isolated from the rest of
           the image outside of this layer group."""
        return self._isolate

    @isolate.setter
    def isolate(self, isolate: bool) -> None:
        self._apply_combinable_change(isolate, self._isolate, self.set_isolate, UndoAction.LAYER_GROUP_ISOLATE)

    @property
    def isolation_forced(self) -> bool:
        """Whether the group renders isolated regardless of the isolate flag, following the OpenRaster
           isolation="auto" rule: it passes its children through to the content beneath only at Normal mode and full
           opacity."""
        return self.opacity < 1.0 or self.composition_mode != CompositeMode.NORMAL

    @property
    def renders_isolated(self) -> bool:
        """Whether the group renders isolated, either from the isolate flag or because isolation is forced."""
        return self._isolate or self.isolation_forced

    @property
    def count(self) -> int:
        """Returns the number of layers"""
        return len(self._layers)

    def _get_local_bounds(self) -> QRect:
        bounds = None
        for child in self._layers:
            if isinstance(child, TransformLayer):
                child_bounds = child.transformed_bounds
            else:
                child_bounds = child.bounds
            if bounds is None:
                bounds = child_bounds
            else:
                bounds = bounds.united(child_bounds)
        if bounds is None:
            return QRect()
        if self.size != bounds.size():
            self.set_size(bounds.size())
        self._bounds = QRect(bounds)
        return bounds

    def set_size(self, new_size: QSize) -> None:
        """Updates the group's size and schedules a render that resizes its cached image.

        The size follows the children's bounds, and the child change that moved them reports its own area, so a size
        change adds no changed area.
        """
        if self._size != new_size:
            self._size = QSize(new_size)
            self.invalidate_pixmap()
            self.size_changed.emit(self, new_size)
            self._trigger_render(QRect())

    def flip_horizontal(self) -> None:
        """Flip the group horizontally."""
        if self.locked:
            raise ValueError('Attempted transformation on locked layer group.')
        for layer in self.recursive_child_layers:
            if layer.locked:
                raise ValueError(f'Attempted transformation on layer group containing locked layer {layer.name}.')
        bounds = self.bounds
        right_edge = self.bounds.x() + self.bounds.width()

        with self.undo_stack.combining_actions(UndoAction.FLIP_GROUP_HORIZONTAL), self.all_signals_delayed():
            for layer in self.recursive_child_layers:
                if isinstance(layer, TransformLayer):
                    initial_bounds = layer.transformed_bounds
                    initial_x_offset = initial_bounds.x() - bounds.x()
                    final_x = right_edge - initial_x_offset - initial_bounds.width()
                    transform = layer.transform * QTransform.fromScale(-1.0, 1.0)
                    intermediate_transform_bounds = map_rect_precise(layer.bounds, transform).toAlignedRect()
                    transform = transform * QTransform.fromTranslate(final_x - intermediate_transform_bounds.x(), 0)
                    layer.transform = transform

    def flip_vertical(self, added_offset: int = 0) -> None:
        """Flip the group vertically."""
        if self.locked:
            raise ValueError('Attempted transformation on locked layer group.')
        for layer in self.recursive_child_layers:
            if layer.locked:
                raise ValueError(f'Attempted transformation on layer group containing locked layer {layer.name}.')
        bounds = self.bounds
        bottom_edge = self.bounds.y() + self.bounds.height()
        with self.undo_stack.combining_actions(UndoAction.FLIP_GROUP_VERTICAL), self.all_signals_delayed():
            for layer in self.recursive_child_layers:
                if isinstance(layer, TransformLayer):
                    initial_bounds = layer.transformed_bounds
                    initial_y_offset = initial_bounds.y() - bounds.y()
                    final_y = bottom_edge - initial_y_offset - initial_bounds.height() + added_offset
                    transform = layer.transform * QTransform.fromScale(1.0, -1.0)
                    intermediate_transform_bounds = map_rect_precise(layer.bounds, transform).toAlignedRect()
                    transform = transform * QTransform.fromTranslate(0, final_y - intermediate_transform_bounds.y())
                    layer.transform = transform

    @property
    def has_image(self) -> bool:
        """Returns whether any image layers are present."""
        return len(self._layers) > 0

    @property
    def child_layers(self) -> list[Layer]:
        """Returns all child layers."""
        return [*self._layers]

    @property
    def recursive_child_layers(self) -> list[Layer]:
        """Returns all child layers or children of child layers, recursively."""
        flattened_stack: list[Layer] = []
        # Depth-first, in layer order: each pending group's remaining children are visited before its next sibling.
        pending = [iter(self._layers)]
        while pending:
            child_layer = next(pending[-1], None)
            if child_layer is None:
                pending.pop()
                continue
            flattened_stack.append(child_layer)
            if isinstance(child_layer, LayerGroup):
                pending.append(iter(child_layer._layers))  # pylint: disable=protected-access
        return flattened_stack

    def copy(self) -> 'LayerGroup':
        """Returns a copy of this layer, and all the layers within it."""
        copy = LayerGroup(self.name + ' (copy)', self.undo_stack)
        copy.set_opacity(self.opacity)
        copy.set_composition_mode(self.composition_mode)
        copy.set_visible(self.visible)
        copy.set_isolate(self.isolate)
        for layer in self._layers:
            child_layer_copy = layer.copy()
            copy.insert_layer(child_layer_copy, copy.count)
        return copy

    def cut_masked(self, image_mask: QImage) -> None:
        """Clear the contents of an area in the parent image, in every unlocked image layer in the group.

        Non-destructive layers are left unchanged, so callers convert the ones to clear first."""
        assert image_mask.size() == self.bounds.size(), 'Mask should be pre-converted to layer group size'
        with self.undo_stack.combining_actions(UndoAction.CUT_GROUP_CONTENT):
            for layer in self.recursive_child_layers:
                if isinstance(layer, (LayerGroup, NonDestructiveLayer)) or layer.locked or layer.parent_locked:
                    continue
                layer_mask = create_transparent_image(layer.size)
                painter = QPainter(layer_mask)
                group_pos = self.bounds.topLeft()
                if isinstance(layer, TransformLayer):
                    painter_transform = layer.transform.inverted()[0]
                else:
                    layer_pos = layer.bounds.topLeft()
                    painter_transform = QTransform.fromTranslate(-layer_pos.x(), -layer_pos.y())
                painter.setTransform(QTransform.fromTranslate(group_pos.x(),  group_pos.y()) * painter_transform)
                painter.drawImage(0, 0, image_mask)
                painter.end()
                layer.cut_masked(layer_mask)

    def crop_to_content(self) -> None:
        """Crops the layer to remove transparent areas."""
        with self.undo_stack.combining_actions(UndoAction.CROP_GROUP_TO_CONTENT):
            for layer in self.recursive_child_layers:
                if isinstance(layer, (LayerGroup, TextLayer)) or layer.locked or layer.parent_locked:
                    continue
                assert isinstance(layer, (ImageLayer, LayerGroup))
                layer.crop_to_content()

    def set_isolate(self, isolate: bool) -> None:
        """Update the isolate flag.  When isolate is true, child layer compositing is isolated from the rest of
           the image outside of this layer group."""
        if isolate != self._isolate:
            self._isolate = isolate
            self.isolate_changed.emit(self, isolate)
            if self.count > 0:
                self.signal_content_changed(self.bounds)

    def get_qimage(self) -> QImage:
        """Returns combined visible layer content covering the group's bounds, assembled from the tile cache.

        Only tiles that changed since the last call are re-rendered. The returned image is a shallow copy, so painting
        on it leaves the cache unchanged.
        """
        bounds = self.bounds
        if bounds.isEmpty():
            return create_transparent_image(bounds.size())
        self._tiles.discard_outside(bounds)
        if self._image is None or self._image_bounds != bounds:
            self._image = create_transparent_image(bounds.size())
            self._image_bounds = QRect(bounds)
            stale_area = QRegion(bounds)
        else:
            stale_area = self._stale_area.intersected(bounds)
        self._stale_area = QRegion()
        self._tiles.draw_region(self._image, stale_area, bounds.topLeft(), self._render_area)
        return QImage(self._image)

    def cached_image(self, area: QRect, clip: Optional[QRect] = None) -> QImage:
        """Returns the group's content within area, in image coordinates, read from the tile cache.

        Pixels outside the group's bounds, or outside clip when it is given, are transparent. Only the tiles under the
        drawn area are rendered. Like `get_qimage`, this reads the cache as of the last render, so a change still
        waiting on the render timer is missing until `flush_render` runs.
        """
        bounds = self.bounds
        content_area = area.intersected(bounds)
        if clip is not None:
            content_area = content_area.intersected(clip)
        if area == bounds and content_area == bounds:
            return self.get_qimage()
        image = create_transparent_image(area.size())
        if not content_area.isEmpty():
            self._tiles.draw(image, content_area, area.topLeft(), self._render_area)
        return image

    def _render_area(self, image: QImage, area: QRect) -> None:
        """Renders the group's content within area, in image coordinates, into a transparent image the size of area."""
        self.render(base_image=image, transform=QTransform.fromTranslate(-area.x(), -area.y()))

    def preview_image(self) -> QImage:
        """Returns the group's own content for its layer panel preview, covering the group's bounds.

        Like an image layer's preview, this ignores the group's own visibility, opacity and composition mode. Rendering
        never reads the visibility of the groups it is in. Descendants that are hidden themselves, or inside a hidden
        nested group, stay hidden, so a group whose layers are all hidden has a blank preview.
        """
        if self._visible and self._opacity == 1.0 and self._mode == CompositeMode.NORMAL:
            return self.get_qimage()
        bounds = self.bounds
        image = create_transparent_image(bounds.size())
        opacity, mode = self._opacity, self._mode
        # Rendering reads visibility, opacity and mode, so they change without signals and are restored before
        # anything else can read them.
        with self.with_visibility_forced():
            self._opacity, self._mode = 1.0, CompositeMode.NORMAL
            try:
                self.render(base_image=image, transform=QTransform.fromTranslate(-bounds.x(), -bounds.y()))
            finally:
                self._opacity, self._mode = opacity, mode
        return image

    def render(self, base_image: QImage, transform: Optional[QTransform] = None,
               image_bounds: Optional[QRect] = None, z_max: Optional[int] = None,
               image_adjuster: Optional[Callable[['Layer', QImage], QImage]] = None,
               returned_mask: Optional[QImage] = None) -> None:
        """Renders the layer to QImage, optionally specifying render bounds, transformation, a z-level cutoff, and/or
           a final image transformation function.

        Parameters
        ----------
        base_image: QImage
            The base image that all layer content will be painted onto.
        transform: QTransform, optional, default=None
            Optional transformation to apply to image content before rendering. Only translations are supported, any
            other sort of transformation applied to a layer group will result in a ValueError
        image_bounds: QRect, optional, default=None.
            Optional bounds that should be rendered within the base image. If None, the intersection of the base and the
            transformed layer will be used.
        z_max: int, optional, default=None
            If not None, rendering will be blocked at z-levels above this number.
        image_adjuster: Callable[[Layer, QImage], QImage], optional, default=None
            Image adjusting function to pass on to child layers when rendering.
        returned_mask: QImage, optional, default=None
            If not None, draw the rendered bounds onto this image, to use when determining what parts of the base image
            were rendered onto.
        """
        if z_max is not None:
            min_z = self.z_value
            for child in self.recursive_child_layers:
                min_z = min(min_z, child.z_value)
            if min_z > z_max:
                return
        if self.render_would_be_empty(base_image, transform, image_bounds):
            return

        # Validate that transform only contains offset, extract that offset:
        if transform is not None:
            if transform != QTransform.fromTranslate(transform.dx(), transform.dy()):
                raise ValueError('LayerGroup.render called with an incompatible transformation, only translation is '
                                 'supported.')
            transform_offset = QPoint(round(transform.dx()), round(transform.dy()))
        else:
            transform_offset = QPoint()

        # Find the final bounds of all changes within base_image:
        final_bounds = self.bounds.translated(transform_offset)
        if image_bounds is not None:
            final_bounds = final_bounds.intersected(image_bounds)
        base_image_bounds = QRect(QPoint(), base_image.size())
        final_bounds = final_bounds.intersected(base_image_bounds)

        qt_composite_mode = self.composition_mode.qt_composite_mode()
        isolate = self.renders_isolated

        # A pass-through group renders its children straight onto the base, clipped to the final bounds. An isolated
        # group renders them onto a transparent intermediate image, then composites that onto the base with the
        # group's opacity and mode. The intermediate can be skipped when it would be composited at full size and
        # opacity in Normal mode onto a fully transparent base.
        direct_render = not isolate or (qt_composite_mode == QPainter.CompositionMode.CompositionMode_SourceOver
                                        and self.opacity == 1.0 and final_bounds.size() == base_image.size()
                                        and image_is_fully_transparent(base_image))
        if direct_render:
            for layer in reversed(self._layers):
                layer.render(base_image=base_image, transform=QTransform.fromTranslate(transform_offset.x(),
                                                                                       transform_offset.y()),
                             image_bounds=final_bounds, z_max=z_max, image_adjuster=image_adjuster,
                             returned_mask=returned_mask)
            return

        intermediate_base = create_transparent_image(final_bounds.size())
        compositing_mask = create_transparent_image(final_bounds.size())
        layer_translation = QTransform.fromTranslate(-final_bounds.x() + transform_offset.x(),
                                                     -final_bounds.y() + transform_offset.y())
        for layer in reversed(self._layers):
            layer.render(base_image=intermediate_base, transform=layer_translation, z_max=z_max,
                         image_adjuster=image_adjuster, returned_mask=compositing_mask)

        if qt_composite_mode is not None:
            painter = QPainter(base_image)
            painter.setOpacity(self.opacity)
            painter.setCompositionMode(qt_composite_mode)
            painter.drawImage(final_bounds, intermediate_base)
            painter.end()
        else:
            composite_op = self.composition_mode.custom_composite_op()
            composite_transform = QTransform.fromTranslate(final_bounds.x(), final_bounds.y())
            composite_op(intermediate_base, base_image, self.opacity, composite_transform, final_bounds)

        if returned_mask is not None:
            mask_painter = QPainter(returned_mask)
            mask_painter.drawImage(final_bounds, compositing_mask)
            mask_painter.end()

    def set_qimage(self, image: QImage) -> None:
        raise RuntimeError('Tried to directly assign image content to a LayerGroup')

    # LAYER ACCESS / MANIPULATION FUNCTIONS:

    def get_layer_by_index(self, index: int) -> Layer:
        """Returns a layer from the group"""
        assert_valid_index(index, self._layers)
        return self._layers[index]

    def get_layer_by_id(self, layer_id: Optional[int]) -> Optional[Layer]:
        """Returns a layer from the group, or None if no matching layer was found."""
        if layer_id is None:
            return None
        if layer_id == self.id:
            return self
        for layer in self._layers:
            if layer.id == layer_id:
                return layer
            if isinstance(layer, LayerGroup):
                inner_layer = layer.get_layer_by_id(layer_id)
                if inner_layer is not None:
                    return inner_layer
        return None

    def get_layer_index(self, layer: Layer | int) -> Optional[int]:
        """Returns a layer's index in the group, or None if it isn't found."""
        if isinstance(layer, Layer):
            try:
                return self._layers.index(layer)
            except (KeyError, ValueError):
                return None
        if isinstance(layer, int):
            for i in range(self.count):
                if self._layers[i].id == layer:
                    return i
        return None

    def contains(self, child_layer: Layer) -> bool:
        """Returns whether this layer contains a given child layer."""
        return child_layer in self._layers

    def contains_recursive(self, child_layer: Layer) -> bool:
        """Returns whether child_layer is underneath this layer in the layer tree."""
        parent = child_layer.layer_parent
        while parent is not None:
            if parent == self:
                return True
            if isinstance(parent, Layer):
                parent = parent.layer_parent
            else:
                parent = None
        return False

    def remove_layer(self, layer: Layer) -> None:
        """Removes a layer.

        - If the removed layer_index was invalid, throw an assertion error and exit.
        - If the removed layer was active, the previous layer becomes active, or no layer will become active if
          that was the last layer.
        - The 'layer_removed' signal is triggered.
        - If the active layer was after the removed layer, the 'active_layer_index_changed' signal is triggered with
          the adjusted layer_index.
        - If the removed layer was visible, the 'content_changed' signal is triggered.

        Parameters
        ----------
            layer: ImageLayer | int | None, default=None
                The layer object to copy, or its id. If None, the active layer will be used, and the method will fail
                silently if no layer is active.
        """
        assert layer in self._layers, f'layer {layer.name} is not in the image group.'
        layer.content_changed.disconnect(self._layer_content_change_slot)
        if isinstance(layer, TransformLayer):
            layer.transform_changed.disconnect(self._layer_bounds_change_slot)
        elif isinstance(layer, LayerGroup):
            layer.bounds_changed.disconnect(self._layer_bounds_change_slot)
        layer.size_changed.disconnect(self._layer_bounds_change_slot)

        index = self.get_layer_index(layer)
        assert index is not None
        self._layers.pop(index)
        layer.layer_parent = None
        if layer.visible:
            self._trigger_render(self._layer_image_area(layer))
        last_bounds = self._bounds
        bounds = self._get_local_bounds()  # Ensure size is correct
        if bounds != last_bounds:
            self.bounds_changed.emit(self, bounds)
        if isinstance(layer, LayerGroup):
            child_layers = layer.child_layers
            for child_layer in child_layers:
                self.layer_removed.emit(child_layer)
            layer.layer_added.disconnect(self.layer_added)
            layer.layer_removed.disconnect(self.layer_removed)
        self.layer_removed.emit(layer)

    def insert_layer(self, layer: Layer, index: Optional[int]) -> None:
        """Insert a layer into the stack, optionally connect layer signals, and emit all required image stack signals.
           This does not alter the undo history."""
        if index is None:
            index = len(self._layers)
        assert layer not in self._layers, f'layer {layer.name}:{layer.id} is already in the image group.'
        assert layer.undo_stack is self.undo_stack, f'layer {layer.name}:{layer.id} records undo in another stack.'
        empty_image = layer.empty
        assert_valid_index(index, self._layers, allow_end=True)
        layer.content_changed.connect(self._layer_content_change_slot)
        layer_bounds = layer.bounds
        if isinstance(layer, TransformLayer):
            layer_bounds = layer.transformed_bounds
            layer.transform_changed.connect(self._layer_bounds_change_slot)
        elif isinstance(layer, LayerGroup):
            layer.bounds_changed.connect(self._layer_bounds_change_slot)
        bounds_changing = not layer_bounds.isEmpty() and not self._get_local_bounds().contains(layer_bounds)
        layer.size_changed.connect(self._layer_bounds_change_slot)
        self._layers.insert(index, layer)
        layer.layer_parent = self
        if layer.visible and not empty_image:
            self._trigger_render(self._layer_image_area(layer))
        self.layer_added.emit(layer)
        if bounds_changing:
            self._layer_bounds_change_slot(layer)
        if isinstance(layer, LayerGroup):
            for child_layer in layer.recursive_child_layers:
                self.layer_added.emit(child_layer)
            layer.layer_added.connect(self.layer_added)
            layer.layer_removed.connect(self.layer_removed)

    def move_layer(self, layer: Layer, new_index: int) -> None:
        """Moves a layer to a new index.  This does not emit any signals or alter the undo history."""
        assert self.contains(layer) and 0 <= new_index < len(self._layers)
        current_index = self.get_layer_index(layer)
        assert current_index is not None and 0 <= current_index <= len(self._layers)
        if current_index == new_index:
            return
        self._layers.remove(layer)
        self._layers.insert(new_index, layer)
        self._trigger_render(self._layer_image_area(layer))

    def save_state(self) -> Any:
        """Export the current layer state, so it can be restored later."""
        return LayerGroupState(self)

    def restore_state(self, saved_state: Any) -> None:
        """Restore the layer state from a previous saved state."""
        assert isinstance(saved_state, LayerGroupState)
        assert self.id == saved_state.id, (f'saved state from layer {saved_state.id} applied to layer'
                                           f' {self.name}:{self.id}')
        self.set_name(saved_state.name)
        self.set_visible(saved_state.visible)
        self.set_opacity(saved_state.opacity)
        self.set_composition_mode(saved_state.mode)
        self.set_isolate(saved_state.isolate)
        for i, layer in enumerate(saved_state.child_layers):
            layer_at_idx = None if self.count <= i else self.get_layer_by_index(i)
            if layer != layer_at_idx:
                if layer.layer_parent == self:
                    self.move_layer(layer, i)
                else:
                    self.insert_layer(layer, i)
            assert layer.id in saved_state.child_states
            if layer.locked:
                with signals_blocked(layer):
                    layer.set_locked(False)
                    if isinstance(layer, ImageLayer) and layer.alpha_locked:
                        layer.set_alpha_locked(False)
            layer.restore_state(saved_state.child_states[layer.id])
        while self.count > len(saved_state.child_layers):
            extra_layer = self.get_layer_by_index(len(saved_state.child_layers))
            assert extra_layer is not None
            self.remove_layer(extra_layer)

    def set_visible(self, visible: bool) -> None:
        """Sets whether this group is visible, sending `visibility_changed` from every layer inside it with this group
        as the layer argument."""
        if visible != self._visible:
            super().set_visible(visible)
            for layer in self.recursive_child_layers:
                layer.visibility_changed.emit(self, visible)

    def is_empty(self, bounds: Optional[QRect] = None) -> bool:
        """Returns whether this layer contains only fully transparent pixels, optionally restricting the check to a
           bounding rectangle."""
        for layer in self._layers:
            if bounds is not None and isinstance(layer, TransformLayer):
                layer_bounds = map_rect_precise(bounds, layer.transform.inverted()[0]).toAlignedRect()
            else:
                layer_bounds = bounds
            if not layer.is_empty(layer_bounds):
                return False
        return True

    def set_locked(self, locked: bool) -> None:
        """Locks or unlocks the layer."""
        if locked != self.locked:
            super().set_locked(locked)
            self.propagate_parent_lock_signal(self)

    @contextmanager
    def all_signals_delayed(self) -> Generator[None, None, None]:
        """Blocks signals from this layer and all child layers, sending the delayed signals together when the context
           exits."""
        # Cache all signal-relevant non-image data from this layer and all children, recursive.
        content_change_timestamps: dict[Layer, float] = {}
        layer_names: dict[Layer, str] = {}
        visibility_states: dict[Layer, tuple[bool, bool]] = {}
        opacity_states: dict[Layer, float] = {}
        layer_sizes: dict[Layer, QSize] = {}
        layer_modes: dict[Layer, CompositeMode] = {}
        layer_z_values: dict[Layer, int] = {}
        lock_states: dict[Layer, bool] = {}
        parent_states: dict[Layer, Optional[LayerGroup]] = {}
        layer_transforms: dict[TransformLayer, QTransform] = {}
        alpha_lock_states: dict[ImageLayer, bool] = {}
        isolate_states: dict[LayerGroup, bool] = {}
        layer_bounds: dict[LayerGroup, QRect] = {}
        layer_text_data: dict[TextLayer, str] = {}

        all_layers: set[Layer] = {self, *self.recursive_child_layers}
        for layer in all_layers:
            content_change_timestamps[layer] = layer.content_change_timestamp
            layer_names[layer] = layer.name
            visibility_states[layer] = (layer.visible, layer.shown)
            opacity_states[layer] = layer.opacity
            layer_sizes[layer] = layer.size
            layer_modes[layer] = layer.composition_mode
            layer_z_values[layer] = layer.z_value
            lock_states[layer] = layer.locked
            parent = layer.layer_parent
            assert parent is None or isinstance(parent, LayerGroup)
            parent_states[layer] = parent
            if isinstance(layer, TransformLayer):
                layer_transforms[layer] = layer.transform
            if isinstance(layer, ImageLayer):
                alpha_lock_states[layer] = layer.alpha_locked
            if isinstance(layer, LayerGroup):
                isolate_states[layer] = layer.isolate
                layer_bounds[layer] = layer.bounds
            if isinstance(layer, TextLayer):
                layer_text_data[layer] = layer.text_rect.serialize(False)

        try:
            with ExitStack() as stack:
                for layer in all_layers:
                    stack.enter_context(signals_blocked(layer))
                yield
        finally:
            updated_layer_list: set[Layer] = {self, *self.recursive_child_layers}
            for layer in all_layers:
                old_parent = parent_states[layer]
                new_parent = layer.layer_parent
                if old_parent != new_parent:
                    if isinstance(old_parent, LayerGroup) and old_parent in all_layers:
                        old_parent.layer_removed.emit(layer)
                    if isinstance(new_parent, LayerGroup) and new_parent in all_layers:
                        new_parent.layer_added.emit(layer)
                if layer not in updated_layer_list:
                    assert new_parent not in updated_layer_list
                    continue
                if layer.content_change_timestamp > content_change_timestamps[layer]:
                    layer.content_changed.emit(layer, layer.bounds)
                if layer_names[layer] != layer.name:
                    layer.name_changed.emit(layer, layer.name)
                if visibility_states[layer] != (layer.visible, layer.shown):
                    layer.visibility_changed.emit(layer, layer.visible)
                if opacity_states[layer] != layer.opacity:
                    layer.opacity_changed.emit(layer, layer.opacity)
                if layer_modes[layer] != layer.composition_mode:
                    layer.composition_mode_changed.emit(layer, layer.composition_mode)
                if layer_z_values[layer] != layer.z_value:
                    layer.z_value_changed.emit(layer, layer.z_value)
                if lock_states[layer] != layer.locked:
                    layer.lock_changed.emit(layer, layer.locked)
                if isinstance(layer, TransformLayer) and layer_transforms[layer] != layer.transform:
                    layer.transform_changed.emit(layer, layer.transform)
                    layer.content_changed.emit(layer, layer.transform_change_bounds(layer_transforms[layer]))
                if isinstance(layer, ImageLayer) and alpha_lock_states[layer] != layer.alpha_locked:
                    layer.alpha_lock_changed.emit(layer, layer.alpha_locked)
                if isinstance(layer, LayerGroup) and isolate_states[layer] != layer.isolate:
                    layer.isolate_changed.emit(layer, layer.isolate)
                if isinstance(layer, LayerGroup) and layer_bounds[layer] != layer.bounds:
                    layer.bounds_changed.emit(layer, layer.bounds)
                if isinstance(layer, TextLayer) and layer_text_data[layer] != layer.text_rect.serialize(False):
                    layer.text_data_changed.emit(layer.text_rect)

    def propagate_parent_lock_signal(self, source: Layer) -> None:
        """Pass on the lock signal from a parent layer through all child layers as appropriate."""
        assert source == self or isinstance(source, LayerParent) and source.contains_recursive(self)
        if not source.locked and self.locked:
            return
        for layer in self._layers:
            if source.locked or not layer.locked:
                layer.lock_changed.emit(source, source.locked)
            if isinstance(layer, LayerGroup):
                layer.propagate_parent_lock_signal(source)

    def _layer_content_change_slot(self, layer: Layer, changed_rect: QRect) -> None:
        if layer in self._layers and layer.content_change_timestamp > self.content_change_timestamp:
            if isinstance(layer, TransformLayer):
                changed_rect = layer.map_changed_rect_to_image(changed_rect)
            self._trigger_render(changed_rect)

    def _layer_bounds_change_slot(self, layer: Layer, _=None) -> None:
        if layer in self._layers:
            last_bounds = self._bounds
            bounds = self._get_local_bounds()  # Ensure size is correct
            if bounds != last_bounds:
                self.bounds_changed.emit(self, bounds)
                if bounds.size() != last_bounds.size() and layer.content_change_timestamp \
                        > self.content_change_timestamp:
                    # The child's content change that moved the bounds reported its own area, so this render only
                    # resizes the cached image.
                    self._trigger_render(QRect())

    def flush_render(self) -> None:
        """Runs any scheduled render now, so the cached image, the pixmap and content_changed listeners are current.

        Child groups flush first, since a child group's render schedules its parent's.
        """
        for layer in self._layers:
            if isinstance(layer, LayerGroup):
                layer.flush_render()
        if self._render_timer.isActive():
            self._start_render()

    @staticmethod
    def _layer_image_area(layer: Layer) -> QRect:
        """Returns the image area a child layer's content covers, which adding, removing or restacking it changes."""
        if isinstance(layer, TransformLayer):
            return layer.map_changed_rect_to_image(layer.bounds)
        return layer.bounds

    def _trigger_render(self, changed_area: QRect) -> None:
        """Schedules a render that reports changed_area, in image coordinates, united with every other area scheduled
           since the last render."""
        if not changed_area.isEmpty():
            self._changed_area = QRect(changed_area) if self._changed_area.isEmpty() \
                else self._changed_area.united(changed_area)
        if not self._render_timer.isActive():
            self._render_timer.start()

    def signal_content_changed(self, change_bounds: QRect, pixels_changed: bool = True) -> None:
        """Invalidates the cached tiles within change_bounds and the pixmap, then sends the content change signal.

        Empty change_bounds invalidate every tile. Content outside non-empty change_bounds must be unchanged, or the
        cache keeps showing the old content there.
        """
        if change_bounds.isEmpty():
            self._tiles.clear()
            self._image = None
            self._stale_area = QRegion()
        else:
            self._tiles.invalidate(change_bounds)
            if self._image is not None:
                self._stale_area += self._tiles.tile_aligned(change_bounds)
        self.invalidate_pixmap()
        super().signal_content_changed(change_bounds, pixels_changed)

    def _start_render(self) -> None:
        """Invalidates the cached image and reports the union of the areas scheduled since the last render."""
        self._get_local_bounds()  # Ensure size is correct. A size change schedules this render again.
        self._render_timer.stop()
        changed_area = self._changed_area
        self._changed_area = QRect()
        self.signal_content_changed(changed_area)


class LayerGroupState:
    """Preserves a copy of a layer group's state."""

    def __init__(self, layer: LayerGroup) -> None:
        self.name = layer.name
        self.id = layer.id
        self.visible = layer.visible
        self.opacity = layer.opacity
        self.mode = layer.composition_mode
        self.isolate = layer.isolate
        self.child_states: dict[int, ImageLayerState | LayerGroupState] = {}
        self.child_layers: list[Layer] = []
        for i in range(layer.count):
            child = layer.get_layer_by_index(i)
            self.child_layers.append(child)
            self.child_states[child.id] = child.save_state()
