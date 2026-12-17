"""Tests ColorSwatchGrid, and the saved and recent colors in the color panel."""
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QDrag, QDropEvent

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.ui.panel.color_panel import ColorControlPanel
from intrapaint.controller.color_controller import MAX_SAVED_COLORS
from intrapaint.ui.widget.color_picker.color_swatch_grid import ColorSwatchGrid, SWATCH_SIZE
from intrapaint.ui.widget.color_picker.saved_colors_panel import (MAX_VISIBLE_ROWS, SAVE_BUTTON_FULL_TOOLTIP,
                                                                  SavedColorsPanel)
from intrapaint.ui.widget.swatch_grid import SWATCH_SPACING
from test.base_test_case import IntraPaintTestCase
from test.ui.widget.color_picker_test_utils import ChoosingMenu, press, move, release, SignalRecorder

COLORS = ['#ffff0000', '#8000ff00', '#ff0000ff', '#ff123456', '#ffabcdef']


def _center(grid: ColorSwatchGrid, index: int) -> QPointF:
    return QPointF(grid.swatch_rect(index).center())


def _click(widget, point: QPointF) -> None:
    press(widget, point)
    release(widget, point)


def _drop(grid: ColorSwatchGrid, color: QColor, point: QPointF) -> None:
    mime_data = QMimeData()
    mime_data.setColorData(color)
    event = QDropEvent(point, Qt.DropAction.CopyAction, mime_data, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    grid.dropEvent(event)


def _names(colors: list[QColor]) -> list[str]:
    return [color.name(QColor.NameFormat.HexArgb) for color in colors]


class ColorSwatchGridTest(IntraPaintTestCase):
    """Tests ColorSwatchGrid."""

    def setUp(self) -> None:
        super().setUp()
        self.grid = ColorSwatchGrid()
        self.grid.set_colors([QColor(color) for color in COLORS])
        self.clicked = SignalRecorder(self.grid.color_clicked)

    def test_swatches_wrap_to_width(self) -> None:
        """Swatches fill each row before wrapping, and the height grows with the row count."""
        step = SWATCH_SIZE + SWATCH_SPACING
        self.grid.resize(step * 2, 100)
        self.assertEqual(self.grid.columns(), 2)
        self.assertEqual(self.grid.swatch_rect(3).topLeft(), QPoint(step, step))
        self.assertEqual(self.grid.heightForWidth(step * 2), step * 3 - SWATCH_SPACING)
        self.assertEqual(self.grid.heightForWidth(step * 5), SWATCH_SIZE)

    def test_empty_grid_keeps_one_row(self) -> None:
        """An empty grid keeps one row of height."""
        self.grid.set_colors([])
        self.assertEqual(self.grid.heightForWidth(200), SWATCH_SIZE)

    def test_click_emits_color(self) -> None:
        """Clicking a swatch emits its color on release; clicking the gaps emits nothing."""
        self.grid.resize(300, 100)
        press(self.grid, _center(self.grid, 1))
        self.assertEqual(self.clicked.colors, [])
        release(self.grid, _center(self.grid, 1))
        gap = QPointF(SWATCH_SIZE + SWATCH_SPACING / 2, SWATCH_SIZE / 2)
        _click(self.grid, gap)
        self.assertEqual(_names(self.clicked.colors), ['#8000ff00'])

    def test_drag_carries_color_without_clicking(self) -> None:
        """Dragging a swatch starts a drag holding its color, and the release doesn't click it."""
        self.grid.resize(300, 100)
        dragged: list[QColor] = []

        def _exec(drag: QDrag, *_args) -> Qt.DropAction:
            dragged.append(QColor(drag.mimeData().colorData()))
            return Qt.DropAction.CopyAction

        with patch.object(QDrag, 'exec', _exec):
            press(self.grid, _center(self.grid, 2))
            move(self.grid, _center(self.grid, 4))
            release(self.grid, _center(self.grid, 4))
        self.assertEqual(_names(dragged), ['#ff0000ff'])
        self.assertEqual(self.clicked.colors, [])

    def test_drop_emits_insertion_index(self) -> None:
        """A dropped color is emitted with the index of the gap nearest the drop point."""
        self.grid.resize(300, 100)
        self.grid.setAcceptDrops(True)
        dropped = []
        self.grid.color_dropped.connect(lambda color, index: dropped.append((color.name(), index)))
        step = SWATCH_SIZE + SWATCH_SPACING
        _drop(self.grid, QColor('#123123'), QPointF(step * 2 - 2, 5))
        _drop(self.grid, QColor('#456456'), QPointF(step * 2 + 4, 5))
        _drop(self.grid, QColor('#789789'), QPointF(280, 5))
        self.assertEqual(dropped, [('#123123', 2), ('#456456', 2), ('#789789', len(COLORS))])

    def test_current_color_is_highlighted(self) -> None:
        """The swatch matching the current color is drawn with the highlight border."""
        self.grid.resize(300, 100)
        self.grid.set_current_color(QColor('#ff0000ff'))
        image = self.grid.grab().toImage()
        highlight = self.grid.palette().highlight().color()
        rect = self.grid.swatch_rect(2)
        self.assertEqual(image.pixelColor(rect.left() + 1, rect.center().y()).rgb(), highlight.rgb())
        other = self.grid.swatch_rect(3)
        self.assertNotEqual(image.pixelColor(other.left() + 1, other.center().y()).rgb(), highlight.rgb())


class ColorPanelSavedColorsTest(IntraPaintTestCase):
    """Tests the saved and recent colors in ColorControlPanel."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.LAST_BRUSH_COLOR, '#ff336699')
        self.cache.set(Cache.RECENT_COLORS, ['#ff112233', '#ff445566'])
        self.app_config.set(AppConfig.SAVED_COLORS, ['#ffaabbcc'])
        self.panel = ColorControlPanel(self.app_config, self.cache, self.key_config)
        self.saved_grid = self.panel.parts.saved_colors_panel.grid
        self.saved_grid.resize(300, 100)
        self.recent_grid = self.panel.parts.recent_colors_row.grid
        self.recent_grid.resize(300, 100)

    def test_save_button_saves_current_color(self) -> None:
        """The save button adds the current color to the saved colors and their grid."""
        self.panel.parts.saved_colors_panel.save_button.click()
        self.assertEqual(self.app_config.get(AppConfig.SAVED_COLORS), ['#ffaabbcc', '#ff336699'])
        self.assertEqual(_names(self.saved_grid.colors()), ['#ffaabbcc', '#ff336699'])

    def test_remove_button_removes_current_color(self) -> None:
        """The remove button is enabled only when the current color is saved, and removes it."""
        saved_panel = self.panel.parts.saved_colors_panel
        self.assertFalse(saved_panel.remove_button.isEnabled())
        self.assertTrue(saved_panel.save_button.isEnabled())
        self.cache.set(Cache.LAST_BRUSH_COLOR, '#ffaabbcc')
        self.assertTrue(saved_panel.remove_button.isEnabled())
        self.assertFalse(saved_panel.save_button.isEnabled())
        saved_panel.remove_button.click()
        self.assertEqual(self.app_config.get(AppConfig.SAVED_COLORS), [])
        self.assertFalse(saved_panel.remove_button.isEnabled())
        self.assertTrue(saved_panel.save_button.isEnabled())

    def test_full_list_disables_save_and_scrolls(self) -> None:
        """A full list shows its count, disables saving with a tooltip saying why, and scrolls past
        MAX_VISIBLE_ROWS rows."""
        saved_panel = self.panel.parts.saved_colors_panel
        self.app_config.set(AppConfig.SAVED_COLORS, [f'#ff0000{index:02x}' for index in range(MAX_SAVED_COLORS)])
        self.assertIn(f'{MAX_SAVED_COLORS}/{MAX_SAVED_COLORS}', saved_panel.label.text())
        self.assertEqual(self.panel.sections[3].summary(), f'{MAX_SAVED_COLORS} of {MAX_SAVED_COLORS}')
        self.assertFalse(saved_panel.save_button.isEnabled())
        self.assertEqual(saved_panel.save_button.toolTip(), SAVE_BUTTON_FULL_TOOLTIP)
        # A hidden widget gets its resize event only once shown.
        self.panel.resize(240, 1000)
        self.panel.show()
        self.assertFalse(self.panel.sections[3].is_collapsed())
        max_height = MAX_VISIBLE_ROWS * (SWATCH_SIZE + SWATCH_SPACING) - SWATCH_SPACING
        self.assertEqual(saved_panel.scroll_area.maximumHeight(), max_height)
        self.assertGreater(saved_panel.grid.heightForWidth(saved_panel.scroll_area.viewport().width()), max_height)
        self.panel.hide()

    def test_context_menu_removes_the_clicked_color(self) -> None:
        """Right-clicking a saved color and choosing Remove removes that color."""
        self.app_config.set(AppConfig.SAVED_COLORS, ['#ffaabbcc', '#ff112233'])
        with patch('intrapaint.ui.widget.saved_swatches_panel.QMenu', ChoosingMenu):
            self.saved_grid.customContextMenuRequested.emit(self.saved_grid.swatch_rect(1).center())
        self.assertEqual(self.app_config.get(AppConfig.SAVED_COLORS), ['#ffaabbcc'])

    def test_buttons_stack_once_the_swatches_wrap(self) -> None:
        """Save and Remove are icon buttons that sit side by side while the saved colors fit in one row beside them,
        and stack once they wrap."""
        saved_panel = self.panel.parts.saved_colors_panel
        for button in (saved_panel.save_button, saved_panel.remove_button):
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.text(), '')
        saved_panel.resize(240, 200)
        self.assertFalse(saved_panel.buttons_stacked)
        self.app_config.set(AppConfig.SAVED_COLORS, [f'#ff0000{index:02x}' for index in range(MAX_SAVED_COLORS)])
        self.assertTrue(saved_panel.buttons_stacked)
        self.app_config.set(AppConfig.SAVED_COLORS, [])
        self.assertFalse(saved_panel.buttons_stacked)

    def test_size_hint_follows_the_visible_rows_while_hidden(self) -> None:
        """A hidden panel's size hint follows its scroll area's height limit, so a window sized from its hint before
        showing, like the color dialog, isn't sized from a stale hint."""
        self.app_config.set(AppConfig.SAVED_COLORS, [f'#ff0000{index:02x}' for index in range(MAX_SAVED_COLORS)])
        saved_panel = SavedColorsPanel(self.app_config)
        max_height = saved_panel.scroll_area.maximumHeight()
        self.assertLessEqual(max_height, MAX_VISIBLE_ROWS * (SWATCH_SIZE + SWATCH_SPACING))
        self.assertLessEqual(saved_panel.sizeHint().height(),
                             saved_panel.label.sizeHint().height() + saved_panel.layout().spacing() + max_height)

    def test_saved_swatch_click_sets_and_commits_foreground(self) -> None:
        """Clicking a saved color sets the foreground and records it as a recent color."""
        _click(self.saved_grid, _center(self.saved_grid, 0))
        self.assertEqual(self.cache.get(Cache.LAST_BRUSH_COLOR), '#ffaabbcc')
        self.assertEqual(self.cache.get(Cache.RECENT_COLORS), ['#ffaabbcc', '#ff112233', '#ff445566'])
        self.assertEqual(self.panel.parts.ring_square.color(), QColor('#ffaabbcc'))

    def test_recent_row_follows_cache_and_click_moves_color_to_front(self) -> None:
        """The recent row shows the recent colors, and clicking one makes it the foreground and the newest."""
        self.assertEqual(_names(self.recent_grid.colors()), ['#ff112233', '#ff445566'])
        _click(self.recent_grid, _center(self.recent_grid, 1))
        self.assertEqual(self.cache.get(Cache.LAST_BRUSH_COLOR), '#ff445566')
        self.assertEqual(_names(self.recent_grid.colors()), ['#ff445566', '#ff112233'])

    def test_drop_saves_and_reorders(self) -> None:
        """Dropping a new color saves it at the drop point, and dropping a saved color moves it there."""
        _drop(self.saved_grid, QColor('#ff336699'), QPointF(0, 5))
        self.assertEqual(self.app_config.get(AppConfig.SAVED_COLORS), ['#ff336699', '#ffaabbcc'])
        _drop(self.saved_grid, QColor('#ff336699'), QPointF(280, 5))
        self.assertEqual(self.app_config.get(AppConfig.SAVED_COLORS), ['#ffaabbcc', '#ff336699'])
