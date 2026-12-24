"""
The primary image editing window: the canvas in the center, with every other panel in a `PanelDock` around it.

- Docks float, tabify and nest freely. Their arrangement is saved with `saveState` (`save_dock_state`) and restored
  once at startup with `restore_dock_state`. `__init__` lays out the first-run layout, which stays when nothing is
  saved or a restore fails. `apply_dock_state` applies a saved layout at any time, for named layouts
  (`intrapaint.ui.dock.saved_layouts`).
- Each tab group shows one dock at a time, and Qt's dock tab bars are never drawn (see
  `intrapaint.ui.dock.dock_groups`).
- `intrapaint.ui.dock.dock_registry` declares the docks, and `build_panels` fills them.
- Which docks the user removed (`PanelDock.set_removed`) is part of the layout: `removed_dock_state` and the
  `removed_state` arguments of `restore_dock_state` and `apply_dock_state` carry it beside the `saveState` text.
- The Tools, Image Generation and ControlNet docks always exist, so a restore can place them even before their
  generator provides content. A dock without content stays hidden (see `PanelDock.set_content`).
- Icon rails along the window edges (`DockRails`) hold each dock's button, the recent tools and Generate. Dragging a
  button moves its dock (`RailDrag`).
- Right-clicking a dock's title area or rail button opens its menu (`build_dock_menu`).
- Dropping local image files on the window emits `files_dropped`. The canvas viewer ignores drags that its scene
  doesn't accept, so they reach the window.
- While the generated image selector replaces the canvas, every dock and rail hides, and the layout from before comes
  back when it closes.
"""
import logging
import os
import sys
from functools import partial
from typing import Callable, Optional

from PySide6.QtCore import Qt, QPoint, QRect, QSize, QObject, QTimer, QEvent, Signal, QByteArray, QMimeData
from PySide6.QtGui import QContextMenuEvent, QIcon, QMouseEvent, QResizeEvent, QKeySequence, QCloseEvent, QImage, \
    QDragEnterEvent, QDropEvent, QAction, QMoveEvent, QScreen, QShowEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QApplication, QSizePolicy, QMenu, \
    QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.help_id import set_help_id
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.controller.image_generation.generation_session import GenerationSession
from intrapaint.ui.generated_image_selector import GeneratedImageSelector
from intrapaint.ui.graphics_items.toast_message import ToastMessageItem
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.modal.modal_utils import request_confirmation, show_error_dialog
from intrapaint.ui.panel.image_panel import ImagePanel

from intrapaint.controller.tool_controller import ToolController
from intrapaint.ui.widget.loading_widget import LoadingWidget
from intrapaint.ui.dock.dock_menu import build_dock_menu
from intrapaint.ui.dock.dock_placement import DockEdge, move_all_to_edge
from intrapaint.ui.dock.dock_rail import DockRails
from intrapaint.ui.dock.dock_groups import close_background_docks, hide_dock_tab_bars
from intrapaint.ui.dock.dock_registry import DOCK_SPECS, DockGroup, DockID, PanelContext
from intrapaint.ui.dock.dock_state import read_dock_groups
from intrapaint.ui.dock.default_layouts import select_default_layout_state
from intrapaint.ui.dock.floating_title_bar import FloatingTitleBar
from intrapaint.ui.dock.rail_drag import RailDrag
from intrapaint.ui.dock.panel_dock import PanelDock
from intrapaint.ui.window.window_geometry import capture_geometry
from intrapaint.util.application_state import (AppStateTracker, APP_STATE_LOADING, APP_STATE_NO_IMAGE,
                                               APP_STATE_EDITING, APP_STATE_SELECTION)
from intrapaint.util.visual.display_size import get_screen_size
from intrapaint.util.shared_constants import TIMELAPSE_MODE_FLAG, APP_ICON_PATH
from intrapaint.util.shared_text import GENERATE_ERROR_TITLE
from intrapaint.util.rich_text import rich_text_format
from intrapaint.util.validation import layout_debug
from intrapaint.util.visual.image_format_utils import IMAGE_READ_FORMATS

logger = logging.getLogger(__name__)

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.window.main_window'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


DEFAULT_LOADING_MESSAGE = _tr('Loading...')
TOAST_GENERATION_STOPPED_EMPTY = _tr('Generation stopped before any images were ready.')
TOAST_GENERATION_EMPTY = _tr('Generation finished without any images.')
TOAST_UNDO_HISTORY_TRIMMED = _tr('Oldest undo steps removed to stay under the undo memory limit.')

CLAMP_DELAY_MS = 50

TITLE_CONFIRM_REMOVE_PANEL = _tr('Remove panel?')
MESSAGE_CONFIRM_REMOVE_PANEL = _tr('Remove the {panel_name} panel from the window? You can add it back from Window >'
                                   ' Panels.')
BUTTON_TEXT_REMOVE_PANEL = _tr('Remove panel')

