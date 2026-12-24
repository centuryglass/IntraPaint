"""Tests that the History panel lists the undo history, and that picking a row goes to its state."""
import sys

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from intrapaint.config.application_config import AppConfig
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.panel.history_panel import START_ROW_LABEL, HistoryPanel
from intrapaint.undo_actions import UndoAction, undo_action_names
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING
from test.base_test_case import IntraPaintTestCase

app = QApplication.instance() or QApplication(sys.argv)

IMAGE_SIZE = QSize(32, 32)
COLORS = ('red', 'green', 'blue', 'yellow')


class HistoryPanelTest(IntraPaintTestCase):
    """Tests a HistoryPanel that follows an ImageStack's history."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, IMAGE_SIZE, IMAGE_SIZE, self.undo_stack, self.app_config,
                                      self.cache)
        self.layer = self.image_stack.create_layer()
        self.undo_stack.clear()
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.panel = HistoryPanel(self.undo_stack, self.app_state)
        self.panel.resize(300, 400)
        self.panel.show()

    def _rows(self) -> list[str]:
        model = self.panel.list_view.model()
        return [model.index(row, 0).data() for row in range(model.rowCount())]

    def _bold_rows(self) -> list[int]:
        model = self.panel.list_view.model()
        fonts = [model.index(row, 0).data(Qt.ItemDataRole.FontRole) for row in range(model.rowCount())]
        return [row for row, font in enumerate(fonts) if font is not None and font.bold()]

    def _dimmed_rows(self) -> list[int]:
        model = self.panel.list_view.model()
        return [row for row in range(model.rowCount())
                if model.index(row, 0).data(Qt.ItemDataRole.ForegroundRole) is not None]

    def _click(self, row: int) -> None:
        view = self.panel.list_view
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                         pos=view.visualRect(view.model().index(row, 0)).center())

    def _render(self) -> QImage:
        self.image_stack.flush_render()
        return self.image_stack.qimage()

    def _paint(self, color: str) -> None:
        image = QImage(IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(color))
        self.layer.image = image

    def _commit(self, name: str) -> None:
        self.undo_stack.commit_action(lambda: None, lambda: None, name)

    def _assert_history(self, names: list[str], position: int) -> None:
        self.assertEqual(self._rows(), [START_ROW_LABEL, *names])
        self.assertEqual(self._bold_rows(), [position])
        self.assertEqual(self._dimmed_rows(), list(range(position + 1, len(names) + 1)))
        self.assertEqual(self.panel.list_view.currentIndex().row(), position)

    def test_rows_follow_history(self) -> None:
        """The rows match the history after commits, undo, redo, a commit that discards undone steps, and a clear."""
        self._assert_history([], 0)
        self._commit('a')
        self._commit('b')
        self._commit('c')
        self._assert_history(['a', 'b', 'c'], 3)
        self.undo_stack.undo()
        self.undo_stack.undo()
        self._assert_history(['a', 'b', 'c'], 1)
        self.undo_stack.redo()
        self._assert_history(['a', 'b', 'c'], 2)
        self._commit('d')
        self._assert_history(['a', 'b', 'd'], 3)
        self.undo_stack.clear()
        self._assert_history([], 0)

    def test_step_limit_drops_oldest_row(self) -> None:
        """A commit into a full history replaces the oldest row, though the undo count stays the same."""
        self.app_config.set(AppConfig.MAX_UNDO, 2)
        self.undo_stack.clear()
        for name in ('a', 'b', 'c'):
            self._commit(name)
        self._assert_history(['b', 'c'], 2)

    def test_memory_limit_drops_released_rows(self) -> None:
        """Steps that the memory limit released have no row, and the first row undoes only the kept steps."""
        limit = self.app_config.get(AppConfig.UNDO_MEMORY_LIMIT) * 1024 * 1024
        self._commit('small')
        self.undo_stack.commit_action(lambda: None, lambda: None, 'large', done_buffers={1: limit + 1},
                                      undone_buffers={1: limit + 1})
        self._assert_history(['large'], 1)
        self._click(0)
        self._assert_history(['large'], 0)

    def test_document_actions_have_names(self) -> None:
        """A real edit shows its translated name."""
        self._paint('red')
        self.image_stack.create_layer()
        names = undo_action_names()
        self._assert_history([names[UndoAction.LAYER_IMAGE], names[UndoAction.CREATE_LAYER]], 2)

    def test_click_matches_undo_and_redo(self) -> None:
        """Clicking any row gives the image that the same number of undo or redo calls gives."""
        for color in COLORS:
            self._paint(color)
        expected = [self._render()]
        for _ in COLORS:
            self.undo_stack.undo()
            expected.insert(0, self._render())
        self.assertEqual(self.undo_stack.undo_count(), 0)
        for row in (3, 1, 4, 0, 2):
            with self.subTest(row=row):
                self._click(row)
                self.assertEqual(self.undo_stack.undo_count(), row)
                self.assertEqual(self._bold_rows(), [row])
                self.assert_images_equal(self._render(), expected[row])

    def test_arrow_keys_wait_for_enter(self) -> None:
        """Arrow keys move the highlight without changing the history, and Enter goes to the highlighted row."""
        self._commit('a')
        self._commit('b')
        view = self.panel.list_view
        QTest.keyClick(view, Qt.Key.Key_Up)
        QTest.keyClick(view, Qt.Key.Key_Up)
        self.assertEqual(view.currentIndex().row(), 0)
        self.assertEqual(self.undo_stack.undo_count(), 2)
        QTest.keyClick(view, Qt.Key.Key_Return)
        self._assert_history(['a', 'b'], 0)

    def test_open_gesture_is_the_current_row(self) -> None:
        """A gesture that is still open has a row, and clicking the row before it undoes the gesture."""
        self._commit('a')
        self._commit('undone')
        self.undo_stack.undo()
        self.undo_stack.begin_gesture('gesture')
        self._assert_history(['a', 'undone'], 1)
        self._commit('b')
        self._assert_history(['a', 'gesture'], 2)
        self._click(1)
        self._assert_history(['a', 'gesture'], 1)

    def test_disabled_while_undo_is_unavailable(self) -> None:
        """While something else blocks editing, the panel is disabled and clicks do nothing."""
        self._commit('a')
        self.app_state.set_app_state(APP_STATE_LOADING)
        self.assertFalse(self.panel.isEnabled())
        self._click(0)
        self.assertEqual(self.undo_stack.undo_count(), 1)
        self.app_state.set_app_state(APP_STATE_EDITING)
        self.assertTrue(self.panel.isEnabled())

    def test_empty_area_click_does_nothing(self) -> None:
        """A click below the last row leaves the history alone."""
        self._commit('a')
        viewport = self.panel.list_view.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(5, viewport.height() - 5))
        self.assertEqual(self.undo_stack.undo_count(), 1)
