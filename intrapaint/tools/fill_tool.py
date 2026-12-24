"""Fill areas within an image."""
from typing import Optional

import numpy as np
from PySide6.QtCore import Qt, QPoint, QRect, QRectF
from PySide6.QtGui import QImage, QIcon, QCursor, QMouseEvent, QColor, QPainter, QBrush
from PySide6.QtWidgets import QWidget, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.image.brush.sample_source import MergedSampleSource
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_content_ops import get_layer_selection_mask
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.tools.base_tool import BaseTool
from intrapaint.ui.input_fields.fill_style_combo_box import FillStyleComboBox
from intrapaint.ui.panel.tool_control_panels.fill_tool_panel import FillToolPanel
from intrapaint.undo_actions import UndoAction
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.shared_text import COLOR_PICK_HINT
from intrapaint.util.visual.gradient import Gradient
from intrapaint.util.visual.image_utils import create_transparent_image, image_data_as_numpy_8bit, ARGB32_ALPHA
from intrapaint.util.visual.image_fill import flood_fill
from intrapaint.util.visual.text_drawing_utils import left_button_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'tools.fill_tool'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ICON_PATH_FILL_TOOL = f'{RESOURCES_DIR}/icons/tools/fill_icon.svg'
CURSOR_PATH_FILL_TOOL = f'{RESOURCES_DIR}/cursors/fill_cursor.svg'
CURSOR_SIZE = 50

FILL_LABEL = _tr('Color fill')
FILL_TOOLTIP = _tr('Fill areas with solid colors')
FILL_CONTROL_HINT = _tr('{left_mouse_icon}: fill')


