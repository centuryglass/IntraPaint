"""Shape tool control panel: a Shape section, an Outline section, a Fill section, a Gradient section, and Antialiasing.

The panel is a view over the shape tool's `Cache` values:
- Shape: the shape type as a `SegmentedControl`, with Vertices and Inner radius under it for the shapes that use them.
- Outline: Width, the line color source, the line style, Dash pattern with its hint while the style is custom, then
  Join.
- Fill: the fill color source, then the fill pattern.
  A color source is a dropdown (foreground, background, custom or gradient) on a line of its own, wide enough for its
  longest option. While the source is custom, the custom color's swatch is beside it. While it is Gradient, a preview of
  that target's gradient is beside it, and clicking it points the Gradient section's editor at that target.
- Gradient: shown while the outline or fill source is Gradient. It holds one `GradientEditor`, which edits
  `Cache.GRADIENT` for the fill and `Cache.GRADIENT_SECONDARY` for the outline. While both sources are Gradient, an
  Outline | Fill switch at its top picks the target, saved in `Cache.SHAPE_TOOL_GRADIENT_TARGET`. Choosing Gradient in
  a source dropdown makes that source the target.
- Antialiasing: at the bottom of a side panel, and in the Shape column of a strip.
- A preview of the shape drawn with these settings (`ShapePreview`).

The shape type and join controls save untranslated names in `Cache` (`ShapeMode.name` and the `JOIN_STYLE_*`
constants), which the shape tool reads. Their segment values are the `ShapeMode` and `_JOIN_STYLES` names.

The panel is a `intrapaint.ui.layout.panel_fit.FitContent`, planned in the space the Tools panel gives it:
- Side: one column. The roomy arrangement puts Outline and Fill side by side, the compact one stacks them. The shape
  type and join show labels, or icons where labels don't fit across. Section headers always show.
- Strip: Shape, Outline and Fill are columns of up to `strip_section_max_width()`. A column stacks sections top to
  bottom while they fit the strip's height (`intrapaint.ui.layout.column_packing`), so a collapsed section lets the next
  one move up beneath it. The roomy arrangement gives each control its own row. The compact one pairs Width with the
  line style and uses icon-only shape types. Section headers are optional, and Width is labeled "Outline" and the fill
  row "Fill" while they are hidden.
- The preview is decorative and optional. A side panel prefers it below the sections, where it takes the column's
  width, and goes beside them only when below doesn't fit. A strip puts it in a column after the sections. Without
  room it hides.
- Join is optional: a plan without room for it moves it to `overflow_content`, which the Tools panel shows in its More
  popover.
- The Gradient section opens where the editor fits, after Join and section headers and before the preview. Otherwise it
  collapses to its header, which opens the editor in a popover when clicked. Its header always shows, so the popover is
  always reachable. The panel's minimum size counts only the collapsed header, so turning a gradient on never makes a
  strip taller.
"""
from typing import Optional

from PySide6.QtCore import QEvent, QRegularExpression, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QKeyEvent, QMouseEvent, QPalette, QPen, QRegularExpressionValidator
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QSizePolicy, QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.controller import color_controller
from intrapaint.ui.ink_style import signal_color
from intrapaint.ui.input_fields.fill_style_combo_box import FillStyleComboBox
from intrapaint.ui.input_fields.number_field import MAX_WIDTH as NUMBER_FIELD_MAX_WIDTH, NumberField
from intrapaint.ui.input_fields.pen_join_style_combo_box import (JOIN_STYLE_BEVEL, JOIN_STYLE_LABELS, JOIN_STYLE_MITER,
                                                          JOIN_STYLE_ROUND,
                                                          PenJoinStyleComboBox)
from intrapaint.ui.input_fields.pen_style_combo_box import PenStyleComboBox
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.input_fields.shape_mode_combo_box import ShapeModeComboBox
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.label_column_layout import normalize_row_label
from intrapaint.ui.layout.panel_fit import REQUIRED, FitItem, FitPlanner, Orientation, Placement
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.panel.tool_control_panels.shape_preview import ShapePreview
from intrapaint.ui.panel.tool_control_panels.stroke_block import tool_section
from intrapaint.ui.widget.color_button import ColorButton
from intrapaint.ui.widget.gradient_editor import GradientEditor, GradientSwatch, gradient_summary
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.layout import clear_grid
from intrapaint.util.visual.gradient import Gradient
from intrapaint.util.visual.shape_mode import ShapeMode
from intrapaint.ui.input_fields.field_factory import create_control_widget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.shape_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


SHAPE_SECTION_TITLE = _tr('Shape')
OUTLINE_SECTION_TITLE = _tr('Outline')
FILL_SECTION_TITLE = _tr('Fill')
GRADIENT_SECTION_TITLE = _tr('Gradient')
GRADIENT_SUMMARY = _tr('{target}: {gradient}')
GRADIENT_TARGET_TOOLTIP = _tr('Which gradient the editor changes: the outline\'s or the fill\'s')
GRADIENT_SWATCH_TOOLTIP = _tr('Edit this gradient in the Gradient section')
VERTICES_LABEL = _tr('Vertices')
INNER_RADIUS_LABEL = _tr('Inner radius')
WIDTH_LABEL = _tr('Width')
COLOR_LABEL = _tr('Color')
DASH_LABEL = _tr('Dash')
JOIN_LABEL = _tr('Join')
NO_LINE_TEXT = _tr('none')
PIXEL_SUFFIX = _tr(' px')
DASH_HINT = _tr('Dash and gap lengths in px, in pairs')
OUTLINE_SUMMARY = _tr('{width} {style}')

