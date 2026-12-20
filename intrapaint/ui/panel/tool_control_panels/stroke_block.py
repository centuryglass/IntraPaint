"""The stroke controls shared by the brush-like tool panels, and the panel that hosts them.

`StrokeBlock` is a view over `Cache` values, in a fixed order so Size never moves between tools:

1. A Stroke section: Size, Opacity and Hardness as `SliderField`s, with pen pressure links inside the fields. The
   links appear once a tablet has been seen and add no row. Key hints are in the field tooltips.
2. A "Color and options" section, or "Options" for a tool with no color: the color pair and Pattern if the tool
   paints a color, then Antialiasing and "Only inside selection".

Both sections are `PanelSection`s that collapse to a summary line. A strip too short for headers hides them.

Tool-specific sections go after the block, in `StrokeToolPanel`. Sections added with `StrokeBlock.add_tool_section`
join the block's grid, and can be planned with its items.

Layout is planned by fit (`intrapaint.ui.layout.panel_fit`) in the space the Tools panel gives `StrokeToolPanel`:
- Side: the Stroke and options sections share column 1, and a preview beside them takes column 2. Tool sections go
  below, spanning every column up to their own width caps. Strip: the Stroke section, the options section and the tool
  sections that don't stretch fill columns in that order, then the stretching tool sections, then a preview beside them.
  A column stacks sections top to bottom while they fit the strip's height (`intrapaint.ui.layout.column_packing`), so a
  collapsed section lets the next one move up beneath it. A stretching tool section always has a column to itself.
- Every control column stops at the column width (`side_column_max_width`, `strip_section_max_width`), or a tool
  section's minimum width if that is wider, so a wide panel leaves spare width after the last column instead of
  stretching the columns apart. A tool section marked with `set_own_side_width` keeps its own cap in a side panel, and
  a stretching tool section takes the strip's spare width while the other columns keep their size hints.
- The color pair and Pattern, and the checkboxes, are required items. In a side panel each row stacks into a column
  when it doesn't fit across. In a strip the color pair row stays inline, because stacking would make it taller.
- In a strip, the checkboxes take one row each when the strip is tall enough for the extra row. A tool with a color
  pair keeps them on one row unless that row is wider than the options column's cap, which would cut off a label.
- A tool with a `StrokePreview` shows it beside the fields or below them in the Stroke section, or hides it. A side
  panel prefers below, where the preview can take the column's width, and goes beside only when below doesn't fit. A
  strip prefers beside, since height is what it lacks. The preview is decorative, so it never moves to the More
  popover. Beside the fields, they keep at least `BESIDE_FIELD_MIN_WIDTH`.
- Headers are required in a side panel and optional in a strip, where they cost height.
"""
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QApplication, QBoxLayout, QCheckBox, QGridLayout, QLabel, QLayout, QVBoxLayout,
                               QWidget)

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.ui.ink_style import set_signal
from intrapaint.ui.input_fields.fill_style_combo_box import FillStyleComboBox
from intrapaint.ui.input_fields.number_field import NumberField
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_preview import StrokePreview
from intrapaint.ui.layout.column_packing import SectionPacker
from intrapaint.ui.layout.panel_fit import (QWIDGETSIZE_MAX, REQUIRED, FitItem, FitPlanner, Orientation, Placement,
                                            cap_side_column, fresh_minimum_size, held_weakly, side_column_max_width,
                                            strip_section_max_width)
from intrapaint.ui.layout.label_column_layout import normalize_row_label
from intrapaint.ui.widget.color_pair_widget import ColorPairWidget
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_text import join_display_list, keys_tooltip
from intrapaint.util.visual.gradient import Gradient
from intrapaint.ui.input_fields.field_factory import create_control_widget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.stroke_block'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


ONLY_INSIDE_SELECTION_LABEL = _tr('Only inside selection')
STROKE_SECTION_TITLE = _tr('Stroke')
COLOR_AND_OPTIONS_SECTION_TITLE = _tr('Color and options')
OPTIONS_SECTION_TITLE = _tr('Options')
PIXEL_SUFFIX = _tr(' px')
PERCENT_SUFFIX = _tr('%')

