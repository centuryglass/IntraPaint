"""A panel header: the panel or tool's icon, name and key, a description, and reset-to-defaults and More buttons.

The description is optional and drawn dim.

- The key and description follow the name. When the first line can't fit them, they move to a second line, where the
  description wraps. That line starts at the icon's left edge, which is inset from the header's edge when the icon
  column is wider than the icon (see `set_icon_width`). A name that still doesn't fit ends with an ellipsis.
- The header holds no config. `reset_requested` fires when the reset button is clicked, and the owner restores its
  declared keys (see `intrapaint.ui.panel.panel_reset`).
- `add_widget` puts an owner's control, such as a mode selector, on the first line before the reset and More buttons.
- The More button opens a popover holding the controls that didn't fit in the panel, plus panel commands. The owner
  supplies them with `set_popover_content` and refreshes them in a `more_requested` handler.
- In a strip too short for the header, the owner hides it and places `more_button` at the end of the panel's row, and
  `restore_more_button` puts it back.
"""
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPaintEvent, QPainter, QPainterPath, QPalette, QPen, QResizeEvent, QTransform
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QStyle, QStyleOptionToolButton,
                               QToolButton, QVBoxLayout, QWidget)

from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.layout.panel_fit import set_own_side_width
from intrapaint.ui.widget.elided_label import ElidedLabel
from intrapaint.ui.widget.keycap_badge import KeycapBadge
from intrapaint.ui.widget.shortcut_tooltip import shortcut_tooltip_text
from intrapaint.ui.dock.floating_edge import draw_dock_frame
from intrapaint.util.layout import add_layout
from intrapaint.util.visual.key_hint_text import KeyHintSource, key_hint_labels

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.panel_header'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


RESET_TOOLTIP = _tr('Reset to defaults')
MORE_TOOLTIP = _tr('More')

ICON_SIZE = 18
BUTTON_SIZE = 24
GLYPH_SIZE = 12.0
HEADER_SPACING = 6
LINE_SPACING = 2
POPOVER_MARGIN = 8
# Space between a popover and the widget it opens from:
POPOVER_GAP = 2