# Pairs of whole numbers separated by spaces, such as "6 3" or "6 3 2 3":
DASH_PATTERN_REGEX = r'\s*(\d+\s+\d+\s*)+'
MIN_COMBO_CHARACTERS = 6
SECTION_SPACING = 10
STACK_SPACING = 6
SEGMENT_ICON_LINE_WIDTH = 6
# Capped columns, and a capped preview's row, share space until they reach their caps, and a spare column or row after
# them takes what is left. Otherwise the layout would center each capped column in a wider cell, or spread spare height
# between the sections:
CONTENT_COLUMN_STRETCH = 100
SPARE_COLUMN_STRETCH = 1

_JOIN_STYLES = {
    'ROUND': (JOIN_STYLE_ROUND, Qt.PenJoinStyle.RoundJoin),
    'BEVEL': (JOIN_STYLE_BEVEL, Qt.PenJoinStyle.BevelJoin),
    'MITER': (JOIN_STYLE_MITER, Qt.PenJoinStyle.MiterJoin),
}

# `Cache.SHAPE_TOOL_GRADIENT_TARGET` options, and the target switch's segment values:
GRADIENT_TARGET_OUTLINE = 'OUTLINE'
GRADIENT_TARGET_FILL = 'FILL'

# The planned items, in placement order:
SHAPE_TYPE_ITEM = FitItem(REQUIRED, 2)
ARRANGEMENT_ITEM = FitItem(REQUIRED, 2)
JOIN_ITEM = FitItem(1, 2)
HEADERS_ITEM = FitItem(2)
# The Gradient section opens when its form is placed, and collapses to its header when the item is left out:
GRADIENT_ITEM = FitItem(3)
PREVIEW_ITEM = FitItem(4, 2)
# Forms of the shape type and join items:
LABELS = 0
ICONS = 1
# Forms of the arrangement item:
ROOMY = 0
COMPACT = 1
# Forms of the preview item, tried in order. A side panel prefers below the sections and a strip prefers a column after
# them, where below isn't available:
BELOW = 0
BESIDE = 1
_PREVIEW_FORMS = {Orientation.SIDE: (BELOW, BESIDE), Orientation.STRIP: (BESIDE, BESIDE)}


def _shape_mode(mode_text: str) -> Optional[ShapeMode]:
    try:
        return ShapeMode.from_text(mode_text)
    except ValueError:
        return None


def _join_name(join_option: str) -> Optional[str]:
    for name, (option, _) in _JOIN_STYLES.items():
        if option == join_option:
            return name
    return None


def build_dash_pattern_validator(parent: Optional[QWidget] = None) -> QRegularExpressionValidator:
    """Returns a validator that accepts dash patterns: one or more pairs of dash and gap lengths, separated by spaces.
    An odd count of numbers is intermediate input, never acceptable."""
    return QRegularExpressionValidator(QRegularExpression(DASH_PATTERN_REGEX), parent)


def gradient_key(target: str) -> str:
    """Returns the `Cache` key holding a gradient target's gradient."""
    return Cache.GRADIENT_SECONDARY if target == GRADIENT_TARGET_OUTLINE else Cache.GRADIENT


class _GradientSourceSwatch(GradientSwatch):
    """A gradient source's preview of its gradient, which emits `clicked` on a click, or on Space or Enter."""

    clicked = Signal()

    def __init__(self, cache: Cache, key: str, parent: QWidget) -> None:
        super().__init__(cache, parent, key)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(GRADIENT_SWATCH_TOOLTIP)
        self.setAccessibleName(GRADIENT_SWATCH_TOOLTIP)

    def mouseReleaseEvent(self, event: Optional[QMouseEvent]) -> None:  # pylint: disable=invalid-name
        """Emits `clicked` when released over the swatch."""
        if event is not None and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: Optional[QKeyEvent]) -> None:  # pylint: disable=invalid-name
        """Emits `clicked` on Space or Enter."""
        if event is not None and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
            return
        super().keyPressEvent(event)


