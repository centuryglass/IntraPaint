"""QComboBox used to select between brush/fill patterns."""
from typing import Optional

from PySide6.QtCore import QSize, QRect, QRectF
from PySide6.QtGui import QBrush, Qt, QPixmap, QPainter, QColor, QImage
from PySide6.QtWidgets import QApplication, QComboBox, QWidget

from intrapaint.config.cache import Cache
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.util.shared_constants import ICON_SIZE, SMALL_ICON_SIZE
from intrapaint.util.visual.gradient import Gradient

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.input_fields.fill_style_combo_box'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


BRUSH_PATTERN_SOLID = 'Solid'
BRUSH_PATTERN_NONE = 'None'
BRUSH_PATTERN_DENSE_1 = 'Dithered, 94%'
BRUSH_PATTERN_DENSE_2 = 'Dithered, 88%'
BRUSH_PATTERN_DENSE_3 = 'Dithered, 62%'
BRUSH_PATTERN_DENSE_4 = 'Dithered, 50%'
BRUSH_PATTERN_DENSE_5 = 'Dithered, 38%'
BRUSH_PATTERN_DENSE_6 = 'Dithered, 12%'
BRUSH_PATTERN_DENSE_7 = 'Dithered, 6%'
BRUSH_PATTERN_HORIZONTAL = 'Horizontal lines'
BRUSH_PATTERN_VERTICAL = 'Vertical lines'
BRUSH_PATTERN_CROSSED = 'Crossed lines'
BRUSH_PATTERN_DIAGONAL_1 = 'Diagonal lines 1'
BRUSH_PATTERN_DIAGONAL_2 = 'Diagonal lines 2'
BRUSH_PATTERN_DIAGONAL_CROSSED = 'Diagonal crossed lines'

# Translated item text for each option name. The option names are what `Cache` stores.
_PATTERN_LABELS = {
    BRUSH_PATTERN_SOLID: _tr('Solid'),
    BRUSH_PATTERN_NONE: _tr('None'),
    BRUSH_PATTERN_DENSE_1: _tr('Dithered, 94%'),
    BRUSH_PATTERN_DENSE_2: _tr('Dithered, 88%'),
    BRUSH_PATTERN_DENSE_3: _tr('Dithered, 62%'),
    BRUSH_PATTERN_DENSE_4: _tr('Dithered, 50%'),
    BRUSH_PATTERN_DENSE_5: _tr('Dithered, 38%'),
    BRUSH_PATTERN_DENSE_6: _tr('Dithered, 12%'),
    BRUSH_PATTERN_DENSE_7: _tr('Dithered, 6%'),
    BRUSH_PATTERN_DIAGONAL_1: _tr('Diagonal lines 1'),
    BRUSH_PATTERN_DIAGONAL_2: _tr('Diagonal lines 2'),
    BRUSH_PATTERN_HORIZONTAL: _tr('Horizontal lines'),
    BRUSH_PATTERN_VERTICAL: _tr('Vertical lines'),
    BRUSH_PATTERN_CROSSED: _tr('Crossed lines'),
    BRUSH_PATTERN_DIAGONAL_CROSSED: _tr('Diagonal crossed lines'),
}

# Item data role holding the untranslated option name that is saved in `Cache`; the item text is its translation.
KEY_ROLE = Qt.ItemDataRole.UserRole + 1


