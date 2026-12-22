"""The overflow button at the end of a dock rail, and its menu of the docks whose buttons the rail has no room for.

- A rail shows the button only while some of its dock buttons are hidden for lack of room (`DockRail.place`). The
  rail sizes and places it.
- The menu lists the hidden docks by tab group, and choosing one toggles it as its rail button would.
- The button shows a hidden dock's badge, preferring a caution badge, so a caution is never hidden with its button.
"""
from typing import Optional

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QIcon, QKeySequence, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QApplication, QMenu, QSizePolicy, QToolButton

from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.dock.panel_dock import PanelDock
from intrapaint.ui.dock.rail_style import draw_badge, draw_press_plate
from intrapaint.util.shared_constants import RESOURCES_DIR

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.dock.rail_overflow'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


OVERFLOW_TOOLTIP = _tr('More panels')

ICON_PATH_MORE = f'{RESOURCES_DIR}/icons/tabs/more.svg'


def overflow_badge_dock(docks: list[PanelDock]) -> Optional[PanelDock]:
    """Returns the dock whose badge the overflow button shows: the first with a caution badge, else the first with any
    badge, else None. Hidden docks show their badges, so a dock that is showing is skipped."""
    badged = [dock for dock in docks if not dock.is_showing and dock.badge_text != '']
    return next((dock for dock in badged if dock.badge_caution), badged[0] if len(badged) > 0 else None)


def build_overflow_menu(groups: list[list[PanelDock]], key_config: KeyConfig) -> QMenu:
    """Returns a menu with a checkable entry per dock, checked while it is showing, and a separator between groups.
    Choosing an entry toggles its dock (`PanelDock.toggle_from_key`)."""
    menu = QMenu()
    for idx, group in enumerate(groups):
        if idx > 0:
            menu.addSeparator()
        for dock in group:
            action = menu.addAction(dock.windowIcon(), dock.windowTitle())
            assert action is not None
            action.setCheckable(True)
            action.setChecked(dock.is_showing)
            key = dock.shortcut_config_key
            if key is not None:
                # Shown beside the entry, and active only while the menu has focus, so it doesn't compete with the
                # dock's own shortcut:
                action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
                action.setShortcuts([QKeySequence(binding) for binding in key_config.get(key) if binding])
            action.triggered.connect(lambda _checked=False, toggle=held_weakly(dock.toggle_from_key): toggle())
    return menu


class RailOverflowButton(QToolButton):
    """Opens the menu of a rail's hidden docks, and shows their most urgent badge."""

    def __init__(self, key_config: KeyConfig) -> None:
        super().__init__()
        self._key_config = ConfigRef(key_config)
        self._groups: list[list[PanelDock]] = []
        self._size = QSize()
        self._icon_size = 0
        self._edge = Qt.Edge.LeftEdge
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIcon(QIcon(ICON_PATH_MORE))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setToolTip(OVERFLOW_TOOLTIP)
        set_help_id(self, HelpIds.WINDOW_MAIN_RAIL_OVERFLOW)
        self.clicked.connect(self._show_menu)

    @property
    def groups(self) -> list[list[PanelDock]]:
        """Returns the hidden docks the menu lists, by tab group."""
        return [list(group) for group in self._groups]

    def set_docks(self, groups: list[list[PanelDock]]) -> None:
        """Sets the hidden docks the menu lists, by tab group, and updates the badge and tooltip."""
        self._groups = [list(group) for group in groups if len(group) > 0]
        badge_dock = overflow_badge_dock([dock for group in self._groups for dock in group])
        tooltip = OVERFLOW_TOOLTIP
        if badge_dock is not None and badge_dock.badge_tooltip != '':
            tooltip += '\n' + '\n'.join(dock.badge_tooltip for group in self._groups for dock in group
                                        if not dock.is_showing and dock.badge_tooltip != '')
        self.setToolTip(tooltip)
        self.update()

    def set_placement(self, size: QSize, icon_size: int, edge: Qt.Edge) -> None:
        """Sets the button's size, its icon's size, and the window edge its rail is on."""
        if size != self._size or icon_size != self._icon_size or edge != self._edge:
            self._size = QSize(size)
            self._icon_size = icon_size
            self._edge = edge
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the size the rail set."""
        return QSize(self._size)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns `sizeHint`."""
        return self.sizeHint()

    def build_menu(self) -> QMenu:
        """Returns a new menu of the hidden docks (`build_overflow_menu`)."""
        return build_overflow_menu(self._groups, self._key_config())

    def _show_menu(self) -> None:
        """Opens the menu beside the button, on the canvas side, and deletes it once it closes."""
        menu = self.build_menu()
        menu.setParent(self, menu.windowFlags())
        menu.aboutToHide.connect(menu.deleteLater)
        menu_size = menu.sizeHint()
        if self._edge == Qt.Edge.RightEdge:
            corner = self.rect().topRight() + QPoint(1, 0)
        elif self._edge == Qt.Edge.LeftEdge:
            corner = self.rect().topLeft() - QPoint(menu_size.width(), 0)
        elif self._edge == Qt.Edge.BottomEdge:
            corner = self.rect().bottomLeft() + QPoint(0, 1)
        else:
            corner = self.rect().topLeft() - QPoint(0, menu_size.height())
        menu.popup(self.mapToGlobal(corner))

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the plate while pressed or hovered, the icon centered, and the badge."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_press_plate(painter, self, self.isDown(), self.underMouse())
        icon_rect = QRect((self.width() - self._icon_size) // 2, (self.height() - self._icon_size) // 2,
                          self._icon_size, self._icon_size)
        self.icon().paint(painter, icon_rect)
        badge_dock = overflow_badge_dock([dock for group in self._groups for dock in group])
        if badge_dock is not None:
            draw_badge(painter, self, icon_rect, self.palette().color(QPalette.ColorRole.Highlight),
                       badge_dock.badge_text, badge_dock.badge_caution)
        painter.end()
