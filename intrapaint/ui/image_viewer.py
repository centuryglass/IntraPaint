"""
Interact with edited image layers through the Qt6 2D graphics engine.
"""
import math
from functools import partial
from typing import Optional

from PySide6.QtCore import Qt, QRect, QRectF, QSize, QPoint, QPointF
from PySide6.QtGui import QPainter, QPainterPath, QColor, QPolygonF, QTransform, QResizeEvent
from PySide6.QtWidgets import QWidget, QSizePolicy

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack_queries import selection_gen_area
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.ui.canvas_extras import CanvasExtras, CanvasExtraCategory, CATEGORY_Z_VALUES
from intrapaint.ui.graphics_items.border import Border
from intrapaint.ui.graphics_items.context_pin_item import ContextPinItem, marker_size_for_view, DEFAULT_MARKER_SIZE
from intrapaint.ui.graphics_items.hatched_region import HatchedRegion
from intrapaint.ui.graphics_items.layer_graphics_item import LayerGraphicsItem
from intrapaint.ui.graphics_items.manual_resolution_label import ManualResolutionLabel
from intrapaint.ui.graphics_items.outline import Outline
from intrapaint.ui.graphics_items.selection_outline import SelectionOutline
from intrapaint.ui.graphics_items.viewport_highlight import ViewportHighlight
from intrapaint.ui.ink_style import ink_colors
from intrapaint.ui.widget.image_graphics_view import ImageGraphicsView
from intrapaint.util.generation_area_utils import RESOLUTION_RULE_MANUAL
from intrapaint.util.visual.graphics_scene_utils import (get_view_bounds_of_scene_item_rect,
                                                         map_scene_item_point_to_view_point)
from intrapaint.util.visual.image_utils import (get_transparency_tile_pixmap, tile_pattern_fill,
                                                TRANSPARENCY_PATTERN_TILE_DIM)

GENERATION_AREA_BORDER_OPACITY = 0.6
IMAGE_BORDER_OPACITY = 0.2
GENERATION_AREA_BORDER_COLOR = Qt.GlobalColor.black
# The veil drawn over everything outside the image. The canvas surround theme color is the color that shows through it:
IMAGE_BORDER_COLOR = GENERATION_AREA_BORDER_COLOR
MIN_OUTLINE_PIXEL_SIZE = 8.0
# Above the image veil and below every other marker. The pixel outline reads as part of the cursor, so it is never a
# registered canvas extra:
PIXEL_OUTLINE_Z_VALUE = CATEGORY_Z_VALUES[CanvasExtraCategory.CANVAS] + 0.25
# Above every layer and the image veil, below the selection outline, generation area outlines and context pins:
VIEWPORT_HIGHLIGHT_Z_VALUE = CATEGORY_Z_VALUES[CanvasExtraCategory.SELECTION] - 0.5
# Z-values within the generation area category. The manual resolution label sets its own lower value.
GENERATION_AREA_OUTLINE_Z_VALUE = 2.0
CONTEXT_PIN_Z_VALUE = GENERATION_AREA_OUTLINE_Z_VALUE + 1
# Z-values within the canvas category. The image veil keeps the default of 0, so the hatching over layer content
# outside the image draws above it, and both outlines draw above the hatching:
OUTSIDE_HATCHING_Z_VALUE = 0.25
IMAGE_OUTLINE_Z_VALUE = 0.5
ACTIVE_LAYER_OUTLINE_Z_VALUE = 1.0


def _disconnect_layer_items(layer_items: dict[int, LayerGraphicsItem]) -> None:
    for layer_item in layer_items.values():
        layer_item.disconnect_layer()



def color_under_overlay(shown: QColor, overlay: QColor, opacity: float) -> QColor:
    """Returns the color that shows as `shown` once `overlay` is drawn over it at `opacity`.

    Channels that would fall outside the displayable range are clamped, so the result only matches `shown` when the
    overlay can produce it.
    """
    if opacity >= 1.0:
        return QColor(shown)
    channels = []
    for shown_channel, overlay_channel in zip(shown.getRgbF()[:3], overlay.getRgbF()[:3]):
        channels.append(min(max((shown_channel - overlay_channel * opacity) / (1.0 - opacity), 0.0), 1.0))
    return QColor.fromRgbF(*channels)

