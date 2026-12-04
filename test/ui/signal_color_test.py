"""Tests for the Ink theme's signal color: where it is marked, and how marked controls and icons draw."""
import sys
from unittest.mock import patch

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox, QPushButton

from intrapaint.ui.ink_style import SIGNAL_PROPERTY, InkStyle, ink_colors, set_signal, signal_color
from intrapaint.ui.modal.modal_utils import request_confirmation, show_error_dialog, show_warning_dialog
from intrapaint.ui.theme import THEME_SYSTEM, apply_theme, THEME_INK
from intrapaint.util.visual.palette_icon import palette_icon
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

ICON_PATH = 'intrapaint/resources/icons/layer/delete_icon.svg'
ICON_SIZE = 16


def _icon_colors(icon_path: str, signal: bool) -> set[int]:
    image = palette_icon(icon_path, signal=signal).pixmap(ICON_SIZE, ICON_SIZE).toImage()
    return {image.pixel(x, y) for x in range(image.width()) for y in range(image.height())
            if QColor(image.pixel(x, y)).alpha() > 0xf0}


def _render(widget: QPushButton | QCheckBox) -> QImage:
    widget.resize(widget.sizeHint())
    return widget.grab().toImage()


def _is_near(color: QColor, expected: QColor, tolerance: int = 40) -> bool:
    return (abs(color.red() - expected.red()) <= tolerance and abs(color.green() - expected.green()) <= tolerance
            and abs(color.blue() - expected.blue()) <= tolerance)


