"""Saved and recent color swatches for the color picker.

`SavedColorsPanel` shows `AppConfig.SAVED_COLORS` as a `SavedSwatchesPanel`: a scrolling grid with icon buttons that
save or remove the current color, and a context menu that removes any swatch. A color dragged onto its grid is saved at
the drop point, which also reorders saved colors. The list holds at most `color_controller.MAX_SAVED_COLORS`.
`RecentColorsRow` shows `Cache.RECENT_COLORS`. Both follow their config key, so every picker shows the same lists.
A swatch click emits `color_clicked`, which the picker treats as a committed choice.
"""
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.controller import color_controller
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.widget.color_picker.color_swatch_grid import ColorSwatchGrid
from intrapaint.ui.widget.saved_swatches_panel import SWATCH_ROW, SavedList, SavedSwatchesPanel, SavedSwatchesText

# The saved colors scroll once they need more rows than MAX_VISIBLE_ROWS, and the layout may shrink the grid's visible
# area to MIN_VISIBLE_ROWS.
MAX_VISIBLE_ROWS = 6
MIN_VISIBLE_ROWS = 2

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.color_picker.saved_colors_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


SAVED_COLORS_LABEL = _tr('Saved colors ({count}/{max_count})')
SAVED_COLORS_SUMMARY = _tr('{count} of {max_count}')
SAVED_COLORS_TOOLTIP = _tr('Click a color to use it. Drag colors here to save them, or drag to reorder them. '
                           'Right-click a color to remove it.')
SAVE_BUTTON_LABEL = _tr('Save')
SAVE_BUTTON_TOOLTIP = _tr('Add the current color to the saved colors')
SAVE_BUTTON_FULL_TOOLTIP = _tr('The saved colors are full. Remove one to save another.')
REMOVE_BUTTON_LABEL = _tr('Remove')
REMOVE_BUTTON_TOOLTIP = _tr('Remove the current color from the saved colors')
REMOVE_ACTION_LABEL = _tr('Remove')
SAVED_COLORS_LIST = SavedList(AppConfig.SAVED_COLORS, color_controller.saved_colors, color_controller.saved_color_index,
                              color_controller.saved_colors_full, color_controller.save_color,
                              color_controller.insert_saved_color, color_controller.remove_saved_color)
SAVED_COLORS_TEXT = SavedSwatchesText(SAVED_COLORS_TOOLTIP, SAVE_BUTTON_LABEL, SAVE_BUTTON_TOOLTIP,
                                      SAVE_BUTTON_FULL_TOOLTIP, REMOVE_BUTTON_LABEL, REMOVE_BUTTON_TOOLTIP,
                                      REMOVE_ACTION_LABEL)
RECENT_COLORS_LABEL = _tr('Recent colors')
RECENT_COLORS_TOOLTIP = _tr('Colors you chose most recently, newest first. Click a color to use it again, or drag it '
                            'to the saved colors.')


class SavedColorsPanel(SavedSwatchesPanel[QColor]):
    """Saved color swatches in a scrolling grid, with icon buttons beside them that save or remove the current color.

    With `labeled` false, it leaves out its count label, for an owner that shows the count elsewhere, such as a section
    header. `summary_changed` carries the count text for that owner.
    """

    color_clicked = Signal(QColor)
    summary_changed = Signal(str)

    def __init__(self, app_config: AppConfig, parent: Optional[QWidget] = None, labeled: bool = True) -> None:
        grid = ColorSwatchGrid(accept_drops=True)
        super().__init__(app_config, SAVED_COLORS_LIST, grid, SAVED_COLORS_TEXT, MAX_VISIBLE_ROWS, MIN_VISIBLE_ROWS,
                         parent)
        set_help_id(self, help_id_for_config_key(AppConfig.SAVED_COLORS), covers_children=True)
        self._color_grid = grid
        grid.color_dropped.connect(self._insert_dropped)
        grid.color_clicked.connect(self.color_clicked)
        self._label = QLabel()
        self._label.setBuddy(grid)
        if labeled:
            self._layout.addWidget(self._label, 0, 0, 1, 2)
        self._layout.setRowStretch(SWATCH_ROW + 1, 1)
        self._set_current(QColor(Qt.GlobalColor.black))
        self._update_items()

    @property
    def grid(self) -> ColorSwatchGrid:
        """The saved color swatches."""
        return self._color_grid

    @property
    def label(self) -> QLabel:
        """The label above the grid, with the saved color count."""
        return self._label

    def summary(self) -> str:
        """Returns the saved color count, for a collapsed section's header."""
        return SAVED_COLORS_SUMMARY.format(count=len(self._color_grid.items()),
                                           max_count=color_controller.MAX_SAVED_COLORS)

    def set_color(self, color: QColor) -> None:
        """Sets the color the buttons save or remove, and highlights it if it is already saved."""
        self._set_current(QColor(color))

    def _update_items(self) -> None:
        super()._update_items()
        self._label.setText(SAVED_COLORS_LABEL.format(count=len(self._color_grid.items()),
                                                      max_count=color_controller.MAX_SAVED_COLORS))
        self.summary_changed.emit(self.summary())


class RecentColorsRow(QWidget):
    """Recent color swatches, newest first. With `labeled` false, it leaves out its label, for an owner that names
    it elsewhere. `summary_changed` carries the count text for that owner."""

    color_clicked = Signal(QColor)
    summary_changed = Signal(str)

    def __init__(self, cache: Cache, parent: Optional[QWidget] = None, labeled: bool = True) -> None:
        super().__init__(parent)
        self._cache = ConfigRef(cache)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._grid = ColorSwatchGrid(wrapped_minimum=True)
        self._grid.setToolTip(RECENT_COLORS_TOOLTIP)
        self._grid.color_clicked.connect(self.color_clicked)
        if labeled:
            label = QLabel(RECENT_COLORS_LABEL)
            layout.addWidget(label)
            label.setBuddy(self._grid)
        layout.addWidget(self._grid)
        self._update_colors()
        cache.connect(self, Cache.RECENT_COLORS, lambda _: self._update_colors())

    def _update_colors(self) -> None:
        self._grid.set_colors(color_controller.recent_colors(self._cache()))
        self.summary_changed.emit(self.summary())

    def summary(self) -> str:
        """Returns the recent color count, for a collapsed section's header."""
        return _tr('%n color(s)', None, len(color_controller.recent_colors(self._cache())))

    @property
    def grid(self) -> ColorSwatchGrid:
        """The recent color swatches."""
        return self._grid

    def set_color(self, color: QColor) -> None:
        """Highlights a color if it is in the list."""
        self._grid.set_current_color(color)
