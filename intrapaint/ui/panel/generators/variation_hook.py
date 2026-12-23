"""Gives generation setting fields a "Test variations..." context menu entry.

The hook stays unaware of the backend: the generator sets `VariationHook.available_check` and
`VariationHook.blocked_reason` and connects `VariationHook.requested`, then opens the popup and runs the sweep.
"""
from functools import partial
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from intrapaint.controller.image_generation.variation_sweep import SweepTarget

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.generators.variation_hook'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


MENU_TEXT_TEST_VARIATIONS = _tr('Test variations...')
MENU_TEXT_TEST_VARIATIONS_BLOCKED = _tr('Test variations... ({reason})',
                                        'Disabled menu entry, such as "Test variations... (ComfyUI only)"')

# Returns a field's sweep target and its label when its menu opens, or None while the field offers no sweep:
TargetResolver = Callable[[], Optional[tuple[SweepTarget, str]]]


class VariationHook(QObject):
    """Offers "Test variations..." in the context menu of the fields it is installed on.

    `available_check` says whether a target can be swept right now. No field shows the menu until it is set, or while
    it rejects the field's target, unless `blocked_reason` returns a reason for the target. The menu then shows the
    entry disabled, with the reason in its text.
    """

    requested = Signal(object, str)
    """Emitted with a `SweepTarget` and its field's label when the user chooses "Test variations..."."""

    def __init__(self) -> None:
        super().__init__()
        self.available_check: Optional[Callable[[SweepTarget], bool]] = None
        self.blocked_reason: Optional[Callable[[SweepTarget], Optional[str]]] = None

    def install(self, field: QWidget, key: str, label: str) -> None:
        """Gives `field` the context menu for config value `key`, shown as `label`."""
        self.install_resolved(field, partial(_fixed_target, key, label))

    def install_resolved(self, field: QWidget, resolve: TargetResolver) -> None:
        """Gives `field` the context menu for the target `resolve` returns each time the menu opens."""
        field.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        field.customContextMenuRequested.connect(partial(self._show_resolved_menu, resolve))

    def build_menu(self, target: SweepTarget, label: str) -> Optional[QMenu]:
        """Returns the context menu for `target`, or None while it can't be swept for no stated reason."""
        # pylint: disable=not-callable
        check = self.available_check
        if check is None or not check(target):
            reason = None if self.blocked_reason is None else self.blocked_reason(target)
            if reason is None:
                return None
            menu = QMenu()
            menu.addAction(MENU_TEXT_TEST_VARIATIONS_BLOCKED.format(reason=reason)).setEnabled(False)
            return menu
        menu = QMenu()
        action = menu.addAction(MENU_TEXT_TEST_VARIATIONS)
        action.triggered.connect(partial(self.requested.emit, target, label))
        return menu

    def build_resolved_menu(self, resolve: TargetResolver) -> Optional[QMenu]:
        """Returns the context menu for the target `resolve` returns now, or None if there is none to sweep."""
        resolved = resolve()
        if resolved is None:
            return None
        return self.build_menu(*resolved)

    def _show_resolved_menu(self, resolve: TargetResolver, _pos: QPoint) -> None:
        menu = self.build_resolved_menu(resolve)
        if menu is not None:
            menu.exec(QCursor.pos())
            menu.deleteLater()


def _fixed_target(key: str, label: str) -> tuple[SweepTarget, str]:
    return key, label
