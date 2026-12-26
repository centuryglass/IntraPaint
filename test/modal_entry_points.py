"""Lists the static convenience functions that open a modal dialog, with what each returns when the dialog is cancelled.

These functions run their own event loop in C++, so a test that patches `QDialog.exec` patches them too. `conftest.py`
blocks them during every test, and the command effects sweep records them.
"""
from typing import Any

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox

STATIC_MODAL_FUNCTIONS: tuple[tuple[type[QDialog], dict[str, Any]], ...] = (
    (QMessageBox, {**{name: QMessageBox.StandardButton.NoButton
                      for name in ('critical', 'warning', 'information', 'question')},
                   'about': None, 'aboutQt': None}),
    (QFileDialog, {'getOpenFileName': ('', ''), 'getOpenFileNames': ([], ''), 'getSaveFileName': ('', ''),
                   'getExistingDirectory': ''}),
    (QInputDialog, {'getText': ('', False), 'getInt': (0, False), 'getDouble': (0.0, False), 'getItem': ('', False),
                    'getMultiLineText': ('', False)}),
    (QColorDialog, {'getColor': QColor()}),
    (QFontDialog, {'getFont': (False, None)}),
)
