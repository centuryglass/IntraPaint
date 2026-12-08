"""The color picker panel (header, Wheel, Sliders, Recent and Saved sections), and the Color dock panel that hosts it.

The panel is a `intrapaint.ui.panel.tool_control_panels.fit_tool_panel.FitToolPanel`, planned by fit like the tool
panels:
- The header (swatch widget, hex field, screen pick button) always shows. A side panel puts it across the top, and a
  strip stacks it in the first column.
- Each section is optional. A plan opens each section that fits, in the order Wheel, Sliders, Recent, Saved, and
  collapses the rest to their summaries. A click on a collapsed section's header opens its body in a popover.
- The Saved section shows Save and Remove below its swatches, in every arrangement, so its header is no wider than
  its title and summary.
- A side panel stacks the sections. A strip packs them into columns (`intrapaint.ui.layout.column_packing`).
- Plans measure the ring at its minimum size. Once a plan is applied, the ring grows to the largest size that still
  fits, in a strip's columns as the plan packed them, up to a strip column's width (`strip_section_max_width`), and the
  saved colors take the height left after that.
  A side panel's sections are no wider than a strip column either, so they don't stretch across a wide panel, and a
  ring narrower than that is centered in its section.

A `standalone` panel, the Color dock's, shows Wheel, Sliders and Saved as tabs in a side panel too small to open both
Wheel and Sliders, with Recent below them. The tabs are the `TABS_PRIORITY` planner item, after Wheel and Sliders in
fill order, so a plan uses them only when it can't open both and the tabs still fit. Its forms show each tab's icon
with its title, then the icon alone, with the title as its tooltip. Below that, the panel collapses sections as above,
so the tabs don't raise its minimum size. Every tab page has the largest page's minimum size, so switching tabs needs no
new plan.

A `DockPanel` hosts the panel as `FitContent`: the Tools panel for the eyedropper's copy, and `ColorDockPanel` for the
Color dock's. The host picks the orientation and gives the panel its space. When the panel's own content changes its
minimum size outside a plan, such as when the recent colors wrap to another row or the screen picking message shows,
the panel asks its host to plan again.
"""
from contextlib import contextmanager
from functools import partial
from typing import Iterator, Optional

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QBoxLayout, QHBoxLayout, QLayout, QSizePolicy, QTabBar, \
    QVBoxLayout, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config_from_key import config_for_key
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.ui.layout.dock_panel import QWIDGETSIZE_MAX, DockPanel
from intrapaint.ui.layout.panel_fit import (FitItem, FitPlanner, Orientation, Placement, fresh_minimum_size,
                                     strip_section_max_width)
from intrapaint.ui.panel.tool_control_panels.fit_tool_panel import FitToolPanel
from intrapaint.ui.widget.color_pair_widget import ColorPairWidget
from intrapaint.ui.widget.color_picker import tab_icons
from intrapaint.ui.widget.color_picker.color_picker_parts import ColorPickerParts
from intrapaint.ui.widget.color_picker.okhsv_ring_square import MIN_SIZE as RING_MIN_SIZE
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.ui.widget.section_popover import SectionPopover

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.color_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


WHEEL_SECTION_TITLE = _tr('Wheel')
SLIDERS_SECTION_TITLE = _tr('Sliders')
RECENT_SECTION_TITLE = _tr('Recent')
SAVED_SECTION_TITLE = _tr('Saved')
WHEEL_SUMMARY = _tr('H {hue}, S {saturation}%, V {value}%')

# Each section's planner item, in fill order. A section left out of a plan collapses to its summary:
WHEEL_PRIORITY = 1
SLIDERS_PRIORITY = 2
TABS_PRIORITY = 3
RECENT_PRIORITY = 4
SAVED_PRIORITY = 5
# The tabs item's index in a placement, after one item per section:
TABS_INDEX = 4

# `Cache.COLOR_PANEL_TAB` values, in tab order:
TAB_KEYS = ('wheel', 'sliders', 'saved')
# The tabs item's form that shows titles. Its other form shows icons alone:
TABS_WITH_TITLES = 0


