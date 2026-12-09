"""Tests InkStyle overrides that Qt calls with unusual arguments, and how it draws checked menu entries."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QStyle, QStyleOptionMenuItem, QWidgetItem

from intrapaint.ui.ink_style import InkStyle, MENU_PLATE_MARGIN, _menu_icon_rect
from test.base_test_case import IntraPaintTestCase


class _StaleItem(QWidgetItem):
    """Stands in for the stale wrapper PySide returns when a freed layout item's address is reused by a widget."""

    def widget(self):  # pylint: disable=invalid-name
        raise AssertionError('a stale wrapper was dereferenced')


class InkStyleTest(IntraPaintTestCase):
    """Covers InkStyle.styleHint."""

    def test_style_hint_ignores_non_widget(self) -> None:
        """A stale wrapper in the widget slot is never dereferenced: the hint is the one for no widget."""
        style = QApplication.style()
        self.assertIsInstance(style, InkStyle)
        button = QPushButton()
        item = _StaleItem(button)
        hint = QStyle.StyleHint.SH_ToolTip_WakeUpDelay
        expected = style.styleHint(hint, None, None, None)
        with self.assertLogs('intrapaint.ui.ink_style', level='WARNING'):
            self.assertEqual(style.styleHint(hint, None, item, None), expected)


ICON_COLOR = QColor(255, 0, 0)


def _is_icon_color(color: QColor) -> bool:
    return color.red() > 200 and color.green() < 60 and color.blue() < 60


class InkStyleMenuItemTest(IntraPaintTestCase):
    """Covers how InkStyle marks a checked menu entry that has an icon."""

    def setUp(self) -> None:
        super().setUp()
        self.menu = QMenu()
        pixmap = QPixmap(64, 64)
        pixmap.fill(ICON_COLOR)
        self.icon = QIcon(pixmap)

    def _option(self, height: int, checked: bool, max_icon_width: int = 0,
                direction: Qt.LayoutDirection = Qt.LayoutDirection.LeftToRight) -> QStyleOptionMenuItem:
        option = QStyleOptionMenuItem()
        option.initFrom(self.menu)
        option.direction = direction
        option.rect = QRect(10, 5, 200, height)
        option.menuItemType = QStyleOptionMenuItem.MenuItemType.Normal
        option.checkType = QStyleOptionMenuItem.CheckType.NonExclusive
        option.checked = checked
        option.icon = self.icon
        option.maxIconWidth = max_icon_width
        option.text = 'Entry\tK'
        return option

    def _render(self, option: QStyleOptionMenuItem) -> QImage:
        image = QImage(230, option.rect.bottom() + 10, QImage.Format.Format_ARGB32)
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        QApplication.style().drawControl(QStyle.ControlElement.CE_MenuItem, option, painter, self.menu)
        painter.end()
        return image

    def _icon_bounds(self, image: QImage) -> QRect:
        bounds = QRect()
        for y in range(image.height()):
            for x in range(image.width()):
                if _is_icon_color(image.pixelColor(x, y)):
                    bounds = bounds.united(QRect(x, y, 1, 1))
        return bounds

    def test_icon_rect_matches_base_style(self) -> None:
        """`_menu_icon_rect` finds the icon where the base style draws it, for any row height, icon width and
        direction."""
        icon_size = QApplication.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize, None, self.menu)
        for height in (20, 25, 32, 40):
            for max_icon_width in (0, 24, 30):
                for direction in (Qt.LayoutDirection.LeftToRight, Qt.LayoutDirection.RightToLeft):
                    option = self._option(height, False, max_icon_width, direction)
                    self.assertEqual(self._icon_bounds(self._render(option)), _menu_icon_rect(option, icon_size),
                                     f'height {height}, max icon width {max_icon_width}, {direction}')

    def test_checked_icon_sits_on_accent_plate(self) -> None:
        """A checked entry's icon has the accent plate around it, and an unchecked entry's icon doesn't."""
        accent = self.menu.palette().color(QPalette.ColorRole.Highlight)
        for checked in (True, False):
            image = self._render(self._option(25, checked))
            bounds = self._icon_bounds(image)
            beside_icon = image.pixelColor(bounds.left() - MENU_PLATE_MARGIN // 2 - 1, bounds.center().y())
            self.assertEqual(beside_icon == accent, checked, f'checked: {checked}')