class FillStyleComboBox(QComboBox):
    """QComboBox used to select between brush/fill patterns"""

    _brush_styles = {
        BRUSH_PATTERN_SOLID: Qt.BrushStyle.SolidPattern,
        BRUSH_PATTERN_NONE: Qt.BrushStyle.NoBrush,
        BRUSH_PATTERN_DENSE_1: Qt.BrushStyle.Dense1Pattern,
        BRUSH_PATTERN_DENSE_2: Qt.BrushStyle.Dense2Pattern,
        BRUSH_PATTERN_DENSE_3: Qt.BrushStyle.Dense3Pattern,
        BRUSH_PATTERN_DENSE_4: Qt.BrushStyle.Dense4Pattern,
        BRUSH_PATTERN_DENSE_5: Qt.BrushStyle.Dense5Pattern,
        BRUSH_PATTERN_DENSE_6: Qt.BrushStyle.Dense6Pattern,
        BRUSH_PATTERN_DENSE_7: Qt.BrushStyle.Dense7Pattern,
        BRUSH_PATTERN_HORIZONTAL: Qt.BrushStyle.HorPattern,
        BRUSH_PATTERN_VERTICAL: Qt.BrushStyle.VerPattern,
        BRUSH_PATTERN_CROSSED: Qt.BrushStyle.CrossPattern,
        BRUSH_PATTERN_DIAGONAL_1: Qt.BrushStyle.BDiagPattern,
        BRUSH_PATTERN_DIAGONAL_2: Qt.BrushStyle.FDiagPattern,
        BRUSH_PATTERN_DIAGONAL_CROSSED: Qt.BrushStyle.DiagCrossPattern
    }

    @staticmethod
    def get_style(name: str) -> Qt.BrushStyle:
        """Returns the brush style associated with an untranslated option name (the `BRUSH_PATTERN_*` constants)."""
        return FillStyleComboBox._brush_styles[name]

    def __init__(self, cache: Optional[Cache] = None, cache_key: Optional[str] = None,
                 include_no_fill_option=False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setIconSize(QSize(SMALL_ICON_SIZE, SMALL_ICON_SIZE))

        for brush_name, brush_style in FillStyleComboBox._brush_styles.items():
            if brush_name == BRUSH_PATTERN_NONE and not include_no_fill_option:
                continue
            icon = FillStyleComboBox._draw_icon(brush_style, Qt.GlobalColor.black, Qt.GlobalColor.white)
            self.addItem(icon, _PATTERN_LABELS[brush_name], brush_style)
            self.setItemData(self.count() - 1, brush_name, KEY_ROLE)

        self.set_option(BRUSH_PATTERN_SOLID)

        if cache is None or cache_key is None:
            assert cache is None and cache_key is None, 'A bound box takes both a cache and a key'
            return
        self.setToolTip(cache.get_tooltip(cache_key))
        set_help_id(self, help_id_for_config_key(cache_key))

        def _update_config(_: int) -> None:
            cache.set(cache_key, self.option())
        self.currentIndexChanged.connect(_update_config)

        def _update_from_config(new_pattern_name: str) -> None:
            if self.findData(new_pattern_name, KEY_ROLE) >= 0 and self.option() != new_pattern_name:
                self.set_option(new_pattern_name)
        cache.connect(self, cache_key, _update_from_config)
        _update_from_config(cache.get(cache_key))

    def option(self) -> str:
        """Returns the untranslated name of the selected option."""
        return str(self.currentData(KEY_ROLE))

    def set_option(self, pattern_name: str) -> None:
        """Selects an option by its untranslated name."""
        index = self.findData(pattern_name, KEY_ROLE)
        if index < 0:
            raise ValueError(f'Unknown brush pattern {pattern_name}')
        self.setCurrentIndex(index)

    @staticmethod
    def _draw_icon(brush_style: Qt.BrushStyle, color: QColor | Qt.GlobalColor,
                   bg_color: QColor | Qt.GlobalColor) -> QPixmap:
        icon = QPixmap(QSize(ICON_SIZE, ICON_SIZE))
        icon.fill(bg_color)
        painter = QPainter(icon)
        painter.drawRect(QRect(0, 0, ICON_SIZE - 1, ICON_SIZE - 1))
        brush = QBrush(brush_style)
        brush.setColor(color)
        painter.fillRect(QRect(0, 0, ICON_SIZE, ICON_SIZE), brush)
        painter.end()
        return icon

    @staticmethod
    def _draw_gradient_icon(brush_style: Qt.BrushStyle, gradient: Gradient, foreground: QColor,
                            background: QColor) -> QPixmap:
        """Returns an icon of the gradient fitted to the icon, masked by a pattern the way `FillTool` masks a fill."""
        bounds = QRectF(0.0, 0.0, ICON_SIZE, ICON_SIZE)
        bg_color = Qt.GlobalColor.white if gradient.color_at(0.5, foreground, background).lightness() < 128 \
            else Qt.GlobalColor.black
        fill = QImage(ICON_SIZE, ICON_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        fill.fill(Qt.GlobalColor.transparent)
        if brush_style != Qt.BrushStyle.NoBrush:
            fill_painter = QPainter(fill)
            fill_painter.fillRect(bounds, gradient.brush(bounds, foreground, background))
            if brush_style != Qt.BrushStyle.SolidPattern:
                mask_brush = QBrush(brush_style)
                mask_brush.setColor(Qt.GlobalColor.black)
                fill_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                fill_painter.fillRect(bounds, mask_brush)
            fill_painter.end()
        icon = QPixmap(QSize(ICON_SIZE, ICON_SIZE))
        icon.fill(bg_color)
        painter = QPainter(icon)
        painter.drawRect(QRect(0, 0, ICON_SIZE - 1, ICON_SIZE - 1))
        painter.drawImage(0, 0, fill)
        painter.end()
        return icon

    def set_icon_gradient(self, gradient: Gradient, foreground: QColor, background: QColor) -> None:
        """Updates all icons to show a gradient through each pattern. The colors resolve a gradient that follows the
        color pair."""
        for brush_name, brush_style in FillStyleComboBox._brush_styles.items():
            index = self.findData(brush_name, KEY_ROLE)
            if index >= 0:
                self.setItemIcon(index, FillStyleComboBox._draw_gradient_icon(brush_style, gradient, foreground,
                                                                              background))

    def set_icon_colors(self, color: QColor) -> None:
        """Updates all icons with a new color."""
        bg_color = Qt.GlobalColor.white if color.lightness() < 128 else Qt.GlobalColor.black
        for brush_name, brush_style in FillStyleComboBox._brush_styles.items():
            icon = FillStyleComboBox._draw_icon(brush_style, color, bg_color)
            index = self.findData(brush_name, KEY_ROLE)
            self.setItemIcon(index, icon)

    def value(self) -> Qt.BrushStyle:
        """Returns the selected brush value."""
        selected_style = self.currentData()
        assert isinstance(selected_style, Qt.BrushStyle)
        return selected_style

    def setValue(self, value: Qt.BrushStyle) -> None:
        """Sets the current value from a brush or brush style."""
        for text, brush in FillStyleComboBox._brush_styles.items():
            if brush.style() == value:
                self.set_option(text)
                return
        raise ValueError(f'Brush style {value} not supported')
