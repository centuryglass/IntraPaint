"""Icon rails along the main window's edges, with one button per `PanelDock`, the recent tools and Generate.

- Each window edge has a `DockRail`, a non-movable `QToolBar`. A dock's button sits in the rail of the area the dock was
  last docked in, so it follows the dock between edges. An open floating dock's button is in its title bar instead
  (`FloatingTitleBar`), and returns to the rail of its last area when the dock closes.
- Side rails (left and right) are `SIDE_RAIL_WIDTH` wide, with an icon and keycap per button. Strip rails (top and
  bottom) show icon, name and keycap.
- The buttons act as the docks' tabs, in tab order. Clicking a button opens its dock in place of the open dock of its
  tab group, at the front of the group, or closes it if it is showing (`PanelDock.toggle_from_key`). A dock with no
  content has no button.
- A rail groups its buttons by tab group and lines each group up with its docks (see `DockRail`).
- A rail that is too short for its buttons first shrinks them, then hides the ones that don't fit behind an overflow
  button (`RailOverflowButton`). Its minimum length doesn't grow with the number of docks it holds (`DockRail`).
- The recent tools sit after the Tools dock's group, and Generate at the end of the Image Generation dock's rail. The
  recent tools fill only the space the other buttons leave, so they never raise the window's minimum size. Their
  maximum count is `AppConfig.TOOLBAR_TOOL_BUTTON_COUNT`.
"""
from functools import partial
from typing import Optional
from weakref import ref

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QPaintEvent, QPalette, QPen, QResizeEvent
from PySide6.QtWidgets import (QApplication, QFrame, QMainWindow, QPushButton, QSizePolicy, QStyle,
                               QStyleOptionButton, QStylePainter, QToolBar, QToolButton, QWidget)
from shiboken6 import isValid

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.tool_controller import ToolController
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import get_help_id, set_help_id
from intrapaint.ui.ink_style import set_primary_button
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.widget.shortcut_tooltip import set_shortcut_tooltip
from intrapaint.ui.dock.dock_groups import docked_groups
from intrapaint.ui.dock.panel_dock import PanelDock
from intrapaint.ui.dock.rail_overflow import RailOverflowButton
from intrapaint.ui.dock.rail_style import (BUTTON_MARGIN, PLATE_RADIUS, RAIL_SPACING, SIDE_RAIL_WIDTH, draw_badge,
                                           draw_press_plate, plate_rect)
from intrapaint.ui.dock.recent_tool_strip import RecentToolStrip
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING
from intrapaint.util.shared_constants import RESOURCES_DIR
from intrapaint.util.visual.key_hint_text import fitted_key_hint_labels, key_hint_labels
from intrapaint.util.visual.keycap import draw_keycap_row, keycap_font, keycap_row_size

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.dock.dock_rail'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GENERATE_BUTTON_TEXT = _tr('Generate')
GENERATE_BUTTON_TOOLTIP = _tr('Start image generation')

ICON_PATH_GENERATE = f'{RESOURCES_DIR}/icons/tabs/sparkle.svg'

SIDE_ICON_SIZE = 20
STRIP_ICON_SIZE = 18
STRIPE_WIDTH = 3
# Height of a side rail's button: icon, gap, and the keycap under it:
SIDE_BUTTON_ICON_TOP = 3
SIDE_BUTTON_GAP = 2
# Widest keycap row a side rail's button shows:
SIDE_KEYCAP_MAX_WIDTH = SIDE_RAIL_WIDTH - 2
STRIP_BUTTON_SPACING = 6
# Space between a strip button's plate edge and its icon, and between its keycap and the opposite edge:
STRIP_BUTTON_PADDING = 6
# Space between a rail's ends and its first and last items:
RAIL_MARGIN = 2
# Space before each dock group after a rail's first, with a rule across its middle:
RULE_SPACE = 7
RULE_WIDTH = 3
# Space between a rule's ends and the rail's sides:
RULE_INSET = 4


