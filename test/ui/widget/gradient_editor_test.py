"""Tests GradientEditor: stop edits, controls and the color pair button all write Cache.GRADIENT, the stop color dialog
edits a stop live, and saved gradients load into the key the editor edits."""
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QDrag, QDropEvent
from PySide6.QtWidgets import QWidget
from PySide6.QtTest import QTest

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller import color_controller, gradient_controller
from intrapaint.controller.gradient_controller import MAX_SAVED_GRADIENTS
from intrapaint.ui.input_fields.geometry_block import DEGREE_SUFFIX
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.widget.gradient_editor import (GRADIENT_MIME_TYPE, RESET_LABEL, RESET_TOOLTIP,
                                                  SAVE_GRADIENT_FULL_TOOLTIP, GradientEditor, GradientSwatch,
                                                  GradientSwatchGrid, gradient_summary)
from intrapaint.ui.widget.panel_header import PanelPopover
from intrapaint.util.visual.gradient import MIN_STOPS, Gradient, GradientKind, GradientSpread
from test.base_test_case import IntraPaintTestCase
from test.ui.widget.color_picker_test_utils import move, press, release

FOREGROUND = QColor(255, 0, 0)
BACKGROUND = QColor(0, 0, 255)
EDITOR_WIDTH = 210


def _cached(cache: Cache) -> Gradient:
    return Gradient.deserialize(cache.get(Cache.GRADIENT))


def _is_highlighted(grid: GradientSwatchGrid, rect: QRect) -> bool:
    """Returns whether the swatch in `rect` has the highlight border."""
    pixel = grid.grab().toImage().pixelColor(rect.left() + 1, rect.center().y())
    return pixel.rgb() == grid.palette().highlight().color().rgb()


class _ChoosingMenu:
    """Stands in for `QMenu`, choosing its first action at once instead of showing a blocking menu."""

    def __init__(self, _parent: QWidget) -> None:
        self._actions: list[str] = []

    def addAction(self, label: str) -> str:  # pylint: disable=invalid-name
        """Records an action, represented by its label."""
        self._actions.append(label)
        return label

    def exec(self, _point: QPoint) -> str:
        """Returns the first action."""
        return self._actions[0]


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

    def test_color_pair_button_restores_color_pair(self) -> None:
        """The color pair button makes the stops follow the color pair again, keeping the type, angle and spread, and
        is checked only while they follow it, including after a click on it while checked."""
        button = self.editor.color_pair_button
        self.assertTrue(button.isChecked())
        button.click()
        self.assertTrue(button.isChecked())
        self.assertTrue(_cached(self.cache).follows_color_pair)
        self.bar.add_stop(0.5)
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.RADIAL.value))
        self.editor.spread_combo.setCurrentIndex(self.editor.spread_combo.findData(GradientSpread.REFLECT.value))
        self.assertFalse(button.isChecked())
        button.click()
        gradient = _cached(self.cache)
        self.assertTrue(gradient.follows_color_pair)
        self.assertEqual(len(gradient.stops), 2)
        self.assertEqual(gradient.kind, GradientKind.RADIAL)
        self.assertEqual(gradient.spread, GradientSpread.REFLECT)
        self.assertTrue(button.isChecked())

    def test_color_pair_button_shares_the_angle_row(self) -> None:
        """Beside the angle slider the color pair button is icon-only, with its label in the tooltip, and the slider
        takes the rest of the row. With no angle, the button shows its label across the row."""
        button = self.editor.color_pair_button
        self.assertIsInstance(self.editor.angle_field, SliderField)
        self.editor.resize(EDITOR_WIDTH * 2, self.editor.sizeHint().height())
        self.editor.layout().activate()
        self.assertEqual(button.text(), '')
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.toolTip(), f'{RESET_LABEL}\n{RESET_TOOLTIP}')
        self.assertEqual(self.editor.angle_field.geometry().right(), self.editor.width() - 1)
        self.assertLess(button.width(), self.editor.width() // 4)

        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.RADIAL.value))
        self.editor.layout().activate()
        self.assertEqual(button.text(), RESET_LABEL)
        self.assertEqual(button.toolTip(), RESET_TOOLTIP)
        self.assertEqual(button.width(), self.editor.width())

    def test_color_pair_icon_follows_the_colors(self) -> None:
        """The color pair button's icon shows the foreground at its top left and the background at its bottom right,
        and follows color changes."""
        def _corners() -> tuple[QColor, QColor]:
            image = self.editor.color_pair_button.icon().pixmap(16, 16).toImage()
            return image.pixelColor(3, 3), image.pixelColor(image.width() - 4, image.height() - 4)

        self.assertEqual(_corners(), (FOREGROUND, BACKGROUND))
        color_controller.set_foreground(self.cache, QColor(0, 255, 0), commit=False)
        self.assertEqual(_corners(), (QColor(0, 255, 0), BACKGROUND))

    def test_controls_write_cache(self) -> None:
        """The type, spread and angle controls each write the cache. Spread disables for conical, and the angle field
        hides for radial."""
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.CONICAL.value))
        self.assertEqual(_cached(self.cache).kind, GradientKind.CONICAL)
        self.assertFalse(self.editor.spread_combo.isEnabled())
        self.editor.angle_field.set_value(45)
        self.assertEqual(_cached(self.cache).angle, 45.0)
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.RADIAL.value))
        self.assertTrue(self.editor.angle_field.isHidden())
        self.assertTrue(self.editor.spread_combo.isEnabled())
        self.editor.kind_combo.setCurrentIndex(self.editor.kind_combo.findData(GradientKind.LINEAR.value))
        self.assertFalse(self.editor.angle_field.isHidden())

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



