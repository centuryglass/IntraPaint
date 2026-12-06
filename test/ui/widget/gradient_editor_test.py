"""Tests GradientEditor: stop edits, controls and the color pair reset all write Cache.GRADIENT."""
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest

from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller
from intrapaint.ui.input_fields.geometry_block import DEGREE_SUFFIX
from intrapaint.ui.widget.gradient_editor import GradientEditor, GradientSwatch, gradient_summary
from intrapaint.util.visual.gradient import MIN_STOPS, Gradient, GradientKind, GradientSpread
from test.base_test_case import IntraPaintTestCase

DIALOG_PATH = 'intrapaint.ui.widget.gradient_editor.ColorDialog.show_color_dialog'
FOREGROUND = QColor(255, 0, 0)
BACKGROUND = QColor(0, 0, 255)
EDITOR_WIDTH = 210


def _cached(cache: Cache) -> Gradient:
    return Gradient.deserialize(cache.get(Cache.GRADIENT))


class GradientEditorTest(IntraPaintTestCase):
    """Tests GradientEditor."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.GRADIENT, '')
        color_controller.set_foreground(self.cache, FOREGROUND, commit=False)
        color_controller.set_background(self.cache, BACKGROUND, commit=False)
        self.editor = GradientEditor(self.app_config, self.cache)
        self.editor.resize(EDITOR_WIDTH, self.editor.sizeHint().height())
        self.bar = self.editor.stop_bar
        self.bar.resize(EDITOR_WIDTH, self.bar.sizeHint().height())

    def _bar_point(self, position: float, marker: bool = False) -> QPoint:
        """Returns a point on the bar at a stop position: on the preview, or on the marker row below it."""
        y = self.bar.height() - 3 if marker else self.bar.bar_bounds().center().y()
        return QPoint(round(self.bar.x_for_position(position)), round(y))

    def test_click_adds_interpolated_stop(self) -> None:
        """Clicking the bar adds a stop there with the color the gradient had, and freezes the color pair."""
        QTest.mouseClick(self.bar, Qt.MouseButton.LeftButton, pos=self._bar_point(0.5))
        gradient = _cached(self.cache)
        self.assertFalse(gradient.follows_color_pair)
        self.assertEqual(len(gradient.stops), 3)
        position, color = gradient.stops[2]
        self.assertAlmostEqual(position, 0.5, delta=0.01)
        self.assertAlmostEqual(color.redF(), 0.5, delta=0.02)
        self.assertAlmostEqual(color.blueF(), 0.5, delta=0.02)
        self.assertEqual(gradient.stops[0][1], FOREGROUND)
        self.assertEqual(self.bar.selected, 2)

    def test_drag_moves_stop(self) -> None:
        """Dragging a stop's marker moves it, and the cache changes when the drag ends."""
        start = self._bar_point(1.0, marker=True)
        QTest.mousePress(self.bar, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(self.bar, self._bar_point(0.75, marker=True))
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')
        QTest.mouseRelease(self.bar, Qt.MouseButton.LeftButton, pos=self._bar_point(0.75, marker=True))
        gradient = _cached(self.cache)
        self.assertEqual(len(gradient.stops), 2)
        self.assertAlmostEqual(gradient.stops[1][0], 0.75, delta=0.01)
        self.assertEqual(gradient.stops[1][1], BACKGROUND)

    def test_drag_off_bar_removes_stop(self) -> None:
        """Dragging a stop far off the bar removes it."""
        QTest.mouseClick(self.bar, Qt.MouseButton.LeftButton, pos=self._bar_point(0.5))
        marker = self._bar_point(0.5, marker=True)
        QTest.mousePress(self.bar, Qt.MouseButton.LeftButton, pos=marker)
        away = QPoint(marker.x(), self.bar.height() + 100)
        QTest.mouseMove(self.bar, away)
        QTest.mouseRelease(self.bar, Qt.MouseButton.LeftButton, pos=away)
        self.assertEqual([position for position, _ in _cached(self.cache).stops], [0.0, 1.0])

    def test_delete_key_removes_selected_stop(self) -> None:
        """Delete removes the selected stop."""
        self.bar.add_stop(0.25)
        self.assertEqual(len(_cached(self.cache).stops), 3)
        QTest.keyClick(self.bar, Qt.Key.Key_Delete)
        self.assertEqual(len(_cached(self.cache).stops), 2)

    def test_minimum_stops_hold(self) -> None:
        """Neither Delete nor dragging off the bar removes a stop when only the minimum remain."""
        QTest.keyClick(self.bar, Qt.Key.Key_Delete)
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')
        marker = self._bar_point(0.0, marker=True)
        QTest.mousePress(self.bar, Qt.MouseButton.LeftButton, pos=marker)
        away = QPoint(marker.x(), self.bar.height() + 100)
        QTest.mouseMove(self.bar, away)
        QTest.mouseRelease(self.bar, Qt.MouseButton.LeftButton, pos=away)
        self.assertEqual(len(_cached(self.cache).stops), MIN_STOPS)

    def test_stop_color_button_sets_selected_stop(self) -> None:
        """The stop color button opens the color dialog and applies its color to the selected stop."""
        self.bar.set_selected(1)
        chosen = QColor(0, 255, 0)
        with patch(DIALOG_PATH, return_value=chosen) as mock_dialog:
            self.editor.stop_color_button.click()
        mock_dialog.assert_called_once()
        self.assertEqual(mock_dialog.call_args.args[0], BACKGROUND)
        mock_dialog.reset_mock()  # Its recorded call holds the configs, which test/qt_cycles.py would count.
        gradient = _cached(self.cache)
        self.assertFalse(gradient.follows_color_pair)
        self.assertEqual(list(gradient.stops), [(0.0, FOREGROUND), (1.0, chosen)])

    def test_cancelled_color_dialog_changes_nothing(self) -> None:
        """Cancelling the color dialog leaves the gradient following the color pair."""
        with patch(DIALOG_PATH, new=lambda *_args: None):
            self.editor.stop_color_button.click()
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')

    def test_reset_restores_color_pair(self) -> None:
        """The reset button makes the stops follow the color pair again, keeping the type, angle and spread."""
        self.bar.add_stop(0.5)
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.RADIAL.value))
        self.editor.spread_combo.setCurrentIndex(self.editor.spread_combo.findData(GradientSpread.REFLECT.value))
        self.assertTrue(self.editor.reset_button.isEnabled())
        self.editor.reset_button.click()
        gradient = _cached(self.cache)
        self.assertTrue(gradient.follows_color_pair)
        self.assertEqual(len(gradient.stops), 2)
        self.assertEqual(gradient.kind, GradientKind.RADIAL)
        self.assertEqual(gradient.spread, GradientSpread.REFLECT)
        self.assertFalse(self.editor.reset_button.isEnabled())

    def test_controls_write_cache(self) -> None:
        """The type, spread and angle controls each write the cache, and the angle field disables for radial."""
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.CONICAL.value))
        self.assertEqual(_cached(self.cache).kind, GradientKind.CONICAL)
        self.assertFalse(self.editor.spread_combo.isEnabled())
        self.editor.angle_field.set_value(45)
        self.assertEqual(_cached(self.cache).angle, 45.0)
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.RADIAL.value))
        self.assertFalse(self.editor.angle_field.isEnabled())
        self.assertTrue(self.editor.spread_combo.isEnabled())

    def test_cache_change_updates_editor(self) -> None:
        """A gradient written to the cache elsewhere shows in the editor."""
        gradient = Gradient(GradientKind.CONICAL, ((0.0, FOREGROUND), (0.3, BACKGROUND), (1.0, FOREGROUND)),
                            False, 120.0, GradientSpread.REPEAT)
        self.cache.set(Cache.GRADIENT, gradient.serialize())
        self.assertEqual(self.editor.gradient, gradient)
        self.assertEqual(self.editor.kind_combo.currentData(), GradientKind.CONICAL.value)
        self.assertEqual(self.editor.angle_field.value(), 120)

    def test_set_key_loads_and_writes_that_key(self) -> None:
        """Pointing the editor at another key loads that key's gradient, and edits and resets write only to it."""
        main = Gradient(GradientKind.RADIAL)
        secondary = Gradient(GradientKind.CONICAL, ((0.0, FOREGROUND), (1.0, BACKGROUND)), False, 30.0)
        self.cache.set(Cache.GRADIENT, main.serialize())
        self.cache.set(Cache.GRADIENT_SECONDARY, secondary.serialize())
        self.editor.set_key(Cache.GRADIENT_SECONDARY)
        self.assertEqual(self.editor.key, Cache.GRADIENT_SECONDARY)
        self.assertEqual(self.editor.gradient, secondary)
        self.editor.angle_field.set_value(60)
        self.assertEqual(Gradient.deserialize(self.cache.get(Cache.GRADIENT_SECONDARY)).angle, 60.0)
        self.editor.reset_to_color_pair()
        self.assertTrue(Gradient.deserialize(self.cache.get(Cache.GRADIENT_SECONDARY)).follows_color_pair)
        self.assertEqual(_cached(self.cache), main)
        # A change to the key it left no longer reaches the editor:
        self.cache.set(Cache.GRADIENT, Gradient(GradientKind.LINEAR, angle=10.0).serialize())
        self.assertEqual(self.editor.gradient.kind, GradientKind.CONICAL)

    def test_delete_button_removes_selected_stop(self) -> None:
        """The delete button removes the selected stop, and disables once only the minimum remain."""
        self.assertFalse(self.editor.delete_stop_button.isEnabled())
        self.bar.add_stop(0.25)
        self.assertTrue(self.editor.delete_stop_button.isEnabled())
        self.assertEqual(self.bar.selected, 2)
        self.editor.delete_stop_button.click()
        self.assertEqual([position for position, _ in _cached(self.cache).stops], [0.0, 1.0])
        self.assertFalse(self.editor.delete_stop_button.isEnabled())

    def test_context_menu_deletes_stop(self) -> None:
        """Right-clicking a stop selects it, and its menu's delete action removes it. The menu is never opened."""
        self.bar.add_stop(0.5)
        self.bar.set_selected(0)
        menu = self.bar.build_context_menu(self._bar_point(0.5, marker=True))
        assert menu is not None
        self.assertEqual(self.bar.selected, 2)
        actions = menu.actions()
        self.assertEqual(len(actions), 1)
        self.assertTrue(actions[0].isEnabled())
        actions[0].trigger()
        menu.deleteLater()
        self.assertEqual([position for position, _ in _cached(self.cache).stops], [0.0, 1.0])

    def test_context_menu_needs_stop_and_spare(self) -> None:
        """There is no menu away from the stops, and its delete action is disabled when only the minimum remain."""
        self.assertIsNone(self.bar.build_context_menu(self._bar_point(0.5)))
        menu = self.bar.build_context_menu(self._bar_point(1.0, marker=True))
        assert menu is not None
        self.assertFalse(menu.actions()[0].isEnabled())
        menu.deleteLater()


