"""Edits a shared gradient in `Cache`: a stop bar, the selected stop's color, type, spread and angle.

The editor edits one gradient key at a time, `Cache.GRADIENT` unless given another (`GradientEditor.set_key`). Every
panel that shows the editor over the same key shares that gradient, so a change in one tool's panel shows in the others.
Editing a stop while the gradient follows the color pair first fixes the pair's current colors in the stops
(`Gradient.frozen`). The Stop color button opens a color dialog that isn't modal and edits the selected stop live
(`GradientEditor.choose_stop_color`).

A tool's collapsed Gradient section shows the same gradient in short: `gradient_summary` for its summary text, and a
`GradientSwatch` in its header.

The angle row starts with a button that resets the gradient to follow the color pair
(`GradientEditor.reset_to_color_pair`). It is icon-only beside the angle slider, and fills the row with its label when
the gradient's type has no angle.

The editor ends with a `SavedGradientsPanel`, which shows `AppConfig.SAVED_GRADIENTS` (`gradient_controller`) and loads
a clicked swatch into the key the editor edits. Every editor shows the same list, so a gradient saved for one key can be
loaded into another.
"""
from dataclasses import replace
from typing import Optional

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QContextMenuEvent, QDrag, QHideEvent, QIcon, QKeyEvent, QLinearGradient,
                           QMouseEvent, QPainter, QPaintEvent, QPalette, QPen, QPixmap, QPolygonF, QResizeEvent)
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QDialog, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.controller import color_controller, gradient_controller
from intrapaint.ui.input_fields.geometry_block import DEGREE_SUFFIX
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.label_column_layout import normalize_row_label
from intrapaint.ui.modal.color_dialog import ColorDialog
from intrapaint.ui.widget.panel_header import PanelPopover
from intrapaint.ui.widget.swatch_grid import SwatchGrid, SwatchScrollArea
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import RESOURCES_DIR, SMALL_ICON_SIZE
from intrapaint.util.visual.gradient import MIN_STOPS, Gradient, GradientKind, GradientSpread
from intrapaint.util.visual.image_utils import get_color_icon, tile_pattern_fill
from intrapaint.util.visual.palette_icon import palette_icon

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.gradient_editor'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


STOP_BAR_TOOLTIP = _tr('Click to add a stop. Drag a stop to move it, or drag it off the bar to remove it. Delete '
                       'or right-click also removes a stop.')
DELETE_STOP_LABEL = _tr('Delete gradient stop')
STOP_COLOR_LABEL = _tr('Stop color')
STOP_COLOR_TOOLTIP = _tr('Choose the selected stop\'s color')
TYPE_LABEL = _tr('Type')
SPREAD_LABEL = _tr('Spread')
ANGLE_LABEL = _tr('Angle')
RESET_LABEL = _tr('Foreground to background')
RESET_TOOLTIP = _tr('Reset the gradient to run from the foreground color to the background color, following them '
                    'when they change')
KIND_NAMES = {
    GradientKind.LINEAR: _tr('Linear'),
    GradientKind.RADIAL: _tr('Radial'),
    GradientKind.CONICAL: _tr('Conical')
}
SPREAD_NAMES = {
    GradientSpread.PAD: _tr('Pad'),
    GradientSpread.REPEAT: _tr('Repeat'),
    GradientSpread.REFLECT: _tr('Reflect')
}

BAR_HEIGHT = 20
MARKER_HEIGHT = 10
MARKER_HALF_WIDTH = 5.0
MIN_BAR_WIDTH = 80
DEFAULT_BAR_WIDTH = 160
CHECKER_TILE_SIZE = 4
SWATCH_WIDTH = 32
SWATCH_HEIGHT = 12
ICON_PATH_DELETE_STOP = f'{RESOURCES_DIR}/icons/layer/delete_icon.svg'
ICON_PATH_SAVE_GRADIENT = f'{RESOURCES_DIR}/icons/layer/plus_icon.svg'
ICON_PATH_REMOVE_GRADIENT = f'{RESOURCES_DIR}/icons/layer/delete_icon.svg'
# The saved gradients' Save and Remove buttons and the color pair button are smaller than the editor's other icon
# buttons, so they fit beside one row of swatches or the angle slider:
SAVED_BUTTON_ICON_SIZE = 16
# The color pair icon's two squares are this many icon pixels wide, offset by COLOR_PAIR_ICON_OFFSET:
COLOR_PAIR_ICON_SQUARE = 10
COLOR_PAIR_ICON_OFFSET = 5
# Pixel density the color pair icon is drawn at, so it stays sharp on high-density screens:
COLOR_PAIR_ICON_SCALE = 2
QWIDGETSIZE_MAX = 16777215
# A stop dragged this far above or below the widget is removed when released:
REMOVE_DISTANCE = 20
ANGLE_MAX = 360
SUMMARY_WITH_ANGLE = _tr('{kind}, {angle}{suffix}')

SAVED_GRADIENTS_TOOLTIP = _tr('Click a saved gradient to use it, or drag to reorder them. Right-click a gradient to '
                              'remove it.')
