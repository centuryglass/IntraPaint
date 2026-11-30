"""The scrolling controls column that dialogs with a preview share.

The column has a fixed width beside the preview, and grows past it to fit controls that need more, so it never cuts
them off or scrolls sideways. `set_stacked(True)` lets it span the dialog's width instead, for a dialog laid out top to
bottom.
"""
from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QBoxLayout, QDialog, QScrollArea, QSizePolicy, QWidget

QWIDGETSIZE_MAX = 16777215
# A dialog opens no larger than this fraction of the screen:
MAX_SCREEN_FRACTION = 0.8


class ControlsColumn(QScrollArea):
    """A frameless vertical scroll area around a dialog's controls, as wide as its column width or the controls'
    minimum width, whichever is larger.

    The horizontal scroll bar is always off. A resizable scroll area never makes its widget narrower than the widget's
    minimum size hint, so content wider than the viewport would be cut off: the column widens instead, whenever the
    controls' layout changes or the vertical scroll bar appears or disappears.
    """

    def __init__(self, controls: QWidget, width: int) -> None:
        super().__init__()
        self._column_width = width
        self._stacked = False
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(controls)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        controls.installEventFilter(self)
        self.verticalScrollBar().rangeChanged.connect(self._fit_width)
        self._fit_width()

    def set_stacked(self, stacked: bool) -> None:
        """Widens the column to the dialog's width when stacked, or fits it to its column width and controls."""
        self._stacked = stacked
        self.setSizePolicy(QSizePolicy.Policy.Expanding if stacked else QSizePolicy.Policy.Fixed,
                           QSizePolicy.Policy.Preferred if stacked else QSizePolicy.Policy.Expanding)
        if stacked:
            self.setMinimumWidth(0)
            self.setMaximumWidth(QWIDGETSIZE_MAX)
        else:
            self._fit_width()

    def fitted_width(self) -> int:
        """Returns the width an unstacked column takes: its column width, or the controls' minimum width plus the
        vertical scroll bar's when it is shown, whichever is larger."""
        controls = self.widget()
        if controls is None:
            return self._column_width
        content_width = controls.minimumSizeHint().width()
        scroll_bar = self.verticalScrollBar()
        if self.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOn \
                or (self.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
                    and scroll_bar.maximum() > scroll_bar.minimum()):
            content_width += scroll_bar.sizeHint().width()
        return max(self._column_width, content_width)

    def _fit_width(self, *_) -> None:
        if not self._stacked:
            self.setFixedWidth(self.fitted_width())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # pylint: disable=invalid-name
        """Refits the column when the controls' layout changes."""
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self._fit_width()
        return super().eventFilter(watched, event)


def stack_body_for_size(body: QBoxLayout, column: ControlsColumn, width: int, height: int) -> None:
    """Lays `body` out top to bottom while the dialog is taller than it is wide, and left to right otherwise."""
    stacked = height > width
    direction = QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
    if body.direction() != direction:
        body.setDirection(direction)
        column.set_stacked(stacked)


def fit_dialog_to_screen(dialog: QDialog, preferred: QSize) -> None:
    """Resizes a dialog to `preferred`, bounded by a fraction of the screen but never below its minimum size."""
    size = preferred
    screen = dialog.screen()
    if screen is not None:
        available = screen.availableGeometry().size()
        size = size.boundedTo(QSize(round(available.width() * MAX_SCREEN_FRACTION),
                                    round(available.height() * MAX_SCREEN_FRACTION)))
    dialog.resize(size.expandedTo(dialog.minimumSizeHint()))
