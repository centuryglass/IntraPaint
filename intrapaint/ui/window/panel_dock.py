"""A `QDockWidget` that hosts one main window panel and tells the panel where it is docked.

- A `DockPanel` gets the size it fills, which leaves out the dock's title bar, through `set_host_facts`, and picks
  its own orientation. Other content sizes itself.
- A tab group shows one dock at a time, and the edge rails act as its tabs. Opening a dock with `open_in_group`, its
  key, its toggle action or a mouse drop into a group closes the group's other docks and moves the dock to the front
  of the group's tab order. A dock in the background of a group is closed. `show` opens a dock without closing the
  others, so code opens docks with `open_in_group`.
- Code that moves an open dock out of its group calls `open_next_in_group` first, so the group stays open at its
  size with its next dock in front.
- A docked dock has no title bar; its rail button names it and moves it, and the notch in its upper-left corner
  (`DockNotch`) drags it. A floating dock shows the title bar set with `set_floating_title_bar`, or Qt's without one,
  and is dragged by it. `show_title_bar_for_drag` shows Qt's title bar while docked, so a rail button or notch drag can
  hand off to Qt's own dock drag (see `intrapaint.ui.window.qt_dock_drag`).
- The dock's owner can set a badge (`set_badge`), a short text its rail buttons draw while the dock is not showing. A
  caution badge marks settings that won't apply as set.
- A `DockPanel`'s title note (`DockPanel.set_title_note`) is the dock's `title_note`, which its floating title bar
  shows. The dock re-emits the panel's `title_note_changed`, and emits it when its content changes.
- The dock's key (`shortcut_config_key`) opens and focuses the dock, or closes it if it is already open.
- A dock with no content is hidden and its toggle action is hidden too. It remembers whether it was open, and opens
  again when content arrives, unless another dock in its group is open by then.
- A removed dock (`set_removed`) is unavailable like a dock with no content, but stays in the layout, closed, so
  adding it back returns it to its tab group. Opening it floats it until it closes, when it docks back, still removed.
  Docking it by hand adds it back.
- `QMainWindow.saveState` identifies docks by object name, so every dock needs a unique, permanent one. Renaming one
  drops its saved placement.
"""
from contextlib import contextmanager
from typing import Iterator, Optional
from weakref import ref

from PySide6.QtCore import QByteArray, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QResizeEvent
from PySide6.QtWidgets import QDockWidget, QMainWindow, QWidget

from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.ui.layout.dock_panel import DockPanel
from intrapaint.ui.window.dock_notch import DockNotch
from intrapaint.ui.window.dock_state import SavedGroup, move_dock_in_tab_group, read_dock_groups
from intrapaint.ui.window.floating_edge import FloatingEdge
from intrapaint.ui.window.qt_dock_drag import start_qt_dock_drag
from intrapaint.util.application_state import APP_STATE_SELECTION, AppStateTracker


class _NoTitleBar(QWidget):
    """The title bar of a docked dock: empty, so Qt draws none.

    `QDockWidget` adds its title bar's size hint to the dock's minimum size. A plain widget's invalid (-1, -1) hint
    would shrink that minimum below the content's, so the hint is zero.
    """

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns an empty size."""
        return QSize(0, 0)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns an empty size."""
        return QSize(0, 0)


