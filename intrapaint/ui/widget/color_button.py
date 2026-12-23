"""Opens a color picker to set a cached color, setting the brush color by default."""
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QPushButton, QApplication, QWidget, QSizePolicy

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.config_from_key import config_for_key
from intrapaint.help.help_definitions import help_id_for_config_key
from intrapaint.help.help_id import set_help_id
from intrapaint.ui.modal.color_dialog import ColorDialog
from intrapaint.util.shared_constants import SMALL_ICON_SIZE
from intrapaint.util.visual.image_utils import get_color_icon

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.widget.color_button'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


COLOR_BUTTON_LABEL = _tr('Color')
COLOR_BUTTON_TOOLTIP = _tr('Select paint color')


class ColorButton(QPushButton):
    """Opens a color picker to set the brush color."""

    def __init__(self, app_config: AppConfig, cache: Cache, config_key: Optional[str] = 'last_brush_color',
                 parent: Optional[QWidget] = None):
        super().__init__(parent=parent)
        # The button connects to the config that holds `config_key`, which can be either one:
        self._app_config = ConfigRef(app_config)
        self._cache = ConfigRef(cache)
        self.setIconSize(QSize(SMALL_ICON_SIZE, SMALL_ICON_SIZE))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._color = QColor()
        self._icon = QPixmap()
        self._config_key = config_key
        if config_key is not None:
            config = config_for_key(config_key, app_config, cache)
            config.connect(self, config_key, self._update_color)
            self.setText(config.get_label(config_key))
            self.setToolTip(config.get_tooltip(config_key))
            self._update_color(config.get(config_key))
            set_help_id(self, help_id_for_config_key(config_key))
        else:
            self.setText(COLOR_BUTTON_LABEL)
            self.setToolTip(COLOR_BUTTON_TOOLTIP)
        self.clicked.connect(self.select_color)

    def _update_color(self, color: str | QColor) -> None:
        if isinstance(color, str):
            color = QColor(color) if QColor(color).isValid() else self._color
        if color != self._color:
            self._color = color
            self._icon = get_color_icon(color)
            self.setIcon(QIcon(self._icon))
            if self._config_key is not None:
                # A config string in another format or case than HexArgb starts a second notification round here.
                config = config_for_key(self._config_key, self._app_config(), self._cache())
                config.set_color(self._config_key, color)
            self.update()

    def select_color(self) -> None:
        """Open the color picker, then apply the selection if connected to config."""
        selection = ColorDialog.show_color_dialog(self._color, self._app_config(), self._cache())
        if selection is not None and selection != self._color:
            if self._config_key is not None:
                config = config_for_key(self._config_key, self._app_config(), self._cache())
                config.set_color(self._config_key, selection)
            else:
                self._update_color(selection)

    @property
    def color(self) -> QColor:
        """Returns the current selected color."""
        return QColor(self._color)

    @color.setter
    def color(self, new_color: QColor) -> None:
        self._update_color(new_color)
