"""Tests the gradient icons in FillStyleComboBox, and the fill tool's Pattern dropdown that shows them."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller import color_controller
from intrapaint.ui.input_fields.fill_style_combo_box import (BRUSH_PATTERN_DENSE_4, BRUSH_PATTERN_NONE,
                                                             BRUSH_PATTERN_SOLID, KEY_ROLE, FillStyleComboBox)
from intrapaint.ui.panel.tool_control_panels.fill_tool_panel import FillToolPanel
from intrapaint.util.shared_constants import ICON_SIZE
from intrapaint.util.visual.gradient import Gradient, GradientKind
from test.base_test_case import IntraPaintTestCase

FOREGROUND = QColor(255, 0, 0)
BACKGROUND = QColor(0, 0, 255)
GOLDEN_DITHERED = 'test/resources/pattern_icons/gradient_dithered_50.png'


def _icon_image(box: FillStyleComboBox, pattern: str) -> QImage:
    index = box.findData(pattern, KEY_ROLE)
    return box.itemIcon(index).pixmap(ICON_SIZE, ICON_SIZE).toImage()


def _gradient_icon(pattern: str, gradient: Gradient) -> QImage:
    # pylint: disable=protected-access
    return FillStyleComboBox._draw_gradient_icon(FillStyleComboBox.get_style(pattern), gradient, FOREGROUND,
                                                 BACKGROUND).toImage()


class FillStyleComboBoxGradientTest(IntraPaintTestCase):
    """Tests gradient pattern icons."""

    def setUp(self) -> None:
        super().setUp()
        color_controller.set_foreground(Cache(), FOREGROUND, commit=False)
        color_controller.set_background(Cache(), BACKGROUND, commit=False)

    def test_gradient_icon_golden(self) -> None:
        """A dithered pattern's icon shows a linear gradient through the pattern."""
        self.assert_image_matches_golden(_gradient_icon(BRUSH_PATTERN_DENSE_4, Gradient()), GOLDEN_DITHERED)

    def test_angle_changes_icon(self) -> None:
        """The icons show the gradient's angle."""
        horizontal = _gradient_icon(BRUSH_PATTERN_SOLID, Gradient(angle=0.0))
        vertical = _gradient_icon(BRUSH_PATTERN_SOLID, Gradient(angle=90.0))
        self.assertNotEqual(horizontal, vertical)
        middle, near, far = ICON_SIZE // 2, 2, ICON_SIZE - 3
        # The foreground stop starts at the left at 0 degrees, and at the bottom at 90:
        self.assertGreater(horizontal.pixelColor(near, middle).red(), horizontal.pixelColor(far, middle).red())
        self.assertGreater(vertical.pixelColor(middle, far).red(), vertical.pixelColor(middle, near).red())

    def test_no_fill_icon_has_no_gradient(self) -> None:
        """The "None" pattern's icon stays empty with a gradient."""
        icon = _gradient_icon(BRUSH_PATTERN_NONE, Gradient(GradientKind.RADIAL))
        self.assertEqual(icon.pixelColor(ICON_SIZE // 2, ICON_SIZE // 2), icon.pixelColor(2, 2))

    def test_fill_panel_icons_follow_gradient_toggle(self) -> None:
        """The fill tool's Pattern icons show the gradient while Gradient is on, and the brush color while it's off."""
        Cache().set(Cache.FILL_TOOL_USE_GRADIENT, False)
        panel = FillToolPanel(AppConfig(), Cache(), KeyConfig())
        box = panel.findChild(FillStyleComboBox)
        assert isinstance(box, FillStyleComboBox)
        solid_color_icon = _icon_image(box, BRUSH_PATTERN_SOLID)
        self.assertEqual(solid_color_icon.pixelColor(ICON_SIZE // 2, ICON_SIZE // 2), FOREGROUND)

        Cache().set(Cache.FILL_TOOL_USE_GRADIENT, True)
        self.assertEqual(_icon_image(box, BRUSH_PATTERN_SOLID), _gradient_icon(BRUSH_PATTERN_SOLID, Gradient()))

        rotated = Gradient(angle=90.0)
        Cache().set(Cache.GRADIENT, rotated.serialize())
        self.assertEqual(_icon_image(box, BRUSH_PATTERN_SOLID), _gradient_icon(BRUSH_PATTERN_SOLID, rotated))

        color_controller.set_background(Cache(), QColor(Qt.GlobalColor.green), commit=False)
        self.assertNotEqual(_icon_image(box, BRUSH_PATTERN_SOLID), _gradient_icon(BRUSH_PATTERN_SOLID, rotated))

        Cache().set(Cache.FILL_TOOL_USE_GRADIENT, False)
        self.assertEqual(_icon_image(box, BRUSH_PATTERN_SOLID), solid_color_icon)
