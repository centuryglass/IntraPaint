"""The bar under the canvas: the active tool's control hints on the left, view controls on the right.

- Hints are "keycap + verb" pairs split from a tool's `get_input_hint()` text. As many as fit show in one line, then a
  "?" button that lists every pair in a popover.
- The view controls are optional Selection overlay and Extras toggles and a navigation window button, the view
  rotation button, the zoom field with its - and + buttons, and Reset view. Rulers and the other view options are in
  the "..." popover.
- The rotation button's glyph shows how the view is turned. While the view is rotated or flipped, a label beside it
  shows the angle. Either opens a popover that rotates, flips and resets the view.
- The bar plans with `plan_fit` on its own width, which is the canvas column's. As it narrows, hint pairs move into
  "?" first, then the angle label leaves, then Reset view's label gives way to its glyph and the zoom field narrows,
  then the toggles and the navigation button move into the "..." popover.
- The bar's minimum size is its smallest plan, so what it shows never widens the window. The angle label is not in the
  smallest plan, so rotating the view doesn't change it.
"""
import math
import re
from functools import partial
from typing import Optional

from PySide6.QtCore import QEvent, QSize, Qt, Signal, SignalInstance
from PySide6.QtGui import QAction, QIcon, QResizeEvent, QTransform
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout,
                               QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.button_weight import ButtonWeight, set_button_weight
from intrapaint.ui.image_viewer import ImageViewer
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.panel_fit import FitItem, FitPlanner, Orientation, Placement, fresh_minimum_size
from intrapaint.ui.widget.image_graphics_view import MIN_IMAGE_ZOOM, MAX_IMAGE_ZOOM, VIEW_ROTATION_STEP, ZOOM_FACTOR
from intrapaint.ui.widget.panel_header import BUTTON_SIZE, GlyphButton, PanelPopover
from intrapaint.ui.widget.shortcut_tooltip import set_shortcut_tooltip
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import RESOURCES_DIR

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.canvas_bar'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ZOOM_FIELD_LABEL = _tr('Zoom')
ZOOM_IN_TOOLTIP = _tr('Zoom in')
ZOOM_OUT_TOOLTIP = _tr('Zoom out')
RESET_VIEW_LABEL = _tr('Reset view')
RESET_VIEW_TOOLTIP = _tr('Restore default image zoom and offset, keeping the view rotation')
RULERS_LABEL = _tr('Rulers')
ROTATION_TOOLTIP = _tr('View rotation')
ROTATION_DESCRIPTION = _tr('Rotate or flip the view without changing the image')
ROTATION_FIELD_LABEL = _tr('Angle')
ROTATE_LEFT_TOOLTIP = _tr('Rotate view left')
ROTATE_RIGHT_TOOLTIP = _tr('Rotate view right')
FLIP_VIEW_LABEL = _tr('Flip horizontally')
RESET_ROTATION_LABEL = _tr('Reset rotation')
RESET_ROTATION_TOOLTIP = _tr('Clear the view rotation and flip')
# Shown after the angle while the view is flipped:
FLIPPED_MARK = '\u2194'
SELECTION_OVERLAY_LABEL = _tr('Selection overlay')
SELECTION_OVERLAY_TOOLTIP = _tr('Show selection overlay')
SELECTION_OVERLAY_DESCRIPTION = _tr('When hidden, only the selection outline is drawn')
EXTRAS_LABEL = _tr('Extras')
EXTRAS_TOOLTIP = _tr('Show canvas extras')
EXTRAS_DESCRIPTION = _tr('While hidden, markers the active tool uses still show while the cursor is over the image')
NAVIGATION_TOOLTIP = _tr('Navigation window')
HINTS_TOOLTIP = _tr('Controls for this tool')
MORE_TOOLTIP = _tr('More view options')
RULER_HIGHLIGHTS_LABEL = _tr('Highlight generation area and selection')
HINTS_LABEL = _tr('Tool control hints')
MENU_ACTION_SHOW_HINTS = _tr('Show tool control hints')
MENU_ACTION_HIDE_HINTS = _tr('Hide tool control hints')

ICON_PATH_NAVIGATION = f'{RESOURCES_DIR}/icons/tabs/navigation.svg'

