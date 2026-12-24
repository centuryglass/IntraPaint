"""A layer used to mark masked regions for inpainting."""
import logging
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import QRect, QPoint, QSize, Qt, SignalInstance, QByteArray, QDataStream, QIODevice
from PySide6.QtGui import QImage, QPolygonF, QPainter, QPainterPath, QColor, QTransform
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.config import ConfigRef
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.undo_size import held_buffers
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStack
from intrapaint.util.visual.image_utils import NpAnyArray
from intrapaint.util.visual.selection_mode import SelectionMode
from intrapaint.util.visual.tiled_mask import TiledMask, FULL_VALUE

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'image.layers.selection_layer'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


logger = logging.getLogger(__name__)

SELECTION_LAYER_NAME = _tr('Selection')
DEFAULT_BRUSH_COLOR_STR = '#55ff0000'

# Pixels around a bounded change whose outline polygons are re-traced, in addition to the change itself.
OUTLINE_RETRACE_MARGIN = 10

# Side length in pixels of the grid cells `_OutlineIndex` sorts polygons into.
OUTLINE_GRID_CELL_SIZE = 128


def _mask_array(mask: QImage) -> NpAnyArray:
    """Returns a writable (height, width) view of an Alpha8 image, without the padding at the end of each row.

    The view doesn't keep the image alive, so the caller must hold a reference to it while using the view.
    """
    assert mask.format() == QImage.Format.Format_Alpha8
    image_ptr = mask.bits()
    assert image_ptr is not None, 'Selection mask was invalid'
    return np.ndarray(shape=(mask.height(), mask.bytesPerLine()), dtype=np.uint8, buffer=image_ptr)[:, :mask.width()]


def _binary_mask(image: QImage) -> QImage:
    """Returns a new Alpha8 image that is 255 wherever the image has any alpha, and 0 elsewhere."""
    if image.format() == QImage.Format.Format_Alpha8:
        mask = image.copy()
        array = _mask_array(mask)
        array[...] = cv2.threshold(array, 0, 255, cv2.THRESH_BINARY)[1]
        return mask
    if image.format() not in (QImage.Format.Format_ARGB32_Premultiplied, QImage.Format.Format_ARGB32):
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    image_ptr = image.constBits()
    assert image_ptr is not None, 'Selection image was invalid'
    pixels = np.ndarray(shape=(image.height(), image.width(), 4), dtype=np.uint8, buffer=image_ptr)
    mask = QImage(image.size(), QImage.Format.Format_Alpha8)
    _mask_array(mask)[...] = cv2.threshold(cv2.extractChannel(pixels, 3), 0, 255, cv2.THRESH_BINARY)[1]
    return mask


def _array_bounds(array: NpAnyArray) -> QRect:
    """Returns the smallest rectangle containing every nonzero element of a 2D array, or a null QRect if none."""
    rows = np.flatnonzero(array.any(axis=1))
    if rows.size == 0:
        return QRect()
    cols = np.flatnonzero(array.any(axis=0))
    return QRect(int(cols[0]), int(rows[0]), int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1))


def _area(array: NpAnyArray, rect: QRect) -> NpAnyArray:
    return array[rect.y():rect.y() + rect.height(), rect.x():rect.x() + rect.width()]


def _alpha8_image(array: NpAnyArray) -> QImage:
    """Returns a new Alpha8 image holding a 2D uint8 array's values."""
    array = np.ascontiguousarray(array)
    height, width = array.shape
    return QImage(array.data, width, height, width, QImage.Format.Format_Alpha8).copy()


