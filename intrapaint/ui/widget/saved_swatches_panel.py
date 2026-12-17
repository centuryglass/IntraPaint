"""A scrolling grid of saved swatches with Save and Remove icon buttons, shared by saved colors and gradients.

`SavedSwatchesPanel` shows a list kept in `AppConfig`, read and changed through the `SavedList` functions its owner
gives it, such as `color_controller`'s saved color functions. It holds what every such list shares: the grid's scroll
area, the Save and Remove buttons with their enabled states and tooltips, the buttons' direction, drops that save or
reorder, and the swatch context menu that removes a swatch. A subclass supplies the grid and the strings.
"""
from dataclasses import dataclass
from typing import Callable, Generic, Optional

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QMenu, QToolButton, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.config import ConfigRef
from intrapaint.ui.widget.swatch_grid import ItemT, SwatchGrid, SwatchScrollArea
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.palette_icon import palette_icon

ICON_PATH_SAVE = f'{RESOURCES_DIR}/icons/layer/plus_icon.svg'
ICON_PATH_REMOVE = f'{RESOURCES_DIR}/icons/layer/delete_icon.svg'
# Smaller than the usual icon buttons, so the pair fits beside one row of swatches:
BUTTON_ICON_SIZE = 16
# The `SavedSwatchesPanel._layout` row holding the swatches and buttons. Row 0 is free for a widget above them:
SWATCH_ROW = 1


@dataclass(frozen=True)
class SavedList(Generic[ItemT]):
    """The `AppConfig` key holding a saved list, and the functions that read and change it."""

    config_key: str
    items: Callable[[AppConfig], list[ItemT]]
    # Returns an item's index in the list, or -1 if it isn't saved:
    index: Callable[[AppConfig, ItemT], int]
    is_full: Callable[[AppConfig], bool]
    # Adds an item at the end:
    save: Callable[[AppConfig, ItemT], object]
    # Saves an item before an index, moving it there if it is already saved:
    insert: Callable[[AppConfig, ItemT, int], object]
    remove: Callable[[AppConfig, int], None]


@dataclass(frozen=True)
class SavedSwatchesText:
    """The translated strings a `SavedSwatchesPanel` shows. The labels are the buttons' accessible names."""

    grid_tooltip: str
    save_label: str
    save_tooltip: str
    save_full_tooltip: str
    remove_label: str
    remove_tooltip: str
    remove_action_label: str