BESIDE_FIELD_MIN_WIDTH = 200
COLUMN_SPACING = 10
MIN_PATTERN_CHARACTERS = 6
# Capped columns share width until they reach their caps, and a spare column after them takes what is left. Without
# it the layout would center each capped column in a wider cell:
CONTROL_COLUMN_STRETCH = 100
SPARE_COLUMN_STRETCH = 1

# The block's planner items, and their forms:
HEADERS_ITEM = 'headers'
PAINT_ITEM = 'paint'
CHECKS_ITEM = 'checks'
PREVIEW_ITEM = 'preview'
INLINE = 0
STACKED = 1
BESIDE = 0
BELOW = 1
# The preview's planner forms are tried in order, so each orientation lists the layout it prefers first:
_PREVIEW_FORMS = {Orientation.SIDE: (BELOW, BESIDE), Orientation.STRIP: (BESIDE, BELOW)}
HEADERS_PRIORITY = 1
PREVIEW_PRIORITY = 2
_FIT_ITEMS = {
    HEADERS_ITEM: FitItem(HEADERS_PRIORITY),
    PAINT_ITEM: FitItem(REQUIRED, 2),
    CHECKS_ITEM: FitItem(REQUIRED, 2),
    PREVIEW_ITEM: FitItem(PREVIEW_PRIORITY, 2),
}


@dataclass(frozen=True)
class StrokeArrangement:
    """How a `StrokeBlock` is laid out: the orientation, whether each row is stacked into a column, the preview's
    form or None while it is hidden, and whether the section headers show."""
    orientation: Orientation
    paint_stacked: bool = False
    checks_stacked: bool = False
    preview: Optional[int] = None
    headers: bool = True


@dataclass(frozen=True)
class StrokeKeys:
    """The `Cache` keys and label overrides one tool's Size, Opacity and Hardness fields use.

    A tool's control panel and its quick stroke card (`QuickStrokeCard`) both build their fields from one constant of
    this type, so the two show the same fields. `opacity_label`, `opacity_tooltip` and `size_label` replace the
    `Cache` labels and description, for tools that name those values differently.
    """
    size_key: str
    opacity_key: Optional[str] = None
    hardness_key: Optional[str] = None
    pressure_size_key: Optional[str] = None
    pressure_opacity_key: Optional[str] = None
    pressure_hardness_key: Optional[str] = None
    color_key: Optional[str] = None
    size_label: Optional[str] = None
    opacity_label: Optional[str] = None
    opacity_tooltip: Optional[str] = None

    def block_kwargs(self) -> dict[str, Optional[str]]:
        """Returns the `StrokeBlock` arguments these keys fill in."""
        return {'size_key': self.size_key, 'opacity_key': self.opacity_key, 'hardness_key': self.hardness_key,
                'pressure_size_key': self.pressure_size_key, 'pressure_opacity_key': self.pressure_opacity_key,
                'pressure_hardness_key': self.pressure_hardness_key, 'color_key': self.color_key,
                'size_label': self.size_label, 'opacity_label': self.opacity_label,
                'opacity_tooltip': self.opacity_tooltip}


def build_stroke_field(owner: QWidget, cache: Cache, key_config: KeyConfig, key: str, pressure_key: Optional[str],
                       decrease_key: str, increase_key: str, suffix: str, display_scale: float,
                       label: Optional[str] = None, tooltip: Optional[str] = None) -> SliderField:
    """Returns a `SliderField` bound to a numeric `Cache` key, as the Tools panel and the quick stroke card show it.

    The field follows changes to the key from anywhere, and writes the user's changes back. `owner` is the widget the
    `Cache` connections end with, so it should be the field's parent or an ancestor. `label` and `tooltip` replace the
    key's own. With a `pressure_key`, the field gets its pen pressure link.
    """
    minimum, maximum, step = cache.get_range(key)
    label = label or normalize_row_label(cache.get_label(key))
    if minimum is None or maximum is None or step is None:
        raise ValueError(f'Cache key {key} needs a numeric range')
    field = SliderField(label, cache.get(key), minimum, maximum, step=step, suffix=suffix,
                        display_scale=display_scale, parent=owner)
    field.setToolTip(keys_tooltip(tooltip or cache.get_tooltip(key), key_config.get(decrease_key),
                                  key_config.get(increase_key)))

    def _field_changed(value: int | float) -> None:
        if cache.get(key) != value:
            cache.set(key, value)

    field.valueChanged.connect(_field_changed)
    cache.connect(owner, key, field.set_value)
    if pressure_key is not None:
        field.set_pressure_link_tooltip(cache.get_tooltip(pressure_key))
        field.set_pressure_link_enabled(bool(cache.get(pressure_key)))
        field.set_pressure_link_available(bool(cache.get(Cache.EXPECT_TABLET_INPUT)))

        def _tablet_expected(expected: bool) -> None:
            field.set_pressure_link_available(bool(expected))
        # One connection per object and key, so the field is the connected object, not the shared owner:
        cache.connect(field, Cache.EXPECT_TABLET_INPUT, _tablet_expected)

        def _link_toggled(enabled: bool) -> None:
            if cache.get(pressure_key) != enabled:
                cache.set(pressure_key, enabled)

        field.pressureLinkToggled.connect(_link_toggled)
        cache.connect(owner, pressure_key, lambda enabled: field.set_pressure_link_enabled(bool(enabled)))
    return field