class SignalColorTest(IntraPaintTestCase):
    """The test session applies THEME_INK in conftest.py, so each test starts and ends with it applied."""

    def tearDown(self) -> None:
        apply_theme(THEME_INK)
        super().tearDown()

    def test_ink_style_has_signal_color(self):
        self.assertIsInstance(QApplication.style(), InkStyle)
        self.assertEqual('#ff5145', signal_color().name())
        self.assertEqual('#303134', ink_colors().canvas_surround.name())

    def test_signal_color_missing_without_ink_style(self):
        apply_theme(THEME_SYSTEM)
        self.assertIsNone(signal_color())
        self.assertIsNone(ink_colors())

    def test_signal_button_draws_text_in_signal_color(self):
        """A signal button keeps the plain button fill, and only its text takes the signal color."""
        plain = QPushButton('Discard')
        marked = QPushButton('Discard')
        set_signal(marked)
        self.assertTrue(marked.property(SIGNAL_PROPERTY))
        plain_image = _render(plain)
        marked_image = _render(marked)
        self.assertEqual(plain_image.size(), marked_image.size())
        self.assertNotEqual(plain_image, marked_image)
        self.assertEqual(plain_image.pixel(3, 3), marked_image.pixel(3, 3))
        self.assertTrue(any(_is_near(marked_image.pixelColor(x, y), signal_color())
                            for x in range(marked_image.width()) for y in range(marked_image.height())))
        self.assertFalse(any(_is_near(plain_image.pixelColor(x, y), signal_color())
                             for x in range(plain_image.width()) for y in range(plain_image.height())))

    def test_signal_check_box_fills_with_signal_color(self):
        plain = QCheckBox()
        plain.setChecked(True)
        marked = QCheckBox()
        marked.setChecked(True)
        set_signal(marked)
        marked_image = _render(marked)
        self.assertNotEqual(_render(plain), marked_image)
        marked_colors = {marked_image.pixel(x, y) for x in range(marked_image.width())
                         for y in range(marked_image.height())}
        self.assertIn(signal_color().rgb(), marked_colors)

    def test_signal_icon_uses_signal_color(self):
        self.assertIn(signal_color().rgb(), _icon_colors(ICON_PATH, signal=True))
        self.assertNotIn(signal_color().rgb(), _icon_colors(ICON_PATH, signal=False))

    def test_signal_icon_unchanged_without_signal_color(self):
        apply_theme(THEME_SYSTEM)
        self.assertEqual(_icon_colors(ICON_PATH, signal=False), _icon_colors(ICON_PATH, signal=True))

    def test_confirmation_marks_confirm_button_only_when_discarding_work(self):
        marked: dict[str, bool] = {}

        def _record(box: QMessageBox) -> int:
            button = box.button(QMessageBox.StandardButton.Ok)
            cancel = box.button(QMessageBox.StandardButton.Cancel)
            marked['confirm'] = bool(button.property(SIGNAL_PROPERTY))
            marked['cancel'] = bool(cancel.property(SIGNAL_PROPERTY))
            return int(QMessageBox.StandardButton.Ok)

        with patch.object(QMessageBox, 'exec', _record, create=True):
            self.assertTrue(request_confirmation(None, 'title', 'message', discards_work=True))
            self.assertEqual({'confirm': True, 'cancel': False}, marked)
            self.assertTrue(request_confirmation(None, 'title', 'message'))
            self.assertEqual({'confirm': False, 'cancel': False}, marked)

    def test_message_boxes_are_drawn_by_qt(self):
        """Native message boxes ignore the style, so signal marks would never show."""
        native_options: list[bool] = []

        def _record(box: QMessageBox) -> int:
            native_options.append(box.testOption(QMessageBox.Option.DontUseNativeDialog))
            return int(QMessageBox.StandardButton.Ok)

        with patch.object(QMessageBox, 'exec', _record, create=True):
            request_confirmation(None, 'title', 'message')
            show_error_dialog(None, 'title', 'message')
            show_warning_dialog(None, 'title', 'message', None)
        self.assertEqual([True, True, True], native_options)

    def test_error_dialog_marks_ok_button_only_with_signal(self):
        marked: list[bool] = []

        def _record(box: QMessageBox) -> int:
            marked.append(bool(box.button(QMessageBox.StandardButton.Ok).property(SIGNAL_PROPERTY)))
            return 0

        with patch.object(QMessageBox, 'exec', _record, create=True):
            show_error_dialog(None, 'title', 'message', signal=True)
            show_error_dialog(None, 'title', 'message')
        self.assertEqual([True, False], marked)

    def test_message_boxes_show_title_icon_and_action_button(self):
        seen: list[tuple[str, str, QMessageBox.Icon, list[str]]] = []

        def _record(box: QMessageBox) -> int:
            buttons = [button.text() for button in box.buttons()]
            seen.append((box.text(), box.informativeText(), box.icon(), buttons))
            return 0

        with patch.object(QMessageBox, 'exec', _record, create=True):
            request_confirmation(None, 'Quit <now>?', 'Line 1\nLine 2', confirm_label='Quit without saving')
            show_warning_dialog(None, 'title', 'message', None)
            show_error_dialog(None, 'title', 'message')
        confirm, warning, error = seen
        self.assertEqual('<b>Quit &lt;now&gt;?</b>', confirm[0])
        self.assertEqual('Line 1<br>Line 2', confirm[1])
        self.assertEqual(QMessageBox.Icon.Question, confirm[2])
        self.assertIn('Quit without saving', confirm[3])
        self.assertEqual(QMessageBox.Icon.Warning, warning[2])
        self.assertEqual(QMessageBox.Icon.Critical, error[2])

    def test_message_boxes_render_message_markup_and_escape_exceptions(self):
        """A string message keeps its tags, while an exception's text displays as written."""
        messages: list[str] = []

        def _record(box: QMessageBox) -> int:
            messages.append(box.informativeText())
            return 0

        with patch.object(QMessageBox, 'exec', _record, create=True):
            show_warning_dialog(None, 'title', '<p>Deleted:</p><ul><li>layer</li></ul>', None)
            show_error_dialog(None, 'title', ValueError('bad <tag> & value'))
        self.assertEqual(['<p>Deleted:</p><ul><li>layer</li></ul>', 'bad &lt;tag&gt; &amp; value'], messages)
