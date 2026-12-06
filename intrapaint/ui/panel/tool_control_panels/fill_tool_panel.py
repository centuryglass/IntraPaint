"""Control panel for the fill/paint bucket tool: a Paint section, a Gradient section, then a Region section.

The Paint section ends with the Gradient checkbox. The Gradient section after it holds the shared `GradientEditor`, and
shows only while the checkbox is checked.

The panel is a `FitToolPanel`. A side panel stacks the sections. A strip packs them into columns
(`intrapaint.ui.layout.column_packing`), so a short strip puts them side by side and a tall one stacks them.

The Gradient section is the one planned item. It opens where the editor fits without scrolling, and otherwise collapses
to its header, which opens the editor in a popover when clicked. It never moves to More. The panel's minimum size
counts only the collapsed header, so turning the gradient on never makes a strip taller.
"""
from typing import Optional

from PySide6.QtWidgets import QApplication, QBoxLayout, QCheckBox, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.ui.input_fields.number_field import MAX_WIDTH as NUMBER_FIELD_MAX_WIDTH
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.label_column_layout import normalize_row_label
from intrapaint.ui.layout.panel_fit import FitItem, FitPlanner, Orientation, Placement
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.panel.tool_control_panels.stroke_block import (build_paint_row, build_selection_only_checkbox,
                                                           tool_section)
from intrapaint.ui.widget.gradient_editor import GradientEditor, GradientSwatch, gradient_summary
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.visual.gradient import Gradient
from intrapaint.ui.input_fields.field_factory import create_control_widget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.fill_tool_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


PAINT_SECTION_TITLE = _tr('Paint')
REGION_SECTION_TITLE = _tr('Region')
GRADIENT_SECTION_TITLE = _tr('Gradient')
THRESHOLD_TOOLTIP = _tr('How closely a color must match the clicked color to be filled. 0 fills only exact matches. '
                        'Shared with the magic wand.')
GRADIENT_TOOLTIP = _tr('Fill with the gradient in the Gradient section instead of a solid color, stretched over the '
                       'filled area')
SAMPLE_MERGED_TOOLTIP = _tr('Fill based on the whole image instead of just the active layer. Shared with the '
                            'magic wand.')

# The Gradient section opens when its form is placed, and collapses to its header when the item is left out:
GRADIENT_ITEM = FitItem(1)


def build_threshold_field(cache: Cache, parent: Optional[QWidget] = None) -> SliderField:
    """Returns the Color threshold field that the Fill and Magic wand panels share, bound to
    `Cache.FILL_THRESHOLD`."""
    minimum, maximum, step = cache.get_range(Cache.FILL_THRESHOLD)
    assert minimum is not None and maximum is not None and step is not None
    field = SliderField(normalize_row_label(cache.get_label(Cache.FILL_THRESHOLD)),
                        cache.get(Cache.FILL_THRESHOLD), minimum, maximum, step=step, decimals=1, parent=parent)
    field.setToolTip(THRESHOLD_TOOLTIP)

    def _field_changed(value: int | float) -> None:
        if cache.get(Cache.FILL_THRESHOLD) != value:
            cache.set(Cache.FILL_THRESHOLD, value)

    field.valueChanged.connect(_field_changed)
    cache.connect(field, Cache.FILL_THRESHOLD, field.set_value)
    return field


def build_sample_merged_checkbox(cache: Cache) -> QCheckBox:
    """Returns the Sample merged checkbox that the Fill and Magic wand panels share."""
    checkbox = create_control_widget(cache, Cache.SAMPLE_MERGED)
    assert isinstance(checkbox, QCheckBox)
    checkbox.setToolTip(SAMPLE_MERGED_TOOLTIP)
    return checkbox


class FillToolPanel(FitToolPanel):
    """Control panel for the fill/paint bucket tool. A section the plan has no room for collapses, so
    `overflow_content` stays empty.

    Without a host that calls `set_fit_space`, the panel plans for its own size when resized.
    """

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        paint_row = build_paint_row(app_config, cache, key_config, Cache.LAST_BRUSH_COLOR,
                                    Cache.FILL_TOOL_BRUSH_PATTERN, self,
                                    Cache.FILL_TOOL_USE_GRADIENT)
        assert paint_row is not None
        # Keeps the Pattern dropdown's right edge level with the Color threshold slider's:
        paint_row.setMaximumWidth(NUMBER_FIELD_MAX_WIDTH)
        self._threshold_field = build_threshold_field(cache, self)
        sample_merged_checkbox = build_sample_merged_checkbox(cache)
        gradient_checkbox = create_control_widget(cache, Cache.FILL_TOOL_USE_GRADIENT)
        assert isinstance(gradient_checkbox, QCheckBox)
        gradient_checkbox.setToolTip(GRADIENT_TOOLTIP)
        self._gradient_checkbox = gradient_checkbox
        self._gradient_editor = GradientEditor(app_config, cache, self)
        self._gradient_editor.setMaximumWidth(NUMBER_FIELD_MAX_WIDTH)
        self._gradient_section = tool_section(GRADIENT_SECTION_TITLE, self._gradient_editor)
        self._gradient_section.add_header_widget(GradientSwatch(cache))
        self._gradient_section.setVisible(cache.get(Cache.FILL_TOOL_USE_GRADIENT))
        self._gradient_summary_changed(cache.get(Cache.GRADIENT))
        cache.connect(self, Cache.GRADIENT, self._gradient_summary_changed)
        cache.connect(self, Cache.FILL_TOOL_USE_GRADIENT, self._use_gradient_changed)
        self._sections = (tool_section(PAINT_SECTION_TITLE, paint_row, build_selection_only_checkbox(cache),
                                       gradient_checkbox),
                          self._gradient_section,
                          tool_section(REGION_SECTION_TITLE, self._threshold_field, sample_merged_checkbox))
        for section in self._sections:
            self._layout.addWidget(section)
            self._packer.watch(section)
        self._layout.addStretch(1)
        self._add_popover_section(self._gradient_section)
        self._planner = FitPlanner([GRADIENT_ITEM], self._apply_fit, self._measure_fit, finish=self._plan_finished)

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        self._orientation = orientation
        (gradient_form,) = placement
        self._gradient_section.set_forced_collapsed(gradient_form is None)
        # A collapsed section in a packed column is too narrow for a one-line summary:
        self._gradient_section.set_summary_below(orientation == Orientation.STRIP)
        self._arrange_box_sections(self._layout, self._sections, orientation)

    def _use_gradient_changed(self, use_gradient: bool) -> None:
        self._gradient_section.setVisible(use_gradient)
        self._refit()

    def _gradient_summary_changed(self, serialized: str) -> None:
        self._gradient_section.set_summary(gradient_summary(Gradient.deserialize(serialized)))

    @property
    def gradient_checkbox(self) -> QCheckBox:
        """The Gradient checkbox."""
        return self._gradient_checkbox

    @property
    def gradient_section(self) -> PanelSection:
        """The Gradient section, shown while the Gradient checkbox is checked."""
        return self._gradient_section

    @property
    def gradient_editor(self) -> GradientEditor:
        """The gradient editor, in the Gradient section."""
        return self._gradient_editor

    @property
    def threshold_field(self) -> SliderField:
        """The Color threshold field."""
        return self._threshold_field
