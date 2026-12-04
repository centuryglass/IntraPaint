"""Tests MyPaintLayerBrush output against golden images, and checks properties that must hold for any stroke.

The test layer is 3x2 MyPaint tiles, so most strokes cross tile boundaries.
"""
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage

from intrapaint.image.brush.mypaint_layer_brush import MyPaintLayerBrush
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.mypaint.mypaint_brush import MyPaintBrush
from intrapaint.image.mypaint.libmypaint import TILE_DIM
from intrapaint.undo_stack import UndoStack
from intrapaint.util.visual.image_utils import image_data_as_numpy_8bit_readonly
from intrapaint.util.visual.image_utils import create_transparent_image
from test.image.brush.brush_test_case import BrushTestCase, LAYER_SIZE, StrokePoint, brush_test_pattern, \
    opacity_gradient_image, line_points, rect_mask

GOLDEN_DIR = 'test/resources/test_images/mypaint'
BRUSH_DIR = 'intrapaint/resources/brushes'
BULK_BRUSH = f'{BRUSH_DIR}/classic/bulk.myb'
BLEND_BRUSH = f'{BRUSH_DIR}/classic/blend+paint.myb'
ERASER_BRUSH = f'{BRUSH_DIR}/classic/ink_eraser.myb'
TEXTURED_BRUSH = f'{BRUSH_DIR}/classic/charcoal.myb'
PRESSURE_SIZED_BRUSH = f'{BRUSH_DIR}/classic/brush.myb'
BRUSH_COLOR = QColor(30, 90, 200)


def zigzag_points() -> list[StrokePoint]:
    """A stroke that doubles back across itself and crosses every tile boundary."""
    return (line_points(QPoint(15, 20), QPoint(175, 60), 9)
            + line_points(QPoint(175, 60), QPoint(20, 100), 9)[1:]
            + line_points(QPoint(20, 100), QPoint(170, 115), 9)[1:])


def edge_crossing_points() -> list[StrokePoint]:
    """A stroke that leaves the layer past three edges and comes back."""
    return (line_points(QPoint(60, 64), QPoint(-30, 64), 6)
            + line_points(QPoint(-30, 64), QPoint(100, -25), 6)[1:]
            + line_points(QPoint(100, -25), QPoint(220, 140), 6)[1:])