class GlyphButton(QToolButton):
    """A flat tool button drawing a reset, More or rotate glyph in the palette's text color, so it follows palette
    changes.

    The rotate glyph is a page with a folded corner and a curved arrow. The page is drawn through the transform set
    with `set_page_transform`, so it can show how a view is turned.
    """

    RESET = 'reset'
    MORE = 'more'
    ROTATE = 'rotate'

    def __init__(self, glyph: str, tooltip: str) -> None:
        super().__init__()
        self._glyph = glyph
        self._page_transform = QTransform()
        self.setAutoRaise(True)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setFixedSize(BUTTON_SIZE, BUTTON_SIZE)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self) -> QSize:
        """Returns the fixed button size."""
        return QSize(BUTTON_SIZE, BUTTON_SIZE)

    def set_page_transform(self, transform: QTransform) -> None:
        """Sets the transform the rotate glyph's page is drawn through, about the page's center. It takes no
        translation."""
        if transform != self._page_transform:
            self._page_transform = QTransform(transform)
            self.update()

    def paintEvent(self, _event) -> None:  # pylint: disable=invalid-name
        """Draws the button's frame with the style, then its glyph."""
        painter = QPainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.icon = QIcon()
        option.text = ''
        option.toolButtonStyle = Qt.ToolButtonStyle.ToolButtonIconOnly
        self.style().drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option, painter, self)
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        color = self.palette().color(group, QPalette.ColorRole.ButtonText)
        center = QPointF(self.width() / 2, self.height() / 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._glyph == self.MORE:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            for offset in (-4.0, 0.0, 4.0):
                painter.drawEllipse(center + QPointF(offset, 0), 1.3, 1.3)
        elif self._glyph == self.ROTATE:
            self._draw_rotate_glyph(painter, center, color)
        else:
            radius = GLYPH_SIZE / 2 - 1
            arc_rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
            path = QPainterPath()
            path.arcMoveTo(arc_rect, 60)
            path.arcTo(arc_rect, 60, 270)
            painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            tip = path.pointAtPercent(0.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            arrow = QPainterPath()
            arrow.moveTo(tip + QPointF(-1.5, -3.5))
            arrow.lineTo(tip + QPointF(3.5, -1.0))
            arrow.lineTo(tip + QPointF(-0.5, 2.5))
            arrow.closeSubpath()
            painter.drawPath(arrow)
        painter.end()

    def _draw_rotate_glyph(self, painter: QPainter, center: QPointF, color: QColor) -> None:
        """Draws a page through the page transform, with a curved arrow over its top right that stays upright."""
        half_width, half_height, fold = 3.0, 4.5, 2.0
        page = QPainterPath()
        page.moveTo(-half_width, -half_height)
        page.lineTo(half_width - fold, -half_height)
        page.lineTo(half_width, -half_height + fold)
        page.lineTo(half_width, half_height)
        page.lineTo(-half_width, half_height)
        page.closeSubpath()
        page.moveTo(half_width - fold, -half_height)
        page.lineTo(half_width - fold, -half_height + fold)
        page.lineTo(half_width, -half_height + fold)
        page_center = center + QPointF(-2.0, 2.0)
        placed = self._page_transform * QTransform.fromTranslate(page_center.x(), page_center.y())
        painter.setPen(QPen(color, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(placed.map(page))

        radius = 8.0
        arc_rect = QRectF(page_center.x() - radius, page_center.y() - radius, radius * 2, radius * 2)
        arc = QPainterPath()
        arc.arcMoveTo(arc_rect, 95)
        arc.arcTo(arc_rect, 95, -60)
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(arc)
        tip = arc.pointAtPercent(1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        head = QPainterPath()
        head.moveTo(tip + QPointF(-3.0, -1.0))
        head.lineTo(tip + QPointF(1.5, -1.5))
        head.lineTo(tip + QPointF(0.5, 3.0))
        head.closeSubpath()
        painter.drawPath(head)


class PanelPopover(QFrame):
    """A frameless popup window holding one widget, which closes on any click outside it.

    A popup also closes whenever another window shows. Content that opens a window beside it, such as a color dialog
    that isn't modal, pins the popover first (`set_pinned`).
    """

    closed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(POPOVER_MARGIN, POPOVER_MARGIN, POPOVER_MARGIN, POPOVER_MARGIN)
        self._content: Optional[QWidget] = None
        self._pinned = False
        self._changing_flags = False

    @property
    def pinned(self) -> bool:
        """Whether the popover stays open when other windows show or take focus (`set_pinned`)."""
        return self._pinned

    def set_pinned(self, pinned: bool) -> None:
        """Makes the popover a frameless tool window that stays open, or a popup again.

        - The change keeps the popover's place and visibility, and doesn't emit `closed`.
        - A pinned popover hides when its parent widget hides, so it never outlives the panel it belongs to.
        """
        if pinned == self._pinned:
            return
        self._pinned = pinned
        parent = self.parentWidget()
        if parent is not None:
            if pinned:
                parent.installEventFilter(self)
            else:
                parent.removeEventFilter(self)
        visible = self.isVisible()
        geometry = self.geometry()
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint) if pinned else Qt.WindowType.Popup
        self._changing_flags = True
        try:
            # Popup and Tool pass through a plain window type, so the Wayland plugin gives the window a new surface.
            # - A surface's xdg_popup or xdg_toplevel role can't change, and the compositor ends the connection when
            #   a client tries.
            # - Qt's Wayland plugin replaces the surface only when the change crosses its popup check. Before the fix
            #   for QTBUG-136110, that check counts Tool as a popup, since Qt::Tool holds all of Qt::Popup's bits.
            # - Removing this step once the minimum Qt has the fix is #1536.
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            self.setWindowFlags(flags)
            if visible:
                self.setGeometry(geometry)
                self.show()
        finally:
            self._changing_flags = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Hides a pinned popover when its parent hides."""
        if self._pinned and watched is self.parentWidget() and event.type() == QEvent.Type.Hide:
            self.hide()
        return super().eventFilter(watched, event)

    @property
    def content(self) -> Optional[QWidget]:
        """Returns the hosted widget, if any."""
        return self._content

    def set_content(self, content: Optional[QWidget]) -> None:
        """Replaces the hosted widget. The popover takes ownership of the new one and detaches the old one."""
        if self._content is not None:
            self.layout().removeWidget(self._content)
            self._content.setParent(None)
        self._content = content
        if content is not None:
            self.layout().addWidget(content)
            content.show()

    def paintEvent(self, event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the same outline a floating `PanelDock` gets (`FloatingEdge`) over the popover's edge.

        `POPOVER_MARGIN` keeps the hosted widget off the edge pixels, so nothing paints over the outline.
        """
        super().paintEvent(event)
        draw_dock_frame(self)

    def hideEvent(self, event) -> None:  # pylint: disable=invalid-name
        """Emits `closed`, except while `set_pinned` changes the window flags."""
        super().hideEvent(event)
        if not self._changing_flags:
            self.closed.emit()

    def popup_below(self, anchor: QWidget, align_left: bool = False, height: Optional[int] = None) -> None:
        """Shows the popover under `anchor`, with its right edge aligned to the anchor's, or its left edge with
        `align_left`.

        - It opens above the anchor instead when the screen has more room there, as in a dock at the bottom.
        - `height` is the height it asks for, its size hint's by default. It shrinks to the room on that side, but not
          below its minimum size hint.
        - It moves sideways to stay on the screen.
        """
        self.adjustSize()
        size = QSize(self.width(), self.height() if height is None else height)
        anchor_rect = QRect(anchor.mapToGlobal(QPoint(0, 0)), anchor.size())
        screen = anchor.screen().availableGeometry()
        room_below = screen.bottom() - anchor_rect.bottom() - POPOVER_GAP
        room_above = anchor_rect.top() - screen.top() - POPOVER_GAP
        above = size.height() > room_below and room_above > room_below
        size.setHeight(max(min(size.height(), room_above if above else room_below), self.minimumSizeHint().height()))
        x = anchor_rect.left() if align_left else anchor_rect.right() - size.width() + 1
        x = max(screen.left(), min(x, screen.right() - size.width() + 1))
        y = anchor_rect.top() - POPOVER_GAP - size.height() if above else anchor_rect.bottom() + POPOVER_GAP
        self.resize(size)
        self.move(x, y)
        self.show()


class _IconLabel(QLabel):
    """The header's icon, with size hints equal to the fixed size its owner sets.

    QLabel caches size hints expanded to its minimum size when its content last changed, so they go stale once
    `PanelHeader.set_icon_width` narrows it.
    """

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the fixed size."""
        return self.minimumSize()

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the fixed size."""
        return self.minimumSize()


class PanelHeader(QWidget):
    """Shows what a panel is for and offers its reset and overflow commands."""

    reset_requested = Signal()
    more_requested = Signal()

    def __init__(self, name: str, icon: Optional[QIcon] = None, key_text: str = '',
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        # The header spans its panel, with the title at the left and the commands at the right:
        set_own_side_width(self)
        self._icon_label = _IconLabel()
        self._icon_label.setFixedSize(ICON_SIZE, ICON_SIZE)
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._name_label = ElidedLabel()
        self._key_badge = self._make_key_badge()
        self._description_label = QLabel()
        self._description_label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        self._description_label.setMinimumWidth(1)
        self._description_label.hide()
        # The key and description, which move to their own line when the first line can't fit them:
        self._details = QWidget()
        details_layout = QHBoxLayout(self._details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(HEADER_SPACING)
        details_layout.addWidget(self._key_badge)
        details_layout.addWidget(self._description_label, stretch=1)
        self._wrapped = False
        self._title_shown = True
        # `_one_line_width`'s inputs and result:
        self._one_line_key: Optional[tuple] = None
        self._one_line_cache = 0
        self._reset_button = GlyphButton(GlyphButton.RESET, RESET_TOOLTIP)
        self._more_button = GlyphButton(GlyphButton.MORE, MORE_TOOLTIP)
        set_help_id(self._reset_button, HelpIds.WINDOW_MAIN_PANEL_RESET)
        set_help_id(self._more_button, HelpIds.WINDOW_MAIN_PANEL_MORE)
        self._more_button.hide()
        # Controls added with `add_widget`:
        self._widgets: list[QWidget] = []
        self._popover = PanelPopover(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(LINE_SPACING)
        self._first_line = QHBoxLayout()
        self._first_line.setSpacing(HEADER_SPACING)
        add_layout(layout, self._first_line)
        self._first_line.addWidget(self._icon_label)
        self._first_line.addWidget(self._name_label)
        self._first_line.addWidget(self._details, stretch=1)
        self._first_line.addWidget(self._reset_button)
        self._first_line.addWidget(self._more_button)
        self._second_line = QHBoxLayout()
        self._second_line.setSpacing(HEADER_SPACING)
        add_layout(layout, self._second_line)
        self._reset_button.clicked.connect(self.reset_requested)
        self._more_button.clicked.connect(self.show_popover)
        self._icon = icon if icon is not None else QIcon()
        self._name_label.set_full_text(name)
        self.set_key_text(key_text)
        self._refresh_icon()

    def _make_key_badge(self) -> KeycapBadge:
        return KeycapBadge()

    @property
    def reset_button(self) -> QToolButton:
        """Returns the reset-to-defaults button."""
        return self._reset_button

    @property
    def more_button(self) -> QToolButton:
        """Returns the More button, which the owner can move to another layout when it hides the header."""
        return self._more_button

    @property
    def key_badge(self) -> KeycapBadge:
        """Returns the keycap showing the panel's key."""
        return self._key_badge

    @property
    def popover(self) -> PanelPopover:
        """Returns the popover the More button opens."""
        return self._popover

    def name(self) -> str:
        """Returns the panel or tool name, in full even while it is elided."""
        return self._name_label.full_text

    @property
    def is_wrapped(self) -> bool:
        """Whether the key and description are on their own line."""
        return self._wrapped

    def set_name(self, name: str, icon: Optional[QIcon] = None) -> None:
        """Changes the shown name, and the icon if one is given, for example when the active tool changes."""
        self._name_label.set_full_text(name)
        if icon is not None:
            self._icon = icon
            self._refresh_icon()
        self._fit_lines()

    def set_icon_width(self, width: int) -> None:
        """Centers the icon in a column `width` pixels wide, to line it up with a column of buttons below or above."""
        self._icon_label.setFixedWidth(max(width, ICON_SIZE))
        self._fit_lines()

    def add_widget(self, widget: QWidget) -> None:
        """Adds a control to the first line, before the reset and More buttons, and shows it. The first line's width
        counts it while it is shown, so a header too narrow for it moves the key and description to the second line
        first."""
        self._first_line.insertWidget(self._first_line.indexOf(self._reset_button), widget)
        self._widgets.append(widget)
        widget.show()
        self._fit_lines()

    def restore_more_button(self) -> None:
        """Puts the More button back at the end of the first line, after its owner moved it elsewhere."""
        self._first_line.addWidget(self._more_button)

    def set_key_text(self, key_text: KeyHintSource) -> None:
        """Shows the key binding `key_text`, such as `["Shift+S", "K"]`, as keycaps after the name, or hides them if
        nothing is bound."""
        self._key_badge.set_text(key_text)
        self._key_badge.setVisible(len(key_hint_labels(key_text)) > 0)
        self._fit_lines()

    def description(self) -> str:
        """Returns the description shown after the key, or the empty string if none is shown."""
        return self._description_label.text()

    def set_description(self, description: str) -> None:
        """Shows a dim description after the key, or hides it if `description` is empty."""
        self._description_label.setText(description)
        self._description_label.setVisible(description != '')
        self._fit_lines()

    def set_reset_tooltip(self, key_text: str = '') -> None:
        """Adds a key binding to the reset button's tooltip, or restores the plain tooltip if `key_text` is empty."""
        self._reset_button.setToolTip(shortcut_tooltip_text(RESET_TOOLTIP, key_text))

    def set_popover_content(self, content: Optional[QWidget]) -> None:
        """Sets the widget the More button shows. With None, the More button is hidden."""
        self._popover.set_content(content)
        self._more_button.setVisible(content is not None)

    def show_popover(self) -> None:
        """Emits `more_requested` so the owner can refresh the content, then shows the popover under the button."""
        self.more_requested.emit()
        if self._popover.content is not None:
            self._popover.popup_below(self._more_button)

    def resizeEvent(self, event: Optional[QResizeEvent]) -> None:  # pylint: disable=invalid-name
        """Moves the key and description to their own line if the first line can't fit them."""
        super().resizeEvent(event)
        self._fit_lines()

    def sizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns the size with the key and description on the first line."""
        return QSize(self._one_line_width(), self._first_line_height())

    def minimum_height_for_width(self, width: int) -> int:
        """Returns the minimum height the header has once it is `width` wide, whether or not it is that wide now.

        The key and description move to a second line below `_one_line_width`, so the minimum height depends on the
        width the header gets.
        """
        wrap = self._needs_second_line(width)
        if wrap == self._wrapped:
            return self.minimumSizeHint().height()
        if wrap:
            return self._first_line_height() + LINE_SPACING + self._details.minimumSizeHint().height()
        return self._first_line_height()

    def _first_line_height(self) -> int:
        widgets = [self._icon_label, self._key_badge, self._reset_button, self._more_button, *self._widgets]
        if self._title_shown:
            widgets.append(self._name_label)
        return max(widget.sizeHint().height() for widget in widgets)

    def _needs_second_line(self, width: int) -> bool:
        has_details = not self._key_badge.isHidden() or not self._description_label.isHidden()
        return has_details and width < self._one_line_width()

    def _one_line_width(self) -> int:
        """Returns the width the first line needs with the key and description on it.

        Measuring text is slow and panel planning reads this often, so the width is kept until something it depends
        on changes.
        """
        widgets = [self._icon_label, self._key_badge, self._reset_button, self._more_button, *self._widgets]
        key = (tuple(widget.isHidden() for widget in widgets),
               tuple(widget.sizeHint().width() for widget in self._widgets), self._icon_label.minimumWidth(),
               self._title_shown, self._key_badge.text, self._name_label.full_text, self._description_label.isHidden(),
               self._description_label.text())
        if key == self._one_line_key:
            return self._one_line_cache
        shown = [widget for widget in widgets if not widget.isHidden()]
        width = sum(widget.sizeHint().width() for widget in shown)
        if self._title_shown:
            width += self._name_label.full_text_width()
        if not self._description_label.isHidden():
            # A pixel to spare on each side for rounding, as `ElidedLabel.full_text_width` has:
            width += self._description_label.fontMetrics().horizontalAdvance(self._description_label.text()) + 2
            width += HEADER_SPACING
        self._one_line_key = key
        self._one_line_cache = width + HEADER_SPACING * len(shown)
        return self._one_line_cache

    def _second_line_indent(self) -> int:
        """The icon's left inset within its column, so the second line starts under the icon's left edge."""
        if self._icon_label.isHidden():
            return 0
        return max(0, (self._icon_label.minimumWidth() - ICON_SIZE) // 2)

    def _fit_lines(self) -> None:
        self.updateGeometry()
        self._second_line.setContentsMargins(self._second_line_indent(), 0, 0, 0)
        wrap = self._needs_second_line(self.width())
        if wrap == self._wrapped:
            return
        self._wrapped = wrap
        if wrap:
            self._first_line.removeWidget(self._details)
            self._second_line.addWidget(self._details)
            self._first_line.insertStretch(2, 1)
        else:
            self._second_line.removeWidget(self._details)
            stretch = self._first_line.takeAt(2)
            if stretch is not None and stretch.spacerItem() is None:
                self._first_line.insertItem(2, stretch)
            self._first_line.insertWidget(2, self._details, stretch=1)
        self._description_label.setWordWrap(wrap)
        self._details.show()
        # The line layouts have no widget of their own, so a measure pass wouldn't clear their cached sizes:
        self._first_line.invalidate()
        self._second_line.invalidate()
        self.layout().invalidate()

    def _refresh_icon(self) -> None:
        if not self._icon.isNull():
            self._icon_label.setPixmap(self._icon.pixmap(QSize(ICON_SIZE, ICON_SIZE)))
        self._icon_label.setVisible(self._title_shown and not self._icon.isNull())

    def changeEvent(self, event: QEvent) -> None:  # pylint: disable=invalid-name
        """Rebuilds the icon pixmap when the palette changes, for icons that recolor themselves, and measures text again
        when the font or style changes."""
        if event.type() == QEvent.Type.PaletteChange:
            self._refresh_icon()
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._one_line_key = None
        super().changeEvent(event)