BAR_HEIGHT = 32
BAR_MARGIN = 8
BAR_SPACING = 6
HINT_SPACING = 12
ZOOM_FIELD_WIDTH = 120
# The zoom field's width while Reset view shows its glyph, leaving room for the rotation glyph in the smallest plan:
ZOOM_FIELD_NARROW_WIDTH = 90
ICON_SIZE = 18

# Separators between the "keycap + verb" pairs in `BaseTool.get_input_hint` text:
HINT_SEPARATOR = re.compile(r'<br\s*/?>|</br>| - ')

# The toggles and the navigation button: in the bar, or left out into "...". Placed first, so they leave the bar last.
TOGGLES_ITEM = 0
# Reset view's label and the zoom field's full width: shown, or left out for the glyph and the narrow width.
LABELS_ITEM = 1
# The rotation button's angle label: shown while the view is rotated or flipped, or left out.
ANGLE_ITEM = 2
# Hint pairs: form n leaves the last n pairs to "?", and leaving the item out leaves all of them.
HINTS_ITEM = 3


def rotation_text(degrees: float, flipped: bool) -> str:
    """Returns the angle label's text for a view rotation and flip: empty for an unturned view."""
    if degrees == 0.0 and not flipped:
        return ''
    angle = f'{degrees:.1f}'.rstrip('0').rstrip('.').replace('-', '\u2212')
    return f'{angle}\u00b0 {FLIPPED_MARK}' if flipped else f'{angle}\u00b0'


def split_hint_pairs(hint_text: str) -> list[str]:
    """Returns the rich text "keycap + verb" pairs in a tool's input hint, in order."""
    return [pair.strip() for pair in HINT_SEPARATOR.split(hint_text) if pair.strip() != '']


def _set_app_config(app_config: AppConfig, key: str, value: bool) -> None:
    app_config.set(key, value)


def _set_cache(cache: Cache, key: str, value: bool) -> None:
    cache.set(key, value)


