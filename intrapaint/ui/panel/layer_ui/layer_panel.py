"""The Layers panel: the selected-layer header (`LayerProperties`), the layer list (`LayerList`) and the action bar.

It is a `DockPanel`, so it shows as much as fits the space its dock reports:

- A side panel stacks the header over the list, and the list takes the spare height. A strip puts the header beside
  the list, so the list stays vertical in its own column. The action bar stays below as the footer.
- Required: the panel header, the eye, thumbnail and name of each row, the selection, opacity, mode and the lock
  toggles. Mode and opacity share a row when it fits across, and stack otherwise.
- The action bar takes the largest of `BAR_FORMS` that fits across the panel: icons with text labels, standard icons,
  or small icons. New layer, New group and Duplicate sit at its left, the moves and Merge down in the middle, and
  Delete alone at the right edge.
- Optional, placed first: the rows' meta line (`META_PRIORITY`). Then the large form (`LARGE_PRIORITY`): text labels
  on the toggles and, with the thumbnail size on Auto, large thumbnails. A fixed thumbnail size
  (`Cache.LAYER_THUMBNAIL_SIZE`) sets the rows' thumbnails whatever the form.
- A strip needs room to read the start of a layer name beside the header (`LayerList.set_readable_names`), and its
  columns stay at the left edge. A strip that would scroll more than a sliver sideways gives way to a side panel
  (`STRIP_SCROLL_LIMIT`).
- The panel header counts the layers under the root, or the selected layers while there are several. Duplicate and
  Delete act on every selected layer (`layer_selection_ops`), and the other buttons on the active layer. While the
  panel floats, its title bar shows the name and the
  count (the title note), so the header hides (`apply_header_form`).

All layer changes go through `ImageStack`.
"""
from dataclasses import dataclass
from typing import Any, Callable, Optional, Union

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_selection_ops import delete_selected_layers, duplicate_selected_layers, \
    merge_selected_layers
from intrapaint.ui.layout.dock_panel import QWIDGETSIZE_MAX, DockPanel
from intrapaint.ui.layout.panel_fit import (REQUIRED, strip_section_max_width, FitItem, Orientation, fresh_minimum_size,
                                            set_own_side_width)
from intrapaint.ui.panel.layer_ui.layer_list import LayerList
from intrapaint.ui.panel.layer_ui.layer_menu import delete_layers_text, duplicate_layers_text, merge_layers_text
from intrapaint.ui.panel.layer_ui.layer_properties import LayerProperties
from intrapaint.ui.panel.layer_ui.layer_row import LARGE_THUMBNAIL_SIZE, MEDIUM_THUMBNAIL_SIZE, SMALL_THUMBNAIL_SIZE
from intrapaint.ui.widget.shortcut_tooltip import set_shortcut_tooltip
from intrapaint.util.layout import add_layout
from intrapaint.util.shared_constants import APP_ICON_PATH, RESOURCES_DIR, SMALL_ICON_SIZE
from intrapaint.util.visual.palette_icon import palette_icon
from intrapaint.util.visual.key_hint_text import key_hint_text

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.layer_ui.layer_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


WINDOW_TITLE = _tr('Image Layers')
PANEL_TITLE = _tr('Layers')
ADD_BUTTON_TITLE = _tr('Add layer')
ADD_BUTTON_TOOLTIP = _tr('Create a new layer above the current active layer.')
ADD_GROUP_BUTTON_TITLE = _tr('Add layer group')
ADD_GROUP_BUTTON_TOOLTIP = _tr('Create a new layer group above the current active layer.')
DUPLICATE_BUTTON_TITLE = _tr('Duplicate layer')
DUPLICATE_BUTTON_TOOLTIP = _tr('Create a duplicate of the active layer above it.')
DUPLICATE_BUTTON_TOOLTIP_MULTIPLE = _tr('Create a duplicate of each selected layer above it.')
DELETE_BUTTON_TITLE = _tr('Delete layer')
DELETE_BUTTON_TOOLTIP = _tr('Delete the active layer.')
DELETE_BUTTON_TOOLTIP_MULTIPLE = _tr('Delete every selected layer.')
LAYER_UP_BUTTON_TITLE = _tr('Move layer up')
LAYER_UP_BUTTON_TOOLTIP = _tr('Move the active layer up.')
LAYER_DOWN_BUTTON_TITLE = _tr('Move layer down')
LAYER_DOWN_BUTTON_TOOLTIP = _tr('Move the active layer down.')
MERGE_DOWN_BUTTON_TITLE = _tr('Merge down')
MERGE_DOWN_BUTTON_TOOLTIP = _tr('Merge the active layer with the one below it.')
MERGE_DOWN_BUTTON_TOOLTIP_MULTIPLE = _tr('Merge the selected layers into one layer.')
# The action bar's button text in its labeled form:
ADD_BUTTON_LABEL = _tr('New')
ADD_GROUP_BUTTON_LABEL = _tr('Group')
DUPLICATE_BUTTON_LABEL = _tr('Duplicate')
LAYER_UP_BUTTON_LABEL = _tr('Up')
LAYER_DOWN_BUTTON_LABEL = _tr('Down')
MERGE_DOWN_BUTTON_LABEL = _tr('Merge')
DELETE_BUTTON_LABEL = _tr('Delete')
THUMBNAIL_SIZE_LABEL = _tr('Thumbnails:')
SELECT_PREVIOUS_LABEL = _tr('Select previous layer')
SELECT_NEXT_LABEL = _tr('Select next layer')