class _GenerateButton(QPushButton):
    """The rail's Generate button. In a side rail or a compact strip rail it shows only its icon, at a side rail's
    width. It keeps its text while icon-only, so its rail can measure both forms (`size_for`)."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self._icon_only = False

    @property
    def icon_only(self) -> bool:
        """Whether the button draws only its icon."""
        return self._icon_only

    @icon_only.setter
    def icon_only(self, icon_only: bool) -> None:
        if icon_only != self._icon_only:
            self._icon_only = icon_only
            self.updateGeometry()
            self.update()

    def size_for(self, icon_only: bool) -> QSize:
        """Returns the button's size icon-only, a square a side rail wide, or with its text."""
        if icon_only:
            return QSize(SIDE_RAIL_WIDTH - 2 * BUTTON_MARGIN, SIDE_ICON_SIZE + 2 * BUTTON_MARGIN + 2)
        return super().sizeHint()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns `size_for` the current form."""
        return self.size_for(self._icon_only)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns `sizeHint` while icon-only."""
        return self.sizeHint() if self._icon_only else super().minimumSizeHint()

    def paintEvent(self, event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the button as `QPushButton` does, without its text while icon-only."""
        if not self._icon_only:
            super().paintEvent(event)
            return
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


def toolbar_area_for(area: Qt.DockWidgetArea) -> Qt.ToolBarArea:
    """Returns the toolbar area on the same window edge as a dock area."""
    return {
        Qt.DockWidgetArea.LeftDockWidgetArea: Qt.ToolBarArea.LeftToolBarArea,
        Qt.DockWidgetArea.RightDockWidgetArea: Qt.ToolBarArea.RightToolBarArea,
        Qt.DockWidgetArea.TopDockWidgetArea: Qt.ToolBarArea.TopToolBarArea,
        Qt.DockWidgetArea.BottomDockWidgetArea: Qt.ToolBarArea.BottomToolBarArea,
    }[area]


class RailButton(QToolButton):
    """Shows one dock's icon, and its keycap or name, with a plate and a stripe on the canvas side while the dock is
    showing."""

    def __init__(self, dock: PanelDock, app_config: AppConfig, key_config: KeyConfig) -> None:
        super().__init__()
        self._dock_ref = ref(dock)
        self._app_config = ConfigRef(app_config)
        self._key_config = ConfigRef(key_config)
        self._side = True
        self._compact = False
        self._edge = Qt.Edge.LeftEdge
        self.setAutoRaise(True)
        self.setCheckable(True)
        self.setChecked(dock.is_showing)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIcon(dock.windowIcon())
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setToolTip('')
        self._refresh_tooltip = set_shortcut_tooltip(self, key_config, dock.windowTitle(),
                                                     dock.shortcut_config_key, held_weakly(self._tooltip_description))
        help_id = get_help_id(dock)
        if help_id is not None:
            set_help_id(self, help_id)
        dock.visibilityChanged.connect(self.setChecked)
        dock.visibilityChanged.connect(self._badge_changed)
        dock.badge_changed.connect(self._badge_changed)
        # A click only runs the dock's toggle, since the checked state follows the dock:
        self.clicked.connect(self._toggle_dock)
        app_config.connect(self, AppConfig.TAB_FONT_POINT_SIZE, self._font_changed)
        if dock.shortcut_config_key is not None:
            key_config.connect(self, dock.shortcut_config_key, self._font_changed)
        self.setFont(self._label_font())

    @property
    def _dock(self) -> PanelDock:
        # Held weakly, since the dock's floating title bar holds this button:
        dock = self._dock_ref()
        assert dock is not None, 'A rail button outlived its dock'
        return dock

    @property
    def dock(self) -> PanelDock:
        """Returns the dock this button toggles."""
        return self._dock

    @property
    def badge_text(self) -> str:
        """The dock's badge text while this button shows it: the dock is not showing and has a badge. Otherwise ''."""
        return '' if self._dock.is_showing else self._dock.badge_text

    def _tooltip_description(self) -> str:
        return self._dock.badge_tooltip if self.badge_text != '' else ''

    def _badge_changed(self, *_args) -> None:
        self._refresh_tooltip()
        self.update()

    def set_placement(self, side: bool, edge: Qt.Edge) -> None:
        """Sets whether the button is drawn for a side rail, and the window edge its rail is on."""
        if side != self._side or edge != self._edge:
            self._side = side
            self._edge = edge
            self.updateGeometry()
            self.update()

    @property
    def is_open(self) -> bool:
        """Whether the dock is the open dock of its docked tab group."""
        return not self._dock.isHidden() and not self._dock.isFloating()

    @property
    def compact(self) -> bool:
        """Whether the button leaves out its keycap in a side rail, or its name in a strip rail."""
        return self._compact

    def set_compact(self, compact: bool) -> None:
        """Sets whether the button leaves out its keycap in a side rail, or its name in a strip rail."""
        if compact != self._compact:
            self._compact = compact
            self.updateGeometry()
            self.update()

    def _toggle_dock(self) -> None:
        self._dock.toggle_from_key()
        self.setChecked(self._dock.is_showing)

    def _font_changed(self, *_args) -> None:
        self.setFont(self._label_font())
        self.updateGeometry()
        self.update()

    def _label_font(self) -> QFont:
        font = QFont(QApplication.font())
        font.setPointSize(self._app_config().get(AppConfig.TAB_FONT_POINT_SIZE))
        return font

    def _key_labels(self, compact: bool) -> list[str]:
        """Returns the keycap labels for the dock's binding. A side rail shortens them to fit its width, and shows none
        if even the shortest form doesn't fit, as `ToolButton` does. A compact side rail shows none."""
        key = self._dock.shortcut_config_key
        if key is None or (compact and self._side):
            return []
        if not self._side:
            return key_hint_labels(self._key_config().get(key))
        font = keycap_font(QApplication.font())
        labels = fitted_key_hint_labels(self._key_config().get(key), font, SIDE_KEYCAP_MAX_WIDTH)
        return labels if keycap_row_size(labels, font).width() <= SIDE_KEYCAP_MAX_WIDTH else []

    def _keycap_size(self, compact: bool) -> QSize:
        return keycap_row_size(self._key_labels(compact), keycap_font(QApplication.font()))

    def size_for(self, compact: bool) -> QSize:
        """Returns 32 px wide in a side rail, with room for the icon and the keycap under it unless compact. In a strip
        rail, returns room for the icon, the name unless compact, and the keycap in a row. A strip button is as tall
        either way."""
        key_size = self._keycap_size(compact)
        if self._side:
            height = SIDE_BUTTON_ICON_TOP + SIDE_ICON_SIZE + SIDE_BUTTON_GAP + key_size.height() + BUTTON_MARGIN
            return QSize(SIDE_RAIL_WIDTH, height)
        metrics = QFontMetrics(self.font())
        width = BUTTON_MARGIN * 2 + STRIP_BUTTON_PADDING * 2 + STRIP_ICON_SIZE
        if not compact:
            width += STRIP_BUTTON_SPACING + metrics.horizontalAdvance(self._dock.windowTitle())
        if key_size.width() > 0:
            width += STRIP_BUTTON_SPACING + key_size.width()
        return QSize(width, max(STRIP_ICON_SIZE, metrics.height(), key_size.height()) + 2 * BUTTON_MARGIN + 4)

    def sizeHint(self) -> QSize:
        """Returns `size_for` the button's current form."""
        return self.size_for(self._compact)

    def minimumSizeHint(self) -> QSize:
        """Returns `sizeHint`."""
        return self.sizeHint()

    def _stripe_rect(self) -> QRectF:
        bounds = QRectF(self.rect())
        if self._edge == Qt.Edge.LeftEdge:
            return QRectF(bounds.left(), bounds.top() + 2, STRIPE_WIDTH, bounds.height() - 4)
        if self._edge == Qt.Edge.RightEdge:
            return QRectF(bounds.right() - STRIPE_WIDTH + 1, bounds.top() + 2, STRIPE_WIDTH, bounds.height() - 4)
        if self._edge == Qt.Edge.TopEdge:
            return QRectF(bounds.left() + 2, bounds.top(), bounds.width() - 4, STRIPE_WIDTH)
        return QRectF(bounds.left() + 2, bounds.bottom() - STRIPE_WIDTH + 1, bounds.width() - 4, STRIPE_WIDTH)

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the plate and stripe if the dock is showing, then the icon and keycap, or icon, name and keycap. A
        compact button leaves out a side rail's keycap or a strip rail's name."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        highlight = palette.color(QPalette.ColorRole.Highlight)
        if self.isChecked():
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Shadow), 1))
            painter.setBrush(highlight)
            painter.drawRoundedRect(plate_rect(self), PLATE_RADIUS, PLATE_RADIUS)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(palette.color(QPalette.ColorRole.Shadow))
            painter.drawRect(self._stripe_rect())
        else:
            draw_press_plate(painter, self, self.isDown(), self.underMouse())
        key_labels = self._key_labels(self._compact)
        key_size = self._keycap_size(self._compact)
        if self._side:
            icon_rect = QRect((self.width() - SIDE_ICON_SIZE) // 2, SIDE_BUTTON_ICON_TOP, SIDE_ICON_SIZE,
                              SIDE_ICON_SIZE)
            self.icon().paint(painter, icon_rect)
            if len(key_labels) > 0:
                self._draw_keycaps(painter, QPointF((self.width() - key_size.width()) / 2,
                                                    icon_rect.bottom() + SIDE_BUTTON_GAP), key_labels)
        else:
            icon_rect = QRect(BUTTON_MARGIN + STRIP_BUTTON_PADDING, (self.height() - STRIP_ICON_SIZE) // 2,
                              STRIP_ICON_SIZE, STRIP_ICON_SIZE)
            self.icon().paint(painter, icon_rect)
            content_end = icon_rect.right() + 1
            if not self._compact:
                text_color = palette.color(QPalette.ColorRole.HighlightedText if self.isChecked()
                                           else QPalette.ColorRole.ButtonText)
                painter.setPen(text_color)
                painter.setFont(self.font())
                text_left = content_end + STRIP_BUTTON_SPACING
                text_width = QFontMetrics(self.font()).horizontalAdvance(self._dock.windowTitle())
                painter.drawText(QRect(text_left, 0, text_width, self.height()), Qt.AlignmentFlag.AlignVCenter,
                                 self._dock.windowTitle())
                content_end = text_left + text_width
            if len(key_labels) > 0:
                self._draw_keycaps(painter, QPointF(content_end + STRIP_BUTTON_SPACING,
                                                    (self.height() - key_size.height()) / 2), key_labels)
        draw_badge(painter, self, icon_rect, highlight, self.badge_text, self._dock.badge_caution)
        painter.end()

    def _draw_keycaps(self, painter: QPainter, top_left: QPointF, labels: list[str]) -> None:
        draw_keycap_row(painter, top_left, labels, keycap_font(QApplication.font()), self.palette())


