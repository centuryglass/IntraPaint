"""Tests that config-bound widgets show the stored values they are built from."""
from PySide6.QtCore import QSize, Qt

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.widget.canvas_change_preview_widget import CanvasChangePreviewWidget
from intrapaint.ui.widget.image_graphics_view import ImageGraphicsView
from intrapaint.ui.widget.key_hint_label import KeyHintLabel
from intrapaint.ui.widget.ruler import Ruler
from intrapaint.undo_stack import UndoStack
from test.base_test_case import IntraPaintTestCase

STORED_BINDING = 'Ctrl+K'


class WidgetConfigTest(IntraPaintTestCase):
    """Builds each widget after setting non-default values, and checks it shows them.

    These pin what a widget reads while it is built, so a widget wired to the wrong config shows the wrong values.
    """

    def test_key_hint_label(self) -> None:
        """A label built from a config key takes the stored font size and shows the stored binding."""
        default_size = self.app_config.get(AppConfig.KEY_HINT_FONT_SIZE)
        self.app_config.set(AppConfig.KEY_HINT_FONT_SIZE, default_size + 6)
        self.key_config.set(KeyConfig.BRUSH_TOOL_KEY, [STORED_BINDING])
        label = KeyHintLabel(self.app_config, self.key_config, config_key=KeyConfig.BRUSH_TOOL_KEY)
        self.assertEqual(label.font().pointSize(), default_size + 6)
        self.assertEqual(label.text(), KeyHintLabel(self.app_config, self.key_config, STORED_BINDING).text())

    def test_ruler(self) -> None:
        """A ruler built after the ruler font size grows is thicker than one built before."""
        view = ImageGraphicsView(HotkeyFilter(), self.app_config)
        default_ruler = Ruler(view, Qt.Orientation.Horizontal, self.app_config)
        default_thickness = default_ruler.thickness
        self.app_config.set(AppConfig.RULER_FONT_SIZE, self.app_config.get(AppConfig.RULER_FONT_SIZE) * 3)
        large_ruler = Ruler(view, Qt.Orientation.Horizontal, self.app_config)
        self.assertGreater(large_ruler.thickness, default_thickness)

    def test_canvas_change_preview(self) -> None:
        """The canvas resize preview starts out following the stored crop-layers choice."""
        self.cache.set(Cache.CANVAS_RESIZE_CROP_LAYERS, False)
        image_stack = ImageStack(QSize(64, 64), QSize(32, 32), QSize(8, 8), QSize(512, 512),
                                 UndoStack(), self.app_config, self.cache)
        preview = CanvasChangePreviewWidget(image_stack, self.cache)
        self.assertFalse(preview._cropping_layers)  # pylint: disable=protected-access