class MyPaintLayerBrushTest(BrushTestCase):
    """Drives MyPaintLayerBrush directly on an ImageLayer."""

    brush: MyPaintLayerBrush

    def setUp(self) -> None:
        super().setUp()
        self.layer = ImageLayer(brush_test_pattern(), 'mypaint test layer', UndoStack())
        self.brush = MyPaintLayerBrush(self.layer)
        self.brush.brush_path = BULK_BRUSH
        self.brush.brush_size = 20
        self.brush.brush_color = BRUSH_COLOR

    def assert_stroke_matches_golden(self, image: QImage, golden_name: str) -> None:
        """Checks that a stroke left only valid premultiplied pixels, then compares it with its golden image."""
        self.assert_valid_premultiplied(image)
        self.assert_image_matches_golden(image, f'{GOLDEN_DIR}/{golden_name}.png')

    def test_layer_size_sets_tile_grid(self) -> None:
        """The surface covers the layer with whole tiles."""
        # pylint: disable=protected-access
        surface = self.brush._mp_surface
        self.assertEqual(surface.tiles_width, LAYER_SIZE.width() // TILE_DIM)
        self.assertEqual(surface.tiles_height, LAYER_SIZE.height() // TILE_DIM)

    def test_bulk_on_blank_layer(self) -> None:
        """A simple opaque brush on a transparent layer."""
        self.use_layer(create_transparent_image(LAYER_SIZE))
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'bulk_blank')

    def test_bulk_on_pattern(self) -> None:
        """A simple opaque brush over existing content, including transparent and half-transparent bands."""
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'bulk_pattern')

    def test_pressure(self) -> None:
        """Rising then falling pressure on a brush whose size and opacity follow pressure."""
        points = line_points(QPoint(15, 64), QPoint(175, 64), 8)
        count = len(points)
        pressure_points: list[StrokePoint] = [(x, y, 1.0 - abs(2 * i / (count - 1) - 1)) for i, (x, y, *_)
                                              in enumerate(points)]
        image = self.stroke(pressure_points)
        self.assert_stroke_matches_golden(image, 'bulk_pressure')

    def test_mouse_stroke_stays_inside_outline(self) -> None:
        """A stroke without pressure data stays within the brush outline, on a brush whose radius grows with pressure."""
        self.brush.brush_path = PRESSURE_SIZED_BRUSH
        start, end = QPoint(40, 64), QPoint(150, 64)
        radius = self.brush.brush_size // 2
        initial_image = self.layer.image
        image = self.stroke(line_points(start, end, 8))
        # One extra pixel covers anti-aliasing.
        outline_bounds = QRect(start, end).adjusted(-radius - 1, -radius - 1, radius + 1, radius + 1)
        self.assert_changes_inside(image, initial_image, outline_bounds)

    def test_slow_tracking_stroke_starts_at_first_point(self) -> None:
        """With slow tracking, a stroke's first dabs land on its path, not toward the previous stroke's end."""
        self.brush.brush_path = PRESSURE_SIZED_BRUSH
        self.use_layer(create_transparent_image(LAYER_SIZE))
        radius = self.brush.brush_size // 2
        for start, end in ((QPoint(40, 64), QPoint(150, 64)), (QPoint(60, 30), QPoint(170, 30))):
            with self.subTest(start=start):
                initial_image = self.layer.image
                image = self.stroke(line_points(start, end, 8))
                outline_bounds = QRect(start, end).adjusted(-radius - 1, -radius - 1, radius + 1, radius + 1)
                self.assert_changes_inside(image, initial_image, outline_bounds)

    def test_blending_brush_on_pattern(self) -> None:
        """A brush that picks up and smudges the color under it."""
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'blend_pattern')

    def test_pixel_brushes_paint(self) -> None:
        """The experimental pixel brushes, which set anti_aliasing to 0, paint on blank layers and keep content."""
        for name in ('1pixel', 'pixel_hardink', 'pixelblocking'):
            with self.subTest(brush=name):
                self.brush.brush_path = f'{BRUSH_DIR}/experimental/{name}.myb'
                self.use_layer(create_transparent_image(LAYER_SIZE))
                image = self.stroke(zigzag_points())
                painted = sum(1 for y in range(image.height()) for x in range(image.width())
                              if image.pixelColor(x, y).alpha() > 0)
                self.assertGreater(painted, 0)
                pattern = brush_test_pattern()
                self.use_layer(pattern.copy())
                image = self.stroke(zigzag_points())
                lost = sum(1 for y in range(image.height()) for x in range(image.width())
                           if pattern.pixelColor(x, y).alpha() > 0 and image.pixelColor(x, y).alpha() == 0)
                self.assertEqual(lost, 0)

    def test_eraser_brush_on_pattern(self) -> None:
        """A brush file that erases."""
        self.brush.brush_path = ERASER_BRUSH
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'ink_eraser_pattern')

    def test_eraser_mode(self) -> None:
        """A painting brush switched to eraser mode erases, and switching back paints again."""
        self.brush.eraser = True
        self.stroke(line_points(QPoint(15, 30), QPoint(175, 30), 8))
        self.brush.eraser = False
        image = self.stroke(line_points(QPoint(15, 90), QPoint(175, 90), 8))
        self.assert_stroke_matches_golden(image, 'bulk_eraser_mode')

    def test_textured_brush_on_pattern(self) -> None:
        """A brush with randomized, grainy dabs."""
        self.brush.brush_path = TEXTURED_BRUSH
        self.brush.brush_size = 24
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'charcoal_pattern')

    def test_bulk_on_opacity_gradient(self) -> None:
        """A simple brush across an opacity gradient."""
        self.use_layer(opacity_gradient_image())
        image = self.stroke(zigzag_points())
        self.assert_stroke_matches_golden(image, 'bulk_opacity_gradient')

    def test_blending_brush_on_opacity_gradient(self) -> None:
        """A blending brush dragging transparent and opaque pixels into each other."""
        self.use_layer(opacity_gradient_image())
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        self.stroke(line_points(QPoint(180, 30), QPoint(10, 30), 7))
        image = self.stroke(line_points(QPoint(10, 90), QPoint(180, 90), 7))
        self.assert_stroke_matches_golden(image, 'blend_opacity_gradient')

    def test_stroke_crossing_layer_edges(self) -> None:
        """Dabs partly or fully outside the layer only change pixels inside it."""
        self.brush.brush_size = 30
        image = self.stroke(edge_crossing_points())
        self.assert_stroke_matches_golden(image, 'bulk_crossing_edges')

    def test_blending_brush_crossing_layer_edges(self) -> None:
        """A blending brush sampling partly outside the layer."""
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        image = self.stroke(edge_crossing_points())
        self.assert_stroke_matches_golden(image, 'blend_crossing_edges')

    def test_input_mask_restricts_changes(self) -> None:
        """Only pixels inside the input mask change."""
        selected = QRect(40, 30, 100, 50)
        initial_image = self.layer.image
        self.brush.set_input_mask(rect_mask(selected))
        image = self.stroke(zigzag_points())
        self.assert_changes_inside(image, initial_image, selected)
        self.assert_stroke_matches_golden(image, 'bulk_input_mask')

    def test_blending_brush_with_input_mask(self) -> None:
        """A blending brush inside an input mask only changes pixels inside it."""
        selected = QRect(40, 30, 100, 50)
        initial_image = self.layer.image
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        self.brush.set_input_mask(rect_mask(selected))
        image = self.stroke(zigzag_points())
        self.assert_changes_inside(image, initial_image, selected)
        self.assert_stroke_matches_golden(image, 'blend_input_mask')

    def test_alpha_locked_layer(self) -> None:
        """On an alpha-locked layer, color changes but alpha doesn't."""
        initial_image = self.layer.image
        self.layer.alpha_locked = True
        image = self.stroke(zigzag_points())
        self.assert_images_equal(image.convertToFormat(QImage.Format.Format_Alpha8),
                                 initial_image.convertToFormat(QImage.Format.Format_Alpha8))
        self.assert_stroke_matches_golden(image, 'bulk_alpha_locked')

    def test_blending_brush_on_alpha_locked_layer(self) -> None:
        """A blending brush on an alpha-locked layer doesn't pick up color painted over transparent pixels."""
        initial_image = self.layer.image
        self.layer.alpha_locked = True
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        image = self.stroke(zigzag_points())
        self.assert_images_equal(image.convertToFormat(QImage.Format.Format_Alpha8),
                                 initial_image.convertToFormat(QImage.Format.Format_Alpha8))
        self.assert_stroke_matches_golden(image, 'blend_alpha_locked')

    def test_alpha_lock_setting_restored_after_stroke(self) -> None:
        """Drawing on an alpha-locked layer leaves the brush's own lock_alpha setting unchanged."""
        lock_alpha = self.brush.brush.get_value(MyPaintBrush.LOCK_ALPHA)
        self.layer.alpha_locked = True
        self.stroke(zigzag_points())
        self.assertEqual(self.brush.brush.get_value(MyPaintBrush.LOCK_ALPHA), lock_alpha)

    def stroke_darkness(self, color: QColor, points: list[StrokePoint]) -> int:
        """Draws one stroke on a white layer and returns how much it darkened the layer, summed over every channel."""
        white = QImage(LAYER_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        white.fill(QColor(255, 255, 255))
        self.use_layer(white)
        self.brush.brush_color = color
        image = self.stroke(points)
        return int((255 - image_data_as_numpy_8bit_readonly(image)[:, :, :3].astype(int)).sum())

    def test_color_alpha_lightens_stroke(self) -> None:
        """A color with alpha 128 paints lighter than the same opaque color, keeping pressure-driven opacity."""
        points = line_points(QPoint(15, 64), QPoint(175, 64), 8)
        # PRESSURE_SIZED_BRUSH's radius grows with pressure, so these pressures and size keep its dabs on the layer.
        light_points: list[StrokePoint] = [(x, y, 0.4) for x, y, *_ in points]
        heavy_points: list[StrokePoint] = [(x, y, 0.7) for x, y, *_ in points]
        self.brush.brush_size = 6
        for brush_path in (BULK_BRUSH, PRESSURE_SIZED_BRUSH):
            with self.subTest(brush=brush_path):
                self.brush.brush_path = brush_path
                for pressure_points in (light_points, heavy_points):
                    opaque = self.stroke_darkness(QColor(0, 0, 0, 255), pressure_points)
                    translucent = self.stroke_darkness(QColor(0, 0, 0, 128), pressure_points)
                    self.assertGreater(translucent, 0)
                    self.assertLess(translucent, opaque)
                light = self.stroke_darkness(QColor(0, 0, 0, 128), light_points)
                heavy = self.stroke_darkness(QColor(0, 0, 0, 128), heavy_points)
                self.assertLess(light, heavy)

    def test_opacity_setting_restored_after_translucent_stroke(self) -> None:
        """A stroke with a translucent color leaves the brush's opacity_multiply value and curves unchanged."""
        self.brush.brush_path = PRESSURE_SIZED_BRUSH
        mp_brush = self.brush.brush
        before = mp_brush.get_value(MyPaintBrush.OPAQUE_MULTIPLY)
        mp_brush.scale_opacity(1.0)
        saved = mp_brush._saved_opacity  # pylint: disable=protected-access
        mp_brush.restore_opacity()
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertGreater(len(saved[1]), 0)
        self.brush.brush_color = QColor(0, 0, 0, 100)
        self.stroke(zigzag_points())
        self.assertEqual(mp_brush.get_value(MyPaintBrush.OPAQUE_MULTIPLY), before)
        mp_brush.scale_opacity(1.0)
        self.assertEqual(mp_brush._saved_opacity, saved)  # pylint: disable=protected-access
        mp_brush.restore_opacity()

    def assert_mid_stroke_writes_match_one_write(self, brush_path: str) -> None:
        """Asserts that writing changed tiles back to the layer after every input point gives the same result as
           writing once at the end of the stroke."""
        self.brush.brush_path = brush_path
        expected_image = self.stroke(zigzag_points())

        self.brush = MyPaintLayerBrush(None)
        self.brush.brush_path = brush_path
        self.brush.brush_size = 20
        self.brush.brush_color = BRUSH_COLOR
        self.use_layer(brush_test_pattern())
        self.brush.start_stroke()
        for x, y, *_ in zigzag_points():
            self.brush.stroke_to(x, y, None, None, None)
            self.brush._mp_surface.apply_pending_tile_updates()  # pylint: disable=protected-access
        self.brush.end_stroke()
        self.assert_images_equal(self.layer.image, expected_image)

    def test_mid_stroke_tile_writes_match_one_write_at_end(self) -> None:
        """Writing changed tiles partway through a stroke doesn't change a simple brush's result."""
        self.assert_mid_stroke_writes_match_one_write(BULK_BRUSH)

    def test_blending_mid_stroke_tile_writes_match_one_write_at_end(self) -> None:
        """Writing changed tiles partway through a stroke doesn't change what a blending brush picks up."""
        self.assert_mid_stroke_writes_match_one_write(BLEND_BRUSH)

    def test_layer_edit_between_strokes_is_used(self) -> None:
        """A blending brush picks up changes made to the layer outside the brush since its last stroke."""
        self.brush.brush_path = BLEND_BRUSH
        self.brush.brush_size = 30
        self.stroke(line_points(QPoint(20, 64), QPoint(80, 64), 8))
        with self.layer.borrow_image() as layer_image:
            layer_image.fill(QColor(255, 0, 0))
        image = self.stroke(line_points(QPoint(20, 64), QPoint(170, 64), 8))
        self.assert_stroke_matches_golden(image, 'blend_after_layer_edit')

    def test_click_without_movement_changes_nothing(self) -> None:
        """A single point with no movement paints nothing with a brush that has no dabs per second."""
        image = self.stroke([(96, 64)])
        self.assert_stroke_matches_golden(image, 'bulk_click')