# A saved dock layout carries this version, and `restore_dock_state` rejects any other. Increase it when the docks
# change in a way an older layout can't describe. Increasing it invalidates every named layout in
# `intrapaint.ui.dock.saved_layouts` as well as the auto-saved one.
DOCK_STATE_VERSION = 2

# First-run dock sizes, across the dock area: width for a side area, height for a strip area.
DEFAULT_SIDE_DOCK_WIDTH = 340
DEFAULT_STRIP_DOCK_HEIGHT = 240

# The canvas never shrinks below this. Docks shrink toward their minimum sizes first, and the window's minimum size
# grows if they can't shrink enough. Opening a dock never closes another one to make room.
MIN_CANVAS_SIZE = QSize(320, 240)

# First-run share of a side area's height (or a strip area's width) that the upper dock group takes:
UPPER_GROUP_SHARE = 0.6


class MainWindow(QMainWindow):
    """Main user interface for inpainting."""

    generate_signal = Signal()
    files_dropped = Signal(list)  # Local file paths with a readable image extension.
    cancel_generation = Signal()
    previous_options_available = Signal(bool)
    full_screen_changed = Signal(bool)  # Emitted when the window enters or leaves full screen, however it happened.
    removed_docks_changed = Signal()  # Emitted when any dock is removed or added back.
    """Emitted when `can_restore_previous_options` changes."""

    def __init__(self, image_stack: ImageStack, app_state: AppStateTracker, hotkey_filter: HotkeyFilter,
                 app_config: AppConfig, cache: Cache, key_config: KeyConfig):
        """Builds the window around the canvas, with empty docks in the first-run layout.

        image_stack : ImageStack
            Image layers being edited.
        app_state : AppStateTracker
            Enables the canvas and docks by application state. The window sets it while generated images are shown.
        hotkey_filter : HotkeyFilter
            Handles the canvas, dock and generated image selector keys.
        app_config, cache, key_config : AppConfig, Cache, KeyConfig
            The configs the window and the widgets it builds read.
        """
        super().__init__()
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self._key_config = ConfigRef(key_config)
        self._app_state = app_state
        self._hotkey_filter = hotkey_filter
        self._was_full_screen = False
        # Called on every close request; returning False keeps the window open. None closes without asking.
        self.confirm_close: Optional[Callable[[], bool]] = None
        self.setWindowIcon(QIcon(APP_ICON_PATH))
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding))
        self.setMinimumSize(QSize(0, 0))
        # One coalesced re-clamp for every move, resize and display change:
        self._clamp_timer = QTimer(self)
        self._clamp_timer.setSingleShot(True)
        self._clamp_timer.setInterval(CLAMP_DELAY_MS)
        self._clamp_timer.timeout.connect(self._clamp_to_screen)
        self._watched_displays: set[QObject] = set()
        self._display_signals_connected = False

        if '--dev' in sys.argv:
            def _dbg_layout():
                layout_debug(self)
                return True
            hotkey_filter.register_keybinding('Debug_layout_dump', _dbg_layout, QKeySequence('Alt+U'))

        # Initialize UI/editing data model:
        self._image_stack = image_stack
        self._generation_session = GenerationSession(image_stack, app_state, cache, app_config)
        self._generation_session.generation_started.connect(self.show_generated_options)
        self._generation_session.image_ready.connect(self.load_sample_preview)
        self._generation_session.progress_changed.connect(self.set_loading_message)
        self._generation_session.generation_finished.connect(self._on_generation_finished)
        self._generation_session.generation_failed.connect(self._on_generation_failed)
        self._generation_session.generation_ended.connect(self._on_generation_ended)
        self._generation_session.stop_requested.connect(self.cancel_generation)
        self._image_selector: Optional[GeneratedImageSelector] = None
        self._toast_message: Optional[ToastMessageItem] = None
        self._previous_options_available = False
        image_stack.undo_stack.history_trimmed.connect(self._on_history_trimmed)

        # The central widget shows the canvas, or the generated image selector in its place:
        self._image_panel = ImagePanel(image_stack, hotkey_filter, app_config, cache, key_config,
                                       include_rulers=True)
        self._image_panel.setContentsMargins(1, 1, 1, 1)
        self._main_widget = self._image_panel
        self._central_widget = QStackedWidget(self)
        self._central_widget.setMinimumSize(MIN_CANVAS_SIZE)
        self._central_widget.addWidget(self._main_widget)
        self.setCentralWidget(self._central_widget)
        self._central_widget.setCurrentWidget(self._main_widget)
        # The dock layout from before the image selector opened, which `save_dock_state` saves while it shows:
        self._dock_state_before_selector: Optional[QByteArray] = None
        self._docks_open_before_selector: list[PanelDock] = []
        # The size of each open docked dock before the image selector hid it, for `_restore_dock_sizes`:
        self._dock_sizes_before_selector: dict[PanelDock, QSize] = {}

        # Loading indicator:
        self._is_loading = False
        self._loading_widget = LoadingWidget(app_config)
        screen_size = get_screen_size(self)
        if TIMELAPSE_MODE_FLAG in sys.argv:
            # Show spinner in a new window so timelapse footage isn't mostly loading screens:
            self._loading_widget.setGeometry(50, screen_size.height() - 350, 300, 300)
            self._loading_widget.show()
            self._loading_widget.paused = True
        else:
            self._loading_widget.setParent(self)
            self._loading_widget.setGeometry(self.frameGeometry())
            self._loading_widget.hide()

            def _show_spinner_when_busy(app_state: str) -> None:
                self.set_is_loading(app_state == APP_STATE_LOADING)
            self._app_state.signal().connect(_show_spinner_when_busy)

        # Docks:
        self.setDockNestingEnabled(True)
        hide_dock_tab_bars(self)
        # Top and bottom areas span the full window width:
        self.setCorner(Qt.Corner.TopLeftCorner, Qt.DockWidgetArea.TopDockWidgetArea)
        self.setCorner(Qt.Corner.TopRightCorner, Qt.DockWidgetArea.TopDockWidgetArea)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        # Every dock in `DOCK_SPECS` order, which `docks` follows:
        self._docks: dict[DockID, PanelDock] = {}
        for spec in DOCK_SPECS:
            self._docks[spec.dock_id] = PanelDock(spec.title, spec.dock_id, self, app_state, QIcon(spec.icon_path),
                                                  spec.toggle_key,
                                                  hotkey_filter if spec.toggle_key is not None else None)
            self._docks[spec.dock_id].removed_changed.connect(self.removed_docks_changed)
            # The dock's rail button copies its ID:
            set_help_id(self._docks[spec.dock_id], spec.help_id)
            set_help_id(self._docks[spec.dock_id].toggleViewAction(), spec.help_id)
        self._rails = DockRails(self, app_state, app_config, cache, key_config)
        self._rail_drag = RailDrag(self, self._rails, self._rails.sync)
        for dock in self.docks:
            button = self._rails.add_dock(dock)
            self._rail_drag.watch(button)
            # Looked up on each call, as the rail button's menu below is:
            show_menu = lambda menu_dock, pos: self._show_dock_menu(menu_dock, pos)  # pylint: disable=unnecessary-lambda,unnecessary-lambda-assignment
            dock.set_floating_title_bar(FloatingTitleBar(dock, show_menu, app_config, key_config))
            # The rail blocks context menus, so each button opens the dock menu itself:
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, rail_button=button: self._show_dock_menu(rail_button.dock, rail_button.mapToGlobal(pos)))
            notch = dock.notch
            notch.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            notch.customContextMenuRequested.connect(
                lambda pos, notch_dock=dock, notch_widget=notch: self._show_dock_menu(
                    notch_dock, notch_widget.mapToGlobal(pos)))
        self._rails.set_tools_dock(self.dock(DockID.TOOLS))
        self._rails.set_generation_dock(self.dock(DockID.GENERATION))
        self._rails.generate_button.clicked.connect(self.generate_signal)
        self.reset_dock_layout()

        self._app_state.set_enabled_states(self._image_panel, [APP_STATE_EDITING])
        self.resizeEvent(None)

    def dock(self, dock_id: DockID) -> PanelDock:
        """Returns the dock with an ID."""
        return self._docks[dock_id]

    def _group_docks(self, group: DockGroup) -> list[PanelDock]:
        return [self._docks[spec.dock_id] for spec in DOCK_SPECS if spec.group == group]

    @property
    def upper_docks(self) -> list[PanelDock]:
        """Returns the docks tabified in the upper group of the first-run layout, in tab order."""
        return self._group_docks(DockGroup.UPPER)

    @property
    def lower_docks(self) -> list[PanelDock]:
        """Returns the docks tabified in the lower group of the first-run layout, in tab order."""
        return self._group_docks(DockGroup.LOWER)

    @property
    def docks(self) -> list[PanelDock]:
        """Returns every dock, in `DOCK_SPECS` order."""
        return list(self._docks.values())

    def build_panels(self, context: PanelContext) -> None:
        """Fills each dock whose spec has a factory with the content it builds."""
        for spec in DOCK_SPECS:
            if spec.factory is not None:
                self._docks[spec.dock_id].set_content(spec.factory(context))

    def set_tool_controller(self, tool_controller: ToolController) -> None:
        """Shows the controller's recent tools in the rail of the Tools dock."""
        self._rails.set_tool_controller(tool_controller)

    @property
    def rail_drag(self) -> RailDrag:
        """Returns the handler for rail button drags."""
        return self._rail_drag

    @property
    def rails(self) -> DockRails:
        """Returns the icon rails along the window edges."""
        return self._rails

    def _show_navigation_dock(self) -> None:
        """Opens the Navigation dock in front of its group."""
        self.dock(DockID.NAVIGATION).set_open(True)

    @staticmethod
    def is_removable(dock_id: DockID) -> bool:
        """Returns whether the user can remove a dock."""
        return next(spec.removable for spec in DOCK_SPECS if spec.dock_id == dock_id)

    def set_dock_removed(self, dock_id: DockID, removed: bool) -> None:
        """Removes a dock from the layout or adds it back, closed (see `PanelDock.set_removed`).

        Raises
        ------
        ValueError
            If removing a dock whose spec isn't `removable`.
        """
        if removed and not self.is_removable(dock_id):
            raise ValueError(f'Dock {dock_id} cannot be removed')
        self._docks[dock_id].set_removed(removed)
        self._rails.sync()

    def remove_dock_after_confirmation(self, dock_id: DockID) -> bool:
        """Asks the user to confirm removing a dock, unless `AppConfig.CONFIRM_PANEL_REMOVAL` says not to, then
        removes it. Returns whether it was removed."""
        dock = self._docks[dock_id]
        message = rich_text_format(MESSAGE_CONFIRM_REMOVE_PANEL, panel_name=dock.windowTitle())
        if not request_confirmation(self, TITLE_CONFIRM_REMOVE_PANEL, message, AppConfig.CONFIRM_PANEL_REMOVAL,
                                    self._app_config(), confirm_label=BUTTON_TEXT_REMOVE_PANEL,
                                    remember_confirm_only=True):
            return False
        self.set_dock_removed(dock_id, True)
        return True

    def removed_dock_state(self) -> dict[str, bool]:
        """Returns whether each dock is removed, by object name, for the `removed_state` argument of
        `restore_dock_state` and `apply_dock_state`."""
        return {dock.objectName(): dock.is_removed for dock in self.docks}

    def _apply_removed_state(self, removed_state: Optional[dict[str, bool]]) -> None:
        """Removes or adds back each removable dock as `removed_state` says. A dock it doesn't name, or every dock
        with None, takes its spec's `removed_by_default`."""
        state = removed_state if removed_state is not None else {}
        for spec in DOCK_SPECS:
            removed = spec.removable and bool(state.get(spec.dock_id, spec.removed_by_default))
            self._docks[spec.dock_id].set_removed(removed)

    def dock_toggle_actions(self) -> list[QAction]:
        """Returns each dock's show/hide action, for the menu. An action is hidden while its dock has no content."""
        return [dock.toggleViewAction() for dock in self.docks]

    def move_all_docks_to_edge(self, edge: DockEdge) -> None:
        """Moves every dock that has content into one tab group along a window edge."""
        move_all_to_edge(self, self.docks, edge)
        self._rails.sync()

    def dock_menu(self, dock: PanelDock) -> QMenu:
        """Builds the context menu for a dock (see `build_dock_menu`).

        Its moves don't all emit `dockLocationChanged`, so the rails resync after any of its actions.
        """
        dock_id = DockID(dock.objectName())
        remove = (lambda: self.remove_dock_after_confirmation(dock_id)) if self.is_removable(dock_id) else None
        menu = build_dock_menu(self, dock, self.docks, remove=remove,
                               add_back=lambda: self.set_dock_removed(dock_id, False))
        for submenu in [menu, *menu.findChildren(QMenu)]:
            for action in submenu.actions():
                if action.menu() is None:
                    action.triggered.connect(lambda _checked=False: self._rails.sync())
        return menu

    def dock_at(self, widget: Optional[QWidget], global_pos: QPoint) -> Optional[PanelDock]:
        """Returns the dock whose title area is at a screen position, given the widget there."""
        while widget is not None and widget is not self:
            if isinstance(widget, PanelDock):
                content = widget.content
                if content is not None and widget.mapFromGlobal(global_pos).y() >= content.geometry().top():
                    return None
                return widget
            widget = widget.parentWidget()
        return None

    def _show_dock_menu(self, dock: PanelDock, global_pos: QPoint) -> None:
        """Shows a dock's menu at a screen position, then deletes it."""
        menu = self.dock_menu(dock)
        menu.exec(global_pos)
        menu.deleteLater()

    def contextMenuEvent(self, event: Optional[QContextMenuEvent]) -> None:  # pylint: disable=invalid-name
        """Shows the dock menu over a dock's title area, and Qt's own menu elsewhere."""
        if event is None:
            return
        dock = self.dock_at(QApplication.widgetAt(event.globalPos()), event.globalPos())
        if dock is None:
            super().contextMenuEvent(event)
            return
        self._show_dock_menu(dock, event.globalPos())

    def reset_dock_layout(self) -> None:
        """Puts every dock back in the default layout for the window's current size, removed only if its spec is
        `removed_by_default`.

        Picks one of the bundled layouts in `intrapaint.ui.dock.default_layouts` by width and height, using the
        window's own size once it has one (`isVisible`), or the screen it will open on before its first show. Falls back
        to `_reset_dock_layout_procedural` if the bundled layout can't be restored, which `DOCK_STATE_VERSION` changing
        can cause.
        """
        self.set_image_selector_visible(False)
        self._apply_removed_state(None)
        size = self.size() if self.isVisible() else get_screen_size(self)
        state = select_default_layout_state(size.width(), size.height())
        if self._restore_layout(QByteArray.fromBase64(state.encode())):
            self._rails.sync()
            return
        logger.warning('Could not apply the bundled default layout, using the procedural fallback layout')
        self._reset_dock_layout_procedural()

    def _reset_dock_layout_procedural(self) -> None:
        """Builds a first-run layout from scratch, used if a bundled default layout fails to restore.

        The upper docks (Tools, Image generation, ControlNet) are tabified in the right area, or in the bottom area on a
        screen taller than wide, with Tools open. The lower docks (Layers, Color, Navigation, History) are tabified in a
        second group under it, or beside it in the bottom area, with Layers open. The other docks are closed, and a dock
        is removed only if its spec is `removed_by_default`. Any dock can be dragged into either group.
        """
        self.set_image_selector_visible(False)
        self._apply_removed_state(None)
        screen_size = get_screen_size(self)
        portrait = screen_size.height() > screen_size.width()
        area = Qt.DockWidgetArea.BottomDockWidgetArea if portrait else Qt.DockWidgetArea.RightDockWidgetArea
        group_split = Qt.Orientation.Horizontal if portrait else Qt.Orientation.Vertical
        first_dock = self.upper_docks[0]
        first_lower_dock = self.lower_docks[0]
        # The upper group is placed first, then the lower group after it in the split direction. Without that
        # direction, or when splitting after tabifying, Qt merges the groups into one.
        with PanelDock.placing_docks():
            for dock in self.docks:
                dock.hide()
            for docks in (self.upper_docks, self.lower_docks):
                for dock in docks:
                    dock.setFloating(False)
                    self.addDockWidget(area, dock, group_split)
                for dock in docks[1:]:
                    self.tabifyDockWidget(docks[0], dock)
        group_docks = [first_dock, first_lower_dock]
        group_sizes = [UPPER_GROUP_SHARE, 1 - UPPER_GROUP_SHARE]
        if portrait:
            self.resizeDocks([first_dock], [DEFAULT_STRIP_DOCK_HEIGHT], Qt.Orientation.Vertical)
            self.resizeDocks(group_docks, [round(size * 1000) for size in group_sizes], Qt.Orientation.Horizontal)
        else:
            self.resizeDocks([first_dock], [DEFAULT_SIDE_DOCK_WIDTH], Qt.Orientation.Horizontal)
            self.resizeDocks(group_docks, [round(size * 1000) for size in group_sizes], Qt.Orientation.Vertical)
        for dock in self.docks:
            dock.set_open(dock in group_docks and not dock.is_removed)
        self._rails.sync()

    def save_dock_state(self) -> str:
        """Returns the dock layout as text for `restore_dock_state`, as it was before the image selector hid it."""
        state = self._dock_state_before_selector if self._dock_state_before_selector is not None \
            else self._save_state_with_waiting_docks()
        return state.toBase64().data().decode()

    def restore_dock_state(self, saved_state: str, removed_state: Optional[dict[str, bool]] = None) -> bool:
        """Restores a layout from `save_dock_state` and `removed_dock_state` at startup, returning whether it did.

        Call it once, after restoring the window geometry so docks are fitted to the restored window size. Empty,
        invalid or wrong-version text leaves the first-run layout from `__init__` in place, with `removed_state`
        applied. See `apply_dock_state` for later changes.
        """
        if saved_state == '':
            self._apply_removed_state(removed_state)
            self._rails.sync()
            return False
        if not self.apply_dock_state(saved_state, removed_state):
            self._apply_removed_state(removed_state)
            self._rails.sync()
            logger.warning('Could not restore the saved panel layout, using the default layout')
            return False
        return True

    def apply_dock_state(self, saved_state: str, removed_state: Optional[dict[str, bool]] = None) -> bool:
        """Applies a layout from `save_dock_state` and `removed_dock_state`, returning whether it did.

        A `removed_state` of None, as from a layout saved before docks could be removed, applies each spec's
        `removed_by_default`. Qt keeps docks inside the window and moves floating docks onto a current display. The
        window's geometry is unchanged. Empty, invalid or wrong-version text leaves the live layout unchanged.
        """
        if saved_state == '':
            return False
        # Closing the selector puts the docks back, so a rejected state leaves the layout from before the selector:
        self.set_image_selector_visible(False)
        # Applied first, so the restore opens a dock the layout adds back and closes one it removes:
        previous_removed_state = self.removed_dock_state()
        self._apply_removed_state(removed_state)
        if not self._restore_layout(QByteArray.fromBase64(saved_state.encode())):
            self._apply_removed_state(previous_removed_state)
            return False
        self._rails.sync()
        return True

    def _restore_layout(self, state: QByteArray) -> bool:
        """Restores a saved dock layout, hides docks without content, and closes each tab group's background docks.
        Returns whether the layout was restored."""
        with PanelDock.placing_docks():
            if not self.restoreState(state, DOCK_STATE_VERSION):
                return False
            self._place_unnamed_docks(state.data())
        for dock in self.docks:
            dock.sync_availability()
        close_background_docks(self, self.docks, state.data())
        return True

    def _place_unnamed_docks(self, state: bytes) -> None:
        """Closes each dock that a restored layout doesn't name, tabified behind the first placed dock of its
        `DockGroup`, or in the right area if that group has no placed dock.

        A dock added after a layout was saved, bundled layouts included, would otherwise stay wherever Qt left it.
        """
        groups = read_dock_groups(state)
        if groups is None:
            return
        named = {saved.name for group in groups for saved in group.docks}
        for spec in DOCK_SPECS:
            if spec.dock_id in named:
                continue
            dock = self._docks[spec.dock_id]
            anchor = next((self._docks[other.dock_id] for other in DOCK_SPECS
                           if other.group == spec.group and other.dock_id in named
                           and not self._docks[other.dock_id].isFloating()
                           and self.dockWidgetArea(self._docks[other.dock_id]) != Qt.DockWidgetArea.NoDockWidgetArea),
                          None)
            dock.setFloating(False)
            if anchor is None:
                self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            else:
                self.tabifyDockWidget(anchor, dock)
            dock.hide()

    def _save_state_with_waiting_docks(self) -> QByteArray:
        """Saves the dock layout with each empty dock that would open once filled shown, so it reopens after a restart
        even if its generator wasn't connected at exit."""
        waiting = [dock for dock in self.docks if not dock.is_available and not dock.is_removed
                   and dock.open_when_available]
        for dock in waiting:
            dock.show()
        state = self.saveState(DOCK_STATE_VERSION)
        for dock in waiting:
            dock.hide()
        return state

    @property
    def generation_session(self) -> GenerationSession:
        """The session that owns the generated image batches and runs generation."""
        return self._generation_session

    def _on_generation_finished(self) -> None:
        self.set_is_loading(False)

    def _on_generation_failed(self, err: BaseException) -> None:
        """Shows the error. `_on_generation_ended` closes the selection screen if no option arrived."""
        self.set_is_loading(False)
        show_error_dialog(self, GENERATE_ERROR_TITLE, err)

    def _on_generation_ended(self) -> None:
        """Lets the selection screen drop the placeholders no image arrived for, and closes it if none arrived.

        A failed run already reported its error. Any other run that produced nothing says so on the canvas.
        """
        if self._image_selector is None or not self.is_image_selector_visible():
            return
        if self._image_selector.finish_generation():
            return
        self.set_image_selector_visible(False)
        if not self._generation_session.failed:
            message = TOAST_GENERATION_STOPPED_EMPTY if self._generation_session.stopped else TOAST_GENERATION_EMPTY
            self._toast_message = ToastMessageItem(message, self._image_panel.image_viewer)

    def _on_history_trimmed(self, _removed_count: int) -> None:
        """Says on the canvas that the undo memory limit removed steps. A dialog would interrupt a held shortcut."""
        self._toast_message = ToastMessageItem(TOAST_UNDO_HISTORY_TRIMMED, self._image_panel.image_viewer)

    def is_image_selector_visible(self) -> bool:
        """Returns whether the generated image selection screen is showing."""
        return hasattr(self, '_image_selector') and self._central_widget.currentWidget() == self._image_selector

    def _ensure_image_selector(self) -> GeneratedImageSelector:
        """Returns the generated image selection screen, creating it on first use."""
        if self._image_selector is None:
            self._image_selector = GeneratedImageSelector(self._image_stack,
                                                          self._generation_session,
                                                          self._hotkey_filter,
                                                          held_weakly(partial(self.set_image_selector_visible, False)),
                                                          self._cache(), self._app_config(), self._key_config())
            self._image_selector.previous_options_available.connect(self._report_previous_options_available)
        return self._image_selector

    def set_image_selector_visible(self, visible: bool):
        """Shows or hides the generated image selection screen.

        Showing it displays whichever batch the selector holds. To pick the batch, call `show_generated_options` or
        `restore_previous_image_selection_options` instead.

        While it shows, docked docks are hidden so it fills the window, and open floating docks stay open but disabled,
        so the layout can't change under it. Hiding a floating dock would let a Wayland compositor re-place its window
        when it shows again, so neither path hides a floating dock or calls `restoreState`, which hides and re-shows
        every floating dock.
        """
        is_visible = self.is_image_selector_visible()
        if visible == is_visible:
            return
        if visible:
            selector = self._ensure_image_selector()
            self._app_state.set_app_state(APP_STATE_SELECTION)
            self._dock_state_before_selector = self._save_state_with_waiting_docks()
            self._docks_open_before_selector = [dock for dock in self.docks if not dock.isHidden()]
            self._dock_sizes_before_selector = {dock: dock.size() for dock in self._docks_open_before_selector
                                                if not dock.isFloating()}
            for dock in self._docks_open_before_selector:
                if dock.isFloating():
                    dock.setEnabled(False)
                else:
                    dock.hide()
            self._rails.set_suspended(True)
            self._central_widget.addWidget(selector)
            self._central_widget.setCurrentWidget(selector)
            self.installEventFilter(selector)
        else:
            assert self._image_selector is not None
            # Stores the batch for re-opening when the selector didn't close itself, as when a generation fails:
            self._image_selector.archive_current_options()
            self._app_state.set_app_state(APP_STATE_EDITING)
            self.removeEventFilter(self._image_selector)
            self._central_widget.setCurrentWidget(self._main_widget)
            self._central_widget.removeWidget(self._image_selector)
            self._rails.set_suspended(False)
            # Hidden docks keep their place, so showing them again brings the layout back without rebuilding it:
            for dock in self._docks_open_before_selector:
                dock.setEnabled(True)
                if dock.isHidden() and dock.is_available:
                    dock.show()
            self._restore_dock_sizes(self._dock_sizes_before_selector)
            self._dock_state_before_selector = None
            self._docks_open_before_selector = []
            self._dock_sizes_before_selector = {}
        self._report_previous_options_available()

    def _restore_dock_sizes(self, sizes: dict[PanelDock, QSize]) -> None:
        """Resizes each open docked dock among `sizes` to its size there.

        Qt forgets the splits between an area's docks while all of them are hidden, and keeps only the area's depth.
        """
        docks = [dock for dock in sizes if not dock.isHidden() and not dock.isFloating()]
        if len(docks) == 0:
            return
        self.resizeDocks(docks, [sizes[dock].width() for dock in docks], Qt.Orientation.Horizontal)
        self.resizeDocks(docks, [sizes[dock].height() for dock in docks], Qt.Orientation.Vertical)

    def show_generated_options(self, paste_mask: Optional[QImage] = None) -> None:
        """Shows the selection screen for a generation that is starting, with placeholders for the results.

        Inpainted results are clipped by paste_mask when applied, or by the selection if it is None.
        """
        self._ensure_image_selector().start_new_options(paste_mask)
        self.set_image_selector_visible(True)

    def can_restore_previous_options(self) -> bool:
        """Returns whether the selection screen is hidden and has a stored batch it can show again."""
        if self._image_selector is None:
            return False
        return not self.is_image_selector_visible() and self._image_selector.can_restore_previous()

    def restore_previous_image_selection_options(self) -> None:
        """Re-opens the selection screen showing the last batch of generated options."""
        # Batches are only stored in the selector, so it exists if one is stored:
        assert self._image_selector is not None
        self._image_selector.restore_previous_options()
        self.set_image_selector_visible(True)

    def _report_previous_options_available(self, _available: Optional[bool] = None) -> None:
        """Emits `previous_options_available` when `can_restore_previous_options` changes.

        `_available` is the selector's own value, which ignores whether the selection screen is showing.
        """
        available = self.can_restore_previous_options()
        if available != self._previous_options_available:
            self._previous_options_available = available
            self.previous_options_available.emit(available)

    def load_sample_preview(self, image: QImage, idx: int) -> None:
        """Adds an image to the generated image selection screen, or drops it if the screen is hidden.

        Closing the screen removes the batch's placeholders, so a result arriving after that has no slot to fill.
        """
        if self._image_selector is None:
            logger.error(f'Tried to load sample {idx} after sampleSelector was closed')
        elif not self.is_image_selector_visible():
            logger.info(f'Dropped sample {idx}: the selection screen closed before it arrived')
        else:
            self._image_selector.add_image_option(image, idx)

    def set_is_loading(self, is_loading: bool, message: Optional[str] = None) -> None:
        """Sets whether the loading spinner is shown, optionally setting loading spinner message text."""
        if is_loading:
            self._app_state.set_app_state(APP_STATE_LOADING)
            self._loading_widget.message = message if message is not None else DEFAULT_LOADING_MESSAGE
            # The selection screen shows its own loading state in each unfilled option:
            if TIMELAPSE_MODE_FLAG in sys.argv or not self.is_image_selector_visible():
                self._loading_widget.show()
                self._loading_widget.raise_()
        else:
            if self._app_state.app_state() == APP_STATE_LOADING:
                if self.is_image_selector_visible():
                    self._app_state.set_app_state(APP_STATE_SELECTION)
                elif self._image_stack.has_image:
                    self._app_state.set_app_state(APP_STATE_EDITING)
                else:
                    self._app_state.set_app_state(APP_STATE_NO_IMAGE)
            if TIMELAPSE_MODE_FLAG in sys.argv:
                self._loading_widget.paused = True
            else:
                self._loading_widget.hide()
        self._is_loading = is_loading
        self.update()

    def set_loading_message(self, message: str) -> None:
        """Sets the loading spinner message text, or the selection screen's progress text while it shows."""
        if self._image_selector is not None and self.is_image_selector_visible():
            self._image_selector.set_progress_text(message)
        if self._loading_widget.isVisible():
            self._loading_widget.message = message

    def _clamp_to_screen(self) -> None:
        """Shrinks the window, frame included, to the available size of the display it is on.

        `resize` sets the size inside the frame, so the frame's margins come off the target size. Each resize schedules
        another clamp, so a clamp that leaves the frame too large repeats forever.
        """
        screen_size = get_screen_size(self, False)
        if screen_size.isNull():
            return
        frame_size = self.frameGeometry().size()
        if frame_size.width() > screen_size.width() or frame_size.height() > screen_size.height():
            margin_width = frame_size.width() - self.width()
            margin_height = frame_size.height() - self.height()
            self.resize(min(self.width(), screen_size.width() - margin_width),
                        min(self.height(), screen_size.height() - margin_height))

    def _watch_displays(self) -> None:
        """Schedules a re-clamp when the window changes screens or a display's usable area changes."""
        window_handle = self.windowHandle()
        if window_handle is not None and window_handle not in self._watched_displays:
            self._watched_displays.add(window_handle)
            window_handle.screenChanged.connect(self._clamp_timer.start)
        for screen in QApplication.screens():
            if screen not in self._watched_displays:
                self._watched_displays.add(screen)
                screen.availableGeometryChanged.connect(self._clamp_timer.start)
        app = QApplication.instance()
        if app is not None and not self._display_signals_connected:
            self._display_signals_connected = True
            app.screenAdded.connect(self._on_screens_changed)
            app.screenRemoved.connect(self._on_screens_changed)

    def _on_screens_changed(self, unused_screen: Optional[QScreen] = None) -> None:
        self._watch_displays()
        self._clamp_timer.start()

    def showEvent(self, event: Optional[QShowEvent]) -> None:
        """Starts watching display changes once the window has a native handle."""
        super().showEvent(event)
        self._watch_displays()

    def changeEvent(self, event: Optional[QEvent]) -> None:  # pylint: disable=invalid-name
        """Reports full screen changes, including ones made by the window manager."""
        super().changeEvent(event)
        if event is not None and event.type() == QEvent.Type.WindowStateChange:
            full_screen = self.isFullScreen()
            if full_screen != self._was_full_screen:
                self._was_full_screen = full_screen
                self.full_screen_changed.emit(full_screen)

    def moveEvent(self, unused_event: Optional[QMoveEvent]) -> None:
        """Schedules a re-clamp as the window moves between displays."""
        if self.isVisible():
            self._clamp_timer.start()

    def resizeEvent(self, unused_event: Optional[QResizeEvent]) -> None:
        """Updates the loading indicator bounds and schedules a re-clamp."""
        if self.isVisible():
            self._clamp_timer.start()
        if hasattr(self, '_loading_widget') and TIMELAPSE_MODE_FLAG not in sys.argv:
            loading_widget_size = int(self.height() / 3)
            loading_bounds = QRect(self.width() // 2 - loading_widget_size // 2,
                                   self.height() // 2 - loading_widget_size // 2,
                                   loading_widget_size, loading_widget_size)
            self._loading_widget.setGeometry(loading_bounds)

    def mousePressEvent(self, event: Optional[QMouseEvent]) -> None:
        """Suppresses mouse events when the loading spinner is active."""
        if not self._is_loading:
            super().mousePressEvent(event)

    @staticmethod
    def _dropped_image_paths(mime_data: Optional[QMimeData]) -> list[str]:
        """Returns the local files in dropped data that have a supported image extension."""
        if mime_data is None or not mime_data.hasUrls():
            return []
        paths = [url.toLocalFile() for url in mime_data.urls() if url.isLocalFile()]
        return [path for path in paths if os.path.splitext(path)[1][1:].upper() in IMAGE_READ_FORMATS
                and os.path.isfile(path)]

    def dragEnterEvent(self, event: Optional[QDragEnterEvent]) -> None:
        """Accepts drags that carry at least one openable image file."""
        if event is not None and len(self._dropped_image_paths(event.mimeData())) > 0:
            event.acceptProposedAction()

    def dropEvent(self, event: Optional[QDropEvent]) -> None:
        """Reports the dropped image files through `files_dropped`."""
        if event is None:
            return
        paths = self._dropped_image_paths(event.mimeData())
        if len(paths) > 0:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)

    def closeEvent(self, event: Optional[QCloseEvent]) -> None:
        """Asks `confirm_close` for permission, then closes the application. Ignores the event if it declines."""
        if self.confirm_close is not None and not self.confirm_close():
            if event is not None:
                event.ignore()
            return
        self._cache().set(Cache.SAVED_MAIN_WINDOW_GEOMETRY, capture_geometry(self).to_json())
        self._cache().set(Cache.SAVED_MAIN_WINDOW_STATE, self.save_dock_state())
        self._cache().set(Cache.REMOVED_PANELS, self.removed_dock_state())
        QApplication.exit()

    def close_without_confirmation(self) -> None:
        """Closes the window and exits the application without consulting `confirm_close`."""
        confirm_close = self.confirm_close
        self.confirm_close = None
        try:
            self.close()
        finally:
            self.confirm_close = confirm_close

    @property
    def image_panel(self) -> ImagePanel:
        """Returns the window's ImagePanel."""
        return self._image_panel
