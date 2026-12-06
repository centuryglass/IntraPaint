"""Tests that each config-bound input field shows the stored value it is built from."""
from intrapaint.config.cache import Cache
from intrapaint.ui.input_fields.fill_style_combo_box import BRUSH_PATTERN_CROSSED, FillStyleComboBox
from intrapaint.ui.input_fields.pen_join_style_combo_box import JOIN_STYLE_BEVEL, PenJoinStyleComboBox
from intrapaint.ui.input_fields.pen_style_combo_box import LINE_STYLE_DASH_DOT, PenStyleComboBox
from intrapaint.ui.input_fields.shape_mode_combo_box import ShapeModeComboBox
from intrapaint.util.visual.shape_mode import ShapeMode
from test.base_test_case import IntraPaintTestCase


class InputFieldConfigTest(IntraPaintTestCase):
    """Builds each cache-bound combo box after setting a non-default value, and checks it shows that value.

    These pin what a field reads while it is built, so a field wired to the wrong config shows the wrong value.
    """

    def test_pen_style_combo_box(self) -> None:
        """The pen style box selects the stored line style and shows the key's tooltip."""
        cache = self.cache
        cache.set(Cache.SHAPE_TOOL_LINE_STYLE, LINE_STYLE_DASH_DOT)
        box = PenStyleComboBox(cache, Cache.SHAPE_TOOL_LINE_STYLE)
        self.assertEqual(box.option(), LINE_STYLE_DASH_DOT)
        self.assertEqual(box.toolTip(), cache.get_tooltip(Cache.SHAPE_TOOL_LINE_STYLE))

    def test_pen_join_style_combo_box(self) -> None:
        """The pen join style box selects the stored join style and shows the key's tooltip."""
        cache = self.cache
        cache.set(Cache.SHAPE_TOOL_LINE_JOIN_STYLE, JOIN_STYLE_BEVEL)
        box = PenJoinStyleComboBox(cache, Cache.SHAPE_TOOL_LINE_JOIN_STYLE)
        self.assertEqual(box.option(), JOIN_STYLE_BEVEL)
        self.assertEqual(box.toolTip(), cache.get_tooltip(Cache.SHAPE_TOOL_LINE_JOIN_STYLE))

    def test_shape_mode_combo_box(self) -> None:
        """The shape mode box selects the stored mode and shows the key's tooltip."""
        cache = self.cache
        cache.set(Cache.SHAPE_TOOL_MODE, ShapeMode.STAR.name)
        box = ShapeModeComboBox(cache, Cache.SHAPE_TOOL_MODE)
        self.assertEqual(box.value(), ShapeMode.STAR)
        self.assertEqual(box.toolTip(), cache.get_tooltip(Cache.SHAPE_TOOL_MODE))

    def test_fill_style_combo_box(self) -> None:
        """The fill style box selects the stored pattern and shows the key's tooltip."""
        cache = self.cache
        cache.set(Cache.SHAPE_TOOL_FILL_PATTERN, BRUSH_PATTERN_CROSSED)
        box = FillStyleComboBox(cache, Cache.SHAPE_TOOL_FILL_PATTERN, include_no_fill_option=True)
        self.assertEqual(box.option(), BRUSH_PATTERN_CROSSED)
        self.assertEqual(box.toolTip(), cache.get_tooltip(Cache.SHAPE_TOOL_FILL_PATTERN))
