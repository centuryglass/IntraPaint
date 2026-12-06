"""The color picker as a panel that edits a config color: the header, then Wheel, Sliders, Recent and Saved sections.

The panel is a `intrapaint.ui.panel.tool_control_panels.fit_tool_panel.FitToolPanel`, planned by fit like the tool
panels:
- The header (swatch widget, hex field, screen pick button) always shows. A side panel puts it across the top, and a
  strip stacks it in the first column.
- Each section is optional. A plan opens each section that fits, in the order Wheel, Sliders, Recent, Saved, and
  collapses the rest to their summaries. A click on a collapsed section's header opens its body in a popover.
- A side panel stacks the sections. A strip packs them into columns (`intrapaint.ui.layout.column_packing`).
- Plans measure the ring at its minimum size. Once a plan is applied, the ring grows to the largest size that still
  fits, up to a strip column's width (`strip_section_max_width`), and the saved colors take the height left after that.
  A side panel's sections are no wider than a strip column either, so they don't stretch across a wide panel, and a
  ring narrower than that is centered in its section.

A `standalone` panel, the Color dock's, shows Wheel, Sliders and Saved as tabs in a side panel too small to open both
Wheel and Sliders, with Recent below them. The tabs are the `TABS_PRIORITY` planner item, after Wheel and Sliders in
fill order, so a plan uses them only when it can't open both and the tabs still fit. Its forms show each tab's icon
with its title, then the icon alone, with the title as its tooltip. Below that, the panel collapses sections as above,
so the tabs don't raise its minimum size. Every tab page has the largest page's minimum size, so switching tabs needs no
new plan.

The Tools panel hosts the panel as `FitContent`, inside its own inset and scroll area. The Color dock hosts a
standalone panel directly:
- The dock's area sets the orientation through `set_orientation`, and the panel plans for its own size.
- Its minimum size is the smallest plan's for that orientation, whatever it shows.
- It keeps its content off the dock's edges with the same inset as a `DockPanel`.
- Nothing scrolls, so it plans again whenever its content's minimum size changes outside a plan, such as when the
  recent colors wrap to another row or the screen picking message shows.
"""
from functools import partial
from typing import Optional

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QBoxLayout, QHBoxLayout, QLayout, QSizePolicy, QStyle, QTabBar, \
    QVBoxLayout, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config_from_key import config_for_key
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.ui.layout.dock_panel import QWIDGETSIZE_MAX, host_dock_panel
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

