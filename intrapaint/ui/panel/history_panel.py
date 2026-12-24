"""Lists the undo history's steps by name, and undoes or redoes to the one the user picks.

It fills the History dock. The rows are the entries of `UndoStack.entry_labels`, oldest first, under a first row for the
state before all of them. So a row's number is the `UndoStack.history_position` it stands for.

The current state's row is bold, and is highlighted whenever the history changes. The arrow keys move the highlight
without changing the image, and Enter goes to the highlighted row.
"""
from typing import Any, Optional

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPersistentModelIndex, QSize, Qt
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import QAbstractItemView, QApplication, QListView, QVBoxLayout, QWidget

from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.layout.panel_fit import set_own_side_width
from intrapaint.undo_stack import UndoStack, UndoStackRef
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_NO_IMAGE

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.history_panel'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LIST_NAME = _tr('Undo history')
START_ROW_LABEL = _tr('Start of history')

# The rows the list always has room for, and the characters of a row's name:
MIN_VISIBLE_ROWS = 3
MIN_VISIBLE_CHARACTERS = 10


class HistoryModel(QAbstractListModel):
    """The history's rows: the state before every step, then the state after each one."""

    def __init__(self) -> None:
        super().__init__()
        self._rows = [START_ROW_LABEL]
        self._position = 0

    @property
    def position(self) -> int:
        """The row of the image's current state."""
        return self._position

    def set_history(self, labels: list[str], position: int) -> None:
        """Shows a history's entries, of which the first `position` are done."""
        rows = [START_ROW_LABEL, *labels]
        if rows == self._rows:
            self._position = position
            self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))
            return
        self.beginResetModel()
        self._rows = rows
        self._position = position
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()  # pylint: disable=invalid-name
                 ) -> int:
        """Returns the number of steps, plus one for the start of the history."""
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        """Returns a row's name, in bold for the current state and dimmed for an undone step."""
        if not index.isValid():
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self._rows[index.row()]
        if role == Qt.ItemDataRole.FontRole and index.row() == self._position:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.ForegroundRole and index.row() > self._position:
            return QApplication.palette().brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        return None


class _HistoryList(QListView):
    """A list that can shrink to a few short rows. Longer names are elided, and more rows scroll."""

    def minimumSizeHint(self) -> QSize:  # pylint: disable=invalid-name
        """Returns room for `MIN_VISIBLE_ROWS` rows of `MIN_VISIBLE_CHARACTERS` average characters."""
        frame = 2 * self.frameWidth()
        width = self.fontMetrics().averageCharWidth() * MIN_VISIBLE_CHARACTERS + self.verticalScrollBar().sizeHint(
            ).width()
        return QSize(width + frame, max(self.sizeHintForRow(0), 0) * MIN_VISIBLE_ROWS + frame)


class HistoryPanel(QWidget):
    """Shows the undo history, and goes to a step when its row is clicked. See the module docstring."""

    def __init__(self, undo_stack: UndoStack, app_state: AppStateTracker, parent: Optional[QWidget] = None) -> None:
        """Follows `undo_stack`. The panel is enabled in the same application states as the Edit menu's undo."""
        super().__init__(parent)
        self._undo_stack = UndoStackRef(undo_stack)
        self._model = HistoryModel()
        self._list = _HistoryList()
        self._list.setModel(self._model)
        self._list.setAccessibleName(LIST_NAME)
        self._list.setUniformItemSizes(True)
        self._list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setTextElideMode(Qt.TextElideMode.ElideRight)
        set_help_id(self._list, HelpIds.PANEL_HISTORY)
        set_own_side_width(self._list)
        self.setFocusProxy(self._list)
        QVBoxLayout(self).addWidget(self._list)

        self._list.clicked.connect(self._go_to_row)
        self._list.activated.connect(self._go_to_row)
        undo_stack.history_changed.connect(self._update_rows)
        app_state.set_enabled_states(self, [APP_STATE_EDITING, APP_STATE_NO_IMAGE])
        self._update_rows()

    @property
    def list_view(self) -> QListView:
        """The list of history rows."""
        return self._list

    def _go_to_row(self, index: QModelIndex) -> None:
        # Some styles emit both `clicked` and `activated` for one click. The second finds nothing left to do.
        self._undo_stack().jump_to(index.row())

    def _update_rows(self) -> None:
        undo_stack = self._undo_stack()
        self._model.set_history(undo_stack.entry_labels(), undo_stack.history_position())
        current = self._model.index(self._model.position)
        self._list.setCurrentIndex(current)
        self._list.scrollTo(current)
