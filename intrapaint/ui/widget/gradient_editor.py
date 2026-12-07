"""Edits a shared gradient in `Cache`: a stop bar, the selected stop's color, type, angle and spread.

The editor edits one gradient key at a time, `Cache.GRADIENT` unless given another (`GradientEditor.set_key`). Every
panel that shows the editor over the same key shares that gradient, so a change in one tool's panel shows in the others.
Editing a stop while the gradient follows the color pair first fixes the pair's current colors in the stops
(`Gradient.frozen`).

A tool's collapsed Gradient section shows the same gradient in short: `gradient_summary` for its summary text, and a
`GradientSwatch` in its header.
"""
from dataclasses import replace
from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QAction, QColor, QContextMenuEvent, QIcon, QKeyEvent, QLinearGradient, QMouseEvent,
                           QPainter, QPaintEvent, QPalette, QPen, QPolygonF)
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QMenu, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.controller import color_controller
from intrapaint.ui.input_fields.geometry_block import DEGREE_SUFFIX
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.label_column_layout import LabelColumnLayout
from intrapaint.ui.modal.color_dialog import ColorDialog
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
# A stop dragged this far above or below the widget is removed when released:
REMOVE_DISTANCE = 20
ANGLE_MAX = 360
SUMMARY_WITH_ANGLE = _tr('{kind}, {angle}{suffix}')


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


class GradientEditor(QWidget):
    """Edits a gradient key, `Cache.GRADIENT` unless `key` names another: stops, the selected stop's color, type,
    angle, spread, and a reset to the color pair."""

    def __init__(self, app_config: AppConfig, cache: Cache, parent: Optional[QWidget] = None,
                 key: str = Cache.GRADIENT) -> None:
        super().__init__(parent)
        self._app_config = app_config
        self._cache = ConfigRef(cache)
        self._key = key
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

        form = LabelColumnLayout()
        add_layout(layout, form)
        self._kind_combo = QComboBox(self)
        for kind, name in KIND_NAMES.items():
            self._kind_combo.addItem(name, kind.value)
        self._kind_combo.currentIndexChanged.connect(self._kind_selected)
        form.add_row(TYPE_LABEL, self._kind_combo)
        self._spread_combo = QComboBox(self)
        for spread, name in SPREAD_NAMES.items():
            self._spread_combo.addItem(name, spread.value)
        self._spread_combo.currentIndexChanged.connect(self._spread_selected)
        form.add_row(SPREAD_LABEL, self._spread_combo)

        self._angle_field = SliderField(ANGLE_LABEL, 0, 0, ANGLE_MAX, suffix=DEGREE_SUFFIX, parent=self)
        self._angle_field.valueChanged.connect(self._angle_changed)
        layout.addWidget(self._angle_field)

        self._reset_button = QPushButton(RESET_LABEL, self)
        self._reset_button.setToolTip(RESET_TOOLTIP)
        self._reset_button.clicked.connect(self.reset_to_color_pair)
        layout.addWidget(self._reset_button)

        self._load(_shared_gradient(cache, key))
        cache.connect(self, key, self._cache_gradient_changed)
        cache.connect(self, Cache.LAST_BRUSH_COLOR, self._colors_changed)
        cache.connect(self, Cache.BACKGROUND_COLOR, self._colors_changed)

    @property
    def key(self) -> str:
        """The gradient key the editor edits."""
        return self._key

    def set_key(self, key: str) -> None:
        """Edits another gradient key, loading its gradient."""
        if key == self._key:
            return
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
        """The angle field."""
        return self._angle_field

    @property
    def stop_color_button(self) -> QPushButton:
        """The button that opens a color dialog for the selected stop."""
        return self._stop_color_button

    @property
    def delete_stop_button(self) -> QToolButton:
        """The button that removes the selected stop, disabled while only `MIN_STOPS` remain."""
        return self._delete_stop_button

    @property
    def reset_button(self) -> QPushButton:
        """The "Foreground to background" button."""
        return self._reset_button

    @property
    def gradient(self) -> Gradient:
        """The gradient the editor shows."""
        return self._stop_bar.gradient

    def choose_stop_color(self) -> None:
        """Opens the color dialog for the selected stop, and applies the color chosen."""
        cache = self._cache()
        foreground, background = color_controller.foreground(cache), color_controller.background(cache)
        gradient = self.gradient.frozen(foreground, background)
        index = self._stop_bar.selected
        position, color = gradient.stops[index]
        selection = ColorDialog.show_color_dialog(color, self._app_config, cache)
        if selection is None or selection == color:
            return
        stops = list(gradient.stops)
        stops[index] = (position, QColor(selection))
        self._save(replace(gradient, stops=tuple(stops)))

    def reset_to_color_pair(self) -> None:
        """Sets the stops to follow the color pair, keeping the type, angle and spread."""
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
        self._angle_field.setEnabled(gradient.kind != GradientKind.RADIAL)
        self._spread_combo.setEnabled(gradient.kind != GradientKind.CONICAL)
        self._reset_button.setEnabled(not gradient.follows_color_pair)
        self._delete_stop_button.setEnabled(len(gradient.stops) > MIN_STOPS)
        self._update_stop_color_button()

    def _cache_gradient_changed(self, _serialized: str) -> None:
        self._load(_shared_gradient(self._cache(), self._key))

    def _selection_changed(self, _index: int) -> None:
        self._update_stop_color_button()

    def _colors_changed(self, _color: str) -> None:
        self._stop_bar.update()
        self._update_stop_color_button()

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
