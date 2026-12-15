"""A read-only log text view that follows new lines while scrolled to the end, and otherwise keeps its position.

The view starts following. Scrolling away from the end stops following, and scrolling back to the end resumes it.
`set_log` replaces the whole text, so callers can rebuild it from their own list of lines on every change.
"""
from typing import Optional

from PySide6.QtWidgets import QPlainTextEdit, QWidget


class LogView(QPlainTextEdit):
    """Read-only, wrapping log text that stays at the end while following, and at its scroll position otherwise."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._follows_end = True
        # Set while `set_log` replaces the text, whose clear and refill move the scroll bar without the user:
        self._replacing = False
        scroll_bar = self.verticalScrollBar()
        scroll_bar.valueChanged.connect(self._scrolled)
        scroll_bar.rangeChanged.connect(self._range_changed)

    def follows_end(self) -> bool:
        """Returns whether the view stays scrolled to the end as its text grows."""
        return self._follows_end

    def set_log(self, text: str, scroll_to_end: bool = False) -> None:
        """Replaces the log text, keeping the scroll position unless following. `scroll_to_end` starts following, for
        a log the view did not show before."""
        if scroll_to_end:
            self._follows_end = True
        if self.toPlainText() == text:
            if scroll_to_end:
                self._scroll_to_end()
            return
        scroll_bar = self.verticalScrollBar()
        position = scroll_bar.value()
        self._replacing = True
        try:
            self.setPlainText(text)
        finally:
            self._replacing = False
        if self._follows_end:
            self._scroll_to_end()
        else:
            scroll_bar.setValue(position)

    def _scroll_to_end(self) -> None:
        scroll_bar = self.verticalScrollBar()
        scroll_bar.setValue(scroll_bar.maximum())

    def _scrolled(self, value: int) -> None:
        if not self._replacing:
            self._follows_end = value >= self.verticalScrollBar().maximum()

    def _range_changed(self, _minimum: int, _maximum: int) -> None:
        """Keeps a following view at the end when new text, wrapping or a resize changes the scroll range."""
        if self._follows_end:
            self._scroll_to_end()