class _RailRule(QFrame):
    """The rule at the start of each of a rail's dock groups after the first."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.HLine)
        self.setFrameShadow(QFrame.Shadow.Sunken)

    def set_side(self, side: bool) -> None:
        """Sets whether the rule is horizontal, between rows of a side rail, or vertical."""
        self.setFrameShape(QFrame.Shape.HLine if side else QFrame.Shape.VLine)


class _RailContent(QWidget):
    """The widget a rail holds, which its rail lays out along the rail (`DockRail.place`)."""

    @property
    def _rail(self) -> 'DockRail':
        # Held weakly, since the rail holds its content:
        rail = self._rail_ref()
        assert rail is not None, 'A rail content outlived its rail'
        return rail

    def __init__(self, rail: 'DockRail') -> None:
        super().__init__()
        self._rail_ref = ref(rail)

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns room for every button, rule and the maximum number of recent tools."""
        return self._rail.content_size(with_recent_tools=True)

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns room for every button and rule, without recent tools."""
        return self._rail.content_size(with_recent_tools=False)

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Places the rail's contents for the new length."""
        super().resizeEvent(event)
        self._rail.place()


class DockRail(QToolBar):
    """The rail along one window edge. It places its dock buttons by tab group, then its recent tools and Generate.

    - Each group's buttons start where the group's open dock starts along the rail, so a split area's groups line up
      with their docks. A rule marks the start of each group after the first.
    - A group with no open dock, or one whose start would overlap the group before it, follows the group before it.
      A group that would run past the rail's end moves back to end there. When the groups still don't fit, they are
      packed from the rail's start.
    - The recent tools fill the space between the Tools dock's group and the next group. Generate is at the rail's end.
    - A rail too short for its buttons fits them in the first of these forms that fits (`_fit`):
      1. Full size.
      2. Compact: side rail buttons leave out keycaps, strip rail buttons leave out names, and Generate shows only its
         icon.
      3. Overflow: compact, with the buttons that still don't fit hidden behind an overflow button before Generate.
         Each group's open dock keeps its button. Whole groups stay from the rail's start while they fit, then single
         buttons do.
    - The rail's minimum length is the overflow form's: Generate, the overflow button and each open dock's button. Its
      size hint is the full form's, so the window gives it full size whenever there is room.
    """

    @property
    def _window(self) -> QMainWindow:
        # Held weakly, since the window holds this object:
        window = self._window_ref()
        assert window is not None, 'A dock rail outlived its window'
        return window

    def __init__(self, window: QMainWindow, area: Qt.DockWidgetArea, object_name: str, key_config: KeyConfig) -> None:
        super().__init__(window)
        self.setObjectName(object_name)
        self._window_ref = ref(window)
        self._area = area
        self._side = area in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea)
        self.setMovable(False)
        self.setFloatable(False)
        self.setAllowedAreas(toolbar_area_for(area))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self._content = _RailContent(self)
        # The toolbar gives a widget more than its size hint only along the rail, and only if it expands there:
        self._content.setSizePolicy(QSizePolicy.Policy.Preferred if self._side else QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Expanding if self._side else QSizePolicy.Policy.Preferred)
        self._groups: list[list[RailButton]] = []
        self._rules: list[_RailRule] = []
        self._recent_strip: Optional[RecentToolStrip] = None
        self._recent_group = -1
        self._generate_button: Optional[_GenerateButton] = None
        self._overflow_button = RailOverflowButton(key_config)
        self._overflow_button.setParent(self._content)
        self._overflow_button.hide()
        self.addWidget(self._content)
        self.hide()

    @property
    def area(self) -> Qt.DockWidgetArea:
        """Returns the window edge the rail is on."""
        return self._area

    @property
    def is_side(self) -> bool:
        """Returns whether the rail runs along a left or right edge."""
        return self._side

    @property
    def buttons(self) -> list[RailButton]:
        """Returns the dock buttons in the rail, group by group."""
        return [button for group in self._groups for button in group]

    @property
    def groups(self) -> list[list[RailButton]]:
        """Returns the rail's dock buttons by tab group, in rail order."""
        return [list(group) for group in self._groups]

    @property
    def content(self) -> QWidget:
        """Returns the widget holding the rail's buttons, which positions along the rail are measured in."""
        return self._content

    @property
    def rules(self) -> list[QFrame]:
        """Returns the rules between groups that are showing."""
        return [rule for rule in self._rules if not rule.isHidden()]

    @property
    def recent_tools(self) -> Optional[RecentToolStrip]:
        """Returns the recent tools strip if it is in this rail."""
        return self._recent_strip

    @property
    def generate_button(self) -> Optional[QPushButton]:
        """Returns the Generate button if it is in this rail."""
        return self._generate_button

    @property
    def overflow_button(self) -> RailOverflowButton:
        """Returns the button listing the docks whose buttons don't fit, shown only while there are any."""
        return self._overflow_button

    def _edge(self) -> Qt.Edge:
        return {
            Qt.DockWidgetArea.LeftDockWidgetArea: Qt.Edge.RightEdge,
            Qt.DockWidgetArea.RightDockWidgetArea: Qt.Edge.LeftEdge,
            Qt.DockWidgetArea.TopDockWidgetArea: Qt.Edge.BottomEdge,
            Qt.DockWidgetArea.BottomDockWidgetArea: Qt.Edge.TopEdge,
        }[self._area]

    def set_contents(self, groups: list[list[RailButton]], recent: Optional[RecentToolStrip],
                     recent_group: int, generate: Optional[_GenerateButton]) -> None:
        """Replaces the rail's contents: dock buttons by tab group, the recent tools after group `recent_group`, and
        Generate."""
        for widget in (*self.buttons, self._recent_strip, self._generate_button):
            if widget is not None and widget.parentWidget() is self._content:
                widget.hide()
        self._groups = [list(group) for group in groups]
        self._recent_strip = recent
        self._recent_group = recent_group
        self._generate_button = generate
        for button in self.buttons:
            button.setParent(self._content)
            button.set_placement(self._side, self._edge())
        if recent is not None:
            recent.setParent(self._content)
            recent.set_side(self._side)
        if generate is not None:
            generate.setParent(self._content)
        while len(self._rules) < len(self._groups):
            rule = _RailRule(self._content)
            rule.set_side(self._side)
            self._rules.append(rule)
        self._content.updateGeometry()
        self.refresh_visibility()

    def _shown_groups(self) -> list[tuple[int, list[RailButton]]]:
        """Returns each group's index and its buttons with content, leaving out groups with none."""
        groups = [(idx, [button for button in group if button.dock.is_available])
                  for idx, group in enumerate(self._groups)]
        return [(idx, group) for idx, group in groups if len(group) > 0]

    def _length(self, widget: QWidget) -> int:
        hint = widget.sizeHint()
        return hint.height() if self._side else hint.width()

    def _breadth(self, widget: QWidget) -> int:
        hint = widget.sizeHint()
        return hint.width() if self._side else hint.height()

    def _generate_shown(self) -> bool:
        return self._generate_button is not None and not self._generate_button.isHidden()

    def _button_length(self, button: RailButton, compact: bool) -> int:
        size = button.size_for(compact)
        return size.height() if self._side else size.width()

    def _generate_length(self, compact: bool) -> int:
        """Returns the length Generate and the space before it take, or 0 if it isn't showing."""
        if not self._generate_shown():
            return 0
        assert self._generate_button is not None
        size = self._generate_button.size_for(self._side or compact)
        return (size.height() if self._side else size.width()) + RAIL_SPACING

    def _overflow_size(self, breadth: int) -> QSize:
        """Returns the overflow button's size: a compact side rail button's, or an icon's width in a strip rail."""
        if self._side:
            return QSize(SIDE_RAIL_WIDTH, SIDE_BUTTON_ICON_TOP + SIDE_ICON_SIZE + SIDE_BUTTON_GAP + BUTTON_MARGIN)
        return QSize(2 * BUTTON_MARGIN + 2 * STRIP_BUTTON_PADDING + STRIP_ICON_SIZE, breadth)

    def _overflow_length(self) -> int:
        """Returns the length the overflow button and the space after it take."""
        size = self._overflow_size(0)
        return (size.height() if self._side else size.width()) + RAIL_SPACING

    def _groups_length(self, groups: list[list[RailButton]], compact: bool) -> int:
        """Returns the length the groups' buttons take placed one after another, with a rule space between groups.
        Empty groups take none."""
        groups = [group for group in groups if len(group) > 0]
        return sum(self._button_length(button, compact) for group in groups for button in group) \
            + RAIL_SPACING * sum(len(group) - 1 for group in groups) + RULE_SPACE * max(len(groups) - 1, 0)

    def _form_length(self, groups: list[list[RailButton]], compact: bool, overflow: bool) -> int:
        """Returns the length a form needs: the groups' buttons, Generate, the overflow button if any, and margins."""
        return 2 * RAIL_MARGIN + self._groups_length(groups, compact) + self._generate_length(compact) \
            + (self._overflow_length() if overflow else 0)

    def _fit(self, length: int) -> tuple[bool, list[RailButton]]:
        """Returns whether the buttons are compact at a rail length, and which buttons it hides (see `DockRail`)."""
        groups = [group for _idx, group in self._shown_groups()]
        for compact in (False, True):
            if self._form_length(groups, compact, False) <= length:
                return compact, []
        kept = [[button for button in group if button.is_open] for group in groups]
        if all(len(group_kept) == len(group) for group_kept, group in zip(kept, groups)):
            return True, []

        def _fits(candidate: list[list[RailButton]]) -> bool:
            return self._form_length(candidate, True, True) <= length

        for idx, group in enumerate(groups):
            candidate = list(kept)
            candidate[idx] = list(group)
            if _fits(candidate):
                kept = candidate
        for idx, group in enumerate(groups):
            for button in group:
                if button in kept[idx]:
                    continue
                candidate = list(kept)
                candidate[idx] = [member for member in group if member in kept[idx] or member is button]
                if _fits(candidate):
                    kept = candidate
        hidden = [button for group, group_kept in zip(groups, kept) for button in group if button not in group_kept]
        return True, hidden

    def content_size(self, with_recent_tools: bool) -> QSize:
        """Returns the full form's length with the recent tools' size hint if requested, or else the smallest form's
        length (see `DockRail`), and the breadth of the widest item in any form."""
        groups = [group for _idx, group in self._shown_groups()]
        buttons = [button for group in groups for button in group]
        if with_recent_tools:
            length = self._form_length(groups, False, False)
            if self._recent_strip is not None:
                length += self._length(self._recent_strip) + RAIL_SPACING
        else:
            length = self._form_length(groups, True, False)
            open_buttons = [[button for button in group if button.is_open] for group in groups]
            if sum(len(group) for group in open_buttons) < len(buttons):
                length = min(length, self._form_length(open_buttons, True, True))
        breadths = [self._breadth(button) for button in buttons]
        if self._generate_shown():
            assert self._generate_button is not None
            breadths += [self._generate_button.size_for(True).width()] if self._side \
                else [self._generate_button.size_for(icon_only).height() for icon_only in (False, True)]
        breadth = max(breadths, default=0)
        if with_recent_tools and self._recent_strip is not None:
            breadth = max(breadth, self._breadth(self._recent_strip))
        if self._side:
            return QSize(max(breadth, SIDE_RAIL_WIDTH), length)
        return QSize(length, breadth)

    def _span_start(self, group: list[RailButton]) -> Optional[int]:
        """Returns where the group's open docked dock starts along the rail, or None if it has none."""
        dock = next((button.dock for button in group if not button.dock.isHidden() and not button.dock.isFloating()),
                    None)
        if dock is None or not dock.isVisible():
            return None
        start = self._content.mapFrom(self._window, dock.geometry().topLeft())
        return start.y() if self._side else start.x()

    def _group_length(self, group: list[RailButton]) -> int:
        return sum(self._length(button) for button in group) + RAIL_SPACING * (len(group) - 1)

    def _group_starts(self, groups: list[list[RailButton]], end: int) -> list[int]:
        """Returns where each group's buttons start: at its dock's start, after the group before it, and pulled back
        from the rail's end as far as that allows. Packs the groups from the rail's start if they still don't fit."""
        starts = []
        cursor = RAIL_MARGIN
        for idx, group in enumerate(groups):
            earliest = cursor if idx == 0 else cursor + RULE_SPACE
            span_start = self._span_start(group)
            start = earliest if span_start is None else max(earliest, span_start)
            starts.append(start)
            cursor = start + self._group_length(group)
        latest = end
        for idx in reversed(range(len(groups))):
            starts[idx] = min(starts[idx], latest - self._group_length(groups[idx]))
            latest = starts[idx] - RULE_SPACE
        cursor = RAIL_MARGIN
        for idx, group in enumerate(groups):
            if starts[idx] < (cursor if idx == 0 else cursor + RULE_SPACE):
                return self._packed_starts(groups)
            cursor = starts[idx] + self._group_length(group)
        return starts

    def _packed_starts(self, groups: list[list[RailButton]]) -> list[int]:
        starts = []
        cursor = RAIL_MARGIN
        for idx, group in enumerate(groups):
            start = cursor if idx == 0 else cursor + RULE_SPACE
            starts.append(start)
            cursor = start + self._group_length(group)
        return starts

    def place(self) -> None:
        """Places the buttons, rules, recent tools and Generate along the rail's current length."""
        length = self._content.height() if self._side else self._content.width()
        breadth = self._content.width() if self._side else self._content.height()
        compact, hidden = self._fit(length)
        for button in self.buttons:
            button.set_compact(compact)
            button.setVisible(button.dock.is_available and button not in hidden)
        end = length - RAIL_MARGIN
        if self._generate_button is not None:
            self._generate_button.icon_only = self._side or compact
        if self._generate_shown():
            assert self._generate_button is not None
            generate_length = self._length(self._generate_button)
            end -= generate_length
            self._place(self._generate_button, end, generate_length, breadth)
            end -= RAIL_SPACING
        overflow = self._overflow_button
        overflow.set_docks([[button.dock for button in group if button in hidden]
                            for _idx, group in self._shown_groups()])
        if len(hidden) > 0:
            overflow.set_placement(self._overflow_size(breadth), SIDE_ICON_SIZE if self._side else STRIP_ICON_SIZE,
                                   self._edge())
            overflow_length = self._length(overflow)
            end -= overflow_length
            self._place(overflow, end, overflow_length, breadth)
            end -= RAIL_SPACING
        overflow.setVisible(len(hidden) > 0)
        shown = [(idx, [button for button in group if button not in hidden]) for idx, group in self._shown_groups()]
        shown = [(idx, group) for idx, group in shown if len(group) > 0]
        starts = self._group_starts([group for _idx, group in shown], end)
        for rule in self._rules:
            rule.hide()
        recent_start: Optional[int] = None
        recent_end = end
        for position, ((idx, group), start) in enumerate(zip(shown, starts)):
            if position > 0:
                rule = self._rules[position - 1]
                self._place(rule, start - (RULE_SPACE + RULE_WIDTH) // 2, RULE_WIDTH, breadth - 2 * RULE_INSET,
                            RULE_INSET)
                rule.show()
                if recent_start is not None and recent_end == end:
                    recent_end = start - RULE_SPACE
            cursor = start
            for button in group:
                button_length = self._length(button)
                self._place(button, cursor, button_length, breadth)
                cursor += button_length + RAIL_SPACING
            if idx == self._recent_group:
                recent_start = cursor
        if self._recent_strip is not None:
            if recent_start is None:
                recent_start = RAIL_MARGIN if len(shown) == 0 else max(starts[-1], RAIL_MARGIN)
            self._place(self._recent_strip, recent_start, max(recent_end - recent_start, 0), breadth)

    def _place(self, widget: QWidget, start: int, length: int, breadth: int, offset: Optional[int] = None) -> None:
        """Sets a widget's geometry along the rail, centered across it unless `offset` is given."""
        widget_breadth = min(self._breadth(widget), breadth) if offset is None else breadth
        across = (breadth - widget_breadth) // 2 if offset is None else offset
        if self._side:
            widget.setGeometry(QRect(across, start, widget_breadth, length))
        else:
            widget.setGeometry(QRect(start, across, length, widget_breadth))

    def refresh_visibility(self, suspended: bool = False) -> None:
        """Shows the rail only when it has a button with content, recent tools or a Generate button and is not
        suspended. Then places the contents, which shows each button with content that fits."""
        if self._recent_strip is not None:
            self._recent_strip.show()
        has_content = len(self._shown_groups()) > 0 or self._recent_strip is not None or self._generate_shown()
        self.setVisible(has_content and not suspended)
        self._content.updateGeometry()
        self.place()