class _ColorSourceControl(QWidget):
    """A dropdown choosing where a shape color comes from, with the custom color's swatch beside it while the source
    is custom, and the gradient's preview beside it while the source is Gradient."""

    def __init__(self, cache: Cache, source_key: str, swatch: ColorButton, gradient_swatch: _GradientSourceSwatch,
                 parent: QWidget) -> None:
        super().__init__(parent)
        self.swatch = swatch
        self.swatch.setParent(self)
        self.gradient_swatch = gradient_swatch
        self.gradient_swatch.setParent(self)
        self.combo = QComboBox(self)
        self.combo.setToolTip(cache.get_tooltip(source_key))
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for option in cache.get_options(source_key):
            self.combo.addItem(cache.get_option_display(option), option)
        # The source has a line to itself, so it is wide enough for its longest option:
        self.combo.setMinimumContentsLength(max((len(self.combo.itemText(index))
                                                 for index in range(self.combo.count())), default=0))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.combo)
        layout.addWidget(self.swatch)
        layout.addWidget(self.gradient_swatch)

        def _source_changed(source: str) -> None:
            index = self.combo.findData(source)
            if index >= 0 and self.combo.currentIndex() != index:
                self.combo.setCurrentIndex(index)
            self.swatch.setVisible(source == color_controller.SOURCE_CUSTOM)
            self.gradient_swatch.setVisible(source == color_controller.SOURCE_GRADIENT)

        self.combo.activated.connect(lambda index: cache.set(source_key, self.combo.itemData(index)))
        cache.connect(self, source_key, _source_changed)
        _source_changed(cache.get(source_key))


