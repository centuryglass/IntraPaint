"""Tests TextRect automatic scaling, and its gradients' serialization and rendering."""
import json

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics

from intrapaint.image.text_rect import TextRect, TextRectKeys
from intrapaint.util.visual.gradient import Gradient, GradientKind, GradientSpread
from test.base_test_case import IntraPaintTestCase


class TestTextRect(IntraPaintTestCase):
    """Tests TextRect automatic scaling, and its gradients' serialization and rendering."""

    def test_text_scaled_to_bounds_fits_when_drawn(self) -> None:
        """Scaling text to bounds picks a font that render() can draw inside the bounds."""
        for text, size in (('Text', QSize(200, 60)), ('Two\nlines', QSize(200, 120)), ('Wide line', QSize(300, 40))):
            text_rect = TextRect()
            text_rect.font = QFont()
            text_rect.text = text
            text_rect.size = size
            text_rect.scale_text_to_bounds = True
            drawn_size = QFontMetrics(text_rect.font).boundingRect(QRect(QPoint(0, 0), size),
                                                                   int(text_rect.text_alignment), text).size()
            self.assertLessEqual(drawn_size.width(), size.width(), repr(text))
            self.assertLessEqual(drawn_size.height(), size.height(), repr(text))
            self.assertGreater(text_rect.font.pointSize(), 1, repr(text))

    def test_gradients_round_trip(self) -> None:
        """Serialized data keeps no gradient, either gradient or both, and a loaded rect equals the original."""
        text_gradient = Gradient(stops=((0.0, QColor(Qt.GlobalColor.red)), (0.5, QColor(0, 255, 0, 128)),
                                        (1.0, QColor(Qt.GlobalColor.blue))), follows_color_pair=False, angle=45.0)
        background_gradient = Gradient(GradientKind.CONICAL, follows_color_pair=False, angle=30.0,
                                       spread=GradientSpread.REFLECT)
        for text, background in ((None, None), (text_gradient, None), (None, background_gradient),
                                 (text_gradient, background_gradient)):
            text_rect = TextRect()
            text_rect.text = 'Text'
            text_rect.text_gradient = text
            text_rect.background_gradient = background
            loaded = TextRect.deserialize(text_rect.serialize())
            self.assertEqual(text, loaded.text_gradient)
            self.assertEqual(background, loaded.background_gradient)
            self.assertEqual(text_rect.serialize(), loaded.serialize())
            data = json.loads(text_rect.serialize())
            self.assertEqual(text is not None, TextRectKeys.TEXT_GRADIENT in data)
            self.assertEqual(background is not None, TextRectKeys.BG_GRADIENT in data)

    def test_data_without_gradients_loads_without_them(self) -> None:
        """Data saved before text rects had gradients loads with neither, and a malformed gradient loads as none."""
        data = json.loads(TextRect().serialize())
        loaded = TextRect(data)
        self.assertIsNone(loaded.text_gradient)
        self.assertIsNone(loaded.background_gradient)
        data[TextRectKeys.TEXT_GRADIENT] = '{"kind": "unknown"}'
        self.assertIsNone(TextRect(data).text_gradient)

    def test_gradients_count_in_equality(self) -> None:
        """Text rects that differ only in a gradient aren't equal, so a layer sees a gradient edit as a change."""
        text_rect = TextRect()
        changed = TextRect(text_rect)
        self.assertEqual(text_rect, changed)
        changed.background_gradient = Gradient(follows_color_pair=False)
        self.assertNotEqual(text_rect, changed)

    def test_set_gradient_is_frozen(self) -> None:
        """A gradient that follows the color pair is stored with the text rect's text and background colors fixed in
        its stops, so it renders the same whatever the color pair is later."""
        text_rect = TextRect()
        text_rect.text_color = QColor(Qt.GlobalColor.red)
        text_rect.background_color = QColor(Qt.GlobalColor.blue)
        text_rect.text_gradient = Gradient()
        gradient = text_rect.text_gradient
        assert gradient is not None
        self.assertFalse(gradient.follows_color_pair)
        self.assertEqual([QColor(Qt.GlobalColor.red), QColor(Qt.GlobalColor.blue)],
                         [color for _, color in gradient.stops])

    def test_render_paints_gradients(self) -> None:
        """The background gradient fills the box while the background is filled, and the text gradient colors the
        glyphs, each fitted to the box."""
        red_to_blue = Gradient(stops=((0.0, QColor(Qt.GlobalColor.red)), (1.0, QColor(Qt.GlobalColor.blue))),
                               follows_color_pair=False)
        text_rect = TextRect()
        text_rect.size = QSize(100, 20)
        text_rect.fill_background = True
        text_rect.background_gradient = red_to_blue
        image = text_rect.render_to_image()
        self.assertGreater(image.pixelColor(1, 10).red(), 200)
        self.assertLess(image.pixelColor(1, 10).blue(), 50)
        self.assertGreater(image.pixelColor(98, 10).blue(), 200)
        self.assertLess(image.pixelColor(98, 10).red(), 50)

        text_rect = TextRect()
        font = QFont()
        font.setPixelSize(40)
        text_rect.font = font
        text_rect.text = 'MMMMMMMM'
        text_rect.size = QSize(400, 60)
        text_rect.text_gradient = red_to_blue
        image = text_rect.render_to_image()
        opaque = [(x, image.pixelColor(x, y)) for x in range(image.width()) for y in range(image.height())
                  if image.pixelColor(x, y).alpha() == 255]
        self.assertGreater(len(opaque), 0)
        first_x = min(x for x, _ in opaque)
        last_x = max(x for x, _ in opaque)
        left = [color for x, color in opaque if x < first_x + 20]
        right = [color for x, color in opaque if x > last_x - 20]
        self.assertTrue(all(color.red() > color.blue() for color in left))
        self.assertTrue(all(color.blue() > color.red() for color in right))