def _polygons_from_points(points: NpAnyArray, counts: NpAnyArray) -> list[QPolygonF]:
    """Builds one QPolygonF per run of `counts` rows in a (n, 2) point array, without a QPointF per point.

    The points are serialized in QDataStream's QPolygonF format, a little-endian uint32 point count followed by each
    point as two float64s, and read back in one pass.
    """
    point_bytes = np.ascontiguousarray(points, dtype='<f8').view(np.uint8).ravel()
    header_positions = np.repeat((np.cumsum(counts) - counts) * 16, 4)
    data = QByteArray(np.insert(point_bytes, header_positions, counts.astype('<u4').view(np.uint8)).tobytes())
    stream = QDataStream(data, QIODevice.OpenModeFlag.ReadOnly)  # The stream doesn't keep `data` alive.
    stream.setByteOrder(QDataStream.ByteOrder.LittleEndian)
    polygons = []
    for _ in range(len(counts)):
        polygon = QPolygonF()
        stream >> polygon  # pylint: disable=pointless-statement
        polygons.append(polygon)
    assert stream.status() == QDataStream.Status.Ok and stream.atEnd()
    return polygons


class _OutlineIndex:
    """Holds the selection outline polygons, sorted into a grid by bounding rect so a bounded edit visits only nearby
    polygons.

    Each polygon's bounds are cached as the QRect `QPolygonF.boundingRect().toAlignedRect()` would give.
    """

    def __init__(self) -> None:
        self._polygons: dict[int, tuple[QPolygonF, QRect]] = {}
        self._grid: dict[tuple[int, int], set[int]] = {}
        self._next_id = 0

    def polygons(self) -> list[QPolygonF]:
        """Returns the polygons in the order they were added."""
        return [polygon for polygon, _ in self._polygons.values()]

    def clear(self) -> None:
        """Removes every polygon."""
        self._polygons.clear()
        self._grid.clear()

    @staticmethod
    def _cells(bounds: QRect) -> list[tuple[int, int]]:
        """Returns the grid cells a rectangle touches, counting its right and bottom edges."""
        x_range = range(bounds.x() // OUTLINE_GRID_CELL_SIZE,
                        (bounds.x() + bounds.width()) // OUTLINE_GRID_CELL_SIZE + 1)
        return [(x, y) for y in range(bounds.y() // OUTLINE_GRID_CELL_SIZE,
                                      (bounds.y() + bounds.height()) // OUTLINE_GRID_CELL_SIZE + 1) for x in x_range]

    def add(self, points: NpAnyArray, counts: NpAnyArray) -> None:
        """Adds one polygon per run of `counts` rows in a (n, 2) array of integral image coordinates."""
        if len(counts) == 0:
            return
        starts = np.cumsum(counts) - counts
        mins = np.minimum.reduceat(points, starts, axis=0).astype(int).tolist()
        maxes = np.maximum.reduceat(points, starts, axis=0).astype(int).tolist()
        for polygon, (left, top), (right, bottom) in zip(_polygons_from_points(points, counts), mins, maxes):
            bounds = QRect(left, top, right - left, bottom - top)
            polygon_id = self._next_id
            self._next_id += 1
            self._polygons[polygon_id] = (polygon, bounds)
            for cell in self._cells(bounds):
                self._grid.setdefault(cell, set()).add(polygon_id)

    def remove_connected(self, area: QRect) -> QRect:
        """Removes every polygon whose bounds touch the area, growing the area to hold each one, and returns the area.

        Each removed polygon's bounds, plus one pixel, join the area before the search continues, so the result
        overlaps no remaining polygon's bounds.
        """
        expanded = True
        while expanded:
            expanded = False
            for cell in self._cells(area):
                for polygon_id in list(self._grid.get(cell, ())):
                    if polygon_id not in self._polygons:  # Removed through an earlier cell in this pass
                        continue
                    bounds = self._polygons[polygon_id][1]
                    if bounds.intersects(area):
                        area = area.united(bounds.adjusted(-1, -1, 1, 1))
                        self._remove(polygon_id)
                        expanded = True
        return area

    def _remove(self, polygon_id: int) -> None:
        _, bounds = self._polygons.pop(polygon_id)
        for cell in self._cells(bounds):
            cell_ids = self._grid[cell]
            cell_ids.discard(polygon_id)
            if not cell_ids:
                del self._grid[cell]


class SelectionLayer(ImageLayer):
    """A layer used to select regions for editing or inpainting.

    The selection layer has the following properties:

    - Only one selection layer ever exists, and its size always matches the image size.
    - Layer data is 1-bit, stored in `_mask`, a `TiledMask` holding 0 or 255, so memory follows the selected area.
      `ImageLayer._image` stays a null image. `get_qimage`, `image` and `mask_image` build ARGB32_Premultiplied
      images from the mask on each read, with pixels either #00000000 or the opaque selection color. `set_image`,
      `borrow_image` and `compose` accept any alpha content and keep every pixel with nonzero alpha.
    - Undo history and saved states hold `TiledMask` copies, which share unchanged tiles.
    - The layer cannot be copied.
    - Selection bounds are available as polygons through the `outline` property
    - When the "inpaint selected area only" option is checked, the mask layer pixmap will track the masked area bounds.
    - Functions are provided to adjust the selection area.
    - It is a `CanvasFollower`, so canvas geometry changes redraw the mask with the image.

    The following properties can't be defined within this class itself, but should be enforced by the image stack:
    - The selection layer is always above all other layers.
    - The selection layer cannot be deleted or moved.
    - The selection layer can't be set as the active layer.
    - Contents are not saved.
    """

    def __init__(self, size: QSize, generation_window_signal: SignalInstance, undo_stack: UndoStack,
                 app_config: AppConfig) -> None:
        """Initializes a new selection layer, drawn in `app_config`'s selection color."""
        app_config_ref = ConfigRef(app_config)
        self._outline = _OutlineIndex()
        self._generation_area = QRect()
        self._bounding_box: Optional[QRect] = None
        self._selection_color = QColor()
        self._selected_count = 0  # Number of selected pixels in the mask
        self._mask = TiledMask(QSize(0, 0))
        self._borrowed: Optional[QImage] = None  # Scratch image handed out by borrow_image
        super().__init__(size, SELECTION_LAYER_NAME, undo_stack)

        def _update_color(color_str: str) -> None:
            if color_str == self._selection_color.name():
                return
            self._selection_color = QColor(color_str)
            if self._selection_color.alpha() == 0:
                logger.error(f'Invalid full-transparent selection color {self._selection_color.name()}'
                             f', restoring default {DEFAULT_BRUSH_COLOR_STR}')
                self._selection_color = QColor(DEFAULT_BRUSH_COLOR_STR)
                app_config_ref().set(AppConfig.SELECTION_COLOR, DEFAULT_BRUSH_COLOR_STR)
            self.opacity = self._selection_color.alphaF()
            self.signal_content_changed(self.bounds)  # Images built from the mask use the new color
        _update_color(app_config.get(AppConfig.SELECTION_COLOR))
        app_config.connect(self, AppConfig.SELECTION_COLOR, _update_color)

        self.transform_changed.connect(lambda layer, matrix: self._update_bounds())
        generation_window_signal.connect(self.update_generation_area)

    def update_generation_area(self, new_area: QRect) -> None:
        """Update the area marked for image generation."""
        self._generation_area = QRect(new_area)
        self._update_bounds()
        self.signal_content_changed(self.bounds)

    # Disabling unwanted layer functionality:
    def copy(self) -> 'SelectionLayer':
        """Disallow selection layer copies."""
        raise RuntimeError('The selection layer cannot be copied.')

    @property
    def outline(self) -> list[QPolygonF]:
        """Access the selection outline polygons directly."""
        return self._outline.polygons()

    def _update_bounds(self) -> None:
        """Update saved selection bounds within the generation window."""
        if self._mask.size.isEmpty():
            return
        pos = self.position
        search_area = QRect(self._generation_area).translated(-pos.x(), -pos.y()).intersected(self._mask.bounds)
        if self._selected_count == 0 or search_area.isEmpty():
            self._bounding_box = None
            return
        search_image = self._mask.to_alpha8(search_area)
        bounds = _array_bounds(_mask_array(search_image))
        if bounds.isNull():
            self._bounding_box = None
        else:
            self._bounding_box = bounds.translated(search_area.topLeft() + pos)

    def save_canvas_state(self) -> object:
        """Returns the layer state, for `CanvasFollower`."""
        return self.save_state()

    def restore_canvas_state(self, state: object) -> None:
        """Restores a state from `save_canvas_state`, for `CanvasFollower`."""
        self.restore_state(state)

    def canvas_transformed(self, transform: QTransform, new_bounds: QRect) -> None:
        """Redraws the mask through a canvas transformation, then crops or extends it to cover new_bounds exactly."""
        self.set_transform(self.transform * transform)
        self.apply_transform()
        if self.transformed_bounds != new_bounds:
            self.adjust_local_bounds(self.map_rect_from_image(new_bounds), False)

    def canvas_reset(self, new_size: QSize) -> None:
        """Clears the selection and resizes it to cover a new canvas of new_size, for `CanvasFollower`."""
        self.clear(False)
        self.adjust_local_bounds(QRect(QPoint(), new_size), False)
        self.set_transform(QTransform())

    def generation_area_is_empty(self) -> bool:
        """Returns whether the current selection mask is empty."""
        self._update_bounds()
        return self._bounding_box is None or self._bounding_box.isEmpty()

    def generation_area_fully_selected(self) -> bool:
        """Returns whether the generation area is 100% selected."""
        bounds = QRect(self._generation_area)
        pos = self.position
        bounds.translate(-pos.x(), -pos.y())
        return self._mask.all_full(bounds.intersected(self._mask.bounds))

    def select_all(self) -> None:
        """Selects the entire image."""
        mask = TiledMask(self._mask.size)
        mask.fill(FULL_VALUE)
        self._commit_mask(mask, UndoAction.SELECT_ALL)

    def invert_selection(self) -> None:
        """Select all unselected areas, and unselect all selected areas."""
        mask = self._mask.copy()
        mask.invert()
        self._commit_mask(mask, UndoAction.INVERT_SELECTION)

    def grow_or_shrink_selection(self, num_pixels: int) -> None:
        """Expand the selection outwards a given amount, or shrink it if num_pixels is negative.

        Every edge moves by abs(num_pixels) pixels, and corners stay square.
        """
        mask = self._mask.copy()
        if num_pixels > 0:
            mask.grow(num_pixels)
        elif num_pixels < 0:
            mask.shrink(-num_pixels)
        self._commit_mask(mask, UndoAction.RESIZE_SELECTION)

    def clear(self, save_to_undo_history: bool = True) -> None:
        """Deselects everything."""
        cleared = TiledMask(self._mask.size)
        if save_to_undo_history:
            self._commit_mask(cleared, UndoAction.CLEAR_SELECTION)
        else:
            self._set_mask(cleared)

    def compose(self, content: QImage, bounds: QRect, mode: SelectionMode) -> None:
        """Combines a shape with the selection as one undo step, touching only the shape's bounds.

        Parameters:
            content: QImage
                An image the size of bounds, where pixels with nonzero alpha are inside the shape. It is not read when
                bounds is empty.
            bounds: QRect
                The area content covers, in layer coordinates. Parts outside the layer are ignored.
            mode: SelectionMode
                ADD and SUBTRACT change only bounds. REPLACE and INTERSECT also deselect everything outside it.
        """
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        clipped = bounds.intersected(self._mask.bounds)
        if mode in (SelectionMode.REPLACE, SelectionMode.INTERSECT):
            mask = TiledMask(self._mask.size)
        else:
            mask = self._mask.copy()
        if not clipped.isEmpty():
            if content.size() != bounds.size():
                raise ValueError(f'Content size {content.size()} does not match bounds {bounds}')
            shape_image = _binary_mask(content.copy(clipped.translated(-bounds.x(), -bounds.y())))
            shape = _mask_array(shape_image)
            if mode == SelectionMode.REPLACE:
                result = shape
            else:
                current_image = self._mask.to_alpha8(clipped)
                current = _mask_array(current_image)
                if mode == SelectionMode.ADD:
                    result = current | shape
                elif mode == SelectionMode.SUBTRACT:
                    result = current & ~shape
                else:
                    result = current & shape
            mask.write(clipped, _alpha8_image(result))
        self._commit_mask(mask, UndoAction.CHANGE_SELECTION)

    def compose_path(self, path: QPainterPath, mode: SelectionMode) -> None:
        """Combines a path, in layer coordinates, with the selection as one undo step, as `compose` does."""
        bounds = path.boundingRect().toAlignedRect().adjusted(-1, -1, 1, 1).intersected(self._mask.bounds)
        if bounds.isEmpty():
            self.compose(QImage(), bounds, mode)
            return
        content = QImage(bounds.size(), QImage.Format.Format_ARGB32_Premultiplied)
        content.fill(Qt.GlobalColor.transparent)
        painter = QPainter(content)
        painter.translate(-bounds.x(), -bounds.y())
        painter.fillPath(path, Qt.GlobalColor.black)
        painter.end()
        self.compose(content, bounds, mode)

    def mask_snapshot(self) -> TiledMask:
        """Returns a copy of the selection mask, sharing tiles with it until either one changes."""
        return self._mask.copy()

    @property
    def mask_image(self) -> QImage:
        """Gets the generation area mask content as a QImage"""
        return self.cropped_image_content(self.map_rect_from_image(self._generation_area))

    # Mask storage. `_mask` holds the selection, and every image the layer exposes is built from it.

    def get_qimage(self) -> QImage:
        """Builds the whole selection as an ARGB32_Premultiplied image. Prefer `cropped_image_content` for a region."""
        return self._argb_from_mask(self._mask.bounds)

    def cropped_image_content(self, bounds_rect: QRect) -> QImage:
        """Builds the selection within a rectangle as an ARGB32_Premultiplied image."""
        return self._argb_from_mask(bounds_rect)

    def is_empty(self, bounds: Optional[QRect] = None) -> bool:
        """Returns whether nothing is selected, optionally within a rectangle in layer coordinates."""
        if self._selected_count == 0:
            return True
        if bounds is None:
            return False
        return not self._mask.any_nonzero(bounds)

    def _argb_from_mask(self, rect: QRect) -> QImage:
        rect = rect.intersected(self._mask.bounds)
        if rect.isEmpty():
            return QImage()
        image = QImage(rect.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(self._selection_color.red(), self._selection_color.green(), self._selection_color.blue()))
        painter = QPainter(image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, self._mask.to_alpha8(rect))
        painter.end()
        return image

    def set_qimage(self, image: QImage) -> None:
        """Replaces the selection, keeping every pixel of the image that has nonzero alpha."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        self._replace_mask(TiledMask.from_alpha8(_binary_mask(image)))
        if self.size != image.size():
            self.set_size(image.size())

    def _replace_mask(self, mask: TiledMask) -> None:
        """Stores a new mask, then updates the bounds and outline where it differs from the old one."""
        previous = self._mask
        self._mask = mask
        self._selected_count = mask.nonzero_count()
        if previous.size != mask.size or previous.size.isEmpty():
            self._refresh_after_change(None)
            return
        self._update_bounds()
        for change_bounds in previous.difference_rects(mask):
            self._refresh_after_change(change_bounds)

    def _set_mask(self, mask: TiledMask, offset: Optional[QPoint] = None) -> None:
        """Stores a new mask, resizing and moving the layer as `set_image` does. The layer takes ownership of mask."""
        assert not self.locked and not self.parent_locked, 'Tried to change image in a locked layer'
        if mask.size != self.size:
            self.set_size(mask.size)
        if offset is not None and not offset.isNull():
            transform = self.transform
            transform.translate(offset.x(), offset.y())
            self.set_transform(transform)
        self._replace_mask(mask)
        self.invalidate_pixmap()
        self.signal_content_changed(self.bounds)

    def _commit_mask(self, mask: TiledMask, action_type: UndoAction) -> None:
        """Replaces the mask with a new one of the same size as one undo step."""
        previous = self._mask.copy()

        def _apply(new_mask: TiledMask = mask) -> None:
            self._restore_snapshot(new_mask)

        def _undo(old_mask: TiledMask = previous) -> None:
            self._restore_snapshot(old_mask)

        buffers = held_buffers(mask, previous)
        self.undo_stack.commit_action(_apply, _undo, action_type, done_buffers=buffers, undone_buffers=buffers)

    def adjust_local_bounds(self, relative_bounds: QRect, register_to_undo_history: bool = True) -> None:
        """Crops or extends the mask to relative_bounds, as `ImageLayer.adjust_local_bounds` does, copying only the
        selected area."""
        resized = TiledMask(relative_bounds.size())
        kept = self._mask.content_bounds().intersected(relative_bounds)
        if not kept.isEmpty():
            resized.write(kept.translated(-relative_bounds.x(), -relative_bounds.y()), self._mask.to_alpha8(kept))
        offset = relative_bounds.topLeft()
        if not register_to_undo_history:
            self._set_mask(resized, offset)
            return
        previous = self._mask.copy()

        def _resize(new_mask: TiledMask = resized, off: QPoint = offset) -> None:
            self._restore_snapshot(new_mask, off)

        def _restore(old_mask: TiledMask = previous, off: QPoint = -offset) -> None:
            self._restore_snapshot(old_mask, off)

        buffers = held_buffers(resized, previous)
        self.undo_stack.commit_action(_resize, _restore, UndoAction.LAYER_BOUNDS, done_buffers=buffers,
                                      undone_buffers=buffers)

    def _transformed_image_is_smooth(self, transform: QTransform) -> bool:
        """Never samples smoothly, so a transformed mask stays binary and whole-number scales are exact."""
        return False

    def _undo_snapshot(self) -> TiledMask:
        return self._mask.copy()

    def _set_blank(self, size: QSize) -> None:
        self._set_mask(TiledMask(size))

    def _restore_snapshot(self, snapshot: object, offset: Optional[QPoint] = None) -> None:
        """Puts back a `TiledMask` from `_undo_snapshot`, leaving the snapshot unchanged, or an image through
        `set_image`."""
        if isinstance(snapshot, TiledMask):
            self._set_mask(snapshot.copy(), offset)
        else:
            super()._restore_snapshot(snapshot, offset)

    def _content_copy(self, bounds: QRect) -> QImage:
        return self._argb_from_mask(bounds)

    def _borrow_target(self, change_bounds: QRect) -> QImage:
        """Hands out a full-size scratch image with only change_bounds filled in. Pixels elsewhere are not read."""
        scratch = QImage(self._mask.size, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(scratch)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawImage(change_bounds.topLeft(), self._argb_from_mask(change_bounds))
        painter.end()
        self._borrowed = scratch
        return scratch

    def _commit_borrowed(self, change_bounds: QRect) -> None:
        scratch = self._borrowed
        self._borrowed = None
        assert scratch is not None
        self._ingest(scratch.copy(change_bounds), change_bounds)

    def _apply_borrowed_content(self, content: QImage, bounds: QRect) -> None:
        self._ingest(content, bounds)
        self._refresh_after_change(bounds)
        self.invalidate_pixmap()
        self.signal_content_changed(bounds)

    def _ingest(self, content: QImage, bounds: QRect) -> None:
        """Replaces the mask within bounds with the thresholded content."""
        self._mask.write(bounds, _binary_mask(content))
        self._selected_count = self._mask.nonzero_count()

    def _handle_content_change(self, image: QImage, last_bounds_content: QImage,
                               change_bounds: Optional[QRect] = None) -> None:
        """Updates bounds and outline after `borrow_image` changed the mask within change_bounds."""
        self._refresh_after_change(change_bounds)

    def _refresh_after_change(self, change_bounds: Optional[QRect]) -> None:
        """Updates the selection bounds and outline after the mask changed.

        Parameters:
            change_bounds: Optional[QRect]
                The area (in local coordinates) where the mask changed. If None, the whole mask is treated as changed.
        """
        if self._mask.size.isEmpty():
            return
        self._update_bounds()
        if self._selected_count == 0:
            self._outline.clear()
            return
        if change_bounds is not None:
            change_bounds = change_bounds.intersected(self._mask.bounds)
            if change_bounds.isEmpty():
                return

        # Find edge polygons, using image coordinates:
        pos = self.position
        if change_bounds is not None:
            # Re-trace the change bounds plus a margin, grown until it holds every polygon that touches it. A polygon
            # that touches the traced area but is only partly inside it would come back clipped or duplicated.
            final_image_bounds = self._outline.remove_connected(QRect(change_bounds).translated(pos.x(), pos.y())
                                                                .adjusted(-OUTLINE_RETRACE_MARGIN,
                                                                          -OUTLINE_RETRACE_MARGIN,
                                                                          OUTLINE_RETRACE_MARGIN,
                                                                          OUTLINE_RETRACE_MARGIN))
            trace_area = final_image_bounds.translated(-pos.x(), -pos.y()).intersected(self._mask.bounds)
        else:
            self._outline.clear()
            trace_area = self._mask.content_bounds()
        # Tracing only the selected pixels' bounds keeps the cost tied to the selection, not the canvas. findContours
        # treats the image edge as unselected, so the crop needs no padding.
        if trace_area.isEmpty() or not self._mask.any_nonzero(trace_area):
            return
        if self._mask.all_full(trace_area):
            content_bounds = trace_area
            mask: Optional[NpAnyArray] = None
        else:
            trace_image = self._mask.to_alpha8(trace_area)
            mask = _mask_array(trace_image)
            content_bounds = _array_bounds(mask)
            mask = _area(mask, content_bounds)
            content_bounds.translate(trace_area.topLeft())
            if mask.all():
                mask = None
        x_offset = pos.x() + content_bounds.x()
        y_offset = pos.y() + content_bounds.y()
        if mask is None:
            # A fully selected area is one rectangle, with its vertices in findContours order.
            right = content_bounds.width()
            bottom = content_bounds.height()
            points: NpAnyArray = np.array([[0, 0], [0, bottom], [right, bottom], [right, 0]], np.float64)
            counts: NpAnyArray = np.array([4])
        else:
            # Scaling the mask by 3 puts contour points on pixel edges instead of pixel centers. CHAIN_APPROX_SIMPLE
            # drops only the points inside straight runs, so the polygons still trace every pixel edge. The odd-even
            # fill rule draws holes without the contour hierarchy, so RETR_LIST skips building it.
            cv2_image = cv2.resize(mask, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
            contours, _ = cv2.findContours(cv2_image, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            if len(contours) == 0:
                return
            counts = np.fromiter((len(contour) for contour in contours), np.int64, len(contours))
            points = np.rint(np.concatenate(contours).reshape(-1, 2) / 3.0)
        points += (x_offset, y_offset)
        self._outline.add(points, counts)

    def get_selection_bounds(self) -> Optional[QRect]:
        """Returns the bounds of all selected pixels in image coordinates, inside or outside the generation area.

        Returns None if nothing is selected.
        """
        bounds = self.get_content_bounds()
        return None if bounds.isEmpty() else bounds

    def get_content_bounds(self) -> QRect:
        """Returns the smallest rectangle containing every selected pixel, in image coordinates.

        The result covers the whole layer, not just the generation area. It is an empty QRect when nothing is selected.
        """
        bounds = self.local_content_bounds()
        if bounds.isEmpty():
            return QRect()
        return bounds.translated(self.position)

    def local_content_bounds(self) -> QRect:
        """Returns the smallest rectangle containing every selected pixel, in layer coordinates, or an empty QRect when
        nothing is selected. Pass it to `cropped_image_content` to read only the selected area."""
        if self._selected_count == 0:
            return QRect()
        return self._mask.content_bounds()

    @property
    def generation_area_selection_bounds(self) -> Optional[QRect]:
        """Returns the bounds of the selected pixels inside the generation area, in image coordinates, or None if none
        are selected there."""
        return None if self._bounding_box is None else QRect(self._bounding_box)

    @property
    def position(self) -> QPoint:
        """Returns the mask layer's position relative to image bounds."""
        return self.transformed_bounds.topLeft()
