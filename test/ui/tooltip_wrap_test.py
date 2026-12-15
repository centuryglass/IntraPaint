"""Tests that long plain-text tooltips wrap at the cap and stay on screen."""
import sys

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QLabel, QToolTip, QWidget

from intrapaint.ui.tooltip_wrap import is_tooltip_label, tooltip_max_width
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)


def _words(count: int) -> str:
    return ' '.join(f'word{i}' for i in range(count))


def _hide_tooltip() -> None:
    """Hides the tooltip label at once, so the next tooltip shows a new label.

    `QToolTip.hideText` hides it on a timer, and a tooltip shown before that reuses the visible label.
    """
    for widget in QApplication.topLevelWidgets():
        if is_tooltip_label(widget):
            widget.hide()


# Wider than the cap and narrower than the offscreen screen, so Qt shows it on one line:
MEDIUM_TEXT = _words(12)


class TooltipWrapTest(IntraPaintTestCase):
    """The tooltip wrap filter `apply_appearance_config` installs reshapes Qt's tooltip label."""

    def setUp(self) -> None:
        super().setUp()
        self._anchor = QWidget()
        self._anchor.show()
        self._screen = app.primaryScreen().geometry()
        self._cursor_pos = QCursor.pos()
        _hide_tooltip()

    def tearDown(self) -> None:
        _hide_tooltip()
        QCursor.setPos(self._cursor_pos)
        super().tearDown()

    def _show(self, text: str, pos: QPoint = QPoint(10, 10)) -> QLabel:
        QCursor.setPos(pos)
        QToolTip.showText(pos, text, self._anchor)
        tips = [widget for widget in QApplication.topLevelWidgets() if is_tooltip_label(widget) and widget.isVisible()]
        self.assertEqual(1, len(tips))
        assert isinstance(tips[0], QLabel)
        return tips[0]

    def _assert_on_screen(self, label: QLabel) -> None:
        self.assertTrue(self._screen.contains(label.geometry()), f'{label.geometry()} not in {self._screen}')

    def test_long_plain_tooltip_wraps_at_cap(self) -> None:
        label = self._show(MEDIUM_TEXT)
        natural_width = label.fontMetrics().horizontalAdvance(MEDIUM_TEXT)
        self.assertGreater(natural_width, tooltip_max_width(label))
        self.assertLess(natural_width, self._screen.width())
        self.assertTrue(label.wordWrap())
        self.assertEqual(tooltip_max_width(label), label.width())
        self.assertEqual(label.heightForWidth(label.width()), label.height())
        self._assert_on_screen(label)

    def test_plain_tooltip_wider_than_screen_wraps_at_cap(self) -> None:
        label = self._show(_words(400))
        self.assertEqual(tooltip_max_width(label), label.width())

    def test_short_plain_tooltip_is_unchanged(self) -> None:
        label = self._show('Short tooltip')
        self.assertFalse(label.wordWrap())
        self.assertLess(label.width(), tooltip_max_width(label))

    def test_rich_text_tooltip_keeps_qt_wrapping(self) -> None:
        label = self._show(f'<b>{_words(60)}</b>')
        self.assertTrue(label.wordWrap())
        # Qt sizes the label at its size hint, plus a pixel of width:
        self.assertEqual(label.sizeHint().height(), label.height())
        self.assertLessEqual(abs(label.sizeHint().width() - label.width()), 1)
        self.assertNotEqual(tooltip_max_width(label), label.width())

    def test_reused_label_wraps(self) -> None:
        short_label = self._show('Short tooltip')
        label = self._show(MEDIUM_TEXT, QPoint(20, 20))
        self.assertIs(short_label, label)
        self.assertEqual(tooltip_max_width(label), label.width())
        self._assert_on_screen(label)

    def test_wrapped_tooltip_below_cursor_keeps_its_top_edge(self) -> None:
        unwrapped_top = self._show('Short tooltip', QPoint(30, 30)).geometry().top()
        _hide_tooltip()
        label = self._show(MEDIUM_TEXT, QPoint(30, 30))
        self.assertEqual(unwrapped_top, label.geometry().top())

    def test_wrapped_tooltip_near_bottom_right_flips_above_cursor(self) -> None:
        corner = QPoint(self._screen.right() - 10, self._screen.bottom() - 60)
        label = self._show(MEDIUM_TEXT, corner)
        self._assert_on_screen(label)
        self.assertLess(label.geometry().bottom(), corner.y())
        self.assertFalse(label.geometry().intersects(QRect(corner, corner)))

    def test_wrapped_tooltip_flipped_by_qt_keeps_its_bottom_edge(self) -> None:
        corner = QPoint(100, self._screen.bottom() - 10)
        unwrapped_bottom = self._show('Short tooltip', corner).geometry().bottom()
        _hide_tooltip()
        label = self._show(MEDIUM_TEXT, corner)
        self.assertLess(unwrapped_bottom, corner.y())
        self.assertEqual(unwrapped_bottom, label.geometry().bottom())
        self._assert_on_screen(label)
