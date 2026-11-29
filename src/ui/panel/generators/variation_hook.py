"""Gives generation setting fields a "Test variations..." context menu entry.

The hook stays unaware of the backend: the generator sets `VariationHook.available_check` and connects
`VariationHook.requested`, then opens the popup and runs the sweep.
"""
from functools import partial
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QMenu, QWidget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.generators.variation_hook'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


MENU_TEXT_TEST_VARIATIONS = _tr('Test variations...')


class VariationHook(QObject):
    """Offers "Test variations..." in the context menu of the fields it is installed on.

    `available_check` says whether a config key can be swept right now. No field shows the menu until it is set, or
    while it rejects the field's key.
    """

    requested = Signal(str, str)
    """Emitted with a config key and its field's label when the user chooses "Test variations..."."""

    def __init__(self) -> None:
        super().__init__()
        self.available_check: Optional[Callable[[str], bool]] = None

    def install(self, field: QWidget, key: str, label: str) -> None:
        """Gives `field` the context menu for config value `key`, shown as `label`."""
        field.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        field.customContextMenuRequested.connect(partial(self._show_menu, key, label))

    def build_menu(self, key: str, label: str) -> Optional[QMenu]:
        """Returns the context menu for `key`, or None while it can't be swept."""
        check = self.available_check
        if check is None or not check(key):  # pylint: disable=not-callable
            return None
        menu = QMenu()
        action = menu.addAction(MENU_TEXT_TEST_VARIATIONS)
        action.triggered.connect(partial(self.requested.emit, key, label))
        return menu

    def _show_menu(self, key: str, label: str, _pos: QPoint) -> None:
        menu = self.build_menu(key, label)
        if menu is not None:
            menu.exec(QCursor.pos())
            menu.deleteLater()
