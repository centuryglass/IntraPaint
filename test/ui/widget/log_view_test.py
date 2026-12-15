"""Tests for `LogView`'s scrolling as its text changes."""
from intrapaint.ui.widget.log_view import LogView
from test.base_test_case import IntraPaintTestCase


def _lines(count: int) -> str:
    return '\n'.join(f'line {i}' for i in range(count))


class LogViewTest(IntraPaintTestCase):
    """A log view follows the end until scrolled away, and keeps its place while scrolled away."""

    def setUp(self) -> None:
        super().setUp()
        self.view = LogView()
        self.view.resize(200, 100)
        self.view.show()
        self.scroll_bar = self.view.verticalScrollBar()

    def test_starts_at_the_end(self) -> None:
        """A view given a long log shows its end."""
        self.view.set_log(_lines(100))
        self.assertGreater(self.scroll_bar.maximum(), 0)
        self.assertEqual(self.scroll_bar.value(), self.scroll_bar.maximum())

    def test_follows_new_lines_at_the_end(self) -> None:
        """New lines keep a view at the end, including one scrolled back to the end."""
        self.view.set_log(_lines(100))
        self.view.set_log(_lines(150))
        self.assertEqual(self.scroll_bar.value(), self.scroll_bar.maximum())
        self.scroll_bar.setValue(0)
        self.scroll_bar.setValue(self.scroll_bar.maximum())
        self.view.set_log(_lines(200))
        self.assertTrue(self.view.follows_end())
        self.assertEqual(self.scroll_bar.value(), self.scroll_bar.maximum())

    def test_keeps_position_when_scrolled_away(self) -> None:
        """New lines leave a view scrolled away from the end where it was, until `scroll_to_end` is set."""
        self.view.set_log(_lines(100))
        self.scroll_bar.setValue(10)
        self.assertFalse(self.view.follows_end())
        self.view.set_log(_lines(150))
        self.assertEqual(self.scroll_bar.value(), 10)
        self.view.set_log(_lines(150), scroll_to_end=True)
        self.assertEqual(self.scroll_bar.value(), self.scroll_bar.maximum())
        self.assertTrue(self.view.follows_end())

    def test_follows_while_hidden(self) -> None:
        """A view that gets lines while hidden shows the end once shown."""
        self.view.hide()
        self.view.set_log(_lines(100))
        self.view.show()
        self.assertEqual(self.scroll_bar.value(), self.scroll_bar.maximum())
