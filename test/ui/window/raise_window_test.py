"""Tests that `raise_window` brings an open, hidden-behind or minimized window to the front."""
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from intrapaint.ui.window.raise_window import raise_window
from test.base_test_case import IntraPaintTestCase


class RaiseWindowTest(IntraPaintTestCase):
    """Calls `raise_window` on a plain top-level widget."""

    def setUp(self) -> None:
        super().setUp()
        self.window = QWidget()

    def test_raises_and_activates_a_visible_window(self) -> None:
        """A visible window keeps its place and is raised and activated."""
        self.window.show()
        self.window.move(40, 50)
        with patch.object(self.window, 'raise_') as raised, patch.object(self.window, 'activateWindow') as activated:
            raise_window(self.window)
        raised.assert_called_once()
        activated.assert_called_once()
        self.assertEqual((40, 50), (self.window.x(), self.window.y()))

    def test_shows_a_hidden_window(self) -> None:
        """A window that isn't showing is shown."""
        raise_window(self.window)
        self.assertTrue(self.window.isVisible())

    def test_restores_a_minimized_window(self) -> None:
        """A minimized window is restored, not left minimized."""
        self.window.show()
        self.window.setWindowState(Qt.WindowState.WindowMinimized)
        self.assertTrue(self.window.isMinimized())
        raise_window(self.window)
        self.assertFalse(self.window.isMinimized())