class ZoomField(SliderField):
    """A slider field for the view scale, shown as a percentage, with a fill and steps that follow the scale
    logarithmically, so each step and each pixel dragged zooms by the same factor."""

    def __init__(self, value: float, parent: Optional[QWidget] = None) -> None:
        super().__init__(ZOOM_FIELD_LABEL, value, MIN_IMAGE_ZOOM, MAX_IMAGE_ZOOM, parent=parent, step=0.001,
                         suffix='%', display_scale=100.0, decimals=0)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the width that shows the widest zoom value, leaving the label to elide."""
        return QSize(self.unelided_width() - self.unelided_label_width(), super().minimumSizeHint().height())

    def _fill_fraction(self) -> Optional[float]:
        assert self._minimum is not None and self._maximum is not None
        return math.log(self._value / self._minimum) / math.log(self._maximum / self._minimum)

    def _scrub_delta(self, delta_x: int) -> int | float:
        assert self._minimum is not None and self._maximum is not None
        ratio = self._maximum / self._minimum
        return self._press_value * (ratio ** (delta_x / max(self.width(), 1)) - 1)

    def _step_by(self, amount: int | float) -> None:
        """Zooms by `ZOOM_FACTOR` for each step in `amount`."""
        self.set_value(self._value * ZOOM_FACTOR ** (amount / self.step()))


class CanvasBar(QWidget):
    """Shows control hints and view controls under an image viewer, planning what fits in its width.

    Parameters
    ----------
    image_viewer: ImageViewer
        The viewer the zoom, rotation and reset controls act on.
    app_config: AppConfig
        The config holding the toggles' and hints' settings.
    cache: Cache
        The cache holding the Extras toggle's setting.
    key_config: KeyConfig
        The config holding the bindings the tooltips show.
    include_toggles: bool
        Whether to show the Selection overlay toggle, which follows `AppConfig.SHOW_SELECTION_OVERLAY`, and the Extras
        toggle, which follows `Cache.SHOW_CANVAS_EXTRAS`, and to list Rulers and ruler highlights in "...".
    include_navigation: bool
        Whether to show the navigation window button, which emits `navigation_requested`.
    """

    navigation_requested = Signal()

    def __init__(self, image_viewer: ImageViewer, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 include_toggles: bool = False, include_navigation: bool = False,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image_viewer = image_viewer
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._key_config = ConfigRef(key_config)
        self._hint_pairs: list[str] = []
        self._base_size = QSize(0, BAR_HEIGHT)
        self._planning = False
        self._syncing_zoom = False
        self._popover: Optional[PanelPopover] = None
        self._rotation_controls: Optional[RotationControls] = None
        self.setFixedHeight(BAR_HEIGHT)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

        self._show_hint_action = QAction(MENU_ACTION_SHOW_HINTS, self)
        self._show_hint_action.triggered.connect(partial(_set_app_config, app_config, AppConfig.SHOW_TOOL_CONTROL_HINTS,
                                                         True))
        self._hide_hint_action = QAction(MENU_ACTION_HIDE_HINTS, self)
        self._hide_hint_action.triggered.connect(partial(_set_app_config, app_config, AppConfig.SHOW_TOOL_CONTROL_HINTS,
                                                         False))

        # The bar has no layout, so its row's minimum size never reaches the window:
        self._row = QWidget(self)
        row_layout = QHBoxLayout(self._row)
        row_layout.setContentsMargins(BAR_MARGIN, 0, BAR_MARGIN, 0)
        row_layout.setSpacing(BAR_SPACING)

        self._hint_layout = QHBoxLayout()
        self._hint_layout.setContentsMargins(0, 0, 0, 0)
        self._hint_layout.setSpacing(HINT_SPACING)
        self._hint_labels: list[QLabel] = []
        add_layout(row_layout, self._hint_layout)
        self._hint_button = self._tool_button('?', HINTS_TOOLTIP)
        self._hint_button.clicked.connect(self._show_hint_popover)
        row_layout.addWidget(self._hint_button)
        row_layout.addStretch(1)

        self._overlay_button: Optional[QPushButton] = None
        self._extras_button: Optional[QPushButton] = None
        if include_toggles:
            self._overlay_button = QPushButton(SELECTION_OVERLAY_LABEL)
            self._overlay_button.setCheckable(True)
            self._overlay_button.setChecked(app_config.get(AppConfig.SHOW_SELECTION_OVERLAY))
            set_button_weight(self._overlay_button, ButtonWeight.FLAT)
            set_shortcut_tooltip(self._overlay_button, key_config, SELECTION_OVERLAY_TOOLTIP,
                                 KeyConfig.TOGGLE_SELECTION_OVERLAY_SHORTCUT, SELECTION_OVERLAY_DESCRIPTION)
            assert isinstance(self._overlay_button.toggled, SignalInstance)
            self._overlay_button.toggled.connect(partial(_set_app_config, app_config, AppConfig.SHOW_SELECTION_OVERLAY))
            app_config.connect(self, AppConfig.SHOW_SELECTION_OVERLAY, self._overlay_shown_changed)
            row_layout.addWidget(self._overlay_button)

            self._extras_button = QPushButton(EXTRAS_LABEL)
            self._extras_button.setCheckable(True)
            self._extras_button.setChecked(cache.get(Cache.SHOW_CANVAS_EXTRAS))
            set_button_weight(self._extras_button, ButtonWeight.FLAT)
            set_shortcut_tooltip(self._extras_button, key_config, EXTRAS_TOOLTIP,
                                 KeyConfig.TOGGLE_CANVAS_EXTRAS_SHORTCUT, EXTRAS_DESCRIPTION)
            assert isinstance(self._extras_button.toggled, SignalInstance)
            self._extras_button.toggled.connect(partial(_set_cache, cache, Cache.SHOW_CANVAS_EXTRAS))
            cache.connect(self, Cache.SHOW_CANVAS_EXTRAS, self._extras_shown_changed)
            row_layout.addWidget(self._extras_button)

        self._navigation_button: Optional[QToolButton] = None
        if include_navigation:
            self._navigation_button = QToolButton()
            self._navigation_button.setIcon(QIcon(ICON_PATH_NAVIGATION))
            self._navigation_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
            self._navigation_button.setAutoRaise(True)
            self._navigation_button.setAccessibleName(NAVIGATION_TOOLTIP)
            set_shortcut_tooltip(self._navigation_button, key_config, NAVIGATION_TOOLTIP,
                                 KeyConfig.NAVIGATION_WINDOW_SHORTCUT)
            self._navigation_button.clicked.connect(self.navigation_requested)
            row_layout.addWidget(self._navigation_button)

        self._rotation_glyph = GlyphButton(GlyphButton.ROTATE, ROTATION_TOOLTIP)
        self._rotation_glyph.setAutoRaise(False)
        self._rotation_glyph.clicked.connect(self._show_rotation_popover)
        row_layout.addWidget(self._rotation_glyph)
        self._angle_button = QToolButton()
        self._angle_button.setAutoRaise(True)
        self._angle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._angle_button.setFixedHeight(BUTTON_SIZE)
        self._angle_button.clicked.connect(self._show_rotation_popover)
        for button in (self._rotation_glyph, self._angle_button):
            set_shortcut_tooltip(button, key_config, ROTATION_TOOLTIP, KeyConfig.ROTATE_VIEW_RIGHT_SHORTCUT,
                                 ROTATION_DESCRIPTION)
        row_layout.addWidget(self._angle_button)

        self._zoom_out_button = self._tool_button('−', ZOOM_OUT_TOOLTIP, KeyConfig.ZOOM_OUT)
        self._zoom_out_button.setAutoRaise(False)
        self._zoom_out_button.clicked.connect(self._zoom_out)
        row_layout.addWidget(self._zoom_out_button)
        self._zoom_field = ZoomField(image_viewer.scene_scale)
        self._zoom_field.setFixedWidth(ZOOM_FIELD_WIDTH)
        self._zoom_field.valueChanged.connect(self._zoom_field_changed)
        row_layout.addWidget(self._zoom_field)
        self._zoom_in_button = self._tool_button('+', ZOOM_IN_TOOLTIP, KeyConfig.ZOOM_IN)
        self._zoom_in_button.setAutoRaise(False)
        self._zoom_in_button.clicked.connect(self._zoom_in)
        row_layout.addWidget(self._zoom_in_button)

        self._reset_button = QPushButton(RESET_VIEW_LABEL)
        self._reset_button.setToolTip(RESET_VIEW_TOOLTIP)
        self._reset_glyph = GlyphButton(GlyphButton.RESET, RESET_VIEW_LABEL)
        self._reset_glyph.setToolTip(RESET_VIEW_TOOLTIP)
        self._reset_glyph.setAutoRaise(False)
        for button in (self._reset_button, self._reset_glyph):
            assert isinstance(button.clicked, SignalInstance)
            button.clicked.connect(self._reset_view)
            row_layout.addWidget(button)

        self._more_button = GlyphButton(GlyphButton.MORE, MORE_TOOLTIP)
        self._more_button.clicked.connect(self._show_more_popover)
        row_layout.addWidget(self._more_button)

        self._planner = FitPlanner(self._fit_items(), self._apply_fit, self._measure_fit)
        image_viewer.scale_changed.connect(self._view_changed)
        image_viewer.offset_changed.connect(self._view_changed)
        image_viewer.rotation_changed.connect(self._rotation_changed)
        self._rotation_changed()
        app_config.connect(self, AppConfig.SHOW_TOOL_CONTROL_HINTS, self._hints_shown_changed)
        self._hints_shown_changed(app_config.get(AppConfig.SHOW_TOOL_CONTROL_HINTS))
        self._view_changed()

    def _tool_button(self, text: str, tooltip: str, config_key: Optional[str] = None) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.setAutoRaise(True)
        button.setFixedSize(BUTTON_SIZE, BUTTON_SIZE)
        button.setAccessibleName(tooltip)
        if config_key is None:
            button.setToolTip(tooltip)
        else:
            set_shortcut_tooltip(button, self._key_config(), tooltip, config_key)
        return button

    # -----------------------------------------------------------------------------------------------------------------
    # Content
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def zoom_field(self) -> ZoomField:
        """Returns the field showing and setting the view scale."""
        return self._zoom_field

    @property
    def reset_buttons(self) -> tuple[QPushButton, GlyphButton]:
        """Returns Reset view's labeled and glyph forms."""
        return self._reset_button, self._reset_glyph

    @property
    def hint_pairs(self) -> list[str]:
        """Returns every hint pair, shown or not."""
        return list(self._hint_pairs)

    def shown_hint_count(self) -> int:
        """Returns how many hint pairs the bar shows."""
        return sum(1 for label in self._hint_labels if not label.isHidden())

    def set_hint_text(self, hint_text: str) -> None:
        """Replaces the hints with the pairs in a tool's `get_input_hint()` text."""
        self._hint_pairs = split_hint_pairs(hint_text)
        while len(self._hint_labels) > len(self._hint_pairs):
            label = self._hint_labels.pop()
            self._hint_layout.removeWidget(label)
            label.deleteLater()
        while len(self._hint_labels) < len(self._hint_pairs):
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.RichText)
            self._hint_labels.append(label)
            self._hint_layout.addWidget(label)
        for label, pair in zip(self._hint_labels, self._hint_pairs):
            label.setText(pair)
        self._content_changed()

    def _overlay_shown_changed(self, shown: bool) -> None:
        if self._overlay_button is not None:
            self._overlay_button.setChecked(shown)

    def _extras_shown_changed(self, shown: bool) -> None:
        if self._extras_button is not None:
            self._extras_button.setChecked(shown)

    def _hints_shown_changed(self, shown: bool) -> None:
        self.removeAction(self._show_hint_action if shown else self._hide_hint_action)
        self.addAction(self._hide_hint_action if shown else self._show_hint_action)
        self._content_changed()

    def _fit_items(self) -> list[FitItem]:
        return [FitItem(1), FitItem(2), FitItem(3), FitItem(4, max(1, len(self._hint_pairs)))]

    def _content_changed(self) -> None:
        """Measures the smallest plan again and plans for the current size."""
        if self._planner.items[HINTS_ITEM].form_count != max(1, len(self._hint_pairs)):
            self._planner = FitPlanner(self._fit_items(), self._apply_fit, self._measure_fit)
        self._plan(force=True)

    # -----------------------------------------------------------------------------------------------------------------
    # View controls
    # -----------------------------------------------------------------------------------------------------------------

    def _view_changed(self, *_) -> None:
        """Shows the view's scale, and enables Reset view while the view isn't at its default."""
        self._syncing_zoom = True
        try:
            self._zoom_field.set_value(self._image_viewer.scene_scale)
        finally:
            self._syncing_zoom = False
        at_default = self._image_viewer.is_at_default_view and not self._image_viewer.follow_generation_area
        for button in (self._reset_button, self._reset_glyph):
            button.setEnabled(not at_default)

    @property
    def rotation_buttons(self) -> tuple[GlyphButton, QToolButton]:
        """Returns the rotation button's glyph and its angle label, which both open the rotation popover."""
        return self._rotation_glyph, self._angle_button

    def _rotation_changed(self) -> None:
        """Turns the glyph's page with the view, and shows the angle label only while the view is turned."""
        degrees = self._image_viewer.view_rotation
        flipped = self._image_viewer.view_flipped
        self._rotation_glyph.set_page_transform(QTransform.fromScale(-1.0 if flipped else 1.0, 1.0)
                                                * QTransform().rotate(degrees))
        text = rotation_text(degrees, flipped)
        self._rotation_glyph.setAccessibleName(f'{ROTATION_TOOLTIP} {text}'.strip())
        if text != self._angle_button.text():
            self._angle_button.setText(text)
            self._content_changed()
        if self._rotation_controls is not None:
            self._rotation_controls.sync()

    def _zoom_field_changed(self, scale: float) -> None:
        if not self._syncing_zoom:
            self._image_viewer.scene_scale = scale

    def _zoom_in(self) -> None:
        self._image_viewer.zoom_in()

    def _zoom_out(self) -> None:
        self._image_viewer.zoom_out()

    def _reset_view(self) -> None:
        self._image_viewer.follow_generation_area = False
        self._image_viewer.reset_scale()
        self._view_changed()

    # -----------------------------------------------------------------------------------------------------------------
    # Popovers
    # -----------------------------------------------------------------------------------------------------------------

    def _open_popover(self, content: QWidget, anchor: QWidget, align_left: bool) -> None:
        if self._popover is None:
            self._popover = PanelPopover(self)
        self._popover.set_content(content)
        self._popover.popup_below(anchor, align_left)

    def _show_hint_popover(self) -> None:
        """Lists every hint pair."""
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        for pair in self._hint_pairs:
            label = QLabel(pair)
            label.setTextFormat(Qt.TextFormat.RichText)
            layout.addWidget(label)
        self._open_popover(content, self._hint_button, True)

    def rotation_popover_content(self) -> 'RotationControls':
        """Returns a new widget with the angle field and the rotate, flip and reset controls."""
        controls = RotationControls(self._image_viewer, self._key_config())
        self._rotation_controls = controls
        controls.destroyed.connect(self._rotation_controls_destroyed)
        return controls

    def _rotation_controls_destroyed(self) -> None:
        self._rotation_controls = None

    def _show_rotation_popover(self) -> None:
        self._open_popover(self.rotation_popover_content(), self._rotation_glyph, False)

    def more_popover_content(self) -> QWidget:
        """Returns a new widget with the view options that don't fit in the bar, plus the hints toggle."""
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        app_config = self._app_config()
        cache = self._cache()
        options = [(HINTS_LABEL, AppConfig.SHOW_TOOL_CONTROL_HINTS)]
        if self._overlay_button is not None:
            options = [(SELECTION_OVERLAY_LABEL, AppConfig.SHOW_SELECTION_OVERLAY),
                       (RULERS_LABEL, AppConfig.SHOW_RULERS),
                       (RULER_HIGHLIGHTS_LABEL, AppConfig.SHOW_RULER_HIGHLIGHTS), *options]
        if self._extras_button is not None:
            extras_box = QCheckBox(EXTRAS_TOOLTIP, content)
            extras_box.setChecked(cache.get(Cache.SHOW_CANVAS_EXTRAS))
            extras_box.toggled.connect(partial(_set_cache, cache, Cache.SHOW_CANVAS_EXTRAS))
            layout.addWidget(extras_box)
        for label, key in options:
            check_box = QCheckBox(label, content)
            check_box.setChecked(app_config.get(key))
            check_box.toggled.connect(partial(_set_app_config, app_config, key))
            layout.addWidget(check_box)
        if self._navigation_button is not None:
            navigation_button = QPushButton(QIcon(ICON_PATH_NAVIGATION), NAVIGATION_TOOLTIP, content)
            set_button_weight(navigation_button, ButtonWeight.FLAT)
            set_shortcut_tooltip(navigation_button, self._key_config(), NAVIGATION_TOOLTIP,
                                 KeyConfig.NAVIGATION_WINDOW_SHORTCUT)
            assert isinstance(navigation_button.clicked, SignalInstance)
            navigation_button.clicked.connect(self._navigation_from_popover)
            layout.addWidget(navigation_button)
        return content

    def _show_more_popover(self) -> None:
        self._open_popover(self.more_popover_content(), self._more_button, False)

    def _navigation_from_popover(self) -> None:
        if self._popover is not None:
            self._popover.hide()
        self.navigation_requested.emit()

    # -----------------------------------------------------------------------------------------------------------------
    # Fit planning
    # -----------------------------------------------------------------------------------------------------------------

    def _apply_fit(self, _orientation: Orientation, placement: Placement) -> None:
        """Arranges the bar for a placement. Each item shows only while the items that leave after it are shown, so
        the bar gives up hints, then labels, then toggles, and never shows an earlier one again as room frees up."""
        toggles_shown = placement[TOGGLES_ITEM] is not None
        labels_shown = toggles_shown and placement[LABELS_ITEM] is not None
        angle_shown = labels_shown and placement[ANGLE_ITEM] is not None
        hints_on = self._app_config().get(AppConfig.SHOW_TOOL_CONTROL_HINTS)
        hint_form = placement[HINTS_ITEM]
        shown_hints = 0 if hint_form is None or not hints_on or not angle_shown \
            else len(self._hint_pairs) - hint_form
        for index, label in enumerate(self._hint_labels):
            label.setVisible(index < shown_hints)
        self._hint_button.setVisible(hints_on and shown_hints < len(self._hint_pairs))
        for toggle in (self._extras_button, self._overlay_button, self._navigation_button):
            if toggle is not None:
                toggle.setVisible(toggles_shown)
        self._more_button.setVisible(self._overlay_button is not None
                                     or (not toggles_shown and self._navigation_button is not None))
        self._angle_button.setVisible(angle_shown and self._angle_button.text() != '')
        self._reset_button.setVisible(labels_shown)
        self._zoom_field.setFixedWidth(ZOOM_FIELD_WIDTH if labels_shown else ZOOM_FIELD_NARROW_WIDTH)
        self._reset_glyph.setVisible(not labels_shown)

    def _measure_fit(self) -> QSize:
        # fresh_minimum_size invalidates only the row's own layout, and the hint layout caches the labels it held:
        self._hint_layout.invalidate()
        return fresh_minimum_size(self._row)

    def _plan(self, force: bool = False) -> None:
        """Plans for the bar's width. With `force`, measures the smallest plan first, since the content changed."""
        if self._planning:
            return
        self._planning = True
        try:
            if force:
                base_size = self._planner.base_size(Orientation.STRIP)
                if base_size != self._base_size:
                    self._base_size = base_size
                    self.updateGeometry()
            self._planner.update(Orientation.STRIP, self.size(), force)
            self._row.layout().activate()
        finally:
            self._planning = False

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest plan's width, at the bar's height."""
        return QSize(self._base_size.width(), BAR_HEIGHT)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest plan's width, at the bar's height."""
        return self.sizeHint()

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Plans for the new width."""
        super().resizeEvent(event)
        self._row.setGeometry(self.rect())
        self._plan()

    def changeEvent(self, event: QEvent) -> None:  # pylint: disable=invalid-name
        """Plans again when the font or style changes the controls' sizes."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._plan(force=True)