class StopColorDialogTest(IntraPaintTestCase):
    """Tests the stop color dialog: live edits, OK and Cancel, following the selected stop, and the pinned popover."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.GRADIENT, '')
        color_controller.set_foreground(self.cache, FOREGROUND, commit=False)
        color_controller.set_background(self.cache, BACKGROUND, commit=False)
        self.owner = QWidget()
        self.owner.resize(300, 300)
        self.owner.show()
        self.popover = PanelPopover(self.owner)
        self.editor = GradientEditor(self.app_config, self.cache)
        self.popover.set_content(self.editor)
        self.popover.popup_below(self.owner, align_left=True)

    def tearDown(self) -> None:
        self.editor.end_stop_color_session()
        self.popover.hide()
        self.owner.hide()
        super().tearDown()

    def _open(self, stop: int = 1) -> QWidget:
        self.editor.stop_bar.set_selected(stop)
        self.editor.stop_color_button.click()
        dialog = self.editor.stop_color_dialog
        assert dialog is not None
        return dialog

    def test_dialog_edits_the_stop_live_beside_the_pinned_popover(self) -> None:
        """The dialog isn't modal, the popover stays open, and each color it selects reaches the cache."""
        geometry = self.popover.geometry()
        dialog = self._open()
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.isModal())
        self.assertIs(dialog.parentWidget(), self.owner)
        self.assertTrue(self.popover.pinned)
        self.assertTrue(self.popover.isVisible())
        self.assertIs(self.popover.content, self.editor)
        self.assertLessEqual(abs(self.popover.x() - geometry.x()) + abs(self.popover.y() - geometry.y()), 4)
        self.assertEqual(dialog.comparison.original, BACKGROUND)
        green = QColor(0, 255, 0)
        dialog.selected_color = green
        self.assertEqual(list(_cached(self.cache).stops), [(0.0, FOREGROUND), (1.0, green)])

    def test_ok_keeps_the_edits_and_unpins(self) -> None:
        dialog = self._open()
        dialog.selected_color = QColor(0, 255, 0)
        edited = self.cache.get(Cache.GRADIENT)
        dialog.accept()
        self.assertIsNone(self.editor.stop_color_dialog)
        self.assertEqual(self.cache.get(Cache.GRADIENT), edited)
        self.assertFalse(self.popover.pinned)
        self.assertTrue(self.popover.isVisible())

    def test_cancel_restores_the_gradient(self) -> None:
        """Cancel restores the gradient the dialog opened on, even after edits to several stops."""
        dialog = self._open()
        dialog.selected_color = QColor(0, 255, 0)
        self.editor.stop_bar.set_selected(0)
        dialog.selected_color = QColor(255, 255, 0)
        dialog.reject()
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')
        self.assertFalse(self.popover.pinned)

    def test_selecting_a_stop_loads_it_into_the_dialog(self) -> None:
        """Selecting another stop shows its color as the original and changes no stop."""
        dialog = self._open(1)
        self.editor.stop_bar.set_selected(0)
        self.assertEqual(dialog.selected_color, FOREGROUND)
        self.assertEqual(dialog.comparison.original, FOREGROUND)
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')

    def test_button_raises_the_open_dialog(self) -> None:
        dialog = self._open()
        self.editor.stop_color_button.click()
        self.assertIs(self.editor.stop_color_dialog, dialog)

    def test_reset_closes_the_dialog(self) -> None:
        self._open().selected_color = QColor(0, 255, 0)
        self.editor.color_pair_button.click()
        self.assertIsNone(self.editor.stop_color_dialog)
        self.assertTrue(_cached(self.cache).follows_color_pair)

    def test_saved_gradient_closes_the_dialog(self) -> None:
        self._open().selected_color = QColor(0, 255, 0)
        saved = Gradient(angle=30.0)
        self.editor.saved_panel.gradient_clicked.emit(saved)
        self.assertIsNone(self.editor.stop_color_dialog)
        self.assertEqual(self.cache.get(Cache.GRADIENT), saved.serialize())

    def test_key_change_keeps_the_edits(self) -> None:
        self._open().selected_color = QColor(0, 255, 0)
        edited = self.cache.get(Cache.GRADIENT)
        self.editor.set_key(Cache.GRADIENT_SECONDARY)
        self.assertIsNone(self.editor.stop_color_dialog)
        self.assertEqual(self.cache.get(Cache.GRADIENT), edited)

    def test_hiding_the_owner_closes_popover_and_dialog(self) -> None:
        """A pinned popover hides with its owner, and the editor, hidden, ends the session keeping its edits."""
        green = QColor(0, 255, 0)
        self._open().selected_color = green
        edited = self.cache.get(Cache.GRADIENT)
        self.owner.hide()
        self.assertFalse(self.popover.isVisible())
        self.editor.end_stop_color_session_if_hidden()
        self.assertIsNone(self.editor.stop_color_dialog)
        self.assertEqual(self.cache.get(Cache.GRADIENT), edited)

    def test_visible_editor_keeps_the_session(self) -> None:
        """The deferred hide check leaves the dialog open while the editor shows, as after a body moves."""
        self._open()
        self.editor.end_stop_color_session_if_hidden()
        self.assertIsNotNone(self.editor.stop_color_dialog)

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


