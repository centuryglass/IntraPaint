"""The edited image: a `LayerStack` with an image size, a selection layer, a generation area and rendering."""
import logging
import os
from typing import Optional, Callable

from PIL import Image
from PySide6.QtCore import QSize, QPoint, QRect, Signal, QTimer
from PySide6.QtGui import QPixmap, QImage, QTransform
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.context_pins import ContextPins
from intrapaint.image.layers.canvas_follower import CanvasFollower
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_clipboard import LayerClipboard
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.layer_stack import LayerStack, DEFAULT_LAYER_NAME, FIRST_DEFAULT_LAYER_NUMBER
from intrapaint.image.layers.selection_layer import SelectionLayer
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.text_layer import TextLayer
from intrapaint.image.ora_foreign_data import OraForeignDocumentData
from intrapaint.image.text_rect import TextRect
from intrapaint.image.undo_size import held_buffers
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack
from intrapaint.util.visual.geometry_utils import adjusted_placement_in_bounds
from intrapaint.util.visual.image_utils import create_transparent_image
from intrapaint.util.visual.pil_image_utils import pil_image_to_qimage

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.image_stack'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


NEW_IMAGE_LAYER_GROUP_NAME = _tr('new image')


SELECTION_UPDATE_DELAY_MS = 50


class ImageStack(LayerStack):
    """Manages an edited image composed of multiple layers."""
    generation_area_bounds_changed = Signal(QRect)
    size_changed = Signal(QSize)
    document_changed = Signal()
    """Emitted after `load_image` or `load_layer_stack` replaces the document, even at the same size.

    State that belongs to one document, outside the image stack, clears itself here."""

    def __init__(self,
                 image_size: QSize,
                 generation_area_size: QSize,
                 min_generation_area_size: QSize,
                 max_generation_area_size: QSize,
                 undo_stack: UndoStack,
                 app_config: AppConfig,
                 cache: Cache) -> None:
        """Initializes the image stack with an empty initial layer, recording its edits in `undo_stack`."""
        super().__init__(NEW_IMAGE_LAYER_GROUP_NAME, undo_stack)
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._size = image_size
        # Another program's data from the loaded .ora file. Only `open_raster` uses it, and every load clears it.
        self.ora_foreign_data: Optional[OraForeignDocumentData] = None
        self._min_generation_area_size = min_generation_area_size
        self._max_generation_area_size = max_generation_area_size
        self._generation_area = QRect(0, 0, generation_area_size.width(), generation_area_size.height())
        self.clipboard = LayerClipboard(self)
        self.generation_area = self._generation_area

        def _update_gen_area_size(size: QSize) -> None:
            if size != self._generation_area.size():
                self.generation_area = QRect(self._generation_area.topLeft(), size)

        cache.connect(self, Cache.EDIT_SIZE, _update_gen_area_size)

        # Create selection layer:
        self._selection_layer = SelectionLayer(image_size, self.generation_area_bounds_changed, undo_stack,
                                               app_config)
        self._selection_layer.update_generation_area(self._generation_area)
        self._context_pins = ContextPins(undo_stack)
        self._canvas_followers: list[CanvasFollower] = [self._selection_layer, self._context_pins]

        self._selection_update_timer = QTimer()
        self._selection_update_timer.setInterval(SELECTION_UPDATE_DELAY_MS)
        self._selection_update_timer.setSingleShot(True)
        # Bound methods, as in `LayerStack.__init__`, so the connections don't keep the stack alive:
        self._selection_update_timer.timeout.connect(self._refresh_selection_bounds)

        # Layer stack update handling:
        def _set_name(name: str) -> None:
            self._layer_stack.set_name(os.path.basename(name))

        cache.connect(self._layer_stack, Cache.LAST_FILE_PATH, _set_name)
        self._layer_stack.content_changed.connect(self._schedule_selection_refresh)
        self._layer_stack.visibility_changed.connect(self._schedule_selection_refresh)
        self._layer_stack.opacity_changed.connect(self._schedule_selection_refresh)
        self._layer_stack.composition_mode_changed.connect(self._schedule_selection_refresh)

        # Selection update handling:

        self._selection_layer.content_changed.connect(self._selection_layer_updated)

    # PROPERTY DEFINITIONS:

    @property
    def app_config(self) -> AppConfig:
        """Returns the application settings this stack reads, which `canvas_ops`, `layer_content_ops` and
        `image_stack_queries` read too."""
        return self._app_config()

    @property
    def cache(self) -> Cache:
        """Returns the saved editor state this stack reads and writes, which `canvas_ops` and `image_stack_queries`
        read too."""
        return self._cache()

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
    def context_pins(self) -> ContextPins:
        """Returns the context pins that stretch the inpainting crop."""
        return self._context_pins

    @property
    def canvas_followers(self) -> list[CanvasFollower]:
        """Returns the objects that follow every canvas geometry change, in the order they were added."""
        return list(self._canvas_followers)

    def add_canvas_follower(self, follower: CanvasFollower) -> None:
        """Adds an object that follows every later canvas geometry change and load. The selection layer and context
        pins are added at construction."""
        assert follower not in self._canvas_followers
        self._canvas_followers.append(follower)

    def remove_canvas_follower(self, follower: CanvasFollower) -> None:
        """Stops an object from following canvas geometry changes."""
        self._canvas_followers.remove(follower)

    @property
    def bounds(self) -> QRect:
        """Gets image geometry as a QRect. Image position will always be 0,0, so this is mostly a convenience function
           for assorted rectangle calculations."""
        return QRect(QPoint(0, 0), self._size)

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
                    if next_bounds.size() != self.cache.get(Cache.EDIT_SIZE):
                        self.cache.set(Cache.EDIT_SIZE, QSize(self._generation_area.size()))

            action_type = UndoAction.GENERATION_AREA
            self.undo_stack.commit_action(lambda: update_fn(bounds_rect),
                                      lambda: update_fn(last_bounds),
                                      action_type, merge_target=self)

    # IMAGE ACCESS / MANIPULATION FUNCTIONS:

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

        self.undo_stack.commit_action(_create_new, _remove_new, UndoAction.CREATE_LAYER,
                                      undone_buffers=held_buffers(layer))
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

        self.undo_stack.commit_action(_create_new, _remove_new, UndoAction.CREATE_TEXT_LAYER,
                                      undone_buffers=held_buffers(layer))
        return layer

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
        """Removes every layer, and resets every canvas follower for a canvas of `new_size`."""
        self.ora_foreign_data = None
        for follower in self._canvas_followers:
            follower.canvas_reset(new_size)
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
        self.flush_content_changed()

    # INTERNAL:

    def _refresh_selection_bounds(self) -> None:
        """Grows or shrinks the selection layer to cover both the canvas and all layer content."""
        selection_bounds = self._selection_layer.transformed_bounds
        content_bounds = self._layer_stack.bounds.united(self.bounds)
        if not selection_bounds == content_bounds:
            self._selection_layer.adjust_local_bounds(self._selection_layer.map_rect_from_image(content_bounds), False)

    def _schedule_selection_refresh(self, *_args) -> None:
        """Schedules a selection bounds refresh after the root group's content or display properties change."""
        if not self._selection_update_timer.isActive():
            self._selection_update_timer.start()

    def _selection_layer_updated(self, *_args) -> None:
        """Refresh appropriate caches and send on signals if the selection layer changes."""
        if self._selection_layer.visible:
            self.emit_content_changed()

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
                self.cache.set(Cache.EDIT_SIZE, QSize(bounds_rect.size()))
            self.generation_area_bounds_changed.emit(bounds_rect)

    def update_z_values(self) -> None:
        """Reassigns every layer's z-value from its position in the flattened stack, keeping the selection layer above
        them all."""
        self.selection_layer.z_value = 1
        super().update_z_values()