SAVE_GRADIENT_LABEL = _tr('Save')
SAVE_GRADIENT_TOOLTIP = _tr('Add the current gradient to the saved gradients')
SAVE_GRADIENT_FULL_TOOLTIP = _tr('The saved gradients are full. Remove one to save another.')
REMOVE_GRADIENT_LABEL = _tr('Remove')
REMOVE_GRADIENT_TOOLTIP = _tr('Remove the current gradient from the saved gradients')
REMOVE_GRADIENT_ACTION_LABEL = _tr('Remove')
SAVED_SWATCH_WIDTH = 32
SAVED_SWATCH_HEIGHT = 16
# The saved gradients scroll once they need more rows than SAVED_MAX_VISIBLE_ROWS.
SAVED_MAX_VISIBLE_ROWS = 2
SAVED_MIN_VISIBLE_ROWS = 1
# Drag data holding a `Gradient.serialize` string:
GRADIENT_MIME_TYPE = 'application/x-intrapaint-gradient'


def _shared_gradient(cache: Cache, key: str) -> Gradient:
    return Gradient.deserialize(cache.get(key))


def gradient_summary(gradient: Gradient) -> str:
    """Returns a section summary naming the gradient's type, and its angle unless it is radial, which has none."""
    kind = KIND_NAMES[gradient.kind]
    if gradient.kind == GradientKind.RADIAL:
        return kind
    return SUMMARY_WITH_ANGLE.format(kind=kind, angle=round(gradient.angle) % ANGLE_MAX, suffix=DEGREE_SUFFIX)