class ImageViewer(ImageGraphicsView):
    """Shows the image being edited, and allows the user to select sections."""

    def __init__(self, parent: Optional[QWidget], image_stack: ImageStack, hotkey_filter: HotkeyFilter,
                 app_config: AppConfig, cache: Cache, use_keybindings=True) -> None:
        super().__init__(hotkey_filter, app_config, parent, use_keybindings)
        if hotkey_filter.default_focus() is None:
            hotkey_filter.set_default_focus(self)
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        config = app_config

        # The canvas has no context menu. Prevent, unlike the default, doesn't hand the event to `MainWindow`, whose
        # dock menu would open over the quick stroke card (`QuickStrokeCard`), and the right button reaches the tools:
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        viewport = self.viewport()
        if viewport is not None:
            viewport.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

        self._image_stack = image_stack
        self._generation_area = image_stack.generation_area
        self._layer_items: dict[int, 'LayerGraphicsItem'] = {}
        # Layers outlive the view when something else holds the image stack. destroyed is emitted before the view
        # deletes its scene and the items in it. The slot captures the item dict, not the view: a slot that captured
        # the view would keep it alive.
        self.destroyed.connect(partial(_disconnect_layer_items, self._layer_items))
        self.content_size = image_stack.size
        self.background = get_transparency_tile_pixmap()
        self.setSizePolicy(QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding))
        self._follow_generation_area = False
        # Whether the generation area is enabled. Its outline's isVisible() is False while hidden as a canvas extra.
        self._generation_area_shown = True
        self._hidden: set[int] = set()
        scene = self.scene()
        assert scene is not None
        self._canvas_extras = CanvasExtras(scene, self)
        self._canvas_extras.shown_changed.connect(self._canvas_extras_shown_changed)
        self._selection_poly_outline = SelectionOutline(self, config)
        self._canvas_extras.register(self._selection_poly_outline, CanvasExtraCategory.SELECTION)

        # Generation area and border rectangle setup:
        self._image_outline = Outline(scene, self)
        self._image_border = Border(scene, self)
        self._canvas_extras.register(self._image_outline, CanvasExtraCategory.CANVAS)
        self._canvas_extras.register(self._image_border, CanvasExtraCategory.CANVAS)
        self._image_border.windowed_area = image_stack.bounds
        self._image_border.color = QColor(IMAGE_BORDER_COLOR)
        self._image_border.setOpacity(IMAGE_BORDER_OPACITY)
        self._image_border.setVisible(True)
        self._image_outline.dash_pattern = [1, 0]  # solid line
        self._image_outline.setZValue(IMAGE_OUTLINE_Z_VALUE)
        self._outside_hatching = HatchedRegion()
        self._outside_hatching.setZValue(OUTSIDE_HATCHING_Z_VALUE)
        self._canvas_extras.register(self._outside_hatching, CanvasExtraCategory.CANVAS)
        self._generation_area_outline = Outline(scene, self)
        self._generation_area_outline.setZValue(GENERATION_AREA_OUTLINE_Z_VALUE)
        self._canvas_extras.register(self._generation_area_outline, CanvasExtraCategory.GENERATION_AREA)
        self._manual_resolution_label = ManualResolutionLabel()
        self._manual_resolution_label.setVisible(False)
        self._canvas_extras.register(self._manual_resolution_label, CanvasExtraCategory.GENERATION_AREA)
        for resolution_key in (Cache.GENERATION_SIZE, Cache.GENERATION_RESOLUTION_RULE):
            cache.connect(self, resolution_key, self._update_manual_resolution_label)
        config.connect(self, AppConfig.SHOW_MANUAL_RESOLUTION_LABEL, self._update_manual_resolution_label)
        self.view_changed.connect(self._update_manual_resolution_label)

        # "inpaint selected only" generation area outline:
        self._generation_area_selection_outline = Outline(scene, self)
        self._generation_area_selection_outline.setOpacity(GENERATION_AREA_BORDER_OPACITY)
        self._generation_area_selection_outline.setZValue(GENERATION_AREA_OUTLINE_Z_VALUE)
        self._canvas_extras.register(self._generation_area_selection_outline, CanvasExtraCategory.GENERATION_AREA)
        selection_layer = image_stack.selection_layer
        selection_layer.content_changed.connect(self._selection_content_change_slot)
        self._context_pin_items: list[ContextPinItem] = []
        self._context_pin_marker_size = DEFAULT_MARKER_SIZE
        image_stack.context_pins.changed.connect(self._context_pins_change_slot)
        cache.connect(self, Cache.IMAGE_GENERATION_AVAILABLE, self._update_context_pin_visibility)
        for limit_context_key in (Cache.INPAINT_FULL_RES, Cache.WEBUI_TILING, Cache.WEBUI_TILING_AVAILABLE):
            cache.connect(self, limit_context_key, self._selection_content_change_slot)
        cache.connect(self, Cache.INPAINT_FULL_RES_PADDING, self._selection_content_change_slot)

        # pixel outline
        self._pixel_outline = Outline(scene, self, cosmetic_line_draw=True)
        self._pixel_outline.setVisible(False)
        self._pixel_outline.setZValue(PIXEL_OUTLINE_Z_VALUE)
        self.scale_changed.connect(self._scale_change_slot)

        # animate gen area/selected content borders based on config:
        def _update_outline_animation(is_animating: bool) -> None:
            self._generation_area_selection_outline.animated = is_animating
            self._generation_area_outline.animated = is_animating
            self._pixel_outline.animated = is_animating
        config.connect(self, AppConfig.ANIMATE_OUTLINES_AND_PREVIEWS, _update_outline_animation)
        _update_outline_animation(config.get(AppConfig.ANIMATE_OUTLINES_AND_PREVIEWS))

        # active layer outline:
        self._active_layer_id = -1
        self._active_layer_outline = Outline(scene, self)
        self._active_layer_outline.dash_pattern = [5, 1]  # nearly solid line
        self._active_layer_outline.setZValue(ACTIVE_LAYER_OUTLINE_Z_VALUE)
        self._canvas_extras.register(self._active_layer_outline, CanvasExtraCategory.CANVAS)
        image_stack.active_layer_changed.connect(self._active_layer_change_slot)

        # border drawn when zoomed to generation area:
        self._generation_area_border = Border(scene, self)
        self._generation_area_border.color = QColor(GENERATION_AREA_BORDER_COLOR)
        self._generation_area_border.setOpacity(GENERATION_AREA_BORDER_OPACITY)
        self._generation_area_border.setVisible(False)
        self._generation_area_border.setZValue(GENERATION_AREA_OUTLINE_Z_VALUE)
        self._canvas_extras.register(self._generation_area_border, CanvasExtraCategory.GENERATION_AREA)
        self._viewport_highlight: Optional[ViewportHighlight] = None

        # Connect image stack event handlers:
        image_stack.content_changed.connect(self._update_drawn_borders)
        image_stack.size_changed.connect(self._image_size_changed_slot)
        image_stack.generation_area_bounds_changed.connect(self._generation_area_change_slot)

        # Manually trigger signal handlers to set up the initial state:
        self._image_size_changed_slot(self.content_size)
        self._add_layer_item(image_stack.selection_layer)
        # The scene shows only the composited root group, never per-layer items. Per-layer items would blend against
        # the viewport instead of their isolated groups, and modes with no qt_composite_mode() would render as Normal,
        # so the screen would diverge from saved output.
        self._add_layer_item(image_stack.layer_stack)
        self._generation_area_change_slot(image_stack.generation_area)
        self._context_pins_change_slot(image_stack.context_pins.points)
        self.resizeEvent(None)

    @property
    def canvas_extras(self) -> CanvasExtras:
        """Returns the groups of on-canvas markers drawn over the image. Code that adds a marker to this view's scene
        registers it here."""
        return self._canvas_extras

    def _canvas_extras_shown_changed(self, category: CanvasExtraCategory, _shown: bool) -> None:
        if category == CanvasExtraCategory.CANVAS:
            self.resetCachedContent()
            viewport = self.viewport()
            if viewport is not None:
                viewport.update()

    def set_generation_area_visible(self, visible: bool) -> None:
        """Set whether the generation area will be visible as an outline within the view."""
        self._generation_area_shown = visible
        self._generation_area_outline.setVisible(visible)
        self._update_manual_resolution_label()
        selection_layer = self._image_stack.selection_layer
        self._generation_area_selection_outline.setVisible(visible and selection_layer.visible
                                                           and selection_gen_area(self._image_stack) is not None)
        if visible and self._follow_generation_area:
            self.follow_generation_area = True

    def zoom_to_generation_area(self) -> None:
        """Adjust viewport scale and offset to center the selected editing area in the view. Does nothing if the
           generation area is hidden."""
        if self._generation_area_shown:
            self.zoom_to_bounds(self._image_stack.generation_area)

    def toggle_zoom(self) -> None:
        """Toggles between zooming in on the generation area and zooming out to the full image view."""
        self.follow_generation_area = not self._follow_generation_area
        if not self.follow_generation_area:
            self.reset_scale()

    @property
    def follow_generation_area(self) -> bool:
        """Returns whether the view is tracking the generation area."""
        return self._follow_generation_area and self._generation_area_shown

    @follow_generation_area.setter
    def follow_generation_area(self, should_follow) -> None:
        """Sets whether the view should follow the generation area. The view updates in response only when it is
           set to true and the generation area is not hidden."""
        self._follow_generation_area = should_follow
        if self._generation_area_shown:
            self._generation_area_outline.animated = not should_follow and self._app_config().get(
                AppConfig.ANIMATE_OUTLINES_AND_PREVIEWS)
            self._generation_area_border.setVisible(should_follow)
            if should_follow:
                self.zoom_to_generation_area()

    def sizeHint(self) -> QSize:
        """Returns a null size to ensure the image viewer can be reduced as far as necessary."""
        return QSize()

    def drawBackground(self, painter: Optional[QPainter], rect: QRectF) -> None:
        """Fill the area around the image with the theme's canvas surround, then draw the background as a fixed size
        tiling image. While the image border veil shows, the fill is the color that looks like the surround under it.

        The background is cached, so anything that shows or hides the `CANVAS` category resets the cache."""
        assert painter is not None
        colors = ink_colors()
        if colors is not None:
            if self._canvas_extras.is_shown(CanvasExtraCategory.CANVAS):
                painter.fillRect(rect, color_under_overlay(colors.canvas_surround, QColor(IMAGE_BORDER_COLOR),
                                                           IMAGE_BORDER_OPACITY))
            else:
                painter.fillRect(rect, colors.canvas_surround)
        painter.save()
        painter.setTransform(QTransform())
        # The outline's bounding rect also covers the outline drawn outside the image, so the image's own bounds are
        # used to keep the tiles inside the image:
        image_region = self._image_outline.outlined_region
        content_bounds = get_view_bounds_of_scene_item_rect(image_region, self._image_outline).toRect()
        if self.view_rotation % 90.0 != 0.0:
            # The bounds are axis-aligned, so the tiles are clipped to the turned image:
            corners = (image_region.topLeft(), image_region.topRight(), image_region.bottomRight(),
                       image_region.bottomLeft())
            clip_path = QPainterPath()
            clip_path.addPolygon(QPolygonF([map_scene_item_point_to_view_point(QPointF(corner), self._image_outline)
                                            for corner in corners]))
            clip_path.closeSubpath()
            painter.setClipPath(clip_path)
        tile_size = TRANSPARENCY_PATTERN_TILE_DIM
        tile_pattern_fill(painter, content_bounds, tile_size, Qt.GlobalColor.lightGray, Qt.GlobalColor.darkGray)
        painter.restore()

    def scroll_content(self, dx: int | float, dy: int | float) -> bool:
        """Scroll the generation area by the given offset, returning whether it was able to move."""
        generation_area = self._image_stack.generation_area
        self._image_stack.generation_area = generation_area.translated(int(dx), int(dy))
        self.resizeEvent(None)
        return self._image_stack.generation_area != generation_area

    def widget_point_to_image_pixel(self, widget_point: QPoint) -> QPoint:
        """Returns the image pixel tools receive for a point in widget coordinates.

        Takes the pixel the point is inside while the pixel outline shows, and the nearest pixel corner when zoomed out
        further."""
        scene_point = self.widget_point_to_scene(widget_point)
        if self.scene_scale >= MIN_OUTLINE_PIXEL_SIZE:
            return QPoint(math.floor(scene_point.x()), math.floor(scene_point.y()))
        return scene_point.toPoint()

    def _update_pixel_outline(self, cursor_pos: QPoint) -> None:
        scene_pos = self.widget_point_to_scene(cursor_pos)
        outline_rect = (QRectF(float(math.floor(scene_pos.x())), float(math.floor(scene_pos.y())), 1.0, 1.0)
                        .adjusted(0.1, 0.1, -0.1, -0.1))
        self._pixel_outline.outlined_region = outline_rect
        self._pixel_outline.setVisible(self.scene_scale >= MIN_OUTLINE_PIXEL_SIZE)

    def _scale_change_slot(self, scale: float) -> None:
        self._pixel_outline.setVisible(scale >= MIN_OUTLINE_PIXEL_SIZE)

    def set_cursor_pos(self, widget_cursor_pos: Optional[QPoint | QPointF]) -> None:
        """Moves the pixel outline under the cursor, then records the cursor position."""
        if widget_cursor_pos is None:
            self._pixel_outline.setVisible(False)
        else:
            self._update_pixel_outline(widget_cursor_pos if isinstance(widget_cursor_pos, QPoint)
                                       else widget_cursor_pos.toPoint())
        super().set_cursor_pos(widget_cursor_pos)

    def _update_drawn_borders(self):
        """Make sure that the generation area and layer borders are in the right place in the scene."""
        generation_area = QRectF(self._generation_area.x(), self._generation_area.y(), self._generation_area.width(),
                                 self._generation_area.height())
        image_loaded = self._image_stack.has_image
        self._image_outline.setVisible(image_loaded)
        self._update_outside_hatching()
        self._generation_area_outline.outlined_region = generation_area
        self._generation_area_border.windowed_area = generation_area.toAlignedRect()
        cache = self._cache()
        self._generation_area_selection_outline.setVisible(
            image_loaded and cache.get(Cache.INPAINT_OPTIONS_AVAILABLE) and cache.limited_context_in_effect()
            and self._generation_area_shown)
        self._active_layer_outline.setVisible(True)
        self._active_layer_outline.outlined_region = QRectF(self._image_stack.active_layer.bounds)
        selection_layer = self._image_stack.selection_layer
        bounds = selection_gen_area(self._image_stack)
        if bounds is not None:
            self._generation_area_selection_outline.setVisible(self._generation_area_shown
                                                               and selection_layer.visible)
            self._generation_area_selection_outline.outlined_region = QRectF(bounds)
        else:
            self._generation_area_selection_outline.setVisible(False)
        self._update_manual_resolution_label()

    def _update_outside_hatching(self) -> None:
        """Hatches the parts of shown layers' outlines that lie outside the image, transparent pixels included."""
        image_bounds = self._image_stack.bounds
        outside = QPainterPath()
        if self._image_stack.has_image:
            for layer in self._image_stack.layer_stack.recursive_child_layers:
                if not isinstance(layer, TransformLayer) or not layer.shown \
                        or image_bounds.contains(layer.transformed_bounds):
                    continue
                layer_outline = QPainterPath()
                layer_outline.addPolygon(layer.transform.map(QPolygonF(QRectF(layer.bounds))))
                outside = outside.united(layer_outline)
            if not outside.isEmpty():
                inside = QPainterPath()
                inside.addRect(QRectF(image_bounds))
                outside = outside.subtracted(inside)
        self._outside_hatching.region = outside

    @property
    def outside_hatching(self) -> HatchedRegion:
        """Returns the item that hatches layer content outside the image."""
        return self._outside_hatching

    @property
    def manual_resolution_label(self) -> ManualResolutionLabel:
        """Returns the label that shows the resolution on the generation area while the resolution rule is Manual."""
        return self._manual_resolution_label

    def _update_manual_resolution_label(self, *_args) -> None:
        """Shows the manual resolution label while the generation area shows and the resolution rule is Manual, unless
        AppConfig.SHOW_MANUAL_RESOLUTION_LABEL turns it off."""
        cache = self._cache()
        label = self._manual_resolution_label
        shown = (self._app_config().get(AppConfig.SHOW_MANUAL_RESOLUTION_LABEL) and self._image_stack.has_image
                 and self._generation_area_shown
                 and cache.get(Cache.GENERATION_RESOLUTION_RULE) == RESOLUTION_RULE_MANUAL)
        label.setVisible(shown)
        if not shown:
            return
        resolution = cache.get(Cache.GENERATION_SIZE)
        label.set_resolution(resolution.width(), resolution.height())
        viewport = self.viewport()
        assert viewport is not None
        visible_scene_top = self.mapToScene(viewport.rect().topLeft()).y()
        label.place(QPointF(self._generation_area.topLeft()), visible_scene_top, self.scene_scale)

    # Signal handlers: sync with image/layer changes:
    # noinspection PyUnusedLocal
    def _active_layer_bounds_changed_slot(self, *_args) -> None:
        active_layer = self._image_stack.active_layer
        self._active_layer_outline.outlined_region = QRectF(active_layer.bounds)

    # noinspection PyUnusedLocal
    def _active_layer_change_slot(self, new_active_layer: Layer, *_args) -> None:
        # Every connect made for the new active layer needs a matching disconnect for the old one, including the
        # TransformLayer-only transform_changed connection.
        active_id = None if new_active_layer is None else new_active_layer.id
        if active_id != self._active_layer_id:
            last_active = self._image_stack.get_layer_by_id(self._active_layer_id)
            if last_active is not None:
                if isinstance(last_active, TransformLayer):
                    last_active.transform_changed.disconnect(self._layer_transform_change_slot)
                last_active.size_changed.disconnect(self._active_layer_bounds_changed_slot)
            self._active_layer_id = active_id
            if new_active_layer is not None:
                new_active_layer.size_changed.connect(self._active_layer_bounds_changed_slot)
                if isinstance(new_active_layer, TransformLayer):
                    new_active_layer.transform_changed.connect(self._layer_transform_change_slot)
                    self._active_layer_outline.setTransform(new_active_layer.transform)
                else:
                    self._active_layer_outline.setTransform(QTransform())
                self._active_layer_outline.outlined_region = QRectF(new_active_layer.bounds)
                self._active_layer_outline.setVisible(True)
            else:
                self._active_layer_outline.setVisible(False)

    # noinspection PyUnusedLocal
    def _selection_content_change_slot(self, *_args) -> None:
        """Sync 'inpaint masked only' bounds with selection layer changes."""
        selection_layer = self._image_stack.selection_layer
        bounds = selection_gen_area(self._image_stack)
        if bounds is not None:
            self._generation_area_selection_outline.setVisible(self._generation_area_shown
                                                               and selection_layer.visible)
            self._generation_area_selection_outline.outlined_region = QRectF(bounds)
        else:
            self._generation_area_selection_outline.setVisible(False)
        self._selection_poly_outline.load_polygons(selection_layer.outline)

    def _context_pins_change_slot(self, _pins: list[QPoint]) -> None:
        """Replace the pin markers, and sync the 'inpaint masked only' bounds that pins stretch."""
        scene = self.scene()
        assert scene is not None
        for pin_item in self._context_pin_items:
            scene.removeItem(pin_item)
        self._context_pin_items.clear()
        for pin in self._image_stack.context_pins.points:
            pin_item = ContextPinItem(pin, self._context_pin_marker_size)
            pin_item.setZValue(CONTEXT_PIN_Z_VALUE)
            self._canvas_extras.register(pin_item, CanvasExtraCategory.GENERATION_AREA)
            self._context_pin_items.append(pin_item)
        self._update_context_pin_visibility()
        self._selection_content_change_slot()

    def _update_context_pin_visibility(self, *_) -> None:
        """Shows the pin markers only while an image generator is loaded, since pins do nothing without one."""
        shown = bool(self._cache().get(Cache.IMAGE_GENERATION_AVAILABLE))
        for pin_item in self._context_pin_items:
            pin_item.setVisible(shown)

    @property
    def context_pin_marker_size(self) -> int:
        """Returns the screen size of this view's context pin markers, which scales with the view size."""
        return self._context_pin_marker_size

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:
        """Rescale context pin markers to match the new view size."""
        super().resizeEvent(event)
        if not hasattr(self, '_context_pin_items'):
            return  # Called by ImageGraphicsView before ImageViewer finishes initializing.
        self._context_pin_marker_size = marker_size_for_view(self.size())
        for pin_item in self._context_pin_items:
            pin_item.marker_size = self._context_pin_marker_size

    def _image_size_changed_slot(self, new_size: QSize) -> None:
        """Update bounds and background when the image size changes."""
        if new_size.width() <= 0 or new_size.height() <= 0:
            return
        self.content_size = new_size

        self._update_drawn_borders()
        self._image_border.windowed_area = self._image_stack.bounds
        self._image_outline.outlined_region = self._image_border.windowed_area
        self.resizeEvent(None)

    def _generation_area_change_slot(self, new_rect: QRect) -> None:
        """Update the viewer content when the generation area changes."""
        self._generation_area = new_rect
        self._update_drawn_borders()
        self.resetCachedContent()
        if self.follow_generation_area:
            self.zoom_to_generation_area()
        self.update()

    def _layer_transform_change_slot(self, layer: Layer, _transform: QTransform) -> None:
        """Apply layer transformations to outlines."""
        if layer == self._image_stack.active_layer:
            assert isinstance(layer, TransformLayer)
            self._active_layer_outline.setTransform(layer.transform)

    def _add_layer_item(self, new_layer: Layer) -> None:
        """Adds a new image layer into the view."""
        if self._image_border.windowed_area.isEmpty() and self._image_stack.has_image:
            self._image_border.windowed_area = self._image_stack.bounds if self._image_stack.has_image else QRect()
            self._image_outline.outlined_region = self._image_border.windowed_area
        assert new_layer.id not in self._layer_items
        layer_item = LayerGraphicsItem(new_layer)
        scene = self.scene()
        assert scene is not None
        self._layer_items[new_layer.id] = layer_item
        scene.addItem(layer_item)
        assert new_layer.id in self._layer_items
        if layer_item.isVisible():
            self.resetCachedContent()
            self.update()

    def set_viewport_highlight(self, region: Optional[QRectF | QPolygonF]) -> None:
        """Dims everything outside a scene region and outlines it in the accent color, or removes the highlight with
        None. The highlight draws above layers and below the generation area outline and context pins."""
        if region is None:
            if self._viewport_highlight is not None:
                self._viewport_highlight.setVisible(False)
            return
        if self._viewport_highlight is None:
            scene = self.scene()
            assert scene is not None
            self._viewport_highlight = ViewportHighlight(scene, self)
            self._viewport_highlight.setZValue(VIEWPORT_HIGHLIGHT_Z_VALUE)
        self._viewport_highlight.region = region
        self._viewport_highlight.setVisible(True)

    @property
    def viewport_highlight(self) -> Optional[QPolygonF]:
        """Returns the region `set_viewport_highlight` highlights, or None if there is no highlight."""
        if self._viewport_highlight is None or not self._viewport_highlight.isVisible():
            return None
        return self._viewport_highlight.region

    def _layer_removed_slot(self, removed_layer: Layer) -> None:
        """Removes an image layer from the view."""
        if not self._image_stack.has_image:
            self._image_border.windowed_area = QRect()
        if removed_layer.id not in self._layer_items:
            return
        layer_item = self._layer_items[removed_layer.id]
        layer_was_visible = layer_item.isVisible()
        scene = self.scene()
        assert scene is not None
        layer_item.disconnect_layer()
        scene.removeItem(layer_item)
        del self._layer_items[removed_layer.id]
        if layer_was_visible:
            self.update()