ICON_PATH_PANEL = f'{RESOURCES_DIR}/icons/tabs/layers.svg'
ICON_PATH_ADD_BUTTON = f'{RESOURCES_DIR}/icons/layer/plus_icon.svg'
ICON_PATH_DUPLICATE_BUTTON = f'{RESOURCES_DIR}/icons/layer/duplicate_icon.svg'
ICON_PATH_ADD_GROUP_BUTTON = f'{RESOURCES_DIR}/icons/layer/plus_group_icon.svg'
ICON_PATH_DELETE_BUTTON = f'{RESOURCES_DIR}/icons/layer/delete_icon.svg'
ICON_PATH_LAYER_UP_BUTTON = f'{RESOURCES_DIR}/icons/layer/up_icon.svg'
ICON_PATH_LAYER_DOWN_BUTTON = f'{RESOURCES_DIR}/icons/layer/down_icon.svg'
ICON_PATH_MERGE_BUTTON = f'{RESOURCES_DIR}/icons/layer/merge_icon.svg'

# Optional items, in fill order:
META_PRIORITY = 1
LARGE_PRIORITY = 2
# The largest share of a strip that may be out of view sideways, since a strip scrolled past the layer list shows only
# the header:
STRIP_SCROLL_LIMIT = 0.1
# Thumbnail sizes of the Cache.LAYER_THUMBNAIL_SIZE choices other than Auto:
THUMBNAIL_SIZE_AUTO = 'auto'
THUMBNAIL_SIZES = {'small': SMALL_THUMBNAIL_SIZE, 'medium': MEDIUM_THUMBNAIL_SIZE, 'large': LARGE_THUMBNAIL_SIZE}
# Forms of the mode and opacity row:
CONTROLS_ONE_ROW = 0
CONTROLS_STACKED = 1


def duplicate_button_title(selected_count: int) -> str:
    """Returns the Duplicate button's title for a number of selected layers."""
    return DUPLICATE_BUTTON_TITLE if selected_count <= 1 else duplicate_layers_text(selected_count)


def merge_button_title(selected_count: int) -> str:
    """Returns the Merge button's title for a number of selected layers."""
    return MERGE_DOWN_BUTTON_TITLE if selected_count <= 1 else merge_layers_text(selected_count)


def delete_button_title(selected_count: int) -> str:
    """Returns the Delete button's title for a number of selected layers."""
    return DELETE_BUTTON_TITLE if selected_count <= 1 else delete_layers_text(selected_count)


@dataclass(frozen=True)
class BarForm:
    """How the action bar's buttons look: their icon size, and whether they show text beside the icon."""
    icon_size: int
    labeled: bool = False


# The action bar's forms, largest first:
BAR_FORMS = (BarForm(SMALL_ICON_SIZE, labeled=True), BarForm(SMALL_ICON_SIZE), BarForm(22))


