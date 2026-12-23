"""`ControlNetNote`, the Image Generation panel's stand-in for the ControlNet dock's badge while that dock is removed.

`GeneratorManager` sets its text, tooltip and caution state from the same unit counts as the badge, and opens the
ControlNet dock when it is clicked.
"""
from typing import Optional

from PySide6.QtWidgets import QPushButton, QWidget

from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.ink_style import caution_text_palette


class ControlNetNote(QPushButton):
    """A flat button above Generate naming the enabled ControlNet units. Hidden while its text is empty."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        set_help_id(self, HelpIds.PANEL_CONTROLNET)
        self.setFlat(True)
        self._caution = False
        self.hide()

    @property
    def caution(self) -> bool:
        """Whether the note marks units that won't apply as set, and takes the caution color."""
        return self._caution

    def set_note(self, text: str, tooltip: str = '', caution: bool = False) -> None:
        """Sets the note's text, tooltip and caution state. Empty text hides the note."""
        self.setText(text)
        self.setToolTip(tooltip)
        self._caution = caution
        self.setPalette(caution_text_palette(caution))
        self.setVisible(text != '')