class FillTool(BaseTool):
    """Lets the user fill image areas with solid colors, or with the shared gradient fitted to the filled area."""

    HELP_ID = HelpIds.TOOL_FILL

    def __init__(self, image_stack: ImageStack, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__(KeyConfig.FILL_TOOL_KEY, FILL_LABEL, FILL_TOOLTIP, QIcon(ICON_PATH_FILL_TOOL), cache,
                         key_config)
        self._control_panel: Optional[FillToolPanel] = None
        self._app_config = ConfigRef(app_config)
        self._image_stack = image_stack
        self._color = cache.get_color(Cache.LAST_BRUSH_COLOR, Qt.GlobalColor.black)
        self._threshold = cache.get(Cache.FILL_THRESHOLD)
        self._sample_merged = cache.get(Cache.SAMPLE_MERGED)
        cursor_icon = self.load_cursor_icon(CURSOR_PATH_FILL_TOOL)
        cursor_pixmap = cursor_icon.pixmap(CURSOR_SIZE, CURSOR_SIZE)
        self.cursor = QCursor(cursor_pixmap, 0, round(cursor_pixmap.height() / cursor_pixmap.devicePixelRatio()))
        cache.connect(self, Cache.LAST_BRUSH_COLOR, self._update_color)
        cache.connect(self, Cache.FILL_THRESHOLD, self._update_threshold)
        cache.connect(self, Cache.SAMPLE_MERGED, self._update_sample_merged)

        self._layer = image_stack.active_layer
        self._layer.lock_changed.connect(self._layer_lock_change_slot)
        image_stack.active_layer_changed.connect(self._active_layer_change_slot)
        self._layer_lock_change_slot(self._layer, self._layer.locked or self._layer.parent_locked)

    def get_input_hint(self) -> str:
        """Return text describing different input functionality."""
        fill_hint = FILL_CONTROL_HINT.format(left_mouse_icon=left_button_hint_text())
        eyedropper_hint = BaseTool.modifier_hint(self.key_config, KeyConfig.EYEDROPPER_OVERRIDE_MODIFIER,
                                                 COLOR_PICK_HINT)
        return BaseTool.join_hints(BaseTool.join_hints(fill_hint, eyedropper_hint), super().get_input_hint(),
                                   separator='<br/>')

    def get_control_panel(self) -> Optional[QWidget]:
        """Returns a panel providing controls for customizing tool behavior, or None if no such panel is needed."""
        if self._control_panel is None:
            self._control_panel = FillToolPanel(self._app_config(), self.cache, self.key_config)
            self._control_panel.setEnabled(self._can_fill_active_layer())
        return self._control_panel

    def mouse_click(self, event: Optional[QMouseEvent], image_coordinates: QPoint) -> bool:
        """Copy the color under the mouse on left-click."""
        assert event is not None
        if event.buttons() == Qt.MouseButton.LeftButton:
            layer = self._layer
            if not self.validate_layer(layer, image_stack=self._image_stack):
                return False
            assert isinstance(layer, ImageLayer)
            layer_point = layer.map_from_image(image_coordinates)
            if not layer.bounds.contains(layer_point):
                return True
            if self._sample_merged:
                merged_source = MergedSampleSource(self._image_stack)
                merged_source.snapshot(layer)
                fill_image = merged_source.sample(layer.bounds)
                layer_image = layer.image
            else:
                fill_image = layer.image
                layer_image = fill_image
            mask = flood_fill(fill_image, layer_point, self._color, self._threshold, False)
            assert mask is not None
            fill_pattern: str = self.cache.get(Cache.FILL_TOOL_BRUSH_PATTERN)
            try:
                fill_pattern_style = FillStyleComboBox.get_style(fill_pattern)
            except KeyError:
                fill_pattern_style = Qt.BrushStyle.SolidPattern
            selection_only = self.cache.get(Cache.PAINT_SELECTION_ONLY)
            if selection_only or fill_pattern_style != Qt.BrushStyle.SolidPattern:
                fill_brush = QBrush()
                fill_brush.setStyle(fill_pattern_style)
                mask_painter = QPainter(mask)
                mask_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                if selection_only:
                    selection_mask = get_layer_selection_mask(self._image_stack, layer)
                    mask_painter.drawImage(0, 0, selection_mask)
                if fill_brush.style() != Qt.BrushStyle.SolidPattern:
                    fill_brush.setColor(Qt.GlobalColor.black)
                    mask_painter.fillRect(QRect(QPoint(), mask.size()), fill_brush)
                mask_painter.end()

            # Any mask coverage fills fully; the fill is composited over the layer, so translucent colors blend.
            np_mask = image_data_as_numpy_8bit(mask)
            covered = np_mask[:, :, ARGB32_ALPHA] > 0
            fill_layer = create_transparent_image(layer_image.size())
            if self.cache.get(Cache.FILL_TOOL_USE_GRADIENT):
                self._paint_gradient(fill_layer, covered)
            else:
                color_pixel = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                color_pixel.fill(self._color)
                premultiplied_color = image_data_as_numpy_8bit(color_pixel)[0, 0].copy()
                image_data_as_numpy_8bit(fill_layer)[covered] = premultiplied_color
            painter = QPainter(layer_image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.drawImage(0, 0, fill_layer)
            painter.end()
            with self._image_stack.undo_stack.combining_actions(UndoAction.COLOR_FILL):
                layer.image = layer_image
            return True
        return False

    def _paint_gradient(self, fill_layer: QImage, covered: np.ndarray) -> None:
        """Paints the shared gradient into the covered pixels of a transparent image, fitted to their bounds."""
        rows, columns = np.nonzero(covered)
        if rows.size == 0:
            return
        bounds = QRectF(float(columns.min()), float(rows.min()), float(columns.max() - columns.min() + 1),
                        float(rows.max() - rows.min() + 1))
        gradient = Gradient.deserialize(self.cache.get(Cache.GRADIENT))
        painter = QPainter(fill_layer)
        painter.fillRect(bounds, gradient.brush(bounds, self._color, color_controller.background(self.cache)))
        painter.end()
        image_data_as_numpy_8bit(fill_layer)[~covered] = 0

    def _active_layer_change_slot(self, active_layer: Layer) -> None:
        if self._layer != active_layer:
            self._layer.lock_changed.disconnect(self._layer_lock_change_slot)
            active_layer.lock_changed.connect(self._layer_lock_change_slot)
            self._layer = active_layer
            self._layer_lock_change_slot(self._layer, self._layer.locked or self._layer.parent_locked)

    def _can_fill_active_layer(self) -> bool:
        return isinstance(self._layer, ImageLayer) and not (self._layer.locked or self._layer.parent_locked)

    def _layer_lock_change_slot(self, layer: Layer, locked: bool) -> None:
        assert layer == self._layer or isinstance(layer, LayerGroup) and layer.contains_recursive(self._layer)
        should_enable = isinstance(self._layer, ImageLayer) and not locked
        if self._control_panel is not None:
            self._control_panel.setEnabled(should_enable)
        self.set_disabled_cursor(not should_enable)

    def _update_color(self, color_str: str) -> None:
        self._color = QColor(color_str)

    def _update_threshold(self, threshold: float) -> None:
        self._threshold = threshold

    def _update_sample_merged(self, sample_merged: bool) -> None:
        self._sample_merged = sample_merged