class _PanelLayout(QBoxLayout):
    """The panel's top layout. It reports no height-for-width, which a scroll area asks the layout for, not the panel
    (see `ColorControlPanel.hasHeightForWidth`)."""

    def hasHeightForWidth(self) -> bool:  # pylint: disable=invalid-name
        """The panel plans for the height it gets."""
        return False


class ColorControlPanel(FitToolPanel):
    """The color picker as a panel that edits a config color, planned by fit.

    Committed colors go to `color_controller.commit_color`. A panel editing the foreground color shows the
    foreground/background color pair in its header. No control is optional, so `overflow_content` stays empty. A
    `standalone` panel is the Color dock's, which shows tabs when small (see this module's docstring).
    """

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 config_key: Optional[str] = 'last_brush_color', standalone: bool = False) -> None:
        super().__init__()
        self._app_config = app_config
        self._cache = cache
        swatch_widget = ColorPairWidget(app_config, cache, key_config) if config_key == Cache.LAST_BRUSH_COLOR else None
        self._parts = ColorPickerParts(app_config, cache, swatch_widget, section_controls=True, parent=self)
        parts = self._parts
        # The ring's planned side, or None while plans measure it at its minimum:
        self._ring_side: Optional[int] = None
        self._section_popover: Optional[SectionPopover] = None
        # The minimum size the latest plan left, and the latest need that planned again outside a plan:
        self._planned_need: Optional[QSize] = None
        self._replanned_need: Optional[QSize] = None

        self._layout = _PanelLayout(QBoxLayout.Direction.TopToBottom, self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        # A window's layout would hold its minimum size at the current arrangement's, so a panel planning for its own
        # size couldn't shrink into a smaller arrangement:
        self._layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._layout.addWidget(parts.header)
        # The tab bar, or None unless `standalone`. It shows only while the panel shows tabs:
        self._tab_bar: Optional[QTabBar] = None
        self._tabs_shown = False
        if standalone:
            self._tab_bar = QTabBar()
            self._tab_bar.setUsesScrollButtons(False)
            self._tab_bar.setElideMode(Qt.TextElideMode.ElideNone)
            self._tab_bar.setExpanding(False)
            self._tab_bar.hide()
            self._layout.addWidget(self._tab_bar)
        section_holder = QWidget()
        self._section_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, section_holder)
        self._section_layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(section_holder, stretch=1)

        wheel_body = QWidget()
        self._wheel_layout = QHBoxLayout(wheel_body)
        self._wheel_layout.setContentsMargins(0, 0, 0, 0)
        self._wheel_layout.addWidget(parts.ring_square, alignment=Qt.AlignmentFlag.AlignLeft)
        self._wheel_section = PanelSection(WHEEL_SECTION_TITLE, wheel_body)
        self._sliders_section = PanelSection(SLIDERS_SECTION_TITLE, parts.slider_block)
        parts.slider_block.setMaximumWidth(strip_section_max_width())
        self._recent_section = PanelSection(RECENT_SECTION_TITLE, parts.recent_colors_row)
        saved_buttons = QWidget()
        saved_buttons_layout = QHBoxLayout(saved_buttons)
        saved_buttons_layout.setContentsMargins(0, 0, 0, 0)
        saved_buttons_layout.addWidget(parts.saved_colors_panel.save_button)
        saved_buttons_layout.addWidget(parts.saved_colors_panel.remove_button)
        saved_body = QWidget()
        saved_layout = QVBoxLayout(saved_body)
        saved_layout.setContentsMargins(0, 0, 0, 0)
        saved_layout.addWidget(parts.saved_colors_panel)
        saved_layout.addWidget(saved_buttons)
        saved_layout.addStretch(1)
        self._saved_section = PanelSection(SAVED_SECTION_TITLE, saved_body)
        self._sections = (self._wheel_section, self._sliders_section, self._recent_section, self._saved_section)
        self._tab_pages = (self._wheel_section, self._sliders_section, self._saved_section)
        if self._tab_bar is not None:
            for page, icon in zip(self._tab_pages, (tab_icons.wheel_icon(), tab_icons.sliders_icon(),
                                                    tab_icons.saved_icon())):
                self._tab_bar.addTab(icon, page.title)
            saved_tab = cache.get(Cache.COLOR_PANEL_TAB)
            self._tab_bar.setCurrentIndex(TAB_KEYS.index(saved_tab) if saved_tab in TAB_KEYS else 0)
            self._tab_bar.currentChanged.connect(self._tab_changed)
        for section in self._sections:
            self._section_layout.addWidget(section)
            self._packer.watch(section)
            section.forced_header_clicked.connect(partial(self._open_section_popover, section))
        self._section_layout.addStretch(1)

        parts.color_selected.connect(self._update_summaries)
        parts.slider_block.mode_changed.connect(self._update_summaries)
        parts.recent_colors_row.summary_changed.connect(self._recent_section.set_summary)
        parts.saved_colors_panel.summary_changed.connect(self._saved_section.set_summary)
        self._recent_section.set_summary(parts.recent_colors_row.summary())
        self._saved_section.set_summary(parts.saved_colors_panel.summary())
        self._update_summaries()

        items = [FitItem(priority) for priority in (WHEEL_PRIORITY, SLIDERS_PRIORITY, RECENT_PRIORITY, SAVED_PRIORITY)]
        if self._tab_bar is not None:
            items.append(FitItem(TABS_PRIORITY, form_count=2))
        self._planner = FitPlanner(items, self._apply_fit, self._measure_fit, prepare=self._prepare_fit,
                                   finish=self._plan_finished)
        self._planner.base_size(Orientation.SIDE)

        self._config_key = config_key
        if config_key is not None:
            config = config_for_key(config_key, app_config, cache)
            parts.set_current_color(config.get_color(config_key, Qt.GlobalColor.black))
            config.connect(self, config_key, self._apply_config_color)
            parts.color_selected.connect(self._update_config_color)
            parts.color_committed.connect(self._commit_color)

    @property
    def parts(self) -> ColorPickerParts:
        """The picker's parts, kept on one color."""
        return self._parts

    @property
    def sections(self) -> tuple[PanelSection, ...]:
        """The Wheel, Sliders, Recent and Saved sections, in order."""
        return self._sections

    @property
    def tab_bar(self) -> Optional[QTabBar]:
        """The Wheel, Sliders and Saved tabs, or None unless `standalone`."""
        return self._tab_bar

    @property
    def tabs_shown(self) -> bool:
        """Whether the latest plan shows tabs."""
        return self._tabs_shown

    @property
    def orientation(self) -> Orientation:
        """The orientation of the latest plan."""
        return self._orientation

    def selected_color(self) -> QColor:
        """Gets the current selected color."""
        return self._parts.selected_color()

    def set_current_color(self, color: QColor) -> None:
        """Sets the current selected color."""
        self._parts.set_current_color(color)

    # Planning:

    def fit_base_size(self, orientation: Orientation) -> QSize:
        """Returns the minimum size with every section collapsed and the ring at its smallest, and keeps that
        arrangement until the next `set_fit_space`."""
        self._ring_side = None
        with self._marked_planning():
            return super().fit_base_size(orientation)

    def set_fit_space(self, orientation: Orientation, size: QSize) -> None:
        """Plans for the space the host gives the panel."""
        with self._marked_planning():
            super().set_fit_space(orientation, size)

    @contextmanager
    def _marked_planning(self) -> Iterator[None]:
        """Marks the panel as planning, so layout changes the host's plan makes don't start another (see `event`)."""
        planning = self._planning
        self._planning = True
        try:
            yield
        finally:
            self._planning = planning

    def hasHeightForWidth(self) -> bool:  # pylint: disable=invalid-name
        """The panel plans for the height it gets, so it doesn't ask for one through its swatch grids."""
        return False

    def heightForWidth(self, unused_width: int) -> int:  # pylint: disable=invalid-name
        """The panel has no height-for-width; see `hasHeightForWidth`."""
        return -1

    def event(self, event: QEvent) -> bool:
        """Plans again, through the host if there is one, when the content's minimum size changed outside a plan.

        Only the content's own changes do that, such as the screen picking message showing, since each plan records
        the minimum size it leaves.
        """
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self._planned_need is not None and not self._planning:
            need = self._layout.totalMinimumSize()
            # Plans once for each new need, so a need that planning can't settle doesn't plan in a loop:
            if need not in (self._planned_need, self._replanned_need):
                self._replanned_need = need
                self._refit()
        return handled

    def _prepare_fit(self, _orientation: Orientation) -> None:
        """Measures trial plans with the ring at its smallest."""
        self._ring_side = None

    def _apply_fit(self, orientation: Orientation, placement: Placement) -> None:
        self._orientation = orientation
        strip = orientation == Orientation.STRIP
        self._layout.setDirection(QBoxLayout.Direction.LeftToRight if strip else QBoxLayout.Direction.TopToBottom)
        self._layout.setAlignment(self._parts.header, Qt.AlignmentFlag.AlignTop if strip else Qt.AlignmentFlag(0))
        self._parts.header.set_vertical(strip)
        ring = self._parts.ring_square
        # A side panel centers a ring narrower than the sections' cap over them; a strip column keeps it at the left:
        self._wheel_layout.setAlignment(ring, Qt.AlignmentFlag.AlignLeft if strip else Qt.AlignmentFlag.AlignHCenter)
        if self._ring_side is None:
            ring.setMinimumSize(RING_MIN_SIZE, RING_MIN_SIZE)
            ring.setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX)
            ring.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        else:
            ring.setFixedSize(self._ring_side, self._ring_side)
        tabs = self._uses_tabs(orientation, placement)
        if tabs:
            self._show_tab_titles(placement[TABS_INDEX] == TABS_WITH_TITLES)
        else:
            self._show_tabs(False)
        for section, form in zip(self._sections, placement):
            section.set_forced_collapsed(form is None and not tabs)
        self._arrange_box_sections(self._section_layout, self._sections, orientation)
        if tabs:
            self._show_tabs(True)
            self._fit_tab_pages()

    def _uses_tabs(self, orientation: Orientation, placement: Placement) -> bool:
        """Returns whether a placement shows tabs: in a side panel, with the tabs item placed, unless Wheel and
        Sliders both open."""
        if self._tab_bar is None or orientation != Orientation.SIDE or len(placement) <= TABS_INDEX:
            return False
        return placement[TABS_INDEX] is not None and (placement[0] is None or placement[1] is None)

    def _show_tabs(self, shown: bool) -> None:
        """Switches between tabs and sections: the section headers, and the sections' order, which puts Recent after
        the tab pages."""
        if shown == self._tabs_shown or self._tab_bar is None:
            return
        self._tabs_shown = shown
        self._tab_bar.setVisible(shown)
        for section in self._sections:
            section.set_header_visible(not shown)
        if not shown:
            for page in self._tab_pages:
                page.setMinimumSize(0, 0)
                page.show()
        self._take_items(self._section_layout)
        order = (self._wheel_section, self._sliders_section, self._saved_section, self._recent_section) if shown \
            else self._sections
        for section in order:
            self._section_layout.addWidget(section)
        self._section_layout.addStretch(1)

    def _show_tab_titles(self, shown: bool) -> None:
        """Shows each tab's title beside its icon, or the icon alone with the title as its tooltip."""
        assert self._tab_bar is not None
        for index, page in enumerate(self._tab_pages):
            self._tab_bar.setTabText(index, page.title if shown else '')
            self._tab_bar.setTabToolTip(index, '' if shown else page.title)

    def _fit_tab_pages(self) -> None:
        """Shows the selected tab's page, at the largest page's minimum size."""
        assert self._tab_bar is not None
        need = QSize(0, 0)
        for page in self._tab_pages:
            page.setMinimumSize(0, 0)
            need = need.expandedTo(fresh_minimum_size(page))
        selected = self._tab_pages[max(self._tab_bar.currentIndex(), 0)]
        for page in self._tab_pages:
            page.setVisible(page is selected)
        selected.setMinimumSize(need)

    def _tab_changed(self, index: int) -> None:
        if 0 <= index < len(TAB_KEYS):
            self._cache.set(Cache.COLOR_PANEL_TAB, TAB_KEYS[index])
        if self._tabs_shown:
            self._fit_tab_pages()

    def _plan_finished(self, orientation: Orientation) -> None:
        """Grows the ring into the room the plan leaves, closes the section popover once the plan no longer collapses
        its section, and records the minimum size the plan leaves (see `event`)."""
        self._grow_ring(orientation)
        popover = self._section_popover
        section = None if popover is None else popover.section
        if section is not None and popover is not None and not section.is_collapsed():
            popover.close_section()
        self._planned_need = self._measure_fit()

    def _grow_ring(self, orientation: Orientation) -> None:
        """Sets the ring to the largest side, up to `strip_section_max_width()`, at which the plan still fits the space
        it was made for. The content's minimum size grows with the ring, so the largest fitting side is found by
        bisection.

        A strip's sections stay in the columns the plan packed them into, so the need grows with the ring. Packed again
        at each trial side, a section could move to another column, and a side that fit one packing could be applied to
        another that it doesn't fit.
        """
        assert self._planner is not None
        space = self._planner.available
        placement = self._planner.placement
        if space is None or placement is None or self._wheel_section.is_collapsed():
            return

        def _fits(side: int) -> bool:
            self._ring_side = side
            self._apply_fit(orientation, placement)
            need = self._measure_fit()
            return need.width() <= space.width() and need.height() <= space.height()

        low, high = RING_MIN_SIZE, strip_section_max_width()
        with self._packer.holding_plan():
            if not _fits(low):
                self._ring_side = None
                self._apply_fit(orientation, placement)
                return
            while low < high:
                middle = (low + high + 1) // 2
                if _fits(middle):
                    low = middle
                else:
                    high = middle - 1
            if self._ring_side != low:
                _fits(low)

    def _open_section_popover(self, section: PanelSection) -> None:
        """Shows a collapsed section's body in a popover under its header."""
        if self._section_popover is None:
            self._section_popover = SectionPopover(self)
        self._section_popover.open_section(section)

    # Color:

    def _update_summaries(self, *_args) -> None:
        ring = self._parts.ring_square
        self._wheel_section.set_summary(WHEEL_SUMMARY.format(hue=round(ring.hue),
                                                             saturation=round(ring.saturation * 100),
                                                             value=round(ring.value * 100)))
        self._sliders_section.set_summary(self._parts.slider_block.summary())

    def _apply_config_color(self, color_str: str) -> None:
        self._parts.set_current_color(QColor(color_str))

    def _update_config_color(self, color: QColor) -> None:
        if self._config_key is not None:
            config = config_for_key(self._config_key, self._app_config, self._cache)
            config.set_color(self._config_key, color)

    def _commit_color(self, color: QColor) -> None:
        color_controller.commit_color(self._cache, color)