def build_stroke_fields(owner: QWidget, cache: Cache, key_config: KeyConfig,
                        keys: StrokeKeys) -> list[tuple[SliderField, bool]]:
    """Returns the Size, Opacity and Hardness fields `keys` has, in display order, each with whether it has a pressure
    link."""
    fields = []
    for key, pressure_key, decrease, increase, suffix, scale, label, tooltip in (
            (keys.size_key, keys.pressure_size_key, KeyConfig.BRUSH_SIZE_DECREASE, KeyConfig.BRUSH_SIZE_INCREASE,
             PIXEL_SUFFIX, 1.0, keys.size_label, None),
            (keys.opacity_key, keys.pressure_opacity_key, KeyConfig.BRUSH_OPACITY_DECREASE,
             KeyConfig.BRUSH_OPACITY_INCREASE, PERCENT_SUFFIX, 100.0, keys.opacity_label, keys.opacity_tooltip),
            (keys.hardness_key, keys.pressure_hardness_key, KeyConfig.BRUSH_HARDNESS_DECREASE,
             KeyConfig.BRUSH_HARDNESS_INCREASE, PERCENT_SUFFIX, 100.0, None, None)):
        if key is not None:
            fields.append((build_stroke_field(owner, cache, key_config, key, pressure_key, decrease, increase, suffix,
                                              scale, label, tooltip), pressure_key is not None))
    return fields