class SavedSwatchesPanel(QWidget, Generic[ItemT]):
    """Saved swatches in a scrolling grid, with Save and Remove icon buttons beside it that act on the current item.

    The panel follows its `SavedList`'s config key, so every panel over the same list shows the same swatches. Save is
    enabled while the current item isn't saved and the list has room, and its tooltip says why it is disabled when the
    list is full. Remove is enabled while the current item is saved. Right-clicking a swatch offers to remove it, and
    an item dropped on the grid is saved at the drop point. The buttons sit side by side while every swatch fits in one
    row beside them, and stack once the swatches wrap (`buttons_stacked`).

    A subclass connects its grid's drop signal to `_insert_dropped`, and calls `_update_items` once it is set up. It
    may add widgets to `_layout`, a two-column grid, in the rows above and below `SWATCH_ROW`, and may extend
    `_update_items`, which runs again whenever the list changes.
    """

    def __init__(self, app_config: AppConfig, saved_list: SavedList[ItemT], grid: SwatchGrid[ItemT],
                 text: SavedSwatchesText, max_rows: int, min_rows: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._app_config = ConfigRef(app_config)
        self._saved_list = saved_list
        self._text = text
        self._current: Optional[ItemT] = None
        # The scroll area sits in the top layout: its size hint follows its height limits, and a nested layout would
        # keep the hint it cached before they changed.
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._grid = grid
        grid.setToolTip(text.grid_tooltip)
        grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        grid.customContextMenuRequested.connect(self._show_context_menu)
        self._scroll_area = SwatchScrollArea(grid, max_rows, min_rows)
        self._layout.addWidget(self._scroll_area, SWATCH_ROW, 0, alignment=Qt.AlignmentFlag.AlignTop)
        self._layout.setColumnStretch(0, 1)

        self._button_box = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._button_box.setContentsMargins(0, 0, 0, 0)
        self._button_box.setSpacing(0)
        self._layout.addLayout(self._button_box, SWATCH_ROW, 1, alignment=Qt.AlignmentFlag.AlignTop)
        self._save_button = self._icon_button(ICON_PATH_SAVE, text.save_label)
        self._save_button.clicked.connect(self._save_current)
        self._button_box.addWidget(self._save_button)
        self._remove_button = self._icon_button(ICON_PATH_REMOVE, text.remove_label, signal=True)
        self._remove_button.setToolTip(text.remove_tooltip)
        self._remove_button.clicked.connect(self._remove_current)
        self._button_box.addWidget(self._remove_button)
        app_config.connect(self, saved_list.config_key, lambda _: self._update_items())

    def _icon_button(self, icon_path: str, label: str, signal: bool = False) -> QToolButton:
        button = QToolButton(self)
        button.setIcon(palette_icon(icon_path, signal=signal))
        button.setIconSize(QSize(BUTTON_ICON_SIZE, BUTTON_ICON_SIZE))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setAccessibleName(label)
        return button

    @property
    def grid(self) -> SwatchGrid[ItemT]:
        """The saved swatches."""
        return self._grid

    @property
    def scroll_area(self) -> SwatchScrollArea:
        """The scroll area holding the grid."""
        return self._scroll_area

    @property
    def save_button(self) -> QToolButton:
        """The button that saves the current item."""
        return self._save_button

    @property
    def remove_button(self) -> QToolButton:
        """The button that removes the current item from the saved list."""
        return self._remove_button

    @property
    def buttons_stacked(self) -> bool:
        """Whether the Save and Remove buttons are stacked, which they are once the swatches wrap past one row."""
        return self._button_box.direction() == QBoxLayout.Direction.TopToBottom

    def _set_current(self, item: ItemT) -> None:
        """Sets the item the buttons save or remove, and highlights it if it is already saved."""
        self._current = item
        self._grid.set_current_key(self._grid.item_key(item))
        self._update_buttons()

    def _update_items(self) -> None:
        """Shows the saved list again, after it changed."""
        self._grid.set_items(self._saved_list.items(self._app_config()))
        self._update_buttons()
        self._update_button_direction()
        self._scroll_area.update_height_limits()

    def _update_buttons(self) -> None:
        app_config = self._app_config()
        is_saved = self._current is not None and self._saved_list.index(app_config, self._current) >= 0
        is_full = self._saved_list.is_full(app_config)
        self._save_button.setEnabled(self._current is not None and not is_saved and not is_full)
        self._save_button.setToolTip(self._text.save_full_tooltip if is_full and not is_saved
                                     else self._text.save_tooltip)
        self._remove_button.setEnabled(is_saved)

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Stacks or unstacks the buttons for the new width."""
        super().resizeEvent(event)
        self._update_button_direction()

    def _update_button_direction(self) -> None:
        """Puts the buttons side by side if every swatch fits in one row beside them, and stacks them otherwise.

        The check uses the grid's width beside side-by-side buttons, so it doesn't depend on the current direction.
        """
        buttons_width = self._save_button.sizeHint().width() + self._remove_button.sizeHint().width()
        spacing = self._layout.horizontalSpacing()
        grid_width = self.width() - buttons_width - spacing - self._scroll_area.frameWidth() * 2
        fits = len(self._grid.items()) <= self._grid.columns(max(grid_width, self._grid.SWATCH_WIDTH))
        direction = QBoxLayout.Direction.LeftToRight if fits else QBoxLayout.Direction.TopToBottom
        if direction != self._button_box.direction():
            self._button_box.setDirection(direction)
            # The layout placed the buttons before this handler ran, so they are placed again in the new direction:
            self._layout.activate()

    def _insert_dropped(self, item: ItemT, index: int) -> None:
        """Saves an item dropped on the grid before the index under the drop point."""
        self._saved_list.insert(self._app_config(), item, index)

    def _save_current(self, _checked: bool = False) -> None:
        if self._current is not None:
            self._saved_list.save(self._app_config(), self._current)

    def _remove_current(self, _checked: bool = False) -> None:
        if self._current is None:
            return
        index = self._saved_list.index(self._app_config(), self._current)
        if index >= 0:
            self._saved_list.remove(self._app_config(), index)

    def _show_context_menu(self, point: QPoint) -> None:
        index = self._grid.index_at(point)
        if index < 0:
            return
        menu = QMenu(self)
        remove_action = menu.addAction(self._text.remove_action_label)
        if menu.exec(self._grid.mapToGlobal(point)) == remove_action:
            self._saved_list.remove(self._app_config(), index)