class DockRails(QObject):
    """Owns the four `DockRail`s of a main window and keeps each dock's button in the rail of its area.

    Buttons are grouped by the docks' tab groups (`docked_groups`). The rails are placed again whenever a dock moves,
    resizes, opens or closes.
    """

    @property
    def _window(self) -> QMainWindow:
        # Held weakly, since the window holds this object:
        window = self._window_ref()
        assert window is not None, 'The dock rails outlived its window'
        return window

    def __init__(self, window: QMainWindow, app_state: AppStateTracker, app_config: AppConfig, cache: Cache,
                 key_config: KeyConfig) -> None:
        super().__init__(window)
        self._window_ref = ref(window)
        self._app_config = app_config
        self._cache = cache
        self._key_config = key_config
        self._rails: dict[Qt.DockWidgetArea, DockRail] = {}
        for area, name in ((Qt.DockWidgetArea.LeftDockWidgetArea, 'left_rail'),
                           (Qt.DockWidgetArea.RightDockWidgetArea, 'right_rail'),
                           (Qt.DockWidgetArea.TopDockWidgetArea, 'top_rail'),
                           (Qt.DockWidgetArea.BottomDockWidgetArea, 'bottom_rail')):
            rail = DockRail(window, area, name, key_config)
            self._rails[area] = rail
            window.addToolBar(toolbar_area_for(area), rail)
        self._docks: list[tuple[PanelDock, RailButton]] = []
        self._dock_areas: dict[PanelDock, Qt.DockWidgetArea] = {}
        self._tools_dock: Optional[PanelDock] = None
        self._generation_dock: Optional[PanelDock] = None
        self._recent_strip: Optional[RecentToolStrip] = None
        self._suspended = False
        self._generate_button = _GenerateButton(GENERATE_BUTTON_TEXT)
        self._generate_button.setIcon(QIcon(ICON_PATH_GENERATE))
        self._generate_button.setIconSize(QSize(SIDE_ICON_SIZE, SIDE_ICON_SIZE))
        set_primary_button(self._generate_button)
        set_shortcut_tooltip(self._generate_button, key_config, GENERATE_BUTTON_TOOLTIP, KeyConfig.GENERATE_SHORTCUT)
        set_help_id(self._generate_button, help_id_for_config_key(KeyConfig.GENERATE_SHORTCUT))
        self._generate_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._generate_button.hide()
        app_state.set_enabled_states(self._generate_button, [APP_STATE_EDITING])

    @property
    def generate_button(self) -> QPushButton:
        """Returns the Generate button."""
        return self._generate_button

    @property
    def recent_tools(self) -> Optional[RecentToolStrip]:
        """Returns the recent tools strip, or None before a tool controller is set."""
        return self._recent_strip

    def rail(self, area: Qt.DockWidgetArea) -> DockRail:
        """Returns the rail on one window edge."""
        return self._rails[area]

    def rail_for(self, dock: PanelDock) -> DockRail:
        """Returns the rail holding a registered dock's button."""
        return self._rails[self._dock_areas[dock]]

    def add_dock(self, dock: PanelDock,
                 default_area: Qt.DockWidgetArea = Qt.DockWidgetArea.RightDockWidgetArea) -> RailButton:
        """Adds a button for a dock, in the rail of the dock's area."""
        button = RailButton(dock, self._app_config, self._key_config)
        self._docks.append((dock, button))
        self._dock_areas[dock] = default_area
        dock.dockLocationChanged.connect(held_weakly(partial(self._dock_moved, dock)))
        dock.toggleViewAction().changed.connect(self.sync)
        dock.topLevelChanged.connect(self.sync)
        dock.tab_order_changed.connect(self.sync)
        # The rail's overflow button shows the badges of the docks it hides:
        dock.badge_changed.connect(self._refresh)
        dock.installEventFilter(self)
        self.sync()
        return button

    def set_tools_dock(self, dock: PanelDock) -> None:
        """Puts the recent tools in the rail of this dock, after its group's buttons."""
        self._tools_dock = dock
        self.sync()

    def set_generation_dock(self, dock: PanelDock) -> None:
        """Puts the Generate button in the rail of this dock, shown while the dock is not showing."""
        self._generation_dock = dock
        dock.visibilityChanged.connect(self._refresh)
        self.sync()

    def set_tool_controller(self, tool_controller: ToolController) -> None:
        """Creates the recent tools strip for a tool controller, replacing any earlier one."""
        if self._recent_strip is not None:
            self._recent_strip.setParent(None)
            self._recent_strip.deleteLater()
        self._recent_strip = RecentToolStrip(tool_controller, self._app_config, self._cache, self._key_config)
        self.sync()

    def eventFilter(self, _watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Places the rails again when a dock moves or resizes."""
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize) and not self._suspended:
            for rail in self._rails.values():
                if rail.isVisible():
                    rail.place()
        return False

    def _dock_moved(self, dock: PanelDock, area: Qt.DockWidgetArea) -> None:
        if area in self._rails:
            self._dock_areas[dock] = area
        self.sync()

    def sync(self, *_args) -> None:
        """Moves each button to the rail of its dock's current area, grouped by tab group. Call after a layout change
        Qt doesn't report with `dockLocationChanged`, such as `addDockWidget` or `restoreState`.

        Does nothing once the window's C++ object is being destroyed: the docks it deletes report their changes here,
        since this object is deleted after them."""
        if not isValid(self._window):
            return
        for dock, _button in self._docks:
            area = self._window.dockWidgetArea(dock)
            if area in self._rails:
                self._dock_areas[dock] = area
        buttons = dict(self._docks)
        groups = docked_groups(self._window, [dock for dock, _button in self._docks], with_empty=True)
        grouped = {dock for group in groups for dock in group}
        # An open floating dock's button is in its title bar (`FloatingTitleBar`). Closed floating docks follow the
        # groups of the area they were last docked in, each alone:
        groups += [[dock] for dock, _button in self._docks
                   if dock not in grouped and not (dock.isFloating() and not dock.isHidden())]
        for area, rail in self._rails.items():
            rail_groups = [[buttons[dock] for dock in group] for group in groups
                           if self._dock_areas[group[0]] == area]
            recent_group = -1
            if self._tools_dock is not None and self._dock_areas.get(self._tools_dock) == area:
                recent_group = next((idx for idx, group in enumerate(rail_groups)
                                     if any(button.dock is self._tools_dock for button in group)), -1)
            recent = self._recent_strip if recent_group >= 0 else None
            generate = self._generate_button if self._generation_dock is not None \
                and self._dock_areas.get(self._generation_dock) == area else None
            rail.set_contents(rail_groups, recent, recent_group, generate)
        self._refresh()

    def _refresh(self, *_args) -> None:
        """Updates which buttons and rails are visible, and places each rail's contents."""
        if self._generation_dock is not None:
            dock = self._generation_dock
            self._generate_button.setVisible(dock.is_available and not dock.is_showing)
        for rail in self._rails.values():
            rail.refresh_visibility(self._suspended)

    def set_suspended(self, suspended: bool) -> None:
        """Hides every rail while true, as when the generated image selector fills the window."""
        self._suspended = suspended
        self._refresh()
