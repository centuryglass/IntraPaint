"""A wrapping grid of clickable color swatches, built on `SwatchGrid`.

Colors with alpha show over a checkerboard. The swatch matching `set_current_color` gets a highlighted border. A left
click emits `color_clicked` on release; callers treat it as a finished choice.

Dragging a swatch carries its color as `QMimeData` color data, which other color widgets accept. With
`accept_drops` set, a dropped color emits `color_dropped` with the insertion index under the drop point.
"""
from typing import Optional

from PySide6.QtCore import QMimeData, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from intrapaint.ui.widget.color_picker.color_drag import start_color_drag
from intrapaint.ui.widget.swatch_grid import SwatchGrid
from intrapaint.util.visual.image_utils import tile_pattern_fill

SWATCH_SIZE = 20
CHECKER_TILE_SIZE = 5


def color_key(color: QColor) -> str:
    """Returns the `#aarrggbb` string the grid uses to compare colors."""
    return color.name(QColor.NameFormat.HexArgb)


class ColorSwatchGrid(SwatchGrid[QColor]):
    """A wrapping grid of clickable color swatches."""

    SWATCH_WIDTH = SWATCH_SIZE
    SWATCH_HEIGHT = SWATCH_SIZE

    color_clicked = Signal(QColor)
    # Emits the dropped color and the index it should be inserted before.
    color_dropped = Signal(QColor, int)

    def colors(self) -> list[QColor]:
        """Returns the displayed colors, in order."""
        return [QColor(color) for color in self.items()]

    def set_colors(self, colors: list[QColor]) -> None:
        """Displays a list of colors, left to right then top to bottom."""
        self.set_items([QColor(color) for color in colors])

    def set_current_color(self, color: QColor) -> None:
        """Highlights the swatch that matches a color, if any."""
        self.set_current_key(color_key(color))

    def item_key(self, item: QColor) -> str:
        """Returns the color's `#aarrggbb` string."""
        return color_key(item)

    def _paint_swatch(self, painter: QPainter, bounds: QRect, item: QColor) -> None:
        if item.alpha() < 255:
            tile_pattern_fill(painter, bounds, CHECKER_TILE_SIZE, Qt.GlobalColor.lightGray, Qt.GlobalColor.darkGray)
        painter.fillRect(bounds, item)

    def _tooltip(self, item: QColor) -> str:
        return color_key(item)

    def _start_drag(self, item: QColor) -> None:
        start_color_drag(self, QColor(item), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)

    def _item_from_mime(self, mime_data: QMimeData) -> Optional[QColor]:
        if not mime_data.hasColor():
            return None
        color = QColor(mime_data.colorData())
        return color if color.isValid() else None

    def _emit_clicked(self, item: QColor) -> None:
        self.color_clicked.emit(QColor(item))

    def _emit_dropped(self, item: QColor, index: int) -> None:
        self.color_dropped.emit(item, index)