def build_paint_row(app_config: AppConfig, cache: Cache, key_config: KeyConfig, color_key: Optional[str],
                    pattern_key: Optional[str], parent: QWidget,
                    use_gradient_key: Optional[str] = None) -> Optional[QWidget]:
    """Returns the color pair and Pattern dropdown as one row, or None if the tool has neither.

    The Pattern icons show `color_key`'s color. While the bool `use_gradient_key` is set, they show `Cache.GRADIENT`
    instead.
    """
    if color_key is None and pattern_key is None:
        return None
    row = QWidget(parent)
    row_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, row)
    row_layout.setContentsMargins(0, 0, 0, 0)
    if color_key == Cache.LAST_BRUSH_COLOR:
        row_layout.addWidget(ColorPairWidget(app_config, cache, key_config, row))
    if pattern_key is not None:
        pattern_label = QLabel(normalize_row_label(cache.get_label(pattern_key)))
        pattern_dropdown = FillStyleComboBox(cache, pattern_key)
        pattern_label.setBuddy(pattern_dropdown)
        pattern_dropdown.setSizeAdjustPolicy(pattern_dropdown.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        pattern_dropdown.setMinimumContentsLength(MIN_PATTERN_CHARACTERS)
        row_layout.addWidget(pattern_label)
        row_layout.addWidget(pattern_dropdown, stretch=1)  # Stretches to the row's edge, see `StrokeBlock._arrange`
        if color_key is not None:
            def _update_pattern_icons(_value: object = None) -> None:
                if use_gradient_key is not None and cache.get(use_gradient_key):
                    pattern_dropdown.set_icon_gradient(Gradient.deserialize(cache.get(Cache.GRADIENT)),
                                                       color_controller.foreground(cache),
                                                       color_controller.background(cache))
                else:
                    pattern_dropdown.set_icon_colors(cache.get_color(color_key, Qt.GlobalColor.black))

            icon_keys = [color_key]
            if use_gradient_key is not None:
                icon_keys += [use_gradient_key, Cache.GRADIENT, Cache.LAST_BRUSH_COLOR, Cache.BACKGROUND_COLOR]
            for key in dict.fromkeys(icon_keys):
                cache.connect(row, key, _update_pattern_icons)
            _update_pattern_icons()
    if pattern_key is None:
        row_layout.addStretch(1)
    return row


def tool_section(title: str, *items: QWidget | QLayout) -> PanelSection:
    """Returns a titled section holding `items` in a column, for a tool panel's sections after the stroke block."""
    body_layout = QVBoxLayout()
    body_layout.setContentsMargins(0, 0, 0, 0)
    for item in items:
        if isinstance(item, QLayout):
            # body_layout has no widget until setLayout below, so it can take a filled layout (see add_layout):
            add_layout(body_layout, item)
        else:
            body_layout.addWidget(item)
    body = QWidget()
    body.setLayout(body_layout)
    return PanelSection(title, body)


def build_selection_only_checkbox(cache: Cache) -> QWidget:
    """Returns the "Only inside selection" checkbox shared by every tool that paints."""
    checkbox = create_control_widget(cache, Cache.PAINT_SELECTION_ONLY)
    set_signal(checkbox)
    if isinstance(checkbox, QCheckBox):
        checkbox.setText(ONLY_INSIDE_SELECTION_LABEL)
    return checkbox


class StrokeBlock(QWidget):
    """Size, Opacity and Hardness fields, the color pair and Pattern, and the shared checkboxes.

    `size_label` and `opacity_label` replace the Cache labels, for tools that name those values differently (the
    smudge and filter tools call opacity "Strength"). `opacity_tooltip` replaces the description to match.
    `preview` is the tool's stroke preview, if it has one. `extra_checks` go in the checkbox row after the shared ones.

    `section_toggled` is emitted when the user opens or closes one of the block's sections or a tool section. The
    owner plans again, since the plan depends on the sections' heights.
    """

    section_toggled = Signal()

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig, size_key: str,
                 opacity_key: Optional[str] = None,
                 hardness_key: Optional[str] = None, pressure_size_key: Optional[str] = None,
                 pressure_opacity_key: Optional[str] = None, pressure_hardness_key: Optional[str] = None,
                 color_key: Optional[str] = None, pattern_key: Optional[str] = None,
                 antialias_key: Optional[str] = None, preview: Optional[StrokePreview] = None,
                 opacity_label: Optional[str] = None, opacity_tooltip: Optional[str] = None,
                 size_label: Optional[str] = None, extra_checks: Sequence[QWidget] = (),
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._fields: dict[str, NumberField] = {}
        self._arrangement: Optional[StrokeArrangement] = None

        self._fields_widget = QWidget()
        fields_layout = QVBoxLayout(self._fields_widget)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.setSpacing(4)
        field_keys = StrokeKeys(size_key, opacity_key, hardness_key, pressure_size_key, pressure_opacity_key,
                                pressure_hardness_key, None, size_label, opacity_label, opacity_tooltip)
        for (field, _), key in zip(build_stroke_fields(self, cache, key_config, field_keys),
                                                   (k for k in (size_key, opacity_key, hardness_key) if k)):
            self._fields[key] = field
            fields_layout.addWidget(field)
        self._field_keys = list(self._fields)

        self._paint_widget = build_paint_row(app_config, cache, key_config, color_key, pattern_key, self)
        paint_layout = self._paint_widget.layout() if self._paint_widget is not None else None
        self._paint_layout = paint_layout if isinstance(paint_layout, QBoxLayout) else None

        self._checks_widget = QWidget()
        self._checks_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self._checks_widget)
        self._checks_layout.setContentsMargins(0, 0, 0, 0)
        self._checks_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        if antialias_key is not None:
            antialias_checkbox = create_control_widget(cache, antialias_key)
            if isinstance(antialias_checkbox, QCheckBox):
                antialias_checkbox.setText(normalize_row_label(cache.get_label(antialias_key)))
            self._checks_layout.addWidget(antialias_checkbox)
        self._checks_layout.addWidget(build_selection_only_checkbox(cache))
        for check in extra_checks:
            self._checks_layout.addWidget(check)

        self._preview = preview
        if preview is not None:
            preview.setParent(self)

        self._stroke_body = QWidget()
        self._stroke_layout = QVBoxLayout(self._stroke_body)
        self._stroke_layout.setContentsMargins(0, 0, 0, 0)
        self._stroke_layout.setSpacing(6)
        self._stroke_layout.addWidget(self._fields_widget)
        self._stroke_section = PanelSection(STROKE_SECTION_TITLE, self._stroke_body)
        self._stroke_section.bind_summary(self._stroke_summary,
                                          *(field.valueChanged for field in self._fields.values()))
        self._options_body = QWidget()
        options_layout = QVBoxLayout(self._options_body)
        options_layout.setContentsMargins(0, 0, 0, 0)
        options_layout.setSpacing(6)
        if self._paint_widget is not None:
            options_layout.addWidget(self._paint_widget)
        options_layout.addWidget(self._checks_widget)
        self._options_section = PanelSection(
            COLOR_AND_OPTIONS_SECTION_TITLE if self._paint_widget is not None else OPTIONS_SECTION_TITLE,
            self._options_body)

        # The tool's own sections, after the block's, and whether each takes the height the others leave:
        self._tool_sections: list[tuple[PanelSection, bool]] = []
        # A strip stacks its sections in columns, within the height `set_column_budget` gives:
        self._column_budget = 0
        self._packer = SectionPacker(self._get_column_budget, self._emit_section_toggled)
        self._packer.watch(self._stroke_section)
        self._packer.watch(self._options_section)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(COLUMN_SPACING)
        self._grid.setVerticalSpacing(6)
        self._fit_keys = [key for key, present in ((HEADERS_ITEM, True), (PAINT_ITEM, self._paint_widget is not None),
                                                   (CHECKS_ITEM, True), (PREVIEW_ITEM, self._preview is not None))
                          if present]
        self._arrange(StrokeArrangement(Orientation.SIDE))

    # -----------------------------------------------------------------------------------------------------------------
    # Fields
    # -----------------------------------------------------------------------------------------------------------------

    def field(self, key: str) -> NumberField:
        """Returns the field bound to a Cache key."""
        return self._fields[key]

    def fields(self) -> list[NumberField]:
        """Returns the Size, Opacity and Hardness fields that exist, in display order."""
        return [self._fields[key] for key in self._field_keys]

    # -----------------------------------------------------------------------------------------------------------------
    # Layout
    # -----------------------------------------------------------------------------------------------------------------

    @property
    def fit_items(self) -> list[FitItem]:
        """The block's items for planning: the paint row if the tool has one, the checkboxes, and the preview if the
        tool has one."""
        return [_FIT_ITEMS[key] for key in self._fit_keys]

    @property
    def arrangement(self) -> StrokeArrangement:
        """The block's current arrangement."""
        assert self._arrangement is not None
        return self._arrangement

    def apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        """Arranges the block for the forms its `fit_items` take in a placement."""
        forms = dict(zip(self._fit_keys, placement))
        preview_form = forms.get(PREVIEW_ITEM)
        if preview_form is not None:
            forms[PREVIEW_ITEM] = _PREVIEW_FORMS[orientation][preview_form]
        # Stacking the paint row makes it taller, which only saves room in a side panel:
        side = orientation == Orientation.SIDE
        self._arrange(StrokeArrangement(orientation, paint_stacked=side and forms.get(PAINT_ITEM) == STACKED,
                                        checks_stacked=self._checks_stacked(orientation, forms[CHECKS_ITEM]),
                                        preview=forms.get(PREVIEW_ITEM),
                                        headers=side or forms.get(HEADERS_ITEM) is not None))

    def _checks_stacked(self, orientation: Orientation, form: int) -> bool:
        """Returns whether the checkboxes take one row each in a placement's form for them.

        A side panel tries inline first and stacks when that doesn't fit across, or when the inline row is wider than
        `side_column_max_width()`, since the planner doesn't see that cap. A strip tries stacked first, which fits
        when the strip is tall enough. A tool with a color pair stacks there only if the inline row is wider than the
        options column's cap, since the planner can't see that clipping on the strip's scroll axis.
        """
        if orientation == Orientation.SIDE:
            return form == STACKED or self._inline_checks_width() > side_column_max_width()
        if self._paint_widget is not None and self._inline_checks_width() <= strip_section_max_width():
            return False
        return form == INLINE

    def _inline_checks_width(self) -> int:
        """Returns the width the checkboxes need in one row."""
        direction = self._checks_layout.direction()
        self._checks_layout.setDirection(QBoxLayout.Direction.LeftToRight)
        width = self._checks_layout.minimumSize().width()
        self._checks_layout.setDirection(direction)
        return width

    def add_tool_section(self, section: PanelSection, stretch: bool = False) -> None:
        """Adds a tool's own section after the block's: below them in a side panel, and in the next column in a
        strip. A `stretch` section takes the height the others leave. The block caps the section's width at each
        arrangement, and the owner's form callbacks can change that cap afterwards."""
        self._tool_sections.append((section, stretch))
        self._packer.watch(section)
        arrangement = self.arrangement
        self._arrangement = None
        self._arrange(arrangement)

    def set_tool_section_stretch(self, section: PanelSection, stretch: bool) -> None:
        """Changes whether a tool section takes the height the others leave."""
        sections = [(added, stretch if added is section else added_stretch)
                    for added, added_stretch in self._tool_sections]
        if sections != self._tool_sections:
            self._tool_sections = sections
            arrangement = self.arrangement
            self._arrangement = None
            self._arrange(arrangement)

    @property
    def packer(self) -> SectionPacker:
        """Packs a strip's sections into columns. Its `base_measurement` gives every section its own column."""
        return self._packer

    def set_column_budget(self, budget: int) -> None:
        """Sets the height a strip's columns stack sections within. It takes effect at the next
        `update_tool_columns`. Zero, the starting value, gives every section its own column."""
        self._column_budget = budget

    def _get_column_budget(self) -> int:
        return self._column_budget

    def update_tool_columns(self) -> None:
        """Packs a strip's columns again, after a tool section is shown or hidden or the column budget changed."""
        if self._arrangement is not None and self._arrangement.orientation == Orientation.STRIP:
            self._place_columns()

    def _emit_section_toggled(self) -> None:
        self.section_toggled.emit()

    def _stroke_summary(self) -> str:
        return join_display_list(f'{field.label()} {field.value_text()}' for field in self._fields.values())

    def _arrange(self, arrangement: StrokeArrangement) -> None:
        # Adding the preview to a layout reparents it, which hides it until a queued call shows it again. Its
        # visibility is set after it is placed, so a trial measurement counts it:
        self._place(arrangement)
        if self._preview is not None:
            self._preview.setVisible(arrangement.preview is not None)

    def _place(self, arrangement: StrokeArrangement) -> None:
        if arrangement == self._arrangement:
            return
        self._arrangement = arrangement
        tool_sections = [section for section, _ in self._tool_sections]
        self._packer.clear_grid(self._grid, (self._stroke_section, self._options_section, self._preview,
                                             *tool_sections))
        if self._preview is not None:
            self._stroke_layout.removeWidget(self._preview)
        strip = arrangement.orientation == Orientation.STRIP
        for section in (self._stroke_section, self._options_section, *tool_sections):
            section.set_header_visible(arrangement.headers)
            # A collapsed section in a packed column is too narrow for a one-line summary:
            section.set_summary_below(strip)
        self._checks_layout.setDirection(QBoxLayout.Direction.TopToBottom if arrangement.checks_stacked
                                         else QBoxLayout.Direction.LeftToRight)
        if self._paint_layout is not None:
            self._paint_layout.setDirection(QBoxLayout.Direction.TopToBottom if arrangement.paint_stacked
                                            else QBoxLayout.Direction.LeftToRight)
            # The Pattern combo fills the row's width, but not extra height when stacked:
            for dropdown in self._paint_widget.findChildren(FillStyleComboBox):  # type: ignore[union-attr]
                self._paint_layout.setStretchFactor(dropdown, 0 if arrangement.paint_stacked else 1)
        beside = arrangement.preview == BESIDE
        self._fields_widget.setMinimumWidth(BESIDE_FIELD_MIN_WIDTH if beside else 0)
        column_width = strip_section_max_width() if strip else side_column_max_width()
        for widget in (self._stroke_section, self._options_section):
            widget.setMaximumWidth(column_width)
        for section, stretch in self._tool_sections:
            self._cap_tool_section(section, strip, stretch)
        if self._preview is not None and arrangement.preview == BELOW:
            self._stroke_layout.addWidget(self._preview)
        top = Qt.AlignmentFlag.AlignTop
        if strip:
            if len(self._tool_sections) > 0:
                # With columns after it, an options column wider than its content would leave a gap before them. The
                # fresh measurement counts the checkboxes' direction, which was set a moment ago:
                fresh_minimum_size(self._options_section)
                self._options_section.setMaximumWidth(min(column_width,
                                                          self._options_section.sizeHint().width()))
            self._place_columns()
            return
        self._packer.release()
        # Top-aligned, so Size stays put when a taller preview sits beside the sections. No horizontal alignment,
        # which would size each widget to its hint instead of its column:
        self._grid.addWidget(self._stroke_section, 0, 0, top)
        self._grid.addWidget(self._options_section, 1, 0, top)
        self._grid.setColumnStretch(0, CONTROL_COLUMN_STRETCH)
        spare_column = 1
        if self._preview is not None and beside:
            # The preview spans both sections' rows, and the sections stay in column 1:
            self._grid.addWidget(self._preview, 0, 1, 2, 1)
            self._grid.setColumnStretch(1, CONTROL_COLUMN_STRETCH)
            spare_column = 2
        self._grid.setColumnStretch(spare_column, SPARE_COLUMN_STRETCH)
        # Tool sections span every column, so a section capped wider than the block's columns can use the spare one:
        row = 2
        stretched = False
        for section, stretch in self._tool_sections:
            self._grid.addWidget(section, row, 0, 1, spare_column + 1,
                                 Qt.AlignmentFlag(0) if stretch else top)
            if stretch:
                self._grid.setRowStretch(row, 1)
                stretched = True
            row += 1
        # Height beyond what the sections need goes below them, unless a tool section takes it:
        if not stretched:
            self._grid.setRowStretch(row, 1)

    @staticmethod
    def _cap_tool_section(section: PanelSection, strip: bool, stretch: bool) -> None:
        """Caps a tool section at the column width, or at its minimum width if that is wider. A stretching section in a
        strip isn't capped, since its column takes the spare width."""
        if not strip:
            cap_side_column(section)
            return
        section.setMaximumWidth(QWIDGETSIZE_MAX)
        if not stretch:
            section.setMaximumWidth(max(strip_section_max_width(), fresh_minimum_size(section).width()))

    def _place_columns(self) -> None:
        """Packs the shown sections into a strip's columns, in order, then adds the preview after them if it goes
        beside. Does nothing while the packing and the placement are unchanged."""
        assert self._arrangement is not None
        tool_sections = [section for section, _ in self._tool_sections]
        stretching = {section for section, stretch in self._tool_sections if stretch}
        added = 0

        def _clear() -> None:
            self._packer.clear_grid(self._grid, (self._preview,))

        def _add_column(column: QWidget) -> None:
            nonlocal added
            members = self._packer.plan[added]
            # A stretching section's column spans the spare row too, so it fills the strip's height:
            if any(section in stretching for section in members):
                self._grid.addWidget(column, 0, added, 2, 1)
            else:
                self._grid.addWidget(column, 0, added, Qt.AlignmentFlag.AlignTop)
            self._grid.setColumnStretch(added, CONTROL_COLUMN_STRETCH)
            added += 1

        # Stretching sections go last, so the sections before them can share columns:
        ordered = [*(section for section in tool_sections if section not in stretching),
                   *(section for section in tool_sections if section in stretching)]
        if not self._packer.pack((self._stroke_section, self._options_section, *ordered),
                                 max(self._grid.verticalSpacing(), 0), _add_column, _clear, stretching):
            return
        # The preview is decorative, so it follows the tool's own columns:
        if self._preview is not None and self._arrangement.preview == BESIDE:
            self._grid.addWidget(self._preview, 0, added)
            self._grid.setColumnStretch(added, CONTROL_COLUMN_STRETCH)
            added += 1
        # A shown stretching section's column takes the spare width, and the other columns keep their size hints:
        stretching_columns = [index for index, column in enumerate(self._packer.plan)
                              if any(section in stretching for section in column)]
        if len(stretching_columns) == 0:
            self._grid.setColumnStretch(added, SPARE_COLUMN_STRETCH)
        else:
            for index in range(added):
                self._grid.setColumnStretch(index, CONTROL_COLUMN_STRETCH if index in stretching_columns else 0)
        # Height beyond what the sections need goes below them:
        self._grid.setRowStretch(1, 1)


