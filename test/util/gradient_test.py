"""Tests the shared Gradient value type: serialization and fitting to bounds."""
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QGradient, QLinearGradient

from intrapaint.util.visual.gradient import Gradient, GradientKind, GradientSpread
from test.base_test_case import IntraPaintTestCase

FOREGROUND = QColor(200, 10, 10)
BACKGROUND = QColor(10, 10, 200)
WIDE_RECT = QRectF(10.0, 20.0, 100.0, 40.0)


class GradientTest(IntraPaintTestCase):
    """Tests Gradient."""

    def test_serialization_round_trip(self) -> None:
        """A gradient with every field changed comes back equal."""
        gradient = Gradient(GradientKind.RADIAL,
                            ((0.0, QColor(1, 2, 3)), (0.25, QColor(4, 5, 6, 70)), (1.0, QColor(255, 255, 0))),
                            False, 37.5, GradientSpread.REFLECT)
        self.assertEqual(Gradient.deserialize(gradient.serialize()), gradient)

    def test_empty_string_is_default(self) -> None:
        """The cache's empty default deserializes to the default gradient without a warning."""
        with self.assertNoLogs('intrapaint.util.visual.gradient'):
            self.assertEqual(Gradient.deserialize(''), Gradient())

    def test_malformed_input_returns_default(self) -> None:
        """Unreadable or invalid strings log a warning, and return the default gradient, or None from the strict
        parser."""
        valid = Gradient(GradientKind.CONICAL, follows_color_pair=False).serialize()
        malformed = ['not json', '[]', '{}', valid.replace('conical', 'spiral'),
                     valid.replace('"angle": 0.0', '"angle": "up"'),
                     '{"kind": "linear", "stops": [[0.0, "#ff000000"]], "follows_color_pair": true, "angle": 0, '
                     '"spread": "pad"}',
                     '{"kind": "linear", "stops": [[0.0, "#ff000000"], [2.0, "#ffffffff"]], '
                     '"follows_color_pair": true, "angle": 0, "spread": "pad"}',
                     '{"kind": "linear", "stops": [[0.0, "not a color"], [1.0, "#ffffffff"]], '
                     '"follows_color_pair": true, "angle": 0, "spread": "pad"}']
        for serialized in malformed:
            with self.subTest(serialized=serialized):
                with self.assertLogs('intrapaint.util.visual.gradient', level='WARNING'):
                    self.assertEqual(Gradient.deserialize(serialized), Gradient())
                self.assertIsNone(Gradient.try_deserialize(serialized))

    def test_try_deserialize_reads_valid_input(self) -> None:
        """The strict parser reads a valid string, and rejects the empty string the cache uses for the default."""
        gradient = Gradient(GradientKind.LINEAR, ((0.0, QColor(1, 2, 3)), (1.0, QColor(4, 5, 6))), False, 90.0)
        self.assertEqual(Gradient.try_deserialize(gradient.serialize()), gradient)
        self.assertIsNone(Gradient.try_deserialize(''))

    def test_linear_endpoints_at_zero_degrees(self) -> None:
        """At 0 degrees, a linear gradient runs from the left edge to the right edge through the center."""
        start, end = Gradient(angle=0.0).linear_endpoints(WIDE_RECT)
        self.assertAlmostEqual(start.x(), 10.0)
        self.assertAlmostEqual(start.y(), 40.0)
        self.assertAlmostEqual(end.x(), 110.0)
        self.assertAlmostEqual(end.y(), 40.0)

    def test_linear_endpoints_at_ninety_degrees(self) -> None:
        """At 90 degrees, a linear gradient runs from the bottom edge up to the top edge, not the rect's width."""
        start, end = Gradient(angle=90.0).linear_endpoints(WIDE_RECT)
        self.assertAlmostEqual(start.x(), 60.0)
        self.assertAlmostEqual(start.y(), 60.0)
        self.assertAlmostEqual(end.x(), 60.0)
        self.assertAlmostEqual(end.y(), 20.0)

    def test_linear_endpoints_span_rect_diagonally(self) -> None:
        """At 45 degrees, the endpoints' projection covers the projections of the rect's corners."""
        start, end = Gradient(angle=45.0).linear_endpoints(WIDE_RECT)
        direction = end - start
        length_squared = QPointF.dotProduct(direction, direction)
        for corner in (WIDE_RECT.topLeft(), WIDE_RECT.topRight(), WIDE_RECT.bottomLeft(), WIDE_RECT.bottomRight()):
            fraction = QPointF.dotProduct(corner - start, direction) / length_squared
            self.assertGreaterEqual(fraction, -1e-9)
            self.assertLessEqual(fraction, 1 + 1e-9)
        self.assertAlmostEqual(QPointF.dotProduct(WIDE_RECT.bottomLeft() - start, direction), 0.0)

    def test_follows_color_pair_resolves_to_given_colors(self) -> None:
        """A gradient following the color pair paints the given colors, whatever its stored stops hold."""
        stored = ((0.0, QColor(0, 255, 0)), (0.5, QColor(0, 0, 0)), (1.0, QColor(0, 255, 0)))
        gradient = Gradient(stops=stored, follows_color_pair=True)
        self.assertEqual(gradient.resolved_stops(FOREGROUND, BACKGROUND), [(0.0, FOREGROUND), (1.0, BACKGROUND)])
        brush_gradient = gradient.brush(WIDE_RECT, FOREGROUND, BACKGROUND).gradient()
        assert brush_gradient is not None
        self.assertEqual(brush_gradient.stops(), [(0.0, FOREGROUND), (1.0, BACKGROUND)])

    def test_frozen_fixes_color_pair(self) -> None:
        """Freezing a gradient that follows the color pair stores the pair's colors and stops following it."""
        frozen = Gradient().frozen(FOREGROUND, BACKGROUND)
        self.assertFalse(frozen.follows_color_pair)
        self.assertEqual(list(frozen.stops), [(0.0, FOREGROUND), (1.0, BACKGROUND)])
        self.assertEqual(frozen.resolved_stops(QColor(0, 0, 0), QColor(0, 0, 0)),
                         [(0.0, FOREGROUND), (1.0, BACKGROUND)])

    def test_unsorted_stops_paint_sorted(self) -> None:
        """Stops stay in the order they were added, and are sorted by position for painting."""
        gradient = Gradient(stops=((1.0, BACKGROUND), (0.0, FOREGROUND), (0.5, QColor(0, 0, 0))),
                            follows_color_pair=False)
        self.assertEqual([position for position, _ in gradient.resolved_stops(FOREGROUND, BACKGROUND)],
                         [0.0, 0.5, 1.0])
        self.assertEqual(gradient.color_at(0.25, FOREGROUND, BACKGROUND).getRgb(), (100, 5, 5, 255))

    def test_brush_kinds_and_spread(self) -> None:
        """Each kind makes the matching Qt gradient, with the spread applied."""
        expected = {GradientKind.LINEAR: QGradient.Type.LinearGradient,
                    GradientKind.RADIAL: QGradient.Type.RadialGradient,
                    GradientKind.CONICAL: QGradient.Type.ConicalGradient}
        for kind, gradient_type in expected.items():
            with self.subTest(kind=kind):
                brush = Gradient(kind=kind, spread=GradientSpread.REPEAT).brush(WIDE_RECT, FOREGROUND, BACKGROUND)
                qt_gradient = brush.gradient()
                assert qt_gradient is not None
                self.assertEqual(qt_gradient.type(), gradient_type)
                self.assertEqual(qt_gradient.spread(), QGradient.Spread.RepeatSpread)

    def test_linear_brush_uses_endpoints(self) -> None:
        """A linear brush runs between `linear_endpoints`, in the rect's own coordinates."""
        gradient = Gradient(angle=30.0)
        qt_gradient = gradient.brush(WIDE_RECT, FOREGROUND, BACKGROUND).gradient()
        assert isinstance(qt_gradient, QLinearGradient)
        start, end = gradient.linear_endpoints(WIDE_RECT)
        self.assertEqual((qt_gradient.start(), qt_gradient.finalStop()), (start, end))