def paint_gradient_bar(painter: QPainter, bar_rect: QRectF, gradient: Gradient, foreground: QColor,
                       background: QColor, outline: QColor) -> None:
    """Draws a gradient's stops left to right across a rectangle, over a checkerboard, with a one-pixel outline."""
    tile_pattern_fill(painter, bar_rect.toAlignedRect(), CHECKER_TILE_SIZE, Qt.GlobalColor.lightGray,
                      Qt.GlobalColor.darkGray)
    preview = QLinearGradient(bar_rect.topLeft(), bar_rect.topRight())
    preview.setStops(gradient.resolved_stops(foreground, background))
    painter.fillRect(bar_rect, preview)
    painter.setPen(QPen(outline, 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(bar_rect)


def paint_gradient_preview(painter: QPainter, rect: QRectF, gradient: Gradient, foreground: QColor,
                           background: QColor, outline: QColor) -> None:
    """Draws a gradient fitted to a rectangle with its type, angle and spread (`Gradient.brush`), over a
    checkerboard, with a one-pixel outline."""
    tile_pattern_fill(painter, rect.toAlignedRect(), CHECKER_TILE_SIZE, Qt.GlobalColor.lightGray,
                      Qt.GlobalColor.darkGray)
    painter.fillRect(rect, gradient.brush(rect, foreground, background))
    painter.setPen(QPen(outline, 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(rect)


def color_pair_icon(foreground: QColor, background: QColor) -> QIcon:
    """Returns the usual foreground/background symbol: a foreground square overlapping a background square below and
    to its right, each outlined in white."""
    size = SAVED_BUTTON_ICON_SIZE
    pixmap = QPixmap(size * COLOR_PAIR_ICON_SCALE, size * COLOR_PAIR_ICON_SCALE)
    pixmap.setDevicePixelRatio(COLOR_PAIR_ICON_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(Qt.GlobalColor.white, 1))
    # Centered, with half a pixel in from the edges so the outlines stay sharp:
    margin = (size - COLOR_PAIR_ICON_SQUARE - COLOR_PAIR_ICON_OFFSET) / 2
    # The pen adds half a pixel on each side, so the outlined square is COLOR_PAIR_ICON_SQUARE pixels wide:
    side = COLOR_PAIR_ICON_SQUARE - 1
    for offset, color in ((COLOR_PAIR_ICON_OFFSET, background), (0, foreground)):
        painter.setBrush(color)
        painter.drawRect(QRectF(margin + offset, margin + offset, side, side))
    painter.end()
    return QIcon(pixmap)


class GradientSwatch(QWidget):
    """A small preview of a gradient key, `Cache.GRADIENT` by default, for a Gradient section's header. It draws the
    stops as a left-to-right bar, whatever the gradient's type, and repaints when the gradient or the color pair
    changes."""

    def __init__(self, cache: Cache, parent: Optional[QWidget] = None, key: str = Cache.GRADIENT) -> None:
        super().__init__(parent)
        self._cache = ConfigRef(cache)
        self._key = key
        self.setFixedSize(SWATCH_WIDTH, SWATCH_HEIGHT)
        for color_key in (key, Cache.LAST_BRUSH_COLOR, Cache.BACKGROUND_COLOR):
            cache.connect(self, color_key, self._repaint)

    @property
    def key(self) -> str:
        """The gradient key the swatch shows."""
        return self._key

    def set_key(self, key: str) -> None:
        """Shows another gradient key."""
        if key == self._key:
            return
        cache = self._cache()
        cache.disconnect(self, self._key)
        self._key = key
        cache.connect(self, key, self._repaint)
        self.update()

    def _repaint(self, _value: str) -> None:
        self.update()

    def paintEvent(self, unused_event: Optional[QPaintEvent]) -> None:
        """Draws the gradient bar."""
        cache = self._cache()
        painter = QPainter(self)
        paint_gradient_bar(painter, QRectF(self.rect().adjusted(0, 0, -1, -1)), _shared_gradient(cache, self._key),
                           color_controller.foreground(cache), color_controller.background(cache),
                           self.palette().color(QPalette.ColorRole.Dark))
        painter.end()


class GradientStopBar(QWidget):
    """Previews the gradient over a checkerboard, with a draggable marker below the bar for each stop.

    The bar edits the gradient `set_gradient` gave it, and emits `gradient_changed` once `gradient` holds an edit: on
    adding or removing a stop, and on releasing a dragged one. `selection_changed` gives the selected stop's index.
    """

    gradient_changed = Signal()
    selection_changed = Signal(int)

    def __init__(self, cache: Cache, parent: Optional[QWidget] = None) -> None:
        """Reads the foreground and background colors from `cache` to show stops that follow them."""
        super().__init__(parent)
        # The editor that owns this bar connects to cache, so a strong reference would form a cycle:
        self._cache = ConfigRef(cache)
        self._gradient = Gradient()
        self._selected = 0
        self._dragging = False
        self._drag_removes = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(STOP_BAR_TOOLTIP)

    def sizeHint(self) -> QSize:
        """Wide enough to place stops precisely."""
        return QSize(DEFAULT_BAR_WIDTH, BAR_HEIGHT + MARKER_HEIGHT)

    def minimumSizeHint(self) -> QSize:
        """Narrow enough for a small side panel."""
        return QSize(MIN_BAR_WIDTH, BAR_HEIGHT + MARKER_HEIGHT)

    @property
    def gradient(self) -> Gradient:
        """The gradient being edited."""
        return self._gradient

    @property
    def selected(self) -> int:
        """The selected stop's index in `gradient.stops`."""
        return self._selected

    def set_gradient(self, gradient: Gradient) -> None:
        """Shows a gradient, keeping the selected index if it still exists. Emits nothing."""
        self._gradient = gradient
        self._selected = min(self._selected, len(gradient.stops) - 1)
        self.update()

    def set_selected(self, index: int) -> None:
        """Selects a stop by index."""
        if index != self._selected and 0 <= index < len(self._gradient.stops):
            self._selected = index
            self.update()
            self.selection_changed.emit(index)

    def bar_bounds(self) -> QRectF:
        """Returns the preview bar's bounds. A marker's tip spans its full width."""
        return QRectF(MARKER_HALF_WIDTH, 0.0, max(self.width() - 2 * MARKER_HALF_WIDTH, 1.0), BAR_HEIGHT)

    def x_for_position(self, position: float) -> float:
        """Returns the x-coordinate of a stop position."""
        bar_rect = self.bar_bounds()
        return bar_rect.left() + position * bar_rect.width()

    def _position_at(self, x: float) -> float:
        bar_rect = self.bar_bounds()
        return min(max((x - bar_rect.left()) / bar_rect.width(), 0.0), 1.0)

    def _stop_at(self, point: QPointF) -> Optional[int]:
        """Returns the index of the stop whose marker is under a point, preferring the selected one."""
        if point.y() < BAR_HEIGHT:
            return None
        hits = [index for index, (position, _) in enumerate(self._gradient.stops)
                if abs(self.x_for_position(position) - point.x()) <= MARKER_HALF_WIDTH]
        if not hits:
            return None
        return self._selected if self._selected in hits else hits[-1]

    def _colors(self) -> tuple[QColor, QColor]:
        cache = self._cache()
        return color_controller.foreground(cache), color_controller.background(cache)

    def _edit_stops(self, stops: list[tuple[float, QColor]]) -> None:
        self._gradient = replace(self._gradient, stops=tuple(stops), follows_color_pair=False)
        self.update()

    def _frozen_stops(self) -> list[tuple[float, QColor]]:
        return list(self._gradient.frozen(*self._colors()).stops)

    def add_stop(self, position: float) -> None:
        """Adds a stop at a position with the color the gradient already has there, and selects it."""
        color = self._gradient.color_at(position, *self._colors())
        stops = self._frozen_stops()
        stops.append((position, color))
        self._edit_stops(stops)
        self.gradient_changed.emit()
        self.set_selected(len(stops) - 1)

    def remove_selected(self) -> bool:
        """Removes the selected stop, unless only `MIN_STOPS` remain. Returns whether it was removed."""
        if len(self._gradient.stops) <= MIN_STOPS:
            return False
        stops = self._frozen_stops()
        del stops[self._selected]
        self._selected = min(self._selected, len(stops) - 1)
        self._edit_stops(stops)
        self.gradient_changed.emit()
        self.selection_changed.emit(self._selected)
        return True

    def move_selected(self, position: float) -> None:
        """Moves the selected stop to a position, without emitting `gradient_changed`."""
        stops = self._frozen_stops()
        stops[self._selected] = (min(max(position, 0.0), 1.0), stops[self._selected][1])
        self._edit_stops(stops)

    def mousePressEvent(self, event: Optional[QMouseEvent]) -> None:
        """Selects a stop to drag, or adds one where the bar was clicked."""
        assert event is not None
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position()
        index = self._stop_at(point)
        if index is not None:
            self.set_selected(index)
            self._dragging = True
            self._drag_removes = False
        elif self.bar_bounds().contains(point):
            self.add_stop(self._position_at(point.x()))
            self._dragging = True
            self._drag_removes = False

    def _off_bar(self, point: QPointF) -> bool:
        return point.y() < -REMOVE_DISTANCE or point.y() > self.height() + REMOVE_DISTANCE

    def mouseMoveEvent(self, event: Optional[QMouseEvent]) -> None:
        """Drags the selected stop. Past `REMOVE_DISTANCE` from the widget, the stop is marked for removal."""
        assert event is not None
        if not self._dragging:
            return
        point = event.position()
        self._drag_removes = self._off_bar(point) and len(self._gradient.stops) > MIN_STOPS
        self.move_selected(self._position_at(point.x()))

    def mouseReleaseEvent(self, event: Optional[QMouseEvent]) -> None:
        """Finishes a drag, removing the stop if it was dragged off the bar."""
        assert event is not None
        if not self._dragging or event.button() != Qt.MouseButton.LeftButton:
            return
        self._dragging = False
        if self._drag_removes:
            self._drag_removes = False
            self.remove_selected()
        else:
            self.gradient_changed.emit()

    def build_context_menu(self, position: QPoint) -> Optional[QMenu]:
        """Selects the stop under a bar-local position and returns its menu, or returns None if no stop is there.
        The caller owns the menu."""
        index = self._stop_at(QPointF(position))
        if index is None:
            return None
        self.set_selected(index)
        menu = QMenu(self)
        delete_action = QAction(DELETE_STOP_LABEL, menu)
        delete_action.setEnabled(len(self._gradient.stops) > MIN_STOPS)
        delete_action.triggered.connect(self._delete_action_triggered)
        menu.addAction(delete_action)
        return menu

    def _delete_action_triggered(self, _checked: bool = False) -> None:
        self.remove_selected()

    def contextMenuEvent(self, event: Optional[QContextMenuEvent]) -> None:  # pylint: disable=invalid-name
        """Opens the menu for the stop under the cursor."""
        if event is None or self._dragging:
            return
        menu = self.build_context_menu(event.pos())
        if menu is not None:
            menu.exec(event.globalPos())
            menu.deleteLater()

    def keyPressEvent(self, event: Optional[QKeyEvent]) -> None:
        """Delete or Backspace removes the selected stop."""
        assert event is not None
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, unused_event: Optional[QPaintEvent]) -> None:
        """Draws the gradient over a checkerboard, then the stop markers."""
        painter = QPainter(self)
        paint_gradient_bar(painter, self.bar_bounds(), self._gradient, *self._colors(),
                           self.palette().color(QPalette.ColorRole.Dark))

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self._gradient.frozen(*self._colors()).stops
        order = [index for index in range(len(colors)) if index != self._selected] + [self._selected]
        for index in order:
            position, color = colors[index]
            x = self.x_for_position(position)
            marker = QPolygonF([QPointF(x, BAR_HEIGHT), QPointF(x + MARKER_HALF_WIDTH, self.height() - 0.5),
                                QPointF(x - MARKER_HALF_WIDTH, self.height() - 0.5)])
            painter.setBrush(QColor(color.red(), color.green(), color.blue()))
            selected = index == self._selected
            if selected and self._drag_removes:
                painter.setOpacity(0.4)
            outline = self.palette().color(QPalette.ColorRole.Highlight if selected else QPalette.ColorRole.WindowText)
            painter.setPen(QPen(outline, 2 if selected else 1))
            painter.drawPolygon(marker)
            painter.setOpacity(1.0)
        painter.end()


class GradientSwatchGrid(SwatchGrid[Gradient]):
    """A wrapping grid of gradient swatches. Each draws its gradient with its type, angle and spread, so gradients
    with the same stops at different angles look different. Gradients that follow the color pair use the colors from
    `set_color_pair`. Drags carry the gradient as GRADIENT_MIME_TYPE data."""

    SWATCH_WIDTH = SAVED_SWATCH_WIDTH
    SWATCH_HEIGHT = SAVED_SWATCH_HEIGHT

    gradient_clicked = Signal(object)
    # Emits the dropped gradient and the index it should be inserted before.
    gradient_dropped = Signal(object, int)

    def __init__(self, parent: Optional[QWidget] = None, accept_drops: bool = False) -> None:
        super().__init__(parent, accept_drops)
        self._foreground = QColor(color_controller.DEFAULT_FOREGROUND)
        self._background = QColor(Qt.GlobalColor.white)

    def gradients(self) -> list[Gradient]:
        """Returns the displayed gradients, in order."""
        return self.items()

    def set_gradients(self, gradients: list[Gradient]) -> None:
        """Displays gradients in order."""
        self.set_items(list(gradients))

    def set_color_pair(self, foreground: QColor, background: QColor) -> None:
        """Sets the colors that gradients following the color pair are drawn with."""
        self._foreground = QColor(foreground)
        self._background = QColor(background)
        self.update()

    def item_key(self, item: Gradient) -> str:
        """Returns the gradient's serialized string."""
        return item.serialize()

    def _paint_swatch(self, painter: QPainter, bounds: QRect, item: Gradient) -> None:
        paint_gradient_preview(painter, QRectF(bounds.adjusted(0, 0, -1, -1)), item, self._foreground,
                               self._background, self.palette().color(QPalette.ColorRole.Dark))

    def _tooltip(self, item: Gradient) -> str:
        if item.follows_color_pair:
            return f'{gradient_summary(item)}\n{RESET_LABEL}'
        return gradient_summary(item)

    def _start_drag(self, item: Gradient) -> None:
        mime_data = QMimeData()
        mime_data.setData(GRADIENT_MIME_TYPE, item.serialize().encode('utf-8'))
        pixmap = QPixmap(self.SWATCH_WIDTH, self.SWATCH_HEIGHT)
        painter = QPainter(pixmap)
        self._paint_swatch(painter, pixmap.rect(), item)
        painter.end()
        drag = QDrag(self)
        drag.setMimeData(mime_data)
        drag.setPixmap(pixmap)
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)

    def _item_from_mime(self, mime_data: QMimeData) -> Optional[Gradient]:
        if not mime_data.hasFormat(GRADIENT_MIME_TYPE):
            return None
        return Gradient.try_deserialize(bytes(mime_data.data(GRADIENT_MIME_TYPE).data()).decode('utf-8', 'replace'))

    def _emit_clicked(self, item: Gradient) -> None:
        self.gradient_clicked.emit(item)

    def _emit_dropped(self, item: Gradient, index: int) -> None:
        self.gradient_dropped.emit(item, index)


class SavedGradientsPanel(QWidget):
    """Saved gradient swatches, with icon buttons beside them that save or remove the gradient `set_gradient` gave it.

    It follows `AppConfig.SAVED_GRADIENTS`, so every panel shows the same list. A click on a saved gradient emits
    `gradient_clicked`. A gradient dropped on the grid is saved at the drop point, which reorders a saved one.

    The buttons sit side by side while every swatch fits in one row beside them, and stack once the swatches wrap
    (`buttons_stacked`).
    """

    gradient_clicked = Signal(object)

    def __init__(self, app_config: AppConfig, cache: Cache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._gradient = Gradient()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._grid = GradientSwatchGrid(self, accept_drops=True)
        self._grid.setToolTip(SAVED_GRADIENTS_TOOLTIP)
        self._grid.gradient_clicked.connect(self.gradient_clicked)
        self._grid.gradient_dropped.connect(self._insert_saved_gradient)
        self._grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._grid.customContextMenuRequested.connect(self._show_context_menu)
        self._scroll_area = SwatchScrollArea(self._grid, SAVED_MAX_VISIBLE_ROWS, SAVED_MIN_VISIBLE_ROWS)
        layout.addWidget(self._scroll_area, stretch=1, alignment=Qt.AlignmentFlag.AlignTop)

        self._button_box = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._button_box.setContentsMargins(0, 0, 0, 0)
        self._button_box.setSpacing(0)
        add_layout(layout, self._button_box)
        self._save_button = self._icon_button(ICON_PATH_SAVE_GRADIENT, SAVE_GRADIENT_LABEL)
        self._save_button.clicked.connect(self._save_current_gradient)
        self._button_box.addWidget(self._save_button, alignment=Qt.AlignmentFlag.AlignTop)
        self._remove_button = self._icon_button(ICON_PATH_REMOVE_GRADIENT, REMOVE_GRADIENT_LABEL, signal=True)
        self._remove_button.setToolTip(REMOVE_GRADIENT_TOOLTIP)
        self._remove_button.clicked.connect(self._remove_current_gradient)
        self._button_box.addWidget(self._remove_button, alignment=Qt.AlignmentFlag.AlignTop)

        self._update_gradients()
        self._colors_changed('')
        app_config.connect(self, AppConfig.SAVED_GRADIENTS, lambda _: self._update_gradients())
        cache.connect(self, Cache.LAST_BRUSH_COLOR, self._colors_changed)
        cache.connect(self, Cache.BACKGROUND_COLOR, self._colors_changed)

    def _icon_button(self, icon_path: str, label: str, signal: bool = False) -> QToolButton:
        button = QToolButton(self)
        button.setIcon(palette_icon(icon_path, signal=signal))
        button.setIconSize(QSize(SAVED_BUTTON_ICON_SIZE, SAVED_BUTTON_ICON_SIZE))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setAccessibleName(label)
        return button

    @property
    def grid(self) -> GradientSwatchGrid:
        """The saved gradient swatches."""
        return self._grid

    @property
    def scroll_area(self) -> SwatchScrollArea:
        """The scroll area holding the grid."""
        return self._scroll_area

    @property
    def save_button(self) -> QToolButton:
        """The button that saves the current gradient."""
        return self._save_button

    @property
    def remove_button(self) -> QToolButton:
        """The button that removes the current gradient from the saved gradients."""
        return self._remove_button

    @property
    def buttons_stacked(self) -> bool:
        """Whether the Save and Remove buttons are stacked, which they are once the swatches wrap past one row."""
        return self._button_box.direction() == QBoxLayout.Direction.TopToBottom

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Stacks or unstacks the buttons for the new width."""
        super().resizeEvent(event)
        self._update_button_direction()

    def _update_button_direction(self) -> None:
        """Puts the buttons side by side if every swatch fits in one row beside them, and stacks them otherwise.

        The check uses the grid's width beside side-by-side buttons, so it doesn't depend on the current direction.
        """
        layout = self.layout()
        assert layout is not None
        buttons_width = self._save_button.sizeHint().width() + self._remove_button.sizeHint().width()
        grid_width = self.width() - buttons_width - layout.spacing() - self._scroll_area.frameWidth() * 2
        fits = len(self._grid.gradients()) <= self._grid.columns(max(grid_width, self._grid.SWATCH_WIDTH))
        direction = QBoxLayout.Direction.LeftToRight if fits else QBoxLayout.Direction.TopToBottom
        if direction != self._button_box.direction():
            self._button_box.setDirection(direction)
            # The layout placed the buttons before this handler ran, so they are placed again in the new direction:
            layout.activate()

    def set_gradient(self, gradient: Gradient) -> None:
        """Sets the gradient the buttons save or remove, and highlights it if it is already saved."""
        self._gradient = gradient
        self._grid.set_current_key(gradient.serialize())
        self._update_buttons()

    def _colors_changed(self, _color: str) -> None:
        cache = self._cache()
        self._grid.set_color_pair(color_controller.foreground(cache), color_controller.background(cache))

    def _update_gradients(self) -> None:
        self._grid.set_gradients(gradient_controller.saved_gradients(self._app_config()))
        self._update_buttons()
        self._update_button_direction()
        self._scroll_area.update_height_limits()

    def _update_buttons(self) -> None:
        app_config = self._app_config()
        is_saved = gradient_controller.saved_gradient_index(app_config, self._gradient) >= 0
        is_full = gradient_controller.saved_gradients_full(app_config)
        self._save_button.setEnabled(not is_saved and not is_full)
        self._save_button.setToolTip(SAVE_GRADIENT_FULL_TOOLTIP if is_full and not is_saved
                                     else SAVE_GRADIENT_TOOLTIP)
        self._remove_button.setEnabled(is_saved)

    def _save_current_gradient(self, _checked: bool = False) -> None:
        gradient_controller.save_gradient(self._app_config(), self._gradient)

    def _insert_saved_gradient(self, gradient: Gradient, index: int) -> None:
        gradient_controller.insert_saved_gradient(self._app_config(), gradient, index)

    def _remove_current_gradient(self, _checked: bool = False) -> None:
        index = gradient_controller.saved_gradient_index(self._app_config(), self._gradient)
        if index >= 0:
            gradient_controller.remove_saved_gradient(self._app_config(), index)

    def _show_context_menu(self, point: QPoint) -> None:
        index = self._grid.gradient_index_at(point)
        if index < 0:
            return
        menu = QMenu(self)
        remove_action = menu.addAction(REMOVE_GRADIENT_ACTION_LABEL)
        if menu.exec(self._grid.mapToGlobal(point)) == remove_action:
            gradient_controller.remove_saved_gradient(self._app_config(), index)


class GradientEditor(QWidget):
    """Edits a gradient key, `Cache.GRADIENT` unless `key` names another.

    Top to bottom: the stop bar, the selected stop's color and delete button, type and spread, the color pair button
    and the angle (hidden for radial gradients, which have none), and the saved gradients.
    """

    def __init__(self, app_config: AppConfig, cache: Cache, parent: Optional[QWidget] = None,
                 key: str = Cache.GRADIENT) -> None:
        super().__init__(parent)
        self._app_config = app_config
        self._cache = ConfigRef(cache)
        self._key = key
        self._stop_dialog: Optional[ColorDialog] = None
        self._stop_dialog_original = ''
        self._pinned_popover: Optional[PanelPopover] = None
        self._loading_stop_dialog = False
        # Owned by the editor, so a pending check dies with it:
        self._hide_check_timer = QTimer(self)
        self._hide_check_timer.setSingleShot(True)
        self._hide_check_timer.setInterval(0)
        self._hide_check_timer.timeout.connect(self.end_stop_color_session_if_hidden)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._stop_bar = GradientStopBar(cache, self)
        self._stop_bar.gradient_changed.connect(self._stop_bar_changed)
        self._stop_bar.selection_changed.connect(self._selection_changed)
        layout.addWidget(self._stop_bar)

        stop_row = QHBoxLayout()
        stop_row.setContentsMargins(0, 0, 0, 0)
        add_layout(layout, stop_row)
        self._stop_color_button = QPushButton(STOP_COLOR_LABEL, self)
        self._stop_color_button.setToolTip(STOP_COLOR_TOOLTIP)
        self._stop_color_button.clicked.connect(self.choose_stop_color)
        stop_row.addWidget(self._stop_color_button, stretch=1)
        self._delete_stop_button = QToolButton(self)
        self._delete_stop_button.setIcon(palette_icon(ICON_PATH_DELETE_STOP, signal=True))
        self._delete_stop_button.setIconSize(QSize(SMALL_ICON_SIZE, SMALL_ICON_SIZE))
        self._delete_stop_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._delete_stop_button.setToolTip(DELETE_STOP_LABEL)
        self._delete_stop_button.setAccessibleName(DELETE_STOP_LABEL)
        self._delete_stop_button.clicked.connect(self._delete_stop_clicked)
        stop_row.addWidget(self._delete_stop_button)

        combo_row = QHBoxLayout()
        combo_row.setContentsMargins(0, 0, 0, 0)
        add_layout(layout, combo_row)
        self._kind_combo = QComboBox(self)
        for kind, name in KIND_NAMES.items():
            self._kind_combo.addItem(name, kind.value)
        self._kind_combo.currentIndexChanged.connect(self._kind_selected)
        self._add_combo(combo_row, TYPE_LABEL, self._kind_combo)
        self._spread_combo = QComboBox(self)
        for spread, name in SPREAD_NAMES.items():
            self._spread_combo.addItem(name, spread.value)
        self._spread_combo.currentIndexChanged.connect(self._spread_selected)
        self._add_combo(combo_row, SPREAD_LABEL, self._spread_combo)

        angle_row = QHBoxLayout()
        angle_row.setContentsMargins(0, 0, 0, 0)
        add_layout(layout, angle_row)
        self._color_pair_button = QPushButton(self)
        self._color_pair_button.setAccessibleName(RESET_LABEL)
        self._color_pair_button.setCheckable(True)
        self._color_pair_button.setIconSize(QSize(SAVED_BUTTON_ICON_SIZE, SAVED_BUTTON_ICON_SIZE))
        self._color_pair_button.clicked.connect(self._color_pair_button_clicked)
        angle_row.addWidget(self._color_pair_button)
        self._angle_field = SliderField(ANGLE_LABEL, 0, 0, ANGLE_MAX, suffix=DEGREE_SUFFIX, parent=self)
        self._angle_field.setMaximumWidth(QWIDGETSIZE_MAX)
        self._angle_field.valueChanged.connect(self._angle_changed)
        angle_row.addWidget(self._angle_field, stretch=1)

        self._saved_panel = SavedGradientsPanel(app_config, cache, self)
        self._saved_panel.gradient_clicked.connect(self._saved_gradient_clicked)
        layout.addWidget(self._saved_panel)

        self._update_color_pair_icon()
        self._load(_shared_gradient(cache, key))
        cache.connect(self, key, self._cache_gradient_changed)
        cache.connect(self, Cache.LAST_BRUSH_COLOR, self._colors_changed)
        cache.connect(self, Cache.BACKGROUND_COLOR, self._colors_changed)

    def _add_combo(self, row: QHBoxLayout, label_text: str, combo: QComboBox) -> None:
        """Adds a labeled dropdown to a row, the label being its buddy so mnemonic keys and screen readers work."""
        label = QLabel(normalize_row_label(label_text), self)
        label.setBuddy(combo)
        row.addWidget(label)
        row.addWidget(combo, stretch=1)

    @property
    def key(self) -> str:
        """The gradient key the editor edits."""
        return self._key

    def set_key(self, key: str) -> None:
        """Edits another gradient key, loading its gradient."""
        if key == self._key:
            return
        self.end_stop_color_session()
        cache = self._cache()
        cache.disconnect(self, self._key)
        self._key = key
        cache.connect(self, key, self._cache_gradient_changed)
        self._load(_shared_gradient(cache, key))

    @property
    def stop_bar(self) -> GradientStopBar:
        """The stop bar."""
        return self._stop_bar

    @property
    def kind_combo(self) -> QComboBox:
        """The gradient type dropdown."""
        return self._kind_combo

    @property
    def spread_combo(self) -> QComboBox:
        """The spread dropdown."""
        return self._spread_combo

    @property
    def angle_field(self) -> SliderField:
        """The angle slider."""
        return self._angle_field

    @property
    def color_pair_button(self) -> QPushButton:
        """The button that resets the gradient to follow the color pair, checked while it does."""
        return self._color_pair_button

    @property
    def stop_color_button(self) -> QPushButton:
        """The button that opens a color dialog for the selected stop."""
        return self._stop_color_button

    @property
    def delete_stop_button(self) -> QToolButton:
        """The button that removes the selected stop, disabled while only `MIN_STOPS` remain."""
        return self._delete_stop_button

    @property
    def saved_panel(self) -> SavedGradientsPanel:
        """The saved gradients, below the other controls."""
        return self._saved_panel

    @property
    def gradient(self) -> Gradient:
        """The gradient the editor shows."""
        return self._stop_bar.gradient

    @property
    def stop_color_dialog(self) -> Optional[ColorDialog]:
        """The open stop color dialog, if any (`choose_stop_color`)."""
        return self._stop_dialog

    def choose_stop_color(self) -> None:
        """Opens a color dialog that edits the selected stop's color live, or raises the one already open.

        - The dialog isn't modal, and a popover holding the editor is pinned while it is open, so the gradient stays in
          view and the main window stays usable.
        - On Wayland the pinned popover is hidden while the dialog is open (#1536).
        - Selecting another stop loads its color into the dialog.
        - OK keeps the edits. Cancel restores the gradient the dialog opened on.
        - Resetting to the color pair, loading a saved gradient, `set_key` and hiding the editor close the dialog and
          keep the edits (`end_stop_color_session`).
        """
        if self._stop_dialog is not None:
            self._stop_dialog.raise_()
            self._stop_dialog.activateWindow()
            return
        cache = self._cache()
        window: Optional[QWidget] = self.window()
        if isinstance(window, PanelPopover):
            # A popup closes as soon as another window shows:
            window.set_pinned(True)
            self._pinned_popover = window
            owner = window.parentWidget()
            window = None if owner is None else owner.window()
        self._stop_dialog_original = cache.get(self._key)
        dialog = ColorDialog(self._app_config, cache, window)
        dialog.setModal(False)
        self._stop_dialog = dialog
        self._load_stop_into_dialog()
        dialog.color_picker.color_selected.connect(self._stop_dialog_color_selected)
        dialog.finished.connect(self._stop_dialog_finished)
        dialog.show()

    def end_stop_color_session(self) -> None:
        """Closes the stop color dialog, if open, keeping its edits."""
        if self._stop_dialog is not None:
            self._stop_dialog.accept()

    def end_stop_color_session_if_hidden(self) -> None:
        """Closes the stop color dialog, keeping its edits, if the editor is hidden.

        `hideEvent` defers this, because a section popover hides the editor while moving it to or from its section.
        """
        if not self.isVisible():
            self.end_stop_color_session()

    def hideEvent(self, event: Optional[QHideEvent]) -> None:  # pylint: disable=invalid-name
        """Schedules `end_stop_color_session_if_hidden` while the stop color dialog is open."""
        super().hideEvent(event)
        if self._stop_dialog is not None:
            self._hide_check_timer.start()

    def _selected_stop_color(self) -> QColor:
        cache = self._cache()
        stops = self.gradient.frozen(color_controller.foreground(cache), color_controller.background(cache)).stops
        return QColor(stops[self._stop_bar.selected][1])

    def _load_stop_into_dialog(self) -> None:
        """Shows the selected stop's color in the open dialog as both its original and its current color."""
        dialog = self._stop_dialog
        assert dialog is not None
        color = self._selected_stop_color()
        self._loading_stop_dialog = True
        try:
            dialog.selected_color = color
            dialog.comparison.set_original(color)
            dialog.comparison.set_color(color)
        finally:
            self._loading_stop_dialog = False

    def _stop_dialog_color_selected(self, color: QColor) -> None:
        if self._loading_stop_dialog:
            return
        cache = self._cache()
        gradient = self.gradient.frozen(color_controller.foreground(cache), color_controller.background(cache))
        index = self._stop_bar.selected
        position, stop_color = gradient.stops[index]
        if stop_color == color:
            return
        stops = list(gradient.stops)
        stops[index] = (position, QColor(color))
        self._save(replace(gradient, stops=tuple(stops)))

    def _stop_dialog_finished(self, result: int) -> None:
        dialog = self._stop_dialog
        if dialog is None:
            return
        self._stop_dialog = None
        if result != QDialog.DialogCode.Accepted:
            cache = self._cache()
            if cache.get(self._key) != self._stop_dialog_original:
                cache.set(self._key, self._stop_dialog_original)
        popover = self._pinned_popover
        self._pinned_popover = None
        if popover is not None:
            popover.set_pinned(False)
        dialog.deleteLater()

    def reset_to_color_pair(self) -> None:
        """Sets the stops to follow the color pair, keeping the type, angle and spread."""
        self.end_stop_color_session()
        default = Gradient()
        self._save(replace(self.gradient, stops=default.stops, follows_color_pair=True))

    def _save(self, gradient: Gradient) -> None:
        self._load(gradient)
        serialized = gradient.serialize()
        cache = self._cache()
        if cache.get(self._key) != serialized:
            cache.set(self._key, serialized)

    def _load(self, gradient: Gradient) -> None:
        """Shows a gradient in every control, without writing it back."""
        self._stop_bar.set_gradient(gradient)
        for combo, value in ((self._kind_combo, gradient.kind.value), (self._spread_combo, gradient.spread.value)):
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(value))
            combo.blockSignals(False)
        self._angle_field.blockSignals(True)
        self._angle_field.set_value(round(gradient.angle) % ANGLE_MAX)
        self._angle_field.blockSignals(False)
        has_angle = gradient.kind != GradientKind.RADIAL
        self._angle_field.setHidden(not has_angle)
        self._update_color_pair_button(has_angle)
        self._color_pair_button.setChecked(gradient.follows_color_pair)
        self._spread_combo.setEnabled(gradient.kind != GradientKind.CONICAL)
        self._delete_stop_button.setEnabled(len(gradient.stops) > MIN_STOPS)
        self._update_stop_color_button()
        self._saved_panel.set_gradient(gradient)

    def _cache_gradient_changed(self, _serialized: str) -> None:
        self._load(_shared_gradient(self._cache(), self._key))

    def _saved_gradient_clicked(self, gradient: Gradient) -> None:
        self.end_stop_color_session()
        self._save(gradient)

    def _selection_changed(self, _index: int) -> None:
        self._update_stop_color_button()
        if self._stop_dialog is not None:
            self._load_stop_into_dialog()

    def _colors_changed(self, _color: str) -> None:
        self._stop_bar.update()
        self._update_stop_color_button()
        self._update_color_pair_icon()

    def _update_color_pair_icon(self) -> None:
        cache = self._cache()
        self._color_pair_button.setIcon(color_pair_icon(color_controller.foreground(cache),
                                                        color_controller.background(cache)))

    def _update_color_pair_button(self, beside_angle: bool) -> None:
        """Shows the color pair button as an icon beside the angle slider, or with its label across the row."""
        button = self._color_pair_button
        if beside_angle:
            button.setText('')
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setToolTip(f'{RESET_LABEL}\n{RESET_TOOLTIP}')
        else:
            button.setText(RESET_LABEL)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setToolTip(RESET_TOOLTIP)

    def _color_pair_button_clicked(self, _checked: bool = False) -> None:
        # A click on the checked button unchecks it, and the reset checks it again:
        self.reset_to_color_pair()

    def _update_stop_color_button(self) -> None:
        stops = self.gradient.frozen(color_controller.foreground(self._cache()),
                                     color_controller.background(self._cache())).stops
        self._stop_color_button.setIcon(QIcon(get_color_icon(stops[self._stop_bar.selected][1])))

    def _delete_stop_clicked(self, _checked: bool = False) -> None:
        self._stop_bar.remove_selected()

    def _stop_bar_changed(self) -> None:
        self._save(self._stop_bar.gradient)

    def _kind_selected(self, _index: int) -> None:
        self._save(replace(self.gradient, kind=GradientKind(self._kind_combo.currentData())))

    def _spread_selected(self, _index: int) -> None:
        self._save(replace(self.gradient, spread=GradientSpread(self._spread_combo.currentData())))

    def _angle_changed(self, value: int | float) -> None:
        if value != self.gradient.angle:
            self._save(replace(self.gradient, angle=float(value)))
