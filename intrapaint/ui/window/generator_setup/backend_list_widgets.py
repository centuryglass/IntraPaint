"""The backend window's list rows, badges, status strip, and the labels and size text its pages share.

`BackendList` and the pages fill them in. They hold no backend state, only what they last showed.
"""
from typing import Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

from intrapaint.ui.ink_style import RADIUS, ink_colors
from intrapaint.ui.widget.elided_label import ElidedLabel
from intrapaint.ui.widget.status_dot import StatusDot
from intrapaint.ui.window.generator_setup.backend_checks import SETUP_GUIDE_URL
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.backend_list_widgets'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GUIDE_LINK = _tr('Manual setup guide')
SIZE_GB = _tr('{size} GB')
SIZE_MB = _tr('{size} MB')

STRIP_STRIPE_WIDTH = 3
STRIP_MARGIN = 8
ROW_MARGIN = 6
BADGE_PADDING = 5
# The heading font's size, relative to the window's:
HEADING_SCALE = 1.4


def format_size(byte_count: int) -> str:
    """Returns a byte count in GB with one decimal, or in whole MB below a GB."""
    if byte_count >= 1000 ** 3:
        return SIZE_GB.format(size=f'{byte_count / 1000 ** 3:.1f}')
    return SIZE_MB.format(size=max(1, round(byte_count / 1000 ** 2)))


def dim_label(text: str = '') -> QLabel:
    """Returns a wrapping label in the placeholder text color."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def heading_label(text: str = '') -> QLabel:
    """Returns a label in a page heading's font."""
    label = QLabel(text)
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * HEADING_SCALE)
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)
    return label


def guide_link() -> QLabel:
    """Returns the "Manual setup guide" link, which opens the guide in the browser."""
    label = QLabel(f'<a href="{SETUP_GUIDE_URL}">{GUIDE_LINK} \u2197</a>')
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                  | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
    label.setOpenExternalLinks(True)
    return label


class Badge(QLabel):
    """Short text on a rounded plate, such as a backend's kind or "In use". `accent` draws it in the accent color."""

    def __init__(self, text: str = '', accent: bool = False) -> None:
        super().__init__(text)
        self._accent = accent
        self.setContentsMargins(BADGE_PADDING, 0, BADGE_PADDING, 0)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        font = self.font()
        font.setPointSizeF(font.pointSizeF() * 0.85)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self.setVisible(text != '')

    def set_badge_text(self, text: str) -> None:
        """Changes the text, hiding the badge while it is empty."""
        self.setText(text)
        self.setVisible(text != '')

    def paintEvent(self, event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the plate, then the text."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        colors = ink_colors()
        if self._accent:
            fill = colors.accent_wash if colors is not None else palette.color(QPalette.ColorRole.Highlight)
        else:
            fill = palette.color(QPalette.ColorRole.Mid)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()), RADIUS - 1, RADIUS - 1)
        painter.end()
        super().paintEvent(event)


class BackendRow(QFrame):
    """One clickable list row: status dot, name, badges, and a subtitle."""

    selected = Signal(str)

    def __init__(self, key: str, name: str, badge: str) -> None:
        super().__init__()
        self.key = key
        self._selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(ROW_MARGIN, ROW_MARGIN // 2, ROW_MARGIN, ROW_MARGIN // 2)
        layout.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(ROW_MARGIN)
        self.dot = StatusDot()
        self.name_label = ElidedLabel(name)
        name_font = self.name_label.font()
        name_font.setWeight(QFont.Weight.DemiBold)
        self.name_label.setFont(name_font)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.kind_badge = Badge(badge)
        self.in_use_badge = Badge('', accent=True)
        top.addWidget(self.dot)
        top.addWidget(self.name_label, stretch=1)
        top.addWidget(self.kind_badge)
        top.addWidget(self.in_use_badge)
        add_layout(layout, top)
        self.subtitle = ElidedLabel()
        self.subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.subtitle.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        layout.addWidget(self.subtitle)

    def set_selected(self, selected: bool) -> None:
        """Draws the row as the selected one, or not."""
        if selected != self._selected:
            self._selected = selected
            self.update()

    def mousePressEvent(self, event: Optional[QMouseEvent]) -> None:  # pylint: disable=invalid-name
        """Selects the row."""
        if event is not None and event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.key)

    def keyPressEvent(self, event) -> None:  # pylint: disable=invalid-name
        """Selects the row on Enter or Space."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.selected.emit(self.key)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws the selected row's wash and accent stripe."""
        if self._selected:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            colors = ink_colors()
            highlight = self.palette().color(QPalette.ColorRole.Highlight)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors.accent_wash if colors is not None else highlight)
            painter.drawRoundedRect(QRectF(self.rect()), RADIUS, RADIUS)
            painter.setBrush(highlight)
            painter.drawRect(QRectF(0, 0, 2, self.height()))
            painter.end()
        super().paintEvent(event)


class StatusStrip(QFrame):
    """A status line: a dot, the state, any buttons `add_button` adds, and a detail below."""

    def __init__(self) -> None:
        super().__init__()
        self._stripe: Optional[QColor] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(STRIP_MARGIN + STRIP_STRIPE_WIDTH, STRIP_MARGIN // 2, STRIP_MARGIN,
                                  STRIP_MARGIN // 2)
        layout.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(STRIP_MARGIN)
        self.dot = StatusDot()
        self.state_label = QLabel()
        state_font = self.state_label.font()
        state_font.setWeight(QFont.Weight.DemiBold)
        self.state_label.setFont(state_font)
        top.addWidget(self.dot)
        top.addWidget(self.state_label, stretch=1)
        self._top = top
        add_layout(layout, top)
        self.detail_label = dim_label()
        self.detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.detail_label)

    def add_button(self, text: str) -> QPushButton:
        """Adds a button after any already added, and returns it. A page's primary button goes last."""
        button = QPushButton(text)
        self._top.addWidget(button)
        return button

    def set_state(self, state_text: str, detail: str, color: Optional[QColor]) -> None:
        """Shows a state and its detail, with a dot and stripe in `color`, or neither with None."""
        self.state_label.setText(state_text)
        self.detail_label.setText(detail)
        self.detail_label.setVisible(detail != '')
        self.dot.set_color(color)
        self._stripe = color
        self.setAccessibleName(f'{state_text}. {detail}' if detail else state_text)
        self.update()

    def paintEvent(self, _event: Optional[QPaintEvent]) -> None:  # pylint: disable=invalid-name
        """Draws a rounded plate with a stripe in the status color on its left edge."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(palette.color(QPalette.ColorRole.Mid))
        painter.setBrush(palette.color(QPalette.ColorRole.AlternateBase))
        painter.drawRoundedRect(rect, RADIUS, RADIUS)
        if self._stripe is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._stripe)
            painter.setClipRect(QRectF(rect.left(), rect.top(), STRIP_STRIPE_WIDTH + 1, rect.height()))
            painter.drawRoundedRect(rect, RADIUS, RADIUS)
        painter.end()