class PanelDock(QDockWidget):
    """Hosts one panel, forwards orientation and size to it, and toggles it from a key.

    A dock with a `shortcut_config_key` registers it with `hotkey_filter`, which it then requires.
    """

    _drop_rule_pauses = 0

    badge_changed = Signal()
    removed_changed = Signal(bool)
    title_note_changed = Signal()
    # Emitted after the dock moves within its tab group's order, which Qt reports with no signal of its own:
    tab_order_changed = Signal()

    @property
    def _window(self) -> QMainWindow:
        # Held weakly, since the window holds this object:
        window = self._window_ref()
        assert window is not None, 'A dock outlived its window'
        return window

    def __init__(self, title: str, object_name: str, window: QMainWindow, app_state: AppStateTracker,
                 icon: Optional[QIcon] = None, shortcut_config_key: Optional[str] = None,
                 hotkey_filter: Optional[HotkeyFilter] = None) -> None:
        super().__init__(title, window)
        if shortcut_config_key is not None and hotkey_filter is None:
            raise ValueError(f'PanelDock {object_name} has a shortcut key but no hotkey filter')
        self._app_state = app_state
        self._window_ref = ref(window)
        self.setObjectName(object_name)
        if icon is not None:
            self.setWindowIcon(icon)
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self._shortcut_config_key = shortcut_config_key
        self._content: Optional[QWidget] = None
        self._open_when_available = True
        self._removed = False
        # Where the dock last floated while removed, so opening it again floats it there:
        self._removed_float_geometry: Optional[QRect] = None
        self._showing = False
        self._badge_text = ''
        self._badge_tooltip = ''
        self._badge_caution = False
        self._no_title_bar = _NoTitleBar()
        self._floating_title_bar: Optional[QWidget] = None
        self.setTitleBarWidget(self._no_title_bar)
        self._notch = DockNotch(self, self._start_notch_drag)
        self._notch.move(0, 0)
        self._notch.raise_()
        self._floating_edge = FloatingEdge(self)
        self._floating_edge.hide()
        self.toggleViewAction().setVisible(False)
        self.toggleViewAction().setIcon(self.windowIcon())
        self.visibilityChanged.connect(self._visibility_changed)
        self.dockLocationChanged.connect(self._update_host_facts)
        self.topLevelChanged.connect(self._update_host_facts)
        self.topLevelChanged.connect(self._top_level_changed)
        self.topLevelChanged.connect(self._update_title_bar)
        self.toggleViewAction().triggered.connect(self._toggle_action_triggered)
        if shortcut_config_key is not None:
            assert hotkey_filter is not None
            hotkey_filter.register_config_keybinding(f'PanelDock_{id(self)}_shortcut', self.toggle_from_key,
                                                     shortcut_config_key)

    @staticmethod
    @contextmanager
    def placing_docks() -> Iterator[None]:
        """Stops a dock that stops floating from closing its group's other docks, while code places docks.

        Docking a floating dock outside a mouse drop, as `restoreState`, `setFloating(False)` and the dock menu's moves
        do, would otherwise close docks the caller means to keep open.
        """
        PanelDock._drop_rule_pauses += 1
        try:
            yield
        finally:
            PanelDock._drop_rule_pauses -= 1

    @property
    def shortcut_config_key(self) -> Optional[str]:
        """The `KeyConfig` key that toggles the dock, if it has one."""
        return self._shortcut_config_key

    @property
    def content(self) -> Optional[QWidget]:
        """The hosted panel, or None if the dock has nothing to show."""
        return self._content

    @property
    def is_available(self) -> bool:
        """Whether the dock has content and isn't removed, so it has a rail button and a place in its tab group."""
        return self._content is not None and not self._removed

    @property
    def is_removed(self) -> bool:
        """Whether the user removed the dock from the layout (see `set_removed`)."""
        return self._removed

    def set_removed(self, removed: bool) -> None:
        """Removes the dock from the layout or adds it back, closed in either case.

        A removed dock stays in its tab group in `saveState`, closed, so adding it back returns it there. Removing the
        open dock of a group opens the group's next dock, and removing a floating dock docks it back first.
        """
        if removed == self._removed:
            return
        if removed:
            if self.isFloating():
                self._dock_back()
            elif not self.isHidden():
                self.open_next_in_group()
            self._removed = True
            self._open_when_available = False
            self.hide()
        else:
            self._removed = False
        self.toggleViewAction().setVisible(self.is_available)
        self.removed_changed.emit(removed)

    def _dock_back(self) -> None:
        """Closes a floating dock and returns it to the docked place Qt kept for it."""
        if self.isFloating():
            self._removed_float_geometry = self.geometry()
        with PanelDock.placing_docks():
            self.hide()
            self.setFloating(False)

    def _open_removed(self) -> None:
        """Opens a removed dock floating, where it last floated while removed or centered over the window."""
        if not self.isFloating():
            size = self.size().expandedTo(self.minimumSizeHint())
            with PanelDock.placing_docks():
                self.setFloating(True)
            geometry = self._removed_float_geometry
            if geometry is None:
                geometry = QRect(QPoint(), size)
                geometry.moveCenter(self._window.geometry().center())
            self.setGeometry(geometry)
        self.show()
        self.raise_()

    @property
    def is_showing(self) -> bool:
        """Whether the dock's content is on screen: open, in a shown window."""
        return self._showing

    @property
    def badge_text(self) -> str:
        """Short text the dock's rail buttons show as a badge while the dock is not showing, or '' for none."""
        return self._badge_text

    @property
    def badge_tooltip(self) -> str:
        """Tooltip line describing the badge, or '' for none."""
        return self._badge_tooltip

    @property
    def badge_caution(self) -> bool:
        """Whether the badge marks settings that won't apply as set, and takes the caution color."""
        return self._badge_caution

    def set_badge(self, text: str, tooltip: str = '', caution: bool = False) -> None:
        """Sets the badge text, its tooltip line and whether it is a caution badge. Empty text removes the badge."""
        if text != self._badge_text or tooltip != self._badge_tooltip or caution != self._badge_caution:
            self._badge_text = text
            self._badge_tooltip = tooltip
            self._badge_caution = caution
            self.badge_changed.emit()

    @property
    def title_note(self) -> str:
        """The content's title note (`DockPanel.title_note`), or '' for content that isn't a `DockPanel`."""
        return self._content.title_note if isinstance(self._content, DockPanel) else ''

    @property
    def open_when_available(self) -> bool:
        """Whether a dock with no content opens when content arrives."""
        return self._open_when_available

    def set_content(self, content: Optional[QWidget]) -> None:
        """Replaces the hosted panel. The old one is detached, not deleted. With None, the dock hides until content
        arrives, then reopens if it was open."""
        if content is self._content:
            return
        if self._content is not None:
            self._open_when_available = not self.isHidden()
            if isinstance(self._content, DockPanel):
                self._content.title_note_changed.disconnect(self.title_note_changed)
            self._content.hide()
            self._content.setParent(None)
        self._content = content
        if isinstance(content, DockPanel):
            content.title_note_changed.connect(self.title_note_changed)
        self.title_note_changed.emit()
        if content is None:
            self.toggleViewAction().setVisible(False)
            self.hide()
            return
        self.setWidget(content)
        content.show()
        self._notch.raise_()
        self._floating_edge.fit_parent()
        self.toggleViewAction().setVisible(self.is_available)
        if self._open_when_available and not self._removed:
            if any(not mate.isHidden() for mate in self.group_mates()):
                self._open_when_available = False
            else:
                self.show()
        self._update_host_facts()

    def _saved_group(self) -> Optional[SavedGroup]:
        """Returns this dock's tab group in the current layout, or None if it isn't in the layout."""
        groups = read_dock_groups(self._window.saveState().data())
        name = self.objectName()
        return next((group for group in groups or [] if any(dock.name == name for dock in group.docks)), None)

    def group(self) -> list['PanelDock']:
        """Returns the docks in this dock's tab group, this one included, open or closed, in tab order. A floating
        dock's group is itself alone, and floating docks are left out of other groups."""
        if self.isFloating():
            return [self]
        group = self._saved_group()
        if group is None:
            return [self]
        docks = {dock.objectName(): dock for dock in
                 self._window.findChildren(PanelDock, options=Qt.FindChildOption.FindDirectChildrenOnly)}
        members = [docks.get(saved.name) for saved in group.docks]
        return [dock for dock in members if dock is self or (dock is not None and not dock.isFloating())]

    def group_mates(self) -> list['PanelDock']:
        """Returns the other docks in this dock's tab group, open or closed, in tab order. A floating dock has none, and
        floating docks are left out."""
        return [dock for dock in self.group() if dock is not self]

    def open_in_group(self) -> None:
        """Opens the dock in front of its tab group, closes the group's other docks, and moves the dock to the front
        of the group's tab order. A removed dock opens floating instead, and docks back when it closes."""
        if self._removed:
            self._open_removed()
            return
        self.show()
        self.raise_()
        for mate in self.group_mates():
            mate.set_open(False)
        self._move_to_group_front()

    def open_next_in_group(self) -> Optional['PanelDock']:
        """Opens the first other dock with content in this dock's tab group, behind this one, if this dock is open and
        docked, and returns it. Call before moving an open dock out of its group, so the group keeps its place and
        size."""
        if self.isHidden() or self.isFloating():
            return None
        successor = next((mate for mate in self.group_mates() if mate.is_available), None)
        if successor is not None and successor.isHidden():
            successor.show()
            return successor
        return None

    def move_in_group(self, before: Optional['PanelDock']) -> bool:
        """Moves the dock within its tab group's order, just before another dock of the group, or to the group's end
        with None. Returns whether the order changed."""
        return self._move_before(None if before is None else before.objectName())

    def _move_before(self, before: Optional[str]) -> bool:
        state = self._window.saveState().data()
        moved = move_dock_in_tab_group(state, self.objectName(), before)
        if moved is None or moved == state:
            return False
        with PanelDock.placing_docks():
            self._window.restoreState(QByteArray(moved))
        self.tab_order_changed.emit()
        return True

    def _move_to_group_front(self) -> None:
        if self.isFloating():
            return
        group = self._saved_group()
        if group is not None and len(group.docks) > 1 and group.docks[0].name != self.objectName():
            self._move_before(group.docks[0].name)

    def sync_availability(self) -> None:
        """Hides the dock if it has no content, remembering whether it was open, and closes and docks it back if it is
        removed. Call after `restoreState`, which can show and float any dock."""
        if self._removed:
            if self.isFloating():
                self._dock_back()
            else:
                self.open_next_in_group()
                self.hide()
        elif self._content is None:
            self._open_when_available = not self.isHidden()
            self.hide()

    def set_open(self, is_open: bool) -> None:
        """Opens the dock in its group or closes it, or with no content sets whether it opens once content arrives."""
        if self._content is None:
            self._open_when_available = is_open and not self._removed
        elif is_open:
            self.open_in_group()
        else:
            self.hide()

    def toggle_from_key(self) -> bool:
        """Closes the dock if it is showing, or opens it in its group and focuses it. Returns whether the key was
        used. A removed dock opens floating (see `open_in_group`).

        The key is left unused while the generated image selector shows, so the selector receives it.
        """
        if self._content is None or self._app_state.app_state() == APP_STATE_SELECTION:
            return False
        if self._showing and not self.isHidden():
            self.hide()
            return True
        self.open_in_group()
        self.activateWindow()
        self._content.setFocus()
        return True

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:
        """Updates the content's orientation and size."""
        super().resizeEvent(event)
        self._notch.raise_()
        self._floating_edge.fit_parent()
        self._update_host_facts()

    def _start_notch_drag(self, global_pos: QPoint) -> None:
        start_qt_dock_drag(self._window, self, global_pos)

    @property
    def notch(self) -> DockNotch:
        """The corner triangle that drags the dock while it is docked."""
        return self._notch

    def show_title_bar_for_drag(self) -> None:
        """Shows Qt's title bar while docked, so a press on it starts Qt's dock drag. The bar hides again once the
        dock is docked, or with `restore_title_bar`."""
        self.setTitleBarWidget(None)

    def set_floating_title_bar(self, title_bar: Optional[QWidget]) -> None:
        """Sets the title bar shown while floating, or Qt's with None. Mouse events the bar ignores reach the dock,
        so pressing on its empty space drags the dock."""
        self._floating_title_bar = title_bar
        self.restore_title_bar()

    def restore_title_bar(self) -> None:
        """Shows the floating title bar while floating, and none while docked."""
        self._update_title_bar(self.isFloating())

    def _update_title_bar(self, floating: bool) -> None:
        wanted = self._floating_title_bar if floating else self._no_title_bar
        if self.titleBarWidget() is not wanted:
            self.setTitleBarWidget(wanted)
        self._notch.setVisible(not floating)
        self._notch.raise_()
        self._floating_edge.setVisible(floating)
        self._floating_edge.fit_parent()

    def _toggle_action_triggered(self, checked: bool) -> None:
        """Closes the group's other docks when the toggle action opens this one."""
        if checked and self._content is not None:
            self.open_in_group()

    def _top_level_changed(self, floating: bool) -> None:
        """Brings a dock dropped into a tab group to the front, as `open_in_group` does. A removed dock docked this
        way is added back.

        Qt is still placing the dock when it reports the change, so the tab order changes once control returns to
        the event loop.
        """
        if not floating and PanelDock._drop_rule_pauses == 0 and not self.isHidden():
            if self._removed:
                self.set_removed(False)
            for mate in self.group_mates():
                mate.set_open(False)
            QTimer.singleShot(0, self, self._move_dropped_dock_to_front)

    def _move_dropped_dock_to_front(self) -> None:
        if not self.isHidden():
            self._move_to_group_front()

    def _visibility_changed(self, visible: bool) -> None:
        self._showing = visible
        if not visible and self._removed and self.isFloating() and self.isHidden():
            self._dock_back()
        if visible:
            self._update_host_facts()

    def _update_host_facts(self, *_args) -> None:
        if isinstance(self._content, DockPanel):
            self._content.host_floating_changed(self.isFloating())
            self._content.set_host_facts(self._content.size())