# How many more plans a panel planning for its own size makes for sizes it was given while planning:
MAX_RESIZED_PLANS = 3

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
    `standalone` panel is the Color dock's: it shows tabs when small, and keeps an inset from the dock's edges (see this
    module's docstring).
    """

    def __init__(self, app_config: AppConfig, cache: Cache, key_config: KeyConfig,
                 config_key: Optional[str] = 'last_brush_color', standalone: bool = False) -> None:
        super().__init__()
        self._app_config = app_config
        self._cache = cache
        swatch_widget = ColorPairWidget(app_config, cache, key_config) if config_key == Cache.LAST_BRUSH_COLOR else None
        self._parts = ColorPickerParts(app_config, cache, swatch_widget, section_controls=True, parent=self)
        parts = self._parts
        # The orientation the Color dock's area sets, or None to follow the panel's shape:
        self._dock_orientation: Optional[Orientation] = None
        # The ring's planned side, or None while plans measure it at its minimum:
        self._ring_side: Optional[int] = None
        # Minimum sizes of the smallest plan, by orientation, for a host that isn't a `DockPanel`:
        self._base_sizes: dict[Orientation, QSize] = {}
        self._base_sizes_stale = True
        self._section_popover: Optional[SectionPopover] = None
        self._measuring = False
        # The minimum size the latest plan for the panel's own size left, while it plans for its own size, and the
        # latest need that planned again outside a plan:
        self._planned_need: Optional[QSize] = None
        self._replanned_need: Optional[QSize] = None

        self._layout = _PanelLayout(QBoxLayout.Direction.TopToBottom, self)
        # The style supplies the inset, as it does a `DockPanel`'s, so it follows the font size and DPI:
        inset = self.style().pixelMetric(QStyle.PixelMetric.PM_LayoutLeftMargin, None, self) if standalone else 0
        self._layout.setContentsMargins(inset, inset, inset, inset)
        # A window's layout would set its minimum size to the arrangement's, in place of `minimumSizeHint`:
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
        # The Saved tab shows Save and Remove below the saved colors, while the section has them in its header:
        self._saved_tab_buttons = QWidget()
        self._saved_tab_buttons_layout = QHBoxLayout(self._saved_tab_buttons)
        self._saved_tab_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self._saved_tab_buttons.hide()
        saved_body: QWidget = parts.saved_colors_panel
        if standalone:
            saved_body = QWidget()
            saved_layout = QVBoxLayout(saved_body)
            saved_layout.setContentsMargins(0, 0, 0, 0)
            saved_layout.addWidget(parts.saved_colors_panel)
            saved_layout.addWidget(self._saved_tab_buttons)
            saved_layout.addStretch(1)
        self._saved_section = PanelSection(SAVED_SECTION_TITLE, saved_body)
        self._saved_section.add_header_widget(parts.saved_colors_panel.save_button)
        self._saved_section.add_header_widget(parts.saved_colors_panel.remove_button)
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
        self._measure_base_sizes()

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

    def set_orientation(self, orientation: Optional[Qt.Orientation]) -> None:
        """Arranges the panel for a dock area: vertical for a side panel, horizontal for a strip, or None to follow the
        panel's shape."""
        self._dock_orientation = None if orientation is None else (
            Orientation.SIDE if orientation == Qt.Orientation.Vertical else Orientation.STRIP)
        self.updateGeometry()
        self._plan_own_size(force=True)

    def fit_base_size(self, orientation: Orientation) -> QSize:
        """Returns the minimum size with every section collapsed and the ring at its smallest, and keeps that
        arrangement until the next `set_fit_space`."""
        self._ring_side = None
        return super().fit_base_size(orientation)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the smallest plan's minimum size outside a `DockPanel`, so a dock never shrinks the panel below
        what some plan fits, and the hint doesn't depend on what the panel shows. Inside one, the host plans from
        `fit_base_size`, and the hint is the arrangement's own.

        A plan's trial arrangements activate the layouts of shown ancestors, and a window's layout keeps the minimum it
        reads then, so the hint stays the smallest plan's while a plan runs too.
        """
        if not self._measuring and host_dock_panel(self) is None:
            if self._base_sizes_stale and not self._planning:
                self._measure_base_sizes()
                self._plan_own_size(force=True)
            return QSize(self._base_sizes[self._orientation])
        return super().minimumSizeHint()

    def hasHeightForWidth(self) -> bool:  # pylint: disable=invalid-name
        """The panel plans for the height it gets, so it doesn't ask for one through its swatch grids."""
        return False

    def heightForWidth(self, unused_width: int) -> int:  # pylint: disable=invalid-name
        """The panel has no height-for-width; see `hasHeightForWidth`."""
        return -1

    def changeEvent(self, event: Optional[QEvent]) -> None:  # pylint: disable=invalid-name
        """Forgets the smallest plans' sizes when a change to the style, font or language would change them.

        The panel gets the change before its children do, so `minimumSizeHint` measures them again when next read
        outside a plan, and reports the old sizes until then.
        """
        super().changeEvent(event)
        if event is not None and event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange,
                                                  QEvent.Type.LanguageChange):
            self._base_sizes_stale = True
            self.updateGeometry()

    def _measure_base_sizes(self) -> None:
        """Measures the smallest plan in each orientation. The next plan rearranges the panel."""
        assert self._planner is not None
        orientation_in_use = self._orientation
        self._planning = True
        try:
            for orientation in Orientation:
                self._ring_side = None
                self._base_sizes[orientation] = self._planner.base_size(orientation)
        finally:
            self._planning = False
            self._orientation = orientation_in_use
        self._base_sizes_stale = False

    def event(self, event: QEvent) -> bool:
        """Plans again when the content's minimum size changed outside a plan, while the panel plans for its own size.

        Only the content's own changes do that, such as the screen picking message showing, since a plan records the
        minimum size it leaves.
        """
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self._planned_need is not None and not self._planning \
                and self._plans_own_size():
            need = self._layout.totalMinimumSize()
            # Plans once for each new need, so a need that planning can't settle doesn't plan in a loop:
            if need not in (self._planned_need, self._replanned_need):
                self._replanned_need = need
                self._plan_own_size(force=True)
        return handled

    def _plans_own_size(self) -> bool:
        """Returns whether the panel plans for its own size, with no host giving it space."""
        return self._space is None and host_dock_panel(self) is None

    def _plan_own_size(self, force: bool = False) -> None:
        """Plans for the space the host gave the panel, or for its own size in the dock's orientation without a host.

        Without a host, the panel plans again for its new size if it was resized while planning. Trial placements
        activate the layouts of the panel's ancestors, which can apply a pending resize from the dock, and the resize
        event that delivers arrives while the plan runs, so it starts no plan of its own.
        """
        if self._planning or self._planner is None:
            return
        self._plan_once(force)
        if not self._plans_own_size():
            self._planned_need = None
            return
        for _ in range(MAX_RESIZED_PLANS):
            if self._planner.available == self.size():
                break
            self._plan_once(False)
        self._planned_need = self._measure_fit()

    def _plan_once(self, force: bool) -> None:
        if self._space is not None or self._dock_orientation is None:
            super()._plan_own_size(force)
            return
        self._planning = True
        try:
            self._planner.update(self._dock_orientation, self.size(), force)
        finally:
            self._planning = False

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
        elif not strip:
            for section in self._sections:
                self._cap_width(section)

    def _uses_tabs(self, orientation: Orientation, placement: Placement) -> bool:
        """Returns whether a placement shows tabs: in a side panel, with the tabs item placed, unless Wheel and
        Sliders both open."""
        if self._tab_bar is None or orientation != Orientation.SIDE or len(placement) <= TABS_INDEX:
            return False
        return placement[TABS_INDEX] is not None and (placement[0] is None or placement[1] is None)

    def _show_tabs(self, shown: bool) -> None:
        """Switches between tabs and sections: the section headers, where Save and Remove sit, and the sections' order,
        which puts Recent after the tab pages."""
        if shown == self._tabs_shown or self._tab_bar is None:
            return
        self._tabs_shown = shown
        self._tab_bar.setVisible(shown)
        buttons = (self._parts.saved_colors_panel.save_button, self._parts.saved_colors_panel.remove_button)
        for section in self._sections:
            section.set_header_visible(not shown)
        if shown:
            for button in buttons:
                self._saved_section.remove_header_widget(button)
                self._saved_tab_buttons_layout.addWidget(button)
                button.show()
        else:
            for button in buttons:
                self._saved_tab_buttons_layout.removeWidget(button)
                self._saved_section.add_header_widget(button)
            for page in self._tab_pages:
                page.setMinimumSize(0, 0)
                page.show()
        self._saved_tab_buttons.setVisible(shown)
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
        """Grows the ring into the room the plan leaves, and closes the section popover once the plan no longer
        collapses its section."""
        self._grow_ring(orientation)
        popover = self._section_popover
        section = None if popover is None else popover.section
        if section is not None and popover is not None and not section.is_collapsed():
            popover.close_section()

    def _grow_ring(self, orientation: Orientation) -> None:
        """Sets the ring to the largest side, up to `strip_section_max_width()`, at which the plan still fits the space
        it was made for. The content's minimum size grows with the ring, so the largest fitting side is found by
        bisection."""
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

    def _measure_fit(self) -> QSize:
        """Returns the arranged layout's minimum size, not the smallest plan's that `minimumSizeHint` reports."""
        self._measuring = True
        try:
            return fresh_minimum_size(self)
        finally:
            self._measuring = False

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
