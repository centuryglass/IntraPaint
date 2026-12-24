"""Layer transform tool control panel: the shared `GeometryBlock`, Revert and Clear transform, and a preview.

The geometry block includes its Scale, Angle and Skew fields, and the preview shows the layer over the image.

The panel is a view over the transform tool's state. It emits a signal per field the user changes, and the tool sets
the fields back through the geometry block, without signals.

- The geometry block shows at every size. Its ratio lock is "Keep aspect ratio", and links W:H and Scale X:Scale Y.
  Holding the fixed-aspect modifier locks it temporarily without changing the stored setting.
  `preserve_aspect_ratio_changed` carries whether either one locks the ratio, which the tool's outline also follows.
- Revert restores the transform the layer had when the tool selected it. Clear transform removes the transform, in
  the danger weight and apart from Revert.
- `set_transform_editable(False)` disables the fields and shows a banner above them, for a layer whose transform the
  fields can't express. Revert and Clear transform stay enabled.
- The preview shows the layer over the image bounds, with a legend. It is decorative: it hides where it doesn't fit,
  and takes spare space up to `PREVIEW_MAX_SIZE`.

The panel is a `intrapaint.ui.layout.panel_fit.FitContent`, planned in the space the Tools panel gives it:
- Side: one column, with the buttons under the fields and the preview under them.
- Strip: a geometry column, then the preview. The buttons go under the fields when the strip's height holds both, and
  in a column of their own beside them otherwise. A short strip puts the block's position and size rows on one line.
  The panel has no sections to collapse, and the buttons' place is a planned form, so it doesn't use column packing
  (`intrapaint.ui.layout.column_packing`).
"""
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import (QApplication, QBoxLayout, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_exempt, set_help_id
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.tools.layer_transform_state import MAX_SKEW
from intrapaint.ui.input_fields.geometry_block import (ANGLE, HEIGHT, SCALE_X, SCALE_Y, SKEW, WIDTH, X, Y,
                                                       GeometryBlock, bind_step_keys)
from intrapaint.ui.layout.panel_fit import REQUIRED, FitItem, FitPlanner, Orientation, Placement
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.widget.disabled_banner import DisabledBanner
from intrapaint.undo_actions import UndoAction
from intrapaint.undo_stack import UndoStackRef
from intrapaint.util.layout import add_layout, clear_grid
from intrapaint.util.visual.geometry_utils import get_rect_transformation, get_scaled_placement
from intrapaint.util.visual.image_utils import get_transparency_tile_pixmap

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.layer_transform_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


REVERT_BUTTON_TEXT = _tr('Revert')
REVERT_BUTTON_TOOLTIP = _tr('Restore the transform this layer had when you selected it')
CLEAR_BUTTON_TEXT = _tr('Clear transform')
CLEAR_BUTTON_TOOLTIP = _tr('Remove all movement, scaling, rotation and skew from this layer')
LEGEND_IMAGE = _tr('Image')
LEGEND_LAYER = _tr('Layer')
PERSPECTIVE_MESSAGE = _tr('This layer has a perspective transform, which this tool can\'t edit. Revert and Clear '
                          'transform still work.')

SECTION_SPACING = 10
PREVIEW_MIN_SIZE = QSize(120, 90)
PREVIEW_MAX_SIZE = QSize(300, 300)
PREVIEW_MARGIN = 4
LEGEND_SWATCH_SIZE = 10
IMAGE_BOUNDS_ALPHA = 0.3
LAYER_OUTLINE_WIDTH = 3


# The banner's grid row, above everything else in either orientation:
BANNER_ROW = 0

# The planned items, in placement order:
GEOMETRY_ITEM = FitItem(REQUIRED, 2)
ACTIONS_ITEM = FitItem(REQUIRED, 2)
PREVIEW_ITEM = FitItem(1)
# Forms of the geometry item:
STACKED = 0
HORIZONTAL = 1
# Forms of the actions item:
UNDER = 0
BESIDE = 1


def _image_bounds_color() -> QColor:
    color = QColor(Qt.GlobalColor.black)
    color.setAlphaF(IMAGE_BOUNDS_ALPHA)
    return color


class LayerTransformToolPanel(FitToolPanel):
    """Layer transform tool control panel.

    Without a host that calls `set_fit_space`, the panel plans for its own size when resized.
    """

    x_changed = Signal(float)
    y_changed = Signal(float)
    width_changed = Signal(float)
    height_changed = Signal(float)
    x_scale_changed = Signal(float)
    y_scale_changed = Signal(float)
    angle_changed = Signal(float)
    skew_changed = Signal(float)
    preserve_aspect_ratio_changed = Signal(bool)
    reset_signal = Signal()
    clear_signal = Signal()

    def __init__(self, image_stack: ImageStack, hotkey_filter: HotkeyFilter, key_config: KeyConfig,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._undo_stack = UndoStackRef(image_stack.undo_stack)
        self._geometry = GeometryBlock(show_scale=True, show_angle=True, show_skew=True, integer=False, parent=self)
        self._geometry.set_limits(SKEW, -MAX_SKEW, MAX_SKEW)
        self._geometry.set_image_size(image_stack.size)
        image_stack.size_changed.connect(self._geometry.set_image_size)
        field_signals = {X: self.x_changed, Y: self.y_changed, WIDTH: self.width_changed,
                         HEIGHT: self.height_changed, SCALE_X: self.x_scale_changed, SCALE_Y: self.y_scale_changed,
                         ANGLE: self.angle_changed, SKEW: self.skew_changed}
        self._geometry.valueChanged.connect(lambda name, value: field_signals[name].emit(float(value)))
        for name in field_signals:
            field = self._geometry.field(name)
            field.dragStarted.connect(self._drag_started)
            field.dragFinished.connect(self._drag_finished)

        def _key_predicate() -> bool:
            active_layer = image_stack.active_layer
            return (self.isVisible() and self.isEnabled() and active_layer is not None and not active_layer.locked
                    and not active_layer.parent_locked)

        bind_step_keys(self._geometry, hotkey_filter, key_config, _key_predicate)
        self._geometry.ratioLockToggled.connect(self._lock_changed)
        self._geometry.temporaryLockToggled.connect(self._lock_changed)

        self._revert_button = QPushButton(REVERT_BUTTON_TEXT, self)
        set_help_id(self._revert_button, HelpIds.TOOL_TRANSFORM_REVERT)
        self._revert_button.setToolTip(REVERT_BUTTON_TOOLTIP)
        self._revert_button.clicked.connect(self.reset_signal)
        self._clear_button = QPushButton(CLEAR_BUTTON_TEXT, self)
        set_help_id(self._clear_button, HelpIds.TOOL_TRANSFORM_CLEAR)
        self._clear_button.setToolTip(CLEAR_BUTTON_TOOLTIP)
        set_button_weight(self._clear_button, ButtonWeight.DANGER)
        self._clear_button.clicked.connect(self.clear_signal)
        self._banner = DisabledBanner(PERSPECTIVE_MESSAGE, parent=self)
        # The banner has no fix text, so its button never shows:
        set_help_exempt(self._banner.fix_button)
        self._banner.hide()
        self._transform_editable = True
        self._actions = QWidget(self)
        self._actions_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._actions)
        self._actions_layout.setContentsMargins(0, 0, 0, 0)

        self._preview = _TransformPreview(image_stack.size, self)
        image_stack.size_changed.connect(self._preview.set_image_size)
        self._preview_box = QWidget(self)
        preview_layout = QVBoxLayout(self._preview_box)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(self._preview, stretch=1)
        self._build_legend(preview_layout)
        # Height past the preview's cap goes below the legend:
        preview_layout.addStretch(0)

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(SECTION_SPACING)

        self._planner = FitPlanner([GEOMETRY_ITEM, ACTIONS_ITEM, PREVIEW_ITEM], self._apply_fit, self._measure_fit)
        self._apply_fit(Orientation.SIDE, (STACKED, UNDER, 0))

    def _build_legend(self, parent: QVBoxLayout) -> None:
        """Adds a row naming the preview's image bounds and layer, each beside a swatch drawn as the preview draws
        it."""
        legend = QHBoxLayout()
        legend.setContentsMargins(0, 0, 0, 0)
        add_layout(parent, legend)
        dim_palette = QPalette(self.palette())
        dim_palette.setColor(QPalette.ColorRole.WindowText, self.palette().color(QPalette.ColorRole.PlaceholderText))
        for text, fill, outline in ((LEGEND_IMAGE, _image_bounds_color(), None),
                                    (LEGEND_LAYER, QColor(Qt.GlobalColor.white), QColor(Qt.GlobalColor.black))):
            swatch = QPixmap(LEGEND_SWATCH_SIZE, LEGEND_SWATCH_SIZE)
            swatch.fill(Qt.GlobalColor.transparent)
            painter = QPainter(swatch)
            painter.fillRect(swatch.rect(), fill)
            if outline is not None:
                painter.setPen(QPen(outline, 1))
                painter.drawRect(swatch.rect().adjusted(0, 0, -1, -1))
            painter.end()
            swatch_label = QLabel(self)
            swatch_label.setPixmap(swatch)
            text_label = QLabel(text, self)
            text_label.setPalette(dim_palette)
            legend.addWidget(swatch_label)
            legend.addWidget(text_label)
        legend.addStretch(1)

    # -----------------------------------------------------------------------------------------------------------------
    # Values
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def geometry_block(self) -> GeometryBlock:
        """The position, size, scale, angle and skew fields."""
        return self._geometry

    @property
    def banner(self) -> DisabledBanner:
        """The banner shown while the layer's transform can't be edited with the fields."""
        return self._banner

    def set_transform_editable(self, editable: bool) -> None:
        """Enables the geometry fields, or disables them and shows the banner."""
        if editable == self._transform_editable:
            return
        self._transform_editable = editable
        self._geometry.setEnabled(editable)
        self._banner.setVisible(not editable)
        self._refit()

    @property
    def revert_button(self) -> QPushButton:
        """The button that restores the layer's transform from when it was selected."""
        return self._revert_button

    @property
    def clear_button(self) -> QPushButton:
        """The button that removes the layer's transform."""
        return self._clear_button

    @property
    def preview(self) -> QWidget:
        """The preview with its legend."""
        return self._preview_box

    @property
    def x_position(self) -> float:
        """Accesses the layer's transformed x-position value."""
        return float(self._geometry.value(X))

    @x_position.setter
    def x_position(self, x: float) -> None:
        self._geometry.set_value(X, x)

    @property
    def y_position(self) -> float:
        """Accesses the layer's transformed y-position value."""
        return float(self._geometry.value(Y))

    @y_position.setter
    def y_position(self, y: float) -> None:
        self._geometry.set_value(Y, y)

    @property
    def layer_width(self) -> float:
        """Accesses the layer's transformed width value."""
        return float(self._geometry.value(WIDTH))

    @layer_width.setter
    def layer_width(self, width: float) -> None:
        self._geometry.set_value(WIDTH, width)

    @property
    def layer_height(self) -> float:
        """Accesses the layer's transformed height value."""
        return float(self._geometry.value(HEIGHT))

    @layer_height.setter
    def layer_height(self, height: float) -> None:
        self._geometry.set_value(HEIGHT, height)

    @property
    def x_scale(self) -> float:
        """Accesses the layer's transformed x-scale value."""
        return float(self._geometry.value(SCALE_X))

    @x_scale.setter
    def x_scale(self, x: float) -> None:
        self._geometry.set_value(SCALE_X, x)

    @property
    def y_scale(self) -> float:
        """Accesses the layer's transformed y-scale value."""
        return float(self._geometry.value(SCALE_Y))

    @y_scale.setter
    def y_scale(self, y: float) -> None:
        self._geometry.set_value(SCALE_Y, y)

    @property
    def rotation(self) -> float:
        """Accesses the layer's transformation angle."""
        return float(self._geometry.value(ANGLE))

    @rotation.setter
    def rotation(self, rotation: float) -> None:
        self._geometry.set_value(ANGLE, rotation)

    @property
    def skew(self) -> float:
        """Accesses the layer's skew angle."""
        return float(self._geometry.value(SKEW))

    @skew.setter
    def skew(self, skew: float) -> None:
        self._geometry.set_value(SKEW, skew)

    @property
    def preserve_aspect_ratio(self) -> bool:
        """Accesses the stored "Keep aspect ratio" setting, which the temporary lock doesn't change."""
        return self._geometry.ratio_locked()

    @preserve_aspect_ratio.setter
    def preserve_aspect_ratio(self, preserve_ratio: bool) -> None:
        self._geometry.blockSignals(True)
        try:
            self._geometry.set_ratio_locked(preserve_ratio)
        finally:
            self._geometry.blockSignals(False)

    def _lock_changed(self, _locked: bool) -> None:
        self.preserve_aspect_ratio_changed.emit(self._geometry.effective_ratio_locked())

    def _drag_started(self) -> None:
        self._undo_stack().begin_gesture(UndoAction.TRANSFORM_PANEL_DRAG)

    def _drag_finished(self) -> None:
        self._undo_stack().end_gesture()

    def set_preview_bounds(self, bounds: QRect) -> None:
        """Update the preview widget bounds"""
        self._preview.set_layer_bounds(QRectF(bounds))

    def set_preview_transform(self, transform: QTransform) -> None:
        """Update the preview widget transformation"""
        self._preview.set_transform(transform)

    # -----------------------------------------------------------------------------------------------------------------
    # Layout
    # -----------------------------------------------------------------------------------------------------------------

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        geometry_form, actions_form, preview_form = placement
        self._orientation = orientation
        strip = orientation == Orientation.STRIP
        beside = strip and actions_form == BESIDE
        preview = preview_form is not None
        self._geometry.set_horizontal(strip and geometry_form == HORIZONTAL)
        self._arrange_actions(beside)
        grid = self._grid
        clear_grid(grid, (self._banner, self._geometry, self._actions, self._preview_box))
        top = Qt.AlignmentFlag.AlignTop
        row = BANNER_ROW + 1
        grid.addWidget(self._geometry, row, 0, top)
        if strip:
            if beside:
                grid.addWidget(self._actions, row, 1, 2, 1)
            else:
                grid.addWidget(self._actions, row + 1, 0, top)
            used_columns = 2 if beside else 1
            if preview:
                grid.addWidget(self._preview_box, row, used_columns, 2, 1)
                used_columns += 1
            grid.setRowStretch(row + 1, 1)
        else:
            grid.addWidget(self._actions, row + 1, 0, top)
            if preview:
                grid.addWidget(self._preview_box, row + 2, 0)
            grid.setRowStretch(row + 2 if preview else row + 3, 1)
            used_columns = 1
        grid.addWidget(self._banner, BANNER_ROW, 0, 1, used_columns)
        # Spare width goes to the fields and the preview, up to their caps, and not to a column of buttons:
        for column in range(used_columns):
            grid.setColumnStretch(column, 0 if beside and column == 1 else 1)
        grid.setColumnStretch(used_columns, 0)
        self._preview_box.setVisible(preview)
        self._cap_width(self._geometry, strip)
        if beside:
            self._actions.setMaximumWidth(self._actions.sizeHint().width())
        else:
            self._cap_width(self._actions, strip)

    def _arrange_actions(self, column: bool) -> None:
        """Puts Revert and Clear transform in a row, or a column, with spare room between them."""
        layout = self._actions_layout
        while layout.count() > 0:
            layout.takeAt(0)
        layout.setDirection(QBoxLayout.Direction.TopToBottom if column else QBoxLayout.Direction.LeftToRight)
        layout.addWidget(self._revert_button)
        layout.addStretch(1)
        layout.addWidget(self._clear_button)
        self._actions.setSizePolicy(QSizePolicy.Policy.Preferred,
                                    QSizePolicy.Policy.Expanding if column else QSizePolicy.Policy.Fixed)


class _TransformPreview(QWidget):
    """Draws the layer's transformed bounds over the image bounds, scaled to fit."""

    def __init__(self, image_size: QSize, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image_size = image_size
        self._layer_bounds = QRectF()
        self._layer_transform = QTransform()
        self._brush = QColor(Qt.GlobalColor.white)
        self._pen = QPen(Qt.GlobalColor.black, LAYER_OUTLINE_WIDTH)
        self._pen.setCosmetic(True)
        self._background = get_transparency_tile_pixmap(image_size)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMaximumSize(PREVIEW_MAX_SIZE)

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest size the preview is drawn at."""
        return PREVIEW_MIN_SIZE

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest size the preview is drawn at."""
        return PREVIEW_MIN_SIZE

    def set_image_size(self, new_size: QSize) -> None:
        """Update the previewed size of the edited image."""
        self._image_size = new_size
        self.update()

    def set_layer_bounds(self, new_bounds: QRectF) -> None:
        """Update the previewed layer bounds."""
        self._layer_bounds = new_bounds
        self.update()

    def set_transform(self, new_transform: QTransform) -> None:
        """Update the previewed layer transformation."""
        self._layer_transform = new_transform
        self.update()

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draw the transformed layer over the image bounds."""
        painter = QPainter(self)
        painter.drawTiledPixmap(QRect(QPoint(), self.size()), self._background)
        image_bounds = QRect(QPoint(), self._image_size)
        final_image_poly = self._layer_transform.map(QPolygonF(self._layer_bounds))
        assert isinstance(final_image_poly, QPolygonF)
        full_bounds = image_bounds.united(final_image_poly.boundingRect().toRect())
        scaled_full_bounds = get_scaled_placement(self.size(), full_bounds.size(), PREVIEW_MARGIN)
        initial_transform = get_rect_transformation(full_bounds, scaled_full_bounds)
        painter.setTransform(initial_transform)
        painter.fillRect(image_bounds, _image_bounds_color())
        if not self._layer_bounds.isNull():
            painter.setTransform(self._layer_transform, True)
            painter.setPen(self._pen)
            painter.setBrush(self._brush)
            painter.fillRect(self._layer_bounds, self._brush)
            painter.drawRect(self._layer_bounds)
        painter.end()
