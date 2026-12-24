"""Generic interface for image filtering functions.

Handles the process of opening modal windows to apply the filter and provides the information needed to add the
function as a menu action.
"""
import math
from functools import partial
from typing import Callable, Optional, Any

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QImage, QPainter, QTransform, QIcon
from PySide6.QtWidgets import QApplication

from intrapaint.config.key_config import KeyConfig
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import get_layer_selection_mask
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.ui.modal.image_filter_modal import ImageFilterModal
from intrapaint.undo_actions import UndoAction
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.parameter import Parameter
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.image_utils import (get_transparency_tile_pixmap, image_content_bounds,
                                                image_data_as_numpy_8bit, numpy_bounds_index, ARGB32_ALPHA)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.filter.filter'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ACTION_NAME_FILTER = _tr('Apply image filter')


ICON_PATH_FILTER_GENERIC = f'{RESOURCES_DIR}/icons/tools/filter_icon.svg'


class ImageFilter:
    """Interface for image filtering functions exposed through a modal UI."""

    def __init__(self, image_stack: ImageStack, icon_path=ICON_PATH_FILTER_GENERIC) -> None:
        self._image_stack = image_stack
        self._filter_selection_only = True
        self._filter_active_layer_only = True
        self._icon = QIcon(icon_path)

    @property
    def selection_only(self) -> bool:
        """Controls whether the filter will only be applied to selected areas."""
        return self._filter_selection_only

    @selection_only.setter
    def selection_only(self, use_selection_only: bool) -> None:
        self._filter_selection_only = use_selection_only

    @property
    def active_layer_only(self) -> bool:
        """Controls whether the filter will only be applied to the active layer, or to all visible layers."""
        return self._filter_active_layer_only

    @active_layer_only.setter
    def active_layer_only(self, use_active_only: bool) -> None:
        self._filter_active_layer_only = use_active_only

    def is_local(self) -> bool:
        """Indicates whether the filter operates independently on each pixel (True) or takes neighboring pixels
        into account (False)."""
        return True

    def radius(self, _parameter_values: list[Any]) -> float:
        """Given a set of valid parameters, estimate how far each pixel's influence extends in the final image."""
        return 0.0

    def get_filter_modal(self, app_state: AppStateTracker, key_config: KeyConfig) -> ImageFilterModal:
        """Creates and returns a modal widget that applies the filter to the edited image, updating `app_state`.
        `key_config` defines the modal's key bindings."""
        self.selection_only = not self._image_stack.selection_layer.empty
        modal = ImageFilterModal(self.get_name(),
                                 self.get_modal_description(),
                                 self.get_parameters(),
                                 self.prepare_preview,
                                 partial(self.apply_filter, app_state=app_state),
                                 key_config,
                                 self.selection_only,
                                 self.active_layer_only,
                                 self.prepare_original_preview)

        def _set_active_only(active_only: bool) -> None:
            self.active_layer_only = active_only

        modal.filter_active_only.connect(_set_active_only)
        modal.setWindowIcon(self.get_icon())

        def _set_selection_only(selection_only: bool) -> None:
            self.selection_only = selection_only

        modal.filter_selection_only.connect(_set_selection_only)
        return modal

    def get_name(self) -> str:
        """Return the filter's name string."""
        raise NotImplementedError()

    def get_icon(self) -> QIcon:
        """Return the filter's icon."""
        return self._icon

    def get_modal_description(self) -> str:
        """Returns the modal's description string."""
        raise NotImplementedError()

    def get_config_key(self) -> str:
        """Returns the KeyConfig key used to load menu item info and keybindings."""
        raise NotImplementedError()

    def get_filter(self) -> Callable[..., QImage]:
        """Returns the filter's image variable filtering function."""
        raise NotImplementedError()

    def get_parameters(self) -> list[Parameter]:
        """Returns definitions for the non-image parameters passed to the filtering function."""
        return []

    def validate_parameter_values(self, parameter_values: list[Any]) -> None:
        """Raise an exception if a set of parameter values is not valid for this filter."""
        parameters = self.get_parameters()
        if len(parameter_values) != len(parameters):
            raise ValueError(f'Expected {len(parameters)} parameters, got {len(parameter_values)}')
        for i, parameter in enumerate(parameters):
            parameter.validate(parameter_values[i])

    def _filter_layer_image(self, filter_param_values: list[Any], layer_id: int, layer_image: QImage) -> bool:
        """Apply any required filtering in-place to a layer image, returning whether changes were made."""
        layer = self._image_stack.get_layer_by_id(layer_id)
        assert layer is not None
        if isinstance(layer, LayerGroup):
            return False
        if self._filter_active_layer_only:
            active_layer = self._image_stack.active_layer
            if active_layer.id != layer_id and not (isinstance(active_layer, LayerGroup)
                                                    and active_layer.contains_recursive(layer)):
                return False
        if self._filter_selection_only:
            if isinstance(layer, TransformLayer):
                layer_bounds = layer.transformed_bounds
            else:
                layer_bounds = layer.bounds
            selection_bounds = self._image_stack.selection_layer.map_rect_from_image(layer_bounds)
            if self._image_stack.selection_layer.is_empty(selection_bounds):
                return False
            layer_mask = get_layer_selection_mask(self._image_stack, layer)
            if layer_mask.size() != layer_image.size():
                layer_mask = layer_mask.scaled(layer_image.width(), layer_image.height())
            masked_bounds = image_content_bounds(layer_mask)
            if not self.is_local():
                radius = math.ceil(self.radius(filter_param_values))
                masked_bounds.adjust(-radius, -radius, radius, radius)
                masked_bounds = masked_bounds.intersected(layer.bounds)
            if masked_bounds.size() == layer_image.size():
                filtered_selection_image = self.get_filter()(layer_image, *filter_param_values)
            else:
                filtered_section = layer_image.copy(masked_bounds)
                filtered_selection_image = self.get_filter()(filtered_section, *filter_param_values)
            # Copy filtered content into masked areas:

            np_mask = image_data_as_numpy_8bit(layer_mask)
            np_filtered = image_data_as_numpy_8bit(filtered_selection_image)
            np_final = image_data_as_numpy_8bit(layer_image)

            if masked_bounds != layer.bounds:
                np_mask = numpy_bounds_index(np_mask, masked_bounds)
                np_final = numpy_bounds_index(np_final, masked_bounds)
            selected = np_mask[:, :, ARGB32_ALPHA] > 0
            np_final[selected, :] = np_filtered[selected, :]
        else:
            filtered_image = self.get_filter()(layer_image, *filter_param_values)
            painter = QPainter(layer_image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(QPoint(), filtered_image)
            painter.end()
        return True

    def get_preview_image(self, filter_param_values: list[Any]) -> QImage:
        """
        Generate a preview of how the filter will be applied with given parameter values.
        Parameters
        ----------
            filter_param_values: list
                Parameter values to use, fitting the definitions the filter provides through get_parameters.
        Returns
        -------
            QImage:
                The new preview image, possibly downscaled to avoid excess image processing time.
        """
        return self.prepare_preview(filter_param_values)()

    def prepare_preview(self, filter_param_values: list[Any]) -> Callable[[], QImage]:
        """
        Set up a filter preview on the main thread, returning a function that renders it and is safe to run on a
        worker thread. Anything that needs a QPixmap or reads UI state happens here, not in the returned function.
        """
        return self._prepare_render(filter_param_values)

    def prepare_original_preview(self) -> Callable[[], QImage]:
        """Like `prepare_preview`, for the same region with no filter applied."""
        return self._prepare_render(None)

    def _prepare_render(self, filter_param_values: Optional[list[Any]]) -> Callable[[], QImage]:
        """Prepares a preview render, filtered with the given values or, with None, unfiltered."""
        bounds = self._image_stack.layer_stack.bounds
        preview_bounds = QRect(bounds)
        if self.active_layer_only:
            active_layer = self._image_stack.active_layer
            if isinstance(active_layer, TransformLayer):
                active_bounds = active_layer.transformed_bounds
            else:
                active_bounds = active_layer.bounds
            preview_bounds = preview_bounds.intersected(active_bounds)
        if self._filter_selection_only:
            selection_bounds = self._image_stack.selection_layer.get_content_bounds()
            if not selection_bounds.isEmpty() and preview_bounds.contains(selection_bounds):
                preview_bounds = preview_bounds.intersected(selection_bounds)
        change_size = QSize(preview_bounds.size())
        preview_bounds.setX(max(bounds.x(), preview_bounds.x() - round(change_size.width() * 0.1)))
        preview_bounds.setWidth(min(bounds.x() + bounds.width() - preview_bounds.x(),
                                    round(change_size.width() * 1.2)))
        preview_bounds.setY(max(bounds.y(), preview_bounds.y() - round(change_size.height() * 0.1)))
        preview_bounds.setHeight(min(bounds.y() + bounds.height() - preview_bounds.y(),
                                     round(change_size.height() * 1.2)))
        if preview_bounds.isEmpty():
            return QImage

        preview_transform = QTransform.fromTranslate(-preview_bounds.x(), -preview_bounds.y())
        preview_image = QImage(preview_bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
        background_painter = QPainter(preview_image)
        transparency_pattern = get_transparency_tile_pixmap()
        background_painter.drawTiledPixmap(0, 0, preview_image.width(), preview_image.height(), transparency_pattern)
        background_painter.end()

        def apply_filter(layer: Layer, layer_image: QImage) -> QImage:
            """Apply the filter to each layer image as an intermediate step."""
            if filter_param_values is not None:
                self._filter_layer_image(filter_param_values, layer.id, layer_image)
            return layer_image

        def _render_preview() -> QImage:
            self._image_stack.render(base_image=preview_image, transform=preview_transform,
                                     image_adjuster=apply_filter)
            return preview_image
        return _render_preview

    def apply_filter(self, filter_param_values: list[Any], app_state: AppStateTracker) -> None:
        """
        Applies the filter to the image stack, running filter operations in another thread to prevent hanging.

        Parameters
        ----------
            filter_param_values: list
                Parameter values to use, fitting the definitions the filter provides through get_parameters.
            app_state: AppStateTracker
                Reads `APP_STATE_LOADING` while the filter runs, and `APP_STATE_EDITING` once it finishes.
        """
        updated_layer_images: dict[int, QImage] = {}

        to_convert: list[NonDestructiveLayer] = []
        changed_parent_group: Optional[LayerGroup] = None
        if self._filter_active_layer_only:
            active_layer = self._image_stack.active_layer
            if isinstance(active_layer, LayerGroup):
                changed_parent_group = active_layer
            elif isinstance(active_layer, NonDestructiveLayer) \
                    and not active_layer.locked and not active_layer.parent_locked:
                to_convert.append(active_layer)
        else:
            changed_parent_group = self._image_stack.layer_stack
        if changed_parent_group is not None:
            for child_layer in changed_parent_group.recursive_child_layers:
                if isinstance(child_layer, NonDestructiveLayer) \
                        and not child_layer.locked and not child_layer.parent_locked:
                    to_convert.append(child_layer)

        layer_names = [layer.name for layer in to_convert]
        if len(to_convert) > 0 \
                and not NonDestructiveLayer.confirm_or_cancel_render_to_image(layer_names, ACTION_NAME_FILTER):
            return
        for non_destructive_layer in to_convert:
            self._image_stack.replace_layer_with_image(non_destructive_layer)

        def _filter_images() -> None:
            layer_images: dict[int, QImage] = {}
            if self._filter_selection_only:
                selection_bounds = self._image_stack.selection_layer.get_content_bounds()
            else:
                selection_bounds = None
            for layer in self._image_stack.image_layers:
                if selection_bounds is not None and not selection_bounds.intersects(layer.transformed_bounds):
                    continue
                layer_image = layer.image
                image_changed = self._filter_layer_image(filter_param_values, layer.id, layer_image)
                if image_changed:
                    layer_images[layer.id] = layer_image
            for layer_id, image in layer_images.items():
                updated_layer_images[layer_id] = image

        task = AsyncTask(_filter_images, app_state)

        # _finish must not reference task: the task's connection holds _finish, so that would leave a reference cycle.
        def _finish() -> None:
            app_state.set_app_state(APP_STATE_EDITING)
            if len(updated_layer_images) == 0:
                return
            source_images: dict[int, QImage] = {}
            for layer_id in updated_layer_images:
                layer = self._image_stack.get_layer_by_id(layer_id)
                assert layer is not None
                source_images[layer_id] = layer.image

            def _apply_filters():
                for updated_id, image in updated_layer_images.items():
                    updated_layer = self._image_stack.get_layer_by_id(updated_id)
                    if isinstance(updated_layer, (ImageLayer, LayerGroup)):
                        updated_layer.set_image(image)

            def _undo_filters():
                for updated_id, image in source_images.items():
                    updated_layer = self._image_stack.get_layer_by_id(updated_id)
                    if isinstance(updated_layer, (ImageLayer, LayerGroup)):
                        updated_layer.set_image(image)

            buffers = held_buffers(*source_images.values(), *updated_layer_images.values())
            self._image_stack.undo_stack.commit_action(_apply_filters, _undo_filters, UndoAction.FILTER,
                                                       label=self.get_name(),
                                                       done_buffers=buffers, undone_buffers=buffers)

        task.finish_signal.connect(_finish)
        task.start()
