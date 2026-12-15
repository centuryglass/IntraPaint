"""Brings an already-open top-level window to the front and gives it focus."""
from PySide6.QtWidgets import QWidget


def raise_window(window: QWidget) -> None:
    """Shows `window` if hidden, restores it if minimized, and raises and activates it.

    `raise_()` alone leaves a window behind the main window on some window managers and leaves a minimized window
    minimized, so a menu action that reopens a non-modal window calls this instead.
    """
    if window.isMinimized():
        window.showNormal()
    else:
        window.show()
    window.raise_()
    window.activateWindow()