class ShapeToolPanel(FitToolPanel):
    """Shape tool control panel. Sets shape type, outline properties, and fill properties.

    Without a host that calls `set_fit_space`, the panel plans for its own size when resized.
    """

    def __init__(self, app_config: AppConfig, cache: Cache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        # Whether the Outline rows are paired, which drops the dash pattern's label and hint:
        self._paired = False
        if _shape_mode(cache.get(Cache.SHAPE_TOOL_MODE)) is None:
            cache.set(Cache.SHAPE_TOOL_MODE, ShapeMode.ELLIPSE.name)

        # Shape section:
        self._shape_control = SegmentedControl([Segment(mode.name, mode.display_text(), self._shape_icon(mode))
                                                for mode in ShapeMode], DisplayMode.LABEL, parent=self)
        self._shape_control.setToolTip(cache.get_tooltip(Cache.SHAPE_TOOL_MODE))
        self._shape_control.valueChanged.connect(
            lambda name: cache.set(Cache.SHAPE_TOOL_MODE, ShapeMode[name].name))
        self._vertex_field = self._bound_field(Cache.SHAPE_TOOL_VERTEX_COUNT, VERTICES_LABEL)
        self._inner_radius_field = self._bound_field(Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION, INNER_RADIUS_LABEL,
                                                     step=0.01, page_step=0.1)
        self._antialias_checkbox = create_control_widget(cache, Cache.SHAPE_TOOL_ANTIALIAS)
        if isinstance(self._antialias_checkbox, QCheckBox):
            self._antialias_checkbox.setText(normalize_row_label(cache.get_label(Cache.SHAPE_TOOL_ANTIALIAS)))
        self._antialias_checkbox.setParent(self)
        self._antialias_checkbox.show()
        self._shape_body = QWidget(self)
        self._shape_layout = self._body_grid(self._shape_body)
        self._shape_section = PanelSection(SHAPE_SECTION_TITLE, self._shape_body, parent=self)
        self._shape_section.bind_summary(self._shape_summary, self._shape_control.valueChanged,
                                         self._vertex_field.valueChanged)

        # Outline section:
        self._width_field = self._bound_field(Cache.SHAPE_TOOL_LINE_WIDTH, WIDTH_LABEL, suffix=PIXEL_SUFFIX,
                                              zero_text=NO_LINE_TEXT)
        self._line_color_label = QLabel(COLOR_LABEL, self)
        self._line_color_source = self._source_control(Cache.SHAPE_TOOL_LINE_SOURCE, Cache.SHAPE_TOOL_LINE_COLOR,
                                                       GRADIENT_TARGET_OUTLINE)
        self._pen_style_dropdown = PenStyleComboBox(cache, Cache.SHAPE_TOOL_LINE_STYLE, self)
        self._fit_combo(self._pen_style_dropdown)
        self._line_color_label.setBuddy(self._line_color_source.combo)
        self._line_style_label = QLabel(normalize_row_label(cache.get_label(Cache.SHAPE_TOOL_LINE_STYLE)), self)
        self._line_style_label.setBuddy(self._pen_style_dropdown)
        self._dash_label = QLabel(DASH_LABEL, self)
        self._dash_textbox = create_control_widget(cache, Cache.SHAPE_TOOL_DASH_PATTERN)
        assert isinstance(self._dash_textbox, QLineEdit)
        self._dash_textbox.setValidator(build_dash_pattern_validator(self))
        self._dash_textbox.setParent(self)
        self._dash_label.setBuddy(self._dash_textbox)
        self._dash_textbox.setToolTip(f'{self._dash_textbox.toolTip()}\n{DASH_HINT}')
        self._dash_label.setToolTip(self._dash_textbox.toolTip())
        self._dash_hint = QLabel(DASH_HINT, self)
        self._dash_hint.setWordWrap(True)
        self._dash_textbox.textChanged.connect(self._update_dash_hint)
        self._update_dash_hint()
        self._join_label = QLabel(JOIN_LABEL, self)
        self._join_control = SegmentedControl([Segment(name, JOIN_STYLE_LABELS[option], None) for name, (option, _) in
                                               _JOIN_STYLES.items()], DisplayMode.LABEL, parent=self)
        self._join_control.setToolTip(cache.get_tooltip(Cache.SHAPE_TOOL_LINE_JOIN_STYLE))
        self._join_control.valueChanged.connect(
            lambda name: cache.set(Cache.SHAPE_TOOL_LINE_JOIN_STYLE, _JOIN_STYLES[name][0]))
        self._outline_body = QWidget(self)
        self._outline_layout = self._body_grid(self._outline_body)
        self._outline_section = PanelSection(OUTLINE_SECTION_TITLE, self._outline_body, parent=self)
        self._outline_section.bind_summary(self._outline_summary, self._width_field.valueChanged,
                                           self._pen_style_dropdown.currentTextChanged)

        # Fill section:
        self._fill_color_label = QLabel(COLOR_LABEL, self)
        self._fill_color_source = self._source_control(Cache.SHAPE_TOOL_FILL_SOURCE, Cache.SHAPE_TOOL_FILL_COLOR,
                                                       GRADIENT_TARGET_FILL)
        self._fill_color_label.setBuddy(self._fill_color_source.combo)
        self._fill_style_dropdown = FillStyleComboBox(cache, Cache.SHAPE_TOOL_FILL_PATTERN, True, self)
        self._fit_combo(self._fill_style_dropdown)
        self._fill_style_label = QLabel(normalize_row_label(cache.get_label(Cache.SHAPE_TOOL_FILL_PATTERN)), self)
        self._fill_style_label.setBuddy(self._fill_style_dropdown)
        self._fill_body = QWidget(self)
        self._fill_layout = self._body_grid(self._fill_body)
        self._fill_section = PanelSection(FILL_SECTION_TITLE, self._fill_body, parent=self)
        self._fill_section.bind_summary(self._fill_style_dropdown.currentText,
                                        self._fill_style_dropdown.currentTextChanged)

        # Gradient section:
        self._gradient_target_control = SegmentedControl(
            [Segment(GRADIENT_TARGET_OUTLINE, OUTLINE_SECTION_TITLE, None),
             Segment(GRADIENT_TARGET_FILL, FILL_SECTION_TITLE, None)], DisplayMode.LABEL, parent=self)
        self._gradient_target_control.setToolTip(GRADIENT_TARGET_TOOLTIP)
        self._gradient_target_control.valueChanged.connect(self._gradient_target_chosen)
        self._gradient_editor = GradientEditor(app_config, cache, self)
        self._gradient_editor.setMaximumWidth(NUMBER_FIELD_MAX_WIDTH)
        self._gradient_header_swatch = GradientSwatch(cache)
        self._gradient_section = tool_section(GRADIENT_SECTION_TITLE, self._gradient_target_control,
                                              self._gradient_editor)
        self._gradient_section.setParent(self)
        self._gradient_section.add_header_widget(self._gradient_header_swatch)
        self._add_popover_section(self._gradient_section)

        self._preview = ShapePreview(cache, self)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(SECTION_SPACING)
        self._grid.setVerticalSpacing(STACK_SPACING)
        self._sections = (self._shape_section, self._outline_section, self._fill_section, self._gradient_section)
        for section in self._sections:
            self._packer.watch(section)
        for key in (Cache.SHAPE_TOOL_LINE_SOURCE, Cache.SHAPE_TOOL_FILL_SOURCE, Cache.SHAPE_TOOL_GRADIENT_TARGET,
                    Cache.GRADIENT, Cache.GRADIENT_SECONDARY):
            cache.connect(self._gradient_section, key, self._update_gradient_section)
        self._update_gradient_section(refit=False)

        # The lambda drops `refit`, which the 2-argument rule would otherwise fill with the changed inner key.
        cache.connect(self, Cache.SHAPE_TOOL_MODE,
                      lambda mode_text: self._shape_mode_changed(mode_text))  # pylint: disable=unnecessary-lambda
        cache.connect(self, Cache.SHAPE_TOOL_LINE_JOIN_STYLE, self._join_style_changed)
        self._pen_style_dropdown.currentTextChanged.connect(self._line_style_changed)
        for cache_key in (Cache.SHAPE_TOOL_VERTEX_COUNT, Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION):
            cache.connect(self._shape_control, cache_key, self._update_shape_icons)
        for key in (Cache.SHAPE_TOOL_FILL_COLOR, Cache.SHAPE_TOOL_FILL_SOURCE, Cache.LAST_BRUSH_COLOR,
                    Cache.BACKGROUND_COLOR, Cache.GRADIENT):
            cache.connect(self._fill_style_dropdown, key, self._update_fill_icons)
        for key in (Cache.SHAPE_TOOL_LINE_COLOR, Cache.SHAPE_TOOL_LINE_SOURCE, Cache.LAST_BRUSH_COLOR,
                    Cache.BACKGROUND_COLOR, Cache.GRADIENT_SECONDARY):
            cache.connect(self._pen_style_dropdown, key, self._update_line_icons)
        self._update_fill_icons()
        self._update_line_icons()
        self._join_style_changed(cache.get(Cache.SHAPE_TOOL_LINE_JOIN_STYLE))
        self._shape_mode_changed(cache.get(Cache.SHAPE_TOOL_MODE), refit=False)
        self._line_style_changed(self._pen_style_dropdown.currentText(), refit=False)

        self._planner = FitPlanner([SHAPE_TYPE_ITEM, ARRANGEMENT_ITEM, JOIN_ITEM, HEADERS_ITEM, GRADIENT_ITEM,
                                    PREVIEW_ITEM], self._apply_fit, self._measure_fit, finish=self._plan_finished)
        self._apply_fit(Orientation.SIDE, (LABELS, ROOMY, LABELS, 0, 0, None))

    # -----------------------------------------------------------------------------------------------------------------
    # Controls
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def shape_control(self) -> SegmentedControl:
        """The shape type control."""
        return self._shape_control

    @property
    def join_control(self) -> SegmentedControl:
        """The line join control."""
        return self._join_control

    @property
    def dash_textbox(self) -> QLineEdit:
        """The dash pattern field."""
        assert isinstance(self._dash_textbox, QLineEdit)
        return self._dash_textbox

    @property
    def dash_hint(self) -> QLabel:
        """The hint line under the dash pattern field."""
        return self._dash_hint

    @property
    def vertex_field(self) -> NumberField:
        """The Vertices field."""
        return self._vertex_field

    @property
    def inner_radius_field(self) -> NumberField:
        """The Inner radius field."""
        return self._inner_radius_field

    @property
    def width_field(self) -> NumberField:
        """The outline Width field."""
        return self._width_field

    @property
    def gradient_section(self) -> PanelSection:
        """The Gradient section, shown while the outline or fill source is Gradient."""
        return self._gradient_section

    @property
    def gradient_editor(self) -> GradientEditor:
        """The gradient editor, in the Gradient section."""
        return self._gradient_editor

    @property
    def gradient_target_control(self) -> SegmentedControl:
        """The Outline | Fill switch, shown while both sources are Gradient."""
        return self._gradient_target_control

    def gradient_source_swatch(self, target: str) -> GradientSwatch:
        """The gradient preview beside a target's color source, shown while that source is Gradient."""
        source = self._line_color_source if target == GRADIENT_TARGET_OUTLINE else self._fill_color_source
        return source.gradient_swatch

    def _bound_field(self, key: str, label: str, **kwargs) -> SliderField:
        """Returns a slider field bound to a numeric Cache key."""
        cache = self._cache()
        minimum, maximum, step = cache.get_range(key)
        if minimum is None or maximum is None or step is None:
            raise ValueError(f'Cache key {key} needs a numeric range')
        kwargs.setdefault('step', step)
        field = SliderField(label, cache.get(key), minimum, maximum, parent=self, **kwargs)
        field.setToolTip(cache.get_tooltip(key))

        def _field_changed(value: int | float) -> None:
            if cache.get(key) != value:
                cache.set(key, value)

        field.valueChanged.connect(_field_changed)
        cache.connect(field, key, field.set_value)
        return field

    def _source_control(self, source_key: str, color_key: str, target: str) -> '_ColorSourceControl':
        """Returns a color source dropdown with the custom color's swatch, shown while the source is custom, and the
        target's gradient preview, shown while the source is Gradient. Choosing Gradient, or clicking the preview,
        makes the target the Gradient section's."""
        cache = self._cache()
        gradient_swatch = _GradientSourceSwatch(cache, gradient_key(target), self)
        gradient_swatch.clicked.connect(lambda: self._gradient_swatch_clicked(target))
        control = _ColorSourceControl(cache, source_key, self._swatch(color_key), gradient_swatch, self)

        def _source_chosen(index: int) -> None:
            if control.combo.itemData(index) == color_controller.SOURCE_GRADIENT:
                cache.set(Cache.SHAPE_TOOL_GRADIENT_TARGET, target)

        control.combo.activated.connect(_source_chosen)
        return control

    def _gradient_swatch_clicked(self, target: str) -> None:
        """Points the editor at a target, and shows the editor if its section is collapsed."""
        self._cache().set(Cache.SHAPE_TOOL_GRADIENT_TARGET, target)
        section = self._gradient_section
        if not section.is_collapsed():
            return
        if section.is_expanded():
            self._open_section_popover(section)
        else:
            section.set_expanded(True)

    def _gradient_target_chosen(self, target: str) -> None:
        cache = self._cache()
        if cache.get(Cache.SHAPE_TOOL_GRADIENT_TARGET) != target:
            cache.set(Cache.SHAPE_TOOL_GRADIENT_TARGET, target)

    def _gradient_target(self) -> Optional[str]:
        """Returns the target the editor edits: the saved target while both sources are Gradient, the one that is if
        only one is, or None if neither is."""
        cache = self._cache()
        line = cache.get(Cache.SHAPE_TOOL_LINE_SOURCE) == color_controller.SOURCE_GRADIENT
        fill = cache.get(Cache.SHAPE_TOOL_FILL_SOURCE) == color_controller.SOURCE_GRADIENT
        if line and fill:
            target = cache.get(Cache.SHAPE_TOOL_GRADIENT_TARGET)
            return target if target in (GRADIENT_TARGET_OUTLINE, GRADIENT_TARGET_FILL) else GRADIENT_TARGET_FILL
        if line:
            return GRADIENT_TARGET_OUTLINE
        return GRADIENT_TARGET_FILL if fill else None

    def _update_gradient_section(self, _value=None, refit: bool = True) -> None:
        """Shows the Gradient section while either source is Gradient, with the switch while both are, and points the
        editor, header swatch and summary at the target."""
        target = self._gradient_target()
        cache = self._cache()
        both = cache.get(Cache.SHAPE_TOOL_LINE_SOURCE) == cache.get(Cache.SHAPE_TOOL_FILL_SOURCE) \
            == color_controller.SOURCE_GRADIENT
        section = self._gradient_section
        layout_changed = section.isHidden() != (target is None) or self._gradient_target_control.isHidden() == both
        section.setVisible(target is not None)
        self._gradient_target_control.setVisible(both)
        if target is not None:
            key = gradient_key(target)
            self._gradient_target_control.set_value(target)
            self._gradient_editor.set_key(key)
            self._gradient_header_swatch.set_key(key)
            target_name = OUTLINE_SECTION_TITLE if target == GRADIENT_TARGET_OUTLINE else FILL_SECTION_TITLE
            section.set_summary(GRADIENT_SUMMARY.format(target=target_name,
                                                        gradient=gradient_summary(Gradient.deserialize(
                                                            cache.get(key)))))
        if refit and layout_changed:
            self._refit()

    def _swatch(self, key: str) -> ColorButton:
        button = ColorButton(self._app_config(), self._cache(), key, self)
        button.setText('')
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return button

    @staticmethod
    def _fit_combo(combo_box: PenStyleComboBox | FillStyleComboBox) -> None:
        combo_box.setSizeAdjustPolicy(combo_box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo_box.setMinimumContentsLength(MIN_COMBO_CHARACTERS)
        combo_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _shape_icon(self, mode: ShapeMode) -> QIcon:
        cache = self._cache()
        line_color = self.palette().color(QPalette.ColorRole.WindowText)
        pen = QPen(line_color, SEGMENT_ICON_LINE_WIDTH)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return ShapeModeComboBox.draw_icon(mode, pen, QBrush(Qt.BrushStyle.NoBrush),
                                           cache.get(Cache.SHAPE_TOOL_VERTEX_COUNT),
                                           cache.get(Cache.SHAPE_TOOL_STAR_INNER_POINT_FRACTION),
                                           Qt.GlobalColor.transparent)

    def _update_shape_icons(self, _=None) -> None:
        for mode in ShapeMode:
            self._shape_control.set_segment_icon(mode.name, self._shape_icon(mode))

    def _update_join_icons(self) -> None:
        line_color = self.palette().color(QPalette.ColorRole.WindowText)
        for name, (_, join_style) in _JOIN_STYLES.items():
            icon = PenJoinStyleComboBox.draw_icon(join_style, line_color, Qt.GlobalColor.transparent)
            self._join_control.set_segment_icon(name, QIcon(icon))

    def _update_fill_icons(self, *_) -> None:
        """Shows the fill gradient through each pattern while the fill source is Gradient, or else the fill color."""
        cache = self._cache()
        gradient = color_controller.shape_fill_gradient(cache)
        if gradient is None:
            self._fill_style_dropdown.set_icon_colors(color_controller.shape_fill_color(cache))
        else:
            self._fill_style_dropdown.set_icon_gradient(gradient, color_controller.foreground(cache),
                                                        color_controller.background(cache))

    def _update_line_icons(self, *_) -> None:
        self._pen_style_dropdown.set_icon_colors(color_controller.shape_line_color(self._cache()))

    def _shape_mode_changed(self, mode_text: str, refit: bool = True) -> None:
        mode = _shape_mode(mode_text)
        if mode is None:
            return
        self._shape_control.set_value(mode.name)
        self._vertex_field.setVisible(mode in (ShapeMode.POLYGON, ShapeMode.STAR))
        self._inner_radius_field.setVisible(mode == ShapeMode.STAR)
        if refit:
            self._refit()

    def _join_style_changed(self, join_text: str) -> None:
        name = _join_name(join_text)
        self._join_control.set_value(name if name is not None else 'ROUND')

    def _custom_dash(self) -> bool:
        return self._pen_style_dropdown.value() == Qt.PenStyle.CustomDashLine

    def _line_style_changed(self, _style_name: str, refit: bool = True) -> None:
        """Shows the dash pattern field while the line style is custom, with its label and hint unless the Outline
        rows are paired."""
        custom = self._custom_dash()
        self._dash_textbox.setVisible(custom)
        for widget in (self._dash_label, self._dash_hint):
            widget.setVisible(custom and not self._paired)
        if refit:
            self._refit()

    def _update_dash_hint(self, _=None) -> None:
        """Draws the hint and the dash pattern in the signal color while the pattern can't be used, and the hint dim
        otherwise."""
        invalid = self.dash_textbox.text().strip() != '' and not self.dash_textbox.hasAcceptableInput()
        signal = signal_color()
        if signal is None:
            signal = QColor(Qt.GlobalColor.red)
        hint_palette = QPalette(self.palette())
        hint_palette.setColor(QPalette.ColorRole.WindowText,
                              signal if invalid else self.palette().color(QPalette.ColorRole.PlaceholderText))
        self._dash_hint.setPalette(hint_palette)
        field_palette = QPalette(self.palette())
        if invalid:
            field_palette.setColor(QPalette.ColorRole.Text, signal)
        self.dash_textbox.setPalette(field_palette)
        self._dash_hint.setProperty('invalid', invalid)

    def dash_pattern_invalid(self) -> bool:
        """Returns whether the hint under the dash pattern field marks its text as unusable."""
        return bool(self._dash_hint.property('invalid'))

    def _shape_summary(self) -> str:
        mode = ShapeMode[self._shape_control.value()]
        count = int(self._vertex_field.value())
        if mode == ShapeMode.STAR:
            return _tr('{shape}, %n point(s)', None, count).format(shape=mode.display_text())
        if mode == ShapeMode.POLYGON:
            return _tr('{shape}, %n vertex/vertices', None, count).format(shape=mode.display_text())
        return mode.display_text()

    def _outline_summary(self) -> str:
        if self._width_field.value() == 0:
            return self._width_field.value_text()
        return OUTLINE_SUMMARY.format(width=self._width_field.value_text(),
                                      style=self._pen_style_dropdown.currentText())

    def changeEvent(self, event: Optional[QEvent]) -> None:  # pylint: disable=invalid-name
        """Redraws the segment icons in the new text color after a palette change."""
        super().changeEvent(event)
        if event is not None and event.type() == QEvent.Type.PaletteChange:
            self._update_shape_icons()
            self._update_join_icons()
            self._update_dash_hint()

    # -----------------------------------------------------------------------------------------------------------------
    # Layout
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def preview(self) -> ShapePreview:
        """The shape preview."""
        return self._preview

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        shape_form, arrangement, join_form, headers, gradient_form, preview_form = placement
        self._orientation = orientation
        strip = orientation == Orientation.STRIP
        compact = arrangement == COMPACT
        preview = None if preview_form is None else _PREVIEW_FORMS[orientation][preview_form]
        # A strip plans by height, where both shape type forms are the same, so its compact form picks the icons:
        shape_icons = compact if strip else shape_form == ICONS
        self._shape_control.set_display_mode(DisplayMode.ICON if shape_icons else DisplayMode.LABEL)
        if join_form is not None:
            if self._join_control.segments[0].icon is None:
                self._update_join_icons()
            self._join_control.set_display_mode(DisplayMode.ICON if join_form == ICONS else DisplayMode.LABEL)
        show_headers = not strip or headers is not None
        for section in self._sections:
            # The Gradient section's header opens its popover, so it always shows:
            section.set_header_visible(show_headers or section is self._gradient_section)
            # A collapsed section in a packed column is too narrow for a one-line summary:
            section.set_summary_below(strip)
        self._gradient_section.set_forced_collapsed(gradient_form is None)
        self._width_field.set_label(WIDTH_LABEL if show_headers else OUTLINE_SECTION_TITLE)
        self._fill_color_label.setText(COLOR_LABEL if show_headers else FILL_SECTION_TITLE)
        self._arrange_shape(strip, strip and compact)
        self._arrange_outline(strip and compact, join_form is not None)
        self._arrange_fill()
        self._arrange_sections(strip, not strip and not compact, preview)
        # Moving between the Shape section and the panel reparents the checkbox, which hides it:
        self._antialias_checkbox.show()
        self._preview.setVisible(preview is not None)

    def _arrange_shape(self, strip: bool, paired: bool) -> None:
        """Puts the shape type over the Vertices and Inner radius row, with Antialiasing beside the shape type in a
        paired strip and under the fields in a roomy one. A side panel puts Antialiasing below every section."""
        layout = self._shape_layout
        clear_grid(layout, (self._shape_control, self._vertex_field, self._inner_radius_field,
                             self._antialias_checkbox))
        if paired:
            layout.addWidget(self._shape_control, 0, 0)
            layout.addWidget(self._antialias_checkbox, 0, 1)
        else:
            layout.addWidget(self._shape_control, 0, 0, 1, 2)
        layout.addWidget(self._vertex_field, 1, 0)
        layout.addWidget(self._inner_radius_field, 1, 1)
        if strip and not paired:
            layout.addWidget(self._antialias_checkbox, 2, 0, 1, 2)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)

    def _arrange_outline(self, paired: bool, join_shown: bool) -> None:
        """Lays out the Outline rows: labeled rows, or in a paired strip Width beside the line style, then the color
        source on a line of its own, the dash pattern while the style is custom, and Join. The color source and the
        line style never share a line."""
        self._paired = paired
        layout = self._outline_layout
        widgets = (self._width_field, self._line_color_label, self._line_color_source, self._line_style_label,
                   self._pen_style_dropdown, self._dash_label, self._dash_textbox, self._dash_hint, self._join_label,
                   self._join_control)
        clear_grid(layout, widgets)
        if join_shown:
            self._overflow_layout.removeWidget(self._join_label)
            self._overflow_layout.removeWidget(self._join_control)
        else:
            self._overflow_layout.addWidget(self._join_label)
            self._overflow_layout.addWidget(self._join_control)
        self._join_label.show()
        self._join_control.show()
        if paired:
            layout.addWidget(self._width_field, 0, 0)
            layout.addWidget(self._pen_style_dropdown, 0, 1)
            layout.addWidget(self._line_color_source, 1, 0, 1, 2)
            row = 2
            if self._custom_dash():
                layout.addWidget(self._dash_textbox, row, 0, 1, 2)
                row += 1
            if join_shown:
                layout.addWidget(self._join_control, row, 0, 1, 2)
                self._join_label.hide()
            layout.setColumnStretch(0, 1)
            layout.setColumnStretch(1, 1)
            self._line_color_label.hide()
            self._line_style_label.hide()
            self._line_style_changed(self._pen_style_dropdown.currentText(), refit=False)
            return
        layout.addWidget(self._width_field, 0, 0, 1, 2)
        layout.addWidget(self._line_color_label, 1, 0)
        layout.addWidget(self._line_color_source, 1, 1)
        layout.addWidget(self._line_style_label, 2, 0)
        layout.addWidget(self._pen_style_dropdown, 2, 1)
        layout.addWidget(self._dash_label, 3, 0)
        layout.addWidget(self._dash_textbox, 3, 1)
        layout.addWidget(self._dash_hint, 4, 1)
        if join_shown:
            layout.addWidget(self._join_label, 5, 0)
            layout.addWidget(self._join_control, 5, 1)
        layout.setColumnStretch(1, 1)
        self._line_color_label.show()
        self._line_style_label.show()
        self._line_style_changed(self._pen_style_dropdown.currentText(), refit=False)

    def _arrange_fill(self) -> None:
        """Puts the fill color source and the fill pattern on separate labeled lines."""
        layout = self._fill_layout
        clear_grid(layout, (self._fill_color_label, self._fill_color_source, self._fill_style_label,
                             self._fill_style_dropdown))
        layout.addWidget(self._fill_color_label, 0, 0)
        layout.addWidget(self._fill_color_source, 0, 1)
        layout.addWidget(self._fill_style_label, 1, 0)
        layout.addWidget(self._fill_style_dropdown, 1, 1)
        layout.setColumnStretch(1, 1)

    def _arrange_sections(self, strip: bool, beside: bool, preview: Optional[int]) -> None:
        """Places the sections in strip columns, side by side under Shape, or stacked, with the preview after them or
        below them, and spare room last."""
        grid = self._grid
        if not strip:
            self._packer.release()
        self._packer.clear_grid(grid, (*self._sections, self._antialias_checkbox, self._preview))
        for section in self._sections:
            self._cap_width(section)
        if strip:
            columns = self._pack_grid_columns(grid, self._sections)
            used_rows = 2
            if preview is not None:
                grid.addWidget(self._preview, 0, columns, 2, 1)
                columns += 1
            grid.setRowStretch(1, 1)
        else:
            columns, used_rows = self._place_stacked(beside)
            if preview == BELOW:
                grid.addWidget(self._preview, used_rows, 0, 1, columns)
                # The preview takes spare height up to its cap, and the row after it takes the rest. Without that
                # row, height past the cap would be spread between the sections:
                grid.setRowStretch(used_rows, CONTENT_COLUMN_STRETCH)
                used_rows += 1
            elif preview == BESIDE:
                grid.addWidget(self._preview, 0, columns, used_rows, 1)
                columns += 1
            grid.setRowStretch(used_rows, SPARE_COLUMN_STRETCH)
        for column in range(columns):
            grid.setColumnStretch(column, CONTENT_COLUMN_STRETCH)
        grid.setColumnStretch(columns, SPARE_COLUMN_STRETCH)

    def _place_stacked(self, beside: bool) -> tuple[int, int]:
        """Places a side panel's sections, with Outline beside Fill if `beside`. Returns the columns and rows used."""
        grid = self._grid
        top = Qt.AlignmentFlag.AlignTop
        if beside:
            grid.addWidget(self._shape_section, 0, 0, 1, 2, top)
            grid.addWidget(self._outline_section, 1, 0, top)
            grid.addWidget(self._fill_section, 1, 1, top)
            grid.addWidget(self._gradient_section, 2, 0, 1, 2, top)
            grid.addWidget(self._antialias_checkbox, 3, 0, 1, 2, top)
            return 2, 4
        for row, widget in enumerate((*self._sections, self._antialias_checkbox)):
            grid.addWidget(widget, row, 0, top)
        return 1, len(self._sections) + 1