class GradientSummaryTest(IntraPaintTestCase):
    """Tests gradient_summary and GradientSwatch."""

    def test_summary_names_the_type_and_angle(self) -> None:
        """The summary gives the type and angle, and leaves the angle out for a radial gradient."""
        self.assertEqual(gradient_summary(Gradient(angle=45.0)), f'Linear, 45{DEGREE_SUFFIX}')
        self.assertEqual(gradient_summary(Gradient(kind=GradientKind.CONICAL, angle=450.0)),
                         f'Conical, 90{DEGREE_SUFFIX}')
        self.assertEqual(gradient_summary(Gradient(kind=GradientKind.RADIAL, angle=45.0)), 'Radial')

    def test_swatch_paints_the_cached_gradient(self) -> None:
        """The swatch's left edge shows the gradient's first color, and its right edge the last."""
        color_controller.set_foreground(self.cache, FOREGROUND, commit=False)
        color_controller.set_background(self.cache, BACKGROUND, commit=False)
        self.cache.set(Cache.GRADIENT, '')
        swatch = GradientSwatch(self.cache)
        image = swatch.grab().toImage()
        middle = image.height() // 2
        left = image.pixelColor(2, middle)
        right = image.pixelColor(image.width() - 3, middle)
        self.assertGreater(left.red(), left.blue())
        self.assertGreater(right.blue(), right.red())

    def test_swatch_follows_its_key(self) -> None:
        """A swatch given another key paints that key's gradient, and `set_key` switches it."""
        red_to_blue = Gradient(stops=((0.0, FOREGROUND), (1.0, BACKGROUND)), follows_color_pair=False)
        blue_to_red = Gradient(stops=((0.0, BACKGROUND), (1.0, FOREGROUND)), follows_color_pair=False)
        self.cache.set(Cache.GRADIENT, red_to_blue.serialize())
        self.cache.set(Cache.GRADIENT_SECONDARY, blue_to_red.serialize())
        swatch = GradientSwatch(self.cache, key=Cache.GRADIENT_SECONDARY)

        def _left_is_red() -> bool:
            left = swatch.grab().toImage().pixelColor(2, swatch.height() // 2)
            return left.red() > left.blue()

        self.assertFalse(_left_is_red())
        swatch.set_key(Cache.GRADIENT)
        self.assertEqual(swatch.key, Cache.GRADIENT)
        self.assertTrue(_left_is_red())