class LayerPanel(DockPanel):
    """Shows the image's layers, and edits the active layer. See the module docstring."""

    def __init__(self, image_stack: ImageStack, cache: Cache, key_config: KeyConfig,
                 parent: Optional[QWidget] = None) -> None:
        """Connects to the ImageStack and builds the panel."""
        self._image_stack = image_stack
        self._cache = ConfigRef(cache)
        self._key_config = key_config
        # Whether the large form applies, which sets the thumbnail size while it is on Auto:
        self._large_form = False
        # Whether the panel's dock floats, which hides the header:
        self._floating = False
        # The index in `BAR_FORMS` of the action bar's current form:
        self._bar_form = len(BAR_FORMS) - 1
        # The action bar's minimum width in its narrowest form, as of the latest time that form applied:
        self._narrow_bar_width = 0
        # The buttons whose title follows the selection, with their title function and tooltip refresher:
        self._tooltip_refreshers: list[tuple[QToolButton, Callable[[], str], Callable[[], None]]] = []
        super().__init__(PANEL_TITLE, QIcon(ICON_PATH_PANEL), parent=parent)
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.header.reset_button.hide()

        self._properties = LayerProperties(image_stack)
        self._layer_list = LayerList(image_stack, key_config)
        self._content = QWidget()
        # The layer list fills a side panel's width, under the selected layer's controls:
        set_own_side_width(self._content)
        self._content_layout = QGridLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.insertWidget(0, self._content, stretch=1)

        self._button_bar = QWidget()
        self._button_bar_layout = QHBoxLayout(self._button_bar)
        self._button_bar_layout.setSpacing(0)
        self._button_bar_layout.setContentsMargins(0, 0, 0, 0)
        self._add_button = self._create_button(ICON_PATH_ADD_BUTTON, ADD_BUTTON_TITLE, ADD_BUTTON_LABEL,
                                               ADD_BUTTON_TOOLTIP, image_stack.create_layer,
                                               KeyConfig.NEW_LAYER_SHORTCUT)
        self._add_group_button = self._create_button(ICON_PATH_ADD_GROUP_BUTTON, ADD_GROUP_BUTTON_TITLE,
                                                     ADD_GROUP_BUTTON_LABEL, ADD_GROUP_BUTTON_TOOLTIP,
                                                     image_stack.create_layer_group,
                                                     KeyConfig.NEW_LAYER_GROUP_SHORTCUT)
        self._duplicate_button = self._create_button(
            ICON_PATH_DUPLICATE_BUTTON, lambda: duplicate_button_title(image_stack.selected_layer_count),
            DUPLICATE_BUTTON_LABEL,
            lambda: (DUPLICATE_BUTTON_TOOLTIP if image_stack.selected_layer_count <= 1
                     else DUPLICATE_BUTTON_TOOLTIP_MULTIPLE),
            lambda: duplicate_selected_layers(image_stack), KeyConfig.COPY_LAYER_SHORTCUT)
        self._button_bar_layout.addStretch(1)
        self._move_up_button = self._create_button(ICON_PATH_LAYER_UP_BUTTON, LAYER_UP_BUTTON_TITLE,
                                                   LAYER_UP_BUTTON_LABEL, LAYER_UP_BUTTON_TOOLTIP, self._move_up,
                                                   KeyConfig.MOVE_LAYER_UP_SHORTCUT)
        self._move_down_button = self._create_button(ICON_PATH_LAYER_DOWN_BUTTON, LAYER_DOWN_BUTTON_TITLE,
                                                     LAYER_DOWN_BUTTON_LABEL, LAYER_DOWN_BUTTON_TOOLTIP,
                                                     self._move_down, KeyConfig.MOVE_LAYER_DOWN_SHORTCUT)
        self._merge_down_button = self._create_button(
            ICON_PATH_MERGE_BUTTON, lambda: merge_button_title(image_stack.selected_layer_count),
            MERGE_DOWN_BUTTON_LABEL,
            lambda: (MERGE_DOWN_BUTTON_TOOLTIP if image_stack.selected_layer_count <= 1
                     else MERGE_DOWN_BUTTON_TOOLTIP_MULTIPLE),
            lambda: merge_selected_layers(image_stack), KeyConfig.MERGE_LAYER_DOWN_SHORTCUT)
        self._button_bar_layout.addStretch(1)
        self._delete_button = self._create_button(
            ICON_PATH_DELETE_BUTTON, lambda: delete_button_title(image_stack.selected_layer_count), DELETE_BUTTON_LABEL,
            lambda: DELETE_BUTTON_TOOLTIP if image_stack.selected_layer_count <= 1 else DELETE_BUTTON_TOOLTIP_MULTIPLE,
            lambda: delete_selected_layers(image_stack), KeyConfig.DELETE_LAYER_SHORTCUT, signal=True)
        self._bar_buttons = [self._add_button, self._add_group_button, self._duplicate_button, self._move_up_button,
                             self._move_down_button, self._merge_down_button, self._delete_button]
        # Planning picks a larger form where there is room, so the panel starts with the one that needs the least:
        self._apply_bar_form(len(BAR_FORMS) - 1)
        # The bar spans the layer list above it, with Delete apart at its right end:
        set_own_side_width(self._button_bar)
        self.set_footer(self._button_bar)
        self._build_more_content()

        self.add_fit_item(FitItem(REQUIRED, 2), self._apply_controls_form)
        self.add_fit_item(FitItem(REQUIRED, len(BAR_FORMS), fit_width=True), self._apply_bar_form)
        self.add_fit_item(FitItem(META_PRIORITY), self._apply_meta_form)
        self.add_fit_item(FitItem(LARGE_PRIORITY), self._apply_large_form)
        self.set_strip_scroll_limit(STRIP_SCROLL_LIMIT)
        cache.connect(self, Cache.LAYER_THUMBNAIL_SIZE, self._thumbnail_size_change_slot)
        self._apply_thumbnail_size()

        self._active_layer: Optional[Layer] = None
        image_stack.active_layer_changed.connect(self._active_layer_change_slot)
        image_stack.layer_added.connect(self._layer_count_change_slot)
        image_stack.layer_removed.connect(self._layer_count_change_slot)
        image_stack.selected_layers_changed.connect(self._selection_change_slot)
        self._active_layer_change_slot(image_stack.active_layer)
        self._layer_count_change_slot()
        self.arrange(Orientation.SIDE)

    def _create_button(self, icon_path: str, title: Union[str, Callable[[], str]], label: str,
                       tooltip: Union[str, Callable[[], str]], action: Callable[..., Any], shortcut_key: str,
                       signal: bool = False) -> QToolButton:
        button = QToolButton()
        set_help_id(button, help_id_for_config_key(shortcut_key))
        refresh_tooltip = set_shortcut_tooltip(button, self._key_config, title, shortcut_key, description=tooltip)
        if not isinstance(title, str):
            self._tooltip_refreshers.append((button, title, refresh_tooltip))
        button.setContentsMargins(2, 2, 2, 2)
        button.setIcon(palette_icon(icon_path, signal=signal))
        button.setText(label)
        button.setAccessibleName(title if isinstance(title, str) else title())
        button.setIconSize(QSize(SMALL_ICON_SIZE, SMALL_ICON_SIZE))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        # The lambda drops the checked argument that `clicked` passes:
        button.clicked.connect(lambda: action())  # pylint: disable=unnecessary-lambda
        self._button_bar_layout.addWidget(button)
        return button

    def _move_up(self) -> None:
        self._image_stack.move_layer_by_offset(-1)

    def _move_down(self) -> None:
        self._image_stack.move_layer_by_offset(1)

    @property
    def properties(self) -> LayerProperties:
        """The selected-layer header."""
        return self._properties

    @property
    def layer_list(self) -> LayerList:
        """The image strip and layer rows."""
        return self._layer_list

    def start_rename(self) -> None:
        """Starts editing the active layer's name in its row, or in the image strip for the root."""
        self._layer_list.start_rename(self._image_stack.active_layer)

    # More popover:

    def _build_more_content(self) -> None:
        """Builds the More popover: the thumbnail size, selecting the previous or next layer, and the layer window."""
        self._more_content = QWidget()
        layout = QVBoxLayout(self._more_content)
        layout.setContentsMargins(0, 0, 0, 0)
        cache = self._cache()
        size_row = QHBoxLayout()
        add_layout(layout, size_row)
        size_row.addWidget(QLabel(THUMBNAIL_SIZE_LABEL))
        self._thumbnail_size_box = QComboBox()
        set_help_id(self._thumbnail_size_box, help_id_for_config_key(Cache.LAYER_THUMBNAIL_SIZE))
        for option in cache.get_options(Cache.LAYER_THUMBNAIL_SIZE):
            self._thumbnail_size_box.addItem(cache.get_option_display(Cache.LAYER_THUMBNAIL_SIZE, option), option)
        self._thumbnail_size_box.setCurrentIndex(cache.get_option_index(Cache.LAYER_THUMBNAIL_SIZE))
        self._thumbnail_size_box.activated.connect(self._thumbnail_size_chosen_slot)
        size_row.addWidget(self._thumbnail_size_box)
        self._select_previous_button = self._add_more_button(
            SELECT_PREVIOUS_LABEL, KeyConfig.SELECT_PREVIOUS_LAYER_SHORTCUT, lambda: self._select_offset(-1), layout)
        self._select_next_button = self._add_more_button(
            SELECT_NEXT_LABEL, KeyConfig.SELECT_NEXT_LAYER_SHORTCUT, lambda: self._select_offset(1), layout)

    def _add_more_button(self, text: str, key_config_key: str, action: Callable[[], None],
                         layout: QVBoxLayout) -> QPushButton:
        keys = self._key_config.get(key_config_key)
        button = QPushButton(f'{text} ({key_hint_text(keys)})' if len(keys) > 0 else text)
        set_help_id(button, help_id_for_config_key(key_config_key))
        button.setFlat(True)
        button.clicked.connect(self.header.popover.hide)
        button.clicked.connect(lambda: action())  # pylint: disable=unnecessary-lambda
        layout.addWidget(button)
        return button

    def _select_offset(self, offset: int) -> None:
        self._image_stack.offset_active_selection(offset)

    def _update_select_buttons(self) -> None:
        """Disables 'select previous' at the start of the layer list and 'select next' at its end."""
        active_layer = self._image_stack.active_layer
        self._select_previous_button.setEnabled(self._image_stack.prev_layer(active_layer) is not None)
        self._select_next_button.setEnabled(self._image_stack.next_layer(active_layer) is not None)

    def _thumbnail_size_chosen_slot(self, index: int) -> None:
        self._cache().set(Cache.LAYER_THUMBNAIL_SIZE, self._thumbnail_size_box.itemData(index))

    def more_content(self) -> Optional[QWidget]:
        """Returns the More popover, which the panel always has."""
        return self._more_content

    # Layout:

    def arrange(self, orientation: Orientation) -> None:
        """Puts the selected-layer header over the list in a side panel, and beside it in a strip."""
        super().arrange(orientation)
        layout = self._content_layout
        for widget in (self._properties, self._layer_list):
            layout.removeWidget(widget)
        for index in range(2):
            layout.setRowStretch(index, 0)
            layout.setColumnStretch(index, 0)
        if orientation == Orientation.SIDE:
            layout.addWidget(self._properties, 0, 0)
            layout.addWidget(self._layer_list, 1, 0)
            layout.setRowStretch(1, 1)
            self._properties.setMaximumWidth(QWIDGETSIZE_MAX)
            self._layer_list.setMaximumWidth(QWIDGETSIZE_MAX)
            self._content.setMaximumWidth(QWIDGETSIZE_MAX)
            self._layer_list.set_readable_names(False)
            layout.setAlignment(self._properties, Qt.AlignmentFlag(0))
        else:
            layout.addWidget(self._properties, 0, 0)
            layout.addWidget(self._layer_list, 0, 1)
            layout.setColumnStretch(1, 1)
            layout.setRowStretch(0, 1)
            self._properties.setMaximumWidth(strip_section_max_width())
            self._layer_list.setMaximumWidth(strip_section_max_width())
            # The columns end where their widgets' widths do, and the body's layout keeps them at its left edge:
            self._content.setMaximumWidth(2 * strip_section_max_width() + max(layout.horizontalSpacing(), 0))
            self._layer_list.set_readable_names(True)
            layout.setAlignment(self._properties, Qt.AlignmentFlag.AlignTop)
        self._properties.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def host_floating_changed(self, floating: bool) -> None:
        """Hides the header while the panel floats, since its title bar shows the name and the layer count."""
        if floating != self._floating:
            self._floating = floating
            self.refit()

    def apply_header_form(self, collapsed: bool) -> None:
        """Hides the header while the panel floats, and otherwise wherever `DockPanel` collapses it."""
        super().apply_header_form(collapsed or self._floating)

    def _apply_bar_form(self, form: Optional[int]) -> None:
        assert form is not None
        self._bar_form = form
        bar_form = BAR_FORMS[form]
        style = (Qt.ToolButtonStyle.ToolButtonTextBesideIcon if bar_form.labeled
                 else Qt.ToolButtonStyle.ToolButtonIconOnly)
        for button in self._bar_buttons:
            button.setIconSize(QSize(bar_form.icon_size, bar_form.icon_size))
            button.setToolButtonStyle(style)
        if form == len(BAR_FORMS) - 1:
            self._narrow_bar_width = fresh_minimum_size(self._button_bar).width()

    @property
    def button_bar_style(self) -> Qt.ToolButtonStyle:
        """Returns the tool button style the action bar's buttons have in its current form."""
        return self._add_button.toolButtonStyle()

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the minimum size, with the width the panel has when the action bar is in its narrowest form.

        The labeled bar forms are wider, so a minimum width that included the applied form would keep the dock from
        shrinking the panel, and the panel could never plan for the narrower size. The height stays as the applied
        form measures it, since the forms differ in height as well. Reading the hint changes no widget, since a
        change would post layout requests that repeat while the window is idle.
        """
        hint = super().minimumSizeHint()
        bar_width = self._button_bar.minimumSizeHint().width()
        # The width the rest of the panel needs, when it is wider than the bar in its narrowest form. The scrolled
        # content sits inside the body's margins, beside a side panel's vertical scroll bar:
        margins = self.content_margins()
        content_width = self._content.layout().minimumSize().width() + margins.left() + margins.right()
        if self.content_scrolls and self.orientation == Orientation.SIDE:
            content_width += self.scroll_bar_extent()
        other = max(content_width, self.header.minimumSizeHint().width(), self._narrow_bar_width)
        reduction = bar_width - other
        if reduction <= 0 or hint.width() < bar_width:
            return hint
        return QSize(hint.width() - reduction, hint.height())

    def _apply_controls_form(self, form: Optional[int]) -> None:
        self._properties.set_stacked(form == CONTROLS_STACKED)

    def _apply_meta_form(self, form: Optional[int]) -> None:
        self._layer_list.set_meta_shown(form is not None)

    def _apply_large_form(self, form: Optional[int]) -> None:
        self._large_form = form is not None
        self._properties.set_labeled(self._large_form)
        self._apply_thumbnail_size()

    def _apply_thumbnail_size(self) -> None:
        """Sets the rows' thumbnails to the chosen size, or on Auto to large while the large form applies."""
        choice = self._cache().get(Cache.LAYER_THUMBNAIL_SIZE)
        auto_size = LARGE_THUMBNAIL_SIZE if self._large_form else SMALL_THUMBNAIL_SIZE
        self._layer_list.set_thumbnail_size(THUMBNAIL_SIZES.get(choice, auto_size))

    def _thumbnail_size_change_slot(self, *_args) -> None:
        self._apply_thumbnail_size()
        if self.available_size is not None:
            self.refit()

    # Layer state:

    def _layer_count_change_slot(self, *_args) -> None:
        selected_count = self._image_stack.selected_layer_count
        if selected_count > 1:
            description = _tr('%n layer(s) selected', None, selected_count)
        else:
            description = _tr('%n layer(s)', None, len(self._image_stack.layer_stack.recursive_child_layers))
        self.header.set_description(description)
        self.set_title_note(description)
        self._update_select_buttons()
        # The list's minimum height follows its row count (`LayerList.minimumSizeHint`):
        if self.available_size is not None:
            self.refit()

    def _active_layer_change_slot(self, new_active_layer: Layer) -> None:
        if self._active_layer is not None:
            self._active_layer.lock_changed.disconnect(self._lock_change_slot)
        self._active_layer = new_active_layer
        new_active_layer.lock_changed.connect(self._lock_change_slot)
        for button in (self._move_up_button, self._move_down_button):
            button.setEnabled(new_active_layer != self._image_stack.layer_stack)
        self._lock_change_slot()
        self._update_select_buttons()

    def _selection_change_slot(self) -> None:
        for button, title, refresh_tooltip in self._tooltip_refreshers:
            refresh_tooltip()
            button.setAccessibleName(title())
        self._lock_change_slot()
        self._layer_count_change_slot()

    def _lock_change_slot(self, *_args) -> None:
        # The signal's arguments may describe a parent group's lock, so read the lock state from the layer instead.
        active_layer = self._image_stack.active_layer
        editable = not active_layer.locked and not active_layer.parent_locked
        # Merge and delete refuse a selection with any locked layer, so with several layers selected they are enabled
        # only while every one is editable:
        selected = self._image_stack.effective_selected_layers()
        selection_editable = all(not layer.locked and not layer.parent_locked for layer in selected)
        if len(selected) > 1:
            self._merge_down_button.setEnabled(selection_editable)
        else:
            self._merge_down_button.setEnabled(editable and active_layer != self._image_stack.layer_stack)
        self._delete_button.setEnabled(selection_editable and active_layer != self._image_stack.layer_stack)