def _fixed(angle: float) -> Gradient:
    """Returns a red-to-blue gradient with fixed stops, told apart from the others by its angle."""
    return Gradient(stops=((0.0, FOREGROUND), (1.0, BACKGROUND)), follows_color_pair=False, angle=angle)


def _swatch_center(grid: GradientSwatchGrid, index: int) -> QPointF:
    """Returns the center of the swatch for `grid.gradients()[index]`."""
    return QPointF(grid.swatch_rect(index).center())


def _drop(grid: GradientSwatchGrid, mime_data: QMimeData, point: QPointF) -> None:
    event = QDropEvent(point, Qt.DropAction.MoveAction, mime_data, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    grid.dropEvent(event)


class SavedGradientsTest(IntraPaintTestCase):
    """Tests the saved gradients in GradientEditor."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.GRADIENT, '')
        self.cache.set(Cache.GRADIENT_SECONDARY, '')
        self.app_config.set(AppConfig.SAVED_GRADIENTS, [_fixed(10.0).serialize(), Gradient().serialize()])
        color_controller.set_foreground(self.cache, FOREGROUND, commit=False)
        color_controller.set_background(self.cache, BACKGROUND, commit=False)
        self.editor = GradientEditor(self.app_config, self.cache)
        self.saved = self.editor.saved_panel
        self.grid = self.saved.grid
        self.grid.resize(EDITOR_WIDTH, 100)

    def _click(self, index: int) -> None:
        point = _swatch_center(self.grid, index)
        press(self.grid, point)
        release(self.grid, point)

    def test_click_loads_into_the_edited_key(self) -> None:
        """Clicking a saved gradient sets the key the editor edits, for either key, and leaves the other alone."""
        self._click(0)
        self.assertEqual(self.cache.get(Cache.GRADIENT), _fixed(10.0).serialize())
        self.assertEqual(self.editor.angle_field.value(), 10)
        self.editor.set_key(Cache.GRADIENT_SECONDARY)
        self._click(0)
        self.assertEqual(self.cache.get(Cache.GRADIENT_SECONDARY), _fixed(10.0).serialize())
        self._click(1)
        self.assertTrue(Gradient.deserialize(self.cache.get(Cache.GRADIENT_SECONDARY)).follows_color_pair)
        self.assertEqual(self.cache.get(Cache.GRADIENT), _fixed(10.0).serialize())

    def test_buttons_follow_the_current_gradient(self) -> None:
        """Save is enabled for an unsaved gradient and Remove for a saved one, and each changes the list."""
        self.cache.set(Cache.GRADIENT, _fixed(45.0).serialize())
        self.assertTrue(self.saved.save_button.isEnabled())
        self.assertFalse(self.saved.remove_button.isEnabled())
        self.saved.save_button.click()
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS)[-1], _fixed(45.0).serialize())
        self.assertEqual(len(self.grid.gradients()), 3)
        self.assertFalse(self.saved.save_button.isEnabled())
        self.assertTrue(self.saved.remove_button.isEnabled())
        self.saved.remove_button.click()
        self.assertEqual([gradient.angle for gradient in self.grid.gradients()], [10.0, 0.0])
        self.assertTrue(self.saved.save_button.isEnabled())

    def test_full_list_disables_save(self) -> None:
        """A full list disables saving a new gradient, with a tooltip saying why."""
        self.app_config.set(AppConfig.SAVED_GRADIENTS,
                            [_fixed(float(angle)).serialize() for angle in range(MAX_SAVED_GRADIENTS)])
        self.cache.set(Cache.GRADIENT, _fixed(-1.0).serialize())
        self.assertFalse(self.saved.save_button.isEnabled())
        self.assertEqual(self.saved.save_button.toolTip(), SAVE_GRADIENT_FULL_TOOLTIP)

    def test_current_gradient_is_highlighted(self) -> None:
        """The swatch matching the edited gradient gets the highlight border."""
        self.cache.set(Cache.GRADIENT, _fixed(10.0).serialize())
        self.assertTrue(_is_highlighted(self.grid, self.grid.swatch_rect(0)))
        self.assertFalse(_is_highlighted(self.grid, self.grid.swatch_rect(1)))

    def test_drag_carries_gradient_and_drop_reorders(self) -> None:
        """Dragging a swatch carries its gradient without clicking it, and dropping it moves it in the list."""
        dragged: list[QMimeData] = []

        def _exec(drag: QDrag, *_args) -> Qt.DropAction:
            mime_data = QMimeData()
            mime_data.setData(GRADIENT_MIME_TYPE, drag.mimeData().data(GRADIENT_MIME_TYPE))
            dragged.append(mime_data)
            return Qt.DropAction.MoveAction

        with patch.object(QDrag, 'exec', _exec):
            press(self.grid, _swatch_center(self.grid, 0))
            move(self.grid, _swatch_center(self.grid, 1))
            release(self.grid, _swatch_center(self.grid, 1))
        self.assertEqual(self.cache.get(Cache.GRADIENT), '')
        self.assertEqual(len(dragged), 1)
        end = QPointF(self.grid.swatch_rect(1).right() + 2, self.grid.swatch_rect(1).center().y())
        _drop(self.grid, dragged[0], end)
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS),
                         [Gradient().serialize(), _fixed(10.0).serialize()])

    def test_context_menu_removes_the_clicked_gradient(self) -> None:
        """Right-clicking a saved gradient and choosing Remove removes that gradient."""
        with patch('intrapaint.ui.widget.gradient_editor.QMenu', _ChoosingMenu):
            self.grid.customContextMenuRequested.emit(self.grid.swatch_rect(0).center())
        self.assertEqual(self.app_config.get(AppConfig.SAVED_GRADIENTS), [Gradient().serialize()])

    def test_unreadable_drop_is_ignored(self) -> None:
        """A drop without a readable gradient changes nothing."""
        mime_data = QMimeData()
        mime_data.setData(GRADIENT_MIME_TYPE, b'not json')
        _drop(self.grid, mime_data, QPointF(0, 2))
        self.assertEqual(len(gradient_controller.saved_gradients(self.app_config)), 2)

    def test_swatch_uses_the_color_pair(self) -> None:
        """A saved gradient that follows the color pair draws with the current colors, and repaints when they
        change."""
        rect = self.grid.swatch_rect(1)

        def _left() -> QColor:
            return self.grid.grab().toImage().pixelColor(rect.left() + 3, rect.center().y())

        self.assertGreater(_left().red(), _left().blue())
        color_controller.set_foreground(self.cache, QColor(0, 255, 0), commit=False)
        self.assertGreater(_left().green(), _left().red())

    def test_swatches_show_the_angle(self) -> None:
        """Saved gradients with the same stops at different angles draw differently: a 90 degree swatch runs from
        bottom to top."""
        self.app_config.set(AppConfig.SAVED_GRADIENTS, [_fixed(0.0).serialize(), _fixed(90.0).serialize()])
        image = self.grid.grab().toImage()
        for index, bottom_is_redder in ((0, False), (1, True)):
            rect = self.grid.swatch_rect(index)
            top = image.pixelColor(rect.center().x(), rect.top() + 2)
            bottom = image.pixelColor(rect.center().x(), rect.bottom() - 2)
            self.assertEqual(bottom.red() - top.red() > 32, bottom_is_redder)

    def test_buttons_stack_once_the_swatches_wrap(self) -> None:
        """Save and Remove sit side by side while the swatches fit in one row beside them, and stack once they
        wrap."""
        self.saved.resize(EDITOR_WIDTH, 100)
        self.app_config.set(AppConfig.SAVED_GRADIENTS, [_fixed(10.0).serialize()])
        self.assertFalse(self.saved.buttons_stacked)
        self.app_config.set(AppConfig.SAVED_GRADIENTS,
                            [_fixed(float(angle)).serialize() for angle in range(MAX_SAVED_GRADIENTS)])
        self.assertTrue(self.saved.buttons_stacked)
        self.app_config.set(AppConfig.SAVED_GRADIENTS, [])
        self.assertFalse(self.saved.buttons_stacked)