class RotationControls(QWidget):
    """The rotation popover's content: an angle field, rotate-left and rotate-right buttons, a flip checkbox and Reset
    rotation, kept in step with the viewer by `CanvasBar` calling `sync`."""

    def __init__(self, image_viewer: ImageViewer, key_config: KeyConfig) -> None:
        super().__init__()
        self._image_viewer = image_viewer
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.rotate_left_button = QToolButton()
        self.rotate_left_button.setText('\u21b6')
        self.rotate_left_button.setAccessibleName(ROTATE_LEFT_TOOLTIP)
        set_shortcut_tooltip(self.rotate_left_button, key_config, ROTATE_LEFT_TOOLTIP,
                             KeyConfig.ROTATE_VIEW_LEFT_SHORTCUT)
        self.rotate_left_button.clicked.connect(partial(image_viewer.rotate_view, -VIEW_ROTATION_STEP))
        row.addWidget(self.rotate_left_button)
        self.angle_field = SliderField(ROTATION_FIELD_LABEL, image_viewer.view_rotation, -180.0, 180.0,
                                       step=VIEW_ROTATION_STEP, suffix='\u00b0', decimals=1)
        self.angle_field.valueChanged.connect(self._angle_field_changed)
        row.addWidget(self.angle_field, stretch=1)
        self.rotate_right_button = QToolButton()
        self.rotate_right_button.setText('\u21b7')
        self.rotate_right_button.setAccessibleName(ROTATE_RIGHT_TOOLTIP)
        set_shortcut_tooltip(self.rotate_right_button, key_config, ROTATE_RIGHT_TOOLTIP,
                             KeyConfig.ROTATE_VIEW_RIGHT_SHORTCUT)
        self.rotate_right_button.clicked.connect(partial(image_viewer.rotate_view, VIEW_ROTATION_STEP))
        row.addWidget(self.rotate_right_button)
        add_layout(layout, row)

        self.flip_box = QCheckBox(FLIP_VIEW_LABEL)
        set_shortcut_tooltip(self.flip_box, key_config, FLIP_VIEW_LABEL, KeyConfig.FLIP_VIEW_HORIZONTAL_SHORTCUT)
        self.flip_box.toggled.connect(self._flip_toggled)
        layout.addWidget(self.flip_box)

        self.reset_button = QPushButton(RESET_ROTATION_LABEL)
        set_button_weight(self.reset_button, ButtonWeight.FLAT)
        set_shortcut_tooltip(self.reset_button, key_config, RESET_ROTATION_TOOLTIP,
                             KeyConfig.RESET_VIEW_ROTATION_SHORTCUT)
        assert isinstance(self.reset_button.clicked, SignalInstance)
        self.reset_button.clicked.connect(image_viewer.reset_rotation)
        layout.addWidget(self.reset_button)
        self.sync()

    def sync(self) -> None:
        """Shows the viewer's rotation and flip."""
        self._syncing = True
        try:
            self.angle_field.set_value(self._image_viewer.view_rotation)
            self.flip_box.setChecked(self._image_viewer.view_flipped)
        finally:
            self._syncing = False
        self.reset_button.setEnabled(self._image_viewer.is_rotated)

    def _angle_field_changed(self, degrees: float) -> None:
        if not self._syncing:
            self._image_viewer.view_rotation = degrees

    def _flip_toggled(self, flipped: bool) -> None:
        if not self._syncing:
            self._image_viewer.view_flipped = flipped