class StrokeToolPanel(FitToolPanel):
    """A tool control panel with a `StrokeBlock` first, and the tool's own sections after it.

    - The block's packer is the panel's `_packer`, so `fit_base_size` gives every section its own column. Each plan
      gives the block the panel's column budget.
    - Sections added with `add_tool_section` join the block's arrangement, and those given a `FitItem` are planned
      with the block's items. Controls a plan leaves out go in `overflow_content`.
    - Tool sections open in a popover while a plan forces them collapsed (`FitToolPanel._add_popover_section`).
    - Subclasses arrange their own sections' contents for an orientation in `_arrange_tool_sections`.
    """

    def __init__(self, block: StrokeBlock, cache: Cache) -> None:
        super().__init__(packer=block.packer)
        self._block = block
        self._layout = QVBoxLayout(self)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._layout.addWidget(block)
        self._tool_items: list[tuple[FitItem, Callable[[Orientation, Optional[int]], None]]] = []
        self._planner = self._build_planner()
        block.section_toggled.connect(self._refit)
        cache.connect(self, Cache.EXPECT_TABLET_INPUT, self._tablet_expected_changed)

    @property
    def stroke_block(self) -> StrokeBlock:
        """The panel's stroke controls."""
        return self._block

    @property
    def fit_space(self) -> Optional[QSize]:
        """The size being planned for, or the latest plan's, or None before the first plan."""
        assert self._planner is not None
        return self._planner.available

    def add_tool_section(self, section: PanelSection, item: Optional[FitItem] = None,
                         apply: Optional[Callable[[Orientation, Optional[int]], None]] = None,
                         stretch: bool = False) -> None:
        """Adds a section after the block's, with `StrokeBlock.add_tool_section`.

        With an `item`, planning calls `apply` with the orientation and the form the item takes, or None for an
        optional item left out. `apply` hides a left-out section, or moves its controls to `overflow_content`. A bound
        method is held weakly, since the panel usually owns it.
        """
        self._block.add_tool_section(section, stretch)
        self._add_popover_section(section)
        if item is not None:
            assert apply is not None
            self._tool_items.append((item, held_weakly(apply)))
            self._planner = self._build_planner()

    def add_fit_item(self, item: FitItem, apply: Callable[[Orientation, Optional[int]], None]) -> None:
        """Adds an item to plan with the block's that belongs to no new section, such as another form of a section's
        controls. Planning calls `apply` as for `add_tool_section`, after the items added before it."""
        self._tool_items.append((item, held_weakly(apply)))
        self._planner = self._build_planner()

    def _build_planner(self) -> FitPlanner:
        items = [*self._block.fit_items, *(item for item, _ in self._tool_items)]
        return FitPlanner(items, self._apply_fit, self._measure_fit, finish=self._plan_finished)

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        self._orientation = orientation
        self._arrange_tool_sections(orientation)
        self._block.set_column_budget(self._column_budget())
        block_count = len(self._block.fit_items)
        self._block.apply_fit(orientation, placement[:block_count])
        for (_, apply), form in zip(self._tool_items, placement[block_count:]):
            apply(orientation, form)
        self._block.update_tool_columns()

    def _arrange_tool_sections(self, orientation: Orientation) -> None:
        """Arranges the contents of the tool's own sections for an orientation, before the block places them.
        Subclasses override this."""

    def _tablet_expected_changed(self, expected: bool) -> None:
        """Replans once the pressure links appear: the fields reveal them themselves (`build_stroke_field`).

        Only the reveal replans. Pen use sets the key on every tablet event, and a forced replan on each would
        rearrange the panel in a stream, which flickers it.
        """
        if expected:
            self._plan_own_size(force=True)