class ColorDockPanel(DockPanel):
    """The Color dock's panel: a `DockPanel` that hosts a `standalone` `ColorControlPanel` as `FitContent`.

    It picks the orientation from its size, and gives the color panel the space left inside its scrolled body. Its
    `PanelHeader` stays hidden: the dock's rail button names the dock, and the color panel's swatch row heads it.
    """

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig) -> None:
        super().__init__()
        self._color_panel = ColorControlPanel(app_config, cache, key_config, standalone=True)
        self._body_layout.insertWidget(0, self._color_panel, stretch=1)
        self.arrange(Orientation.SIDE)
        self.refit()

    @property
    def color_panel(self) -> ColorControlPanel:
        """The hosted color panel."""
        return self._color_panel

    def apply_header_form(self, collapsed: bool) -> None:
        """Keeps the header hidden in both orientations."""
        super().apply_header_form(True)

    def prepare_fit(self, orientation: Orientation) -> None:
        """Measures the color panel at its base size while the panel plans."""
        self._color_panel.fit_base_size(orientation)

    def fit_finished(self, orientation: Orientation) -> None:
        """Gives the color panel the space inside the body's margins, less the scroll bar while the content scrolls."""
        available = self.available_size if self.available_size is not None else self.size()
        margins = self.content_margins()
        width = available.width() - margins.left() - margins.right()
        height = available.height() - margins.top() - margins.bottom()
        if self.content_scrolls:
            if orientation == Orientation.SIDE:
                width -= self.scroll_bar_extent()
            else:
                height -= self.scroll_bar_extent()
        self._color_panel.set_fit_space(orientation, QSize(max(width, 0), max(height, 0)))
