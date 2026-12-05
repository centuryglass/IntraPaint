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
        default_size = AppConfig().get(AppConfig.KEY_HINT_FONT_SIZE)
        AppConfig().set(AppConfig.KEY_HINT_FONT_SIZE, default_size + 6)
        KeyConfig().set(KeyConfig.BRUSH_TOOL_KEY, [STORED_BINDING])
        label = KeyHintLabel(AppConfig(), KeyConfig(), config_key=KeyConfig.BRUSH_TOOL_KEY)
        self.assertEqual(label.font().pointSize(), default_size + 6)
        self.assertEqual(label.text(), KeyHintLabel(AppConfig(), KeyConfig(), STORED_BINDING).text())

    def test_ruler(self) -> None:
        """A ruler built after the ruler font size grows is thicker than one built before."""
        view = ImageGraphicsView(HotkeyFilter(), AppConfig())
        default_ruler = Ruler(view, Qt.Orientation.Horizontal, AppConfig())
        default_thickness = default_ruler.thickness
        AppConfig().set(AppConfig.RULER_FONT_SIZE, AppConfig().get(AppConfig.RULER_FONT_SIZE) * 3)
        large_ruler = Ruler(view, Qt.Orientation.Horizontal, AppConfig())
        self.assertGreater(large_ruler.thickness, default_thickness)

    def test_canvas_change_preview(self) -> None:
        """The canvas resize preview starts out following the stored crop-layers choice."""
        Cache().set(Cache.CANVAS_RESIZE_CROP_LAYERS, False)
        image_stack = ImageStack(QSize(64, 64), QSize(32, 32), QSize(8, 8), QSize(512, 512),
                                 UndoStack(), AppConfig(), Cache())
        preview = CanvasChangePreviewWidget(image_stack, Cache())
        self.assertFalse(preview._cropping_layers)  # pylint: disable=protected-access
