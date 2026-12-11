"""Tests for GeneratedImageSelector: batch snapshots, the manual view carry-over between options, re-opening the
previous generation batch, how a run's Cancel, Stop and end close or keep the screen, and how options are drawn."""
import sys
import time
from typing import Optional
from unittest.mock import MagicMock, Mock, patch

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QKeySequence, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import QApplication, QGraphicsScene, QLabel, QMenu, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.generated_image_batch import FullResolutionFrame
from intrapaint.controller.image_generation.generation_session import GenerationSession
from intrapaint.controller.image_generation.test_generator import TestGenerator
from intrapaint.controller.image_generation.variation_sweep import ControlNetTarget, VariationSweep
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.ui.generated_image_selector import (CURRENT_CONTENT_LABEL, GeneratedImageSelector,
                                                    LABEL_TEXT_IMAGE_OPTION, ORIGINAL_CONTENT_LABEL, SCROLL_DEBOUNCE_MS)
from intrapaint.ui.generated_option_view import CAPTION_HEIGHT, ImageOption, OptionOverlay, overlay_sampling
from intrapaint.ui.generated_selector_bars import (CANCEL_BUTTON_TEXT, CLOSE_BUTTON_TEXT, USE_OPTION_BUTTON_TEXT,
                                                   VIEW_GRID, VIEW_SINGLE, _control_hint)
from intrapaint.ui.window.dock_registry import DockID
from intrapaint.ui.window.main_window import MainWindow
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_SELECTION
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.shared_constants import EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT
from intrapaint.util.visual.text_drawing_utils import rich_text_key_hint
from test.base_test_case import IntraPaintTestCase, press_key
from test.image.layers.image_stack_state import select_rect

app = QApplication.instance() or QApplication(sys.argv)

# pylint: disable=protected-access

IMAGE_SIZE = QSize(64, 64)
# The number of images each test batch delivers: `Cache.BATCH_SIZE` with `Cache.BATCH_COUNT` left at 1.
OPTION_COUNT = 5
# A fake clock reading later than any `time.time()` the selector recorded before the test:
_CLOCK_BASE = time.time() + 3600


def _solid(color: QColor, size: QSize = IMAGE_SIZE) -> QImage:
    """An image filled with one color."""
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(color)
    return image


def _option_image(index: int, size: QSize = IMAGE_SIZE) -> QImage:
    """A distinct image standing in for one generated option."""
    return _solid(QColor(index * 40, 128, 255 - index * 40), size)


class GeneratedImageSelectorViewTest(IntraPaintTestCase):
    """Tests that manual pan and zoom carry between options while the same batch is showing."""

    def setUp(self) -> None:
        super().setUp()
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)
        self.selector = GeneratedImageSelector(self.image_stack, session, self.hotkey_filter, lambda: None, self.cache,
                                               self.app_config, self.key_config)
        self.selector.resize(400, 300)
        self.selector._zoom_to_option(0, True)

    def _manual_zoom(self, scale_ratio: float, offset: QPointF) -> None:
        """Applies a manual zoom and pan the way the view's own input handling does."""
        view = self.selector._view
        view.offset = view.offset + offset
        view.scale_without_fixed_scene_point(view.scene_scale * scale_ratio)

    def _scale_ratio(self) -> float:
        return self.selector._view.scene_scale / self.selector._base_option_scale

    def test_step_keeps_zoom_ratio_and_pan(self) -> None:
        """Stepping to the next option keeps the manual zoom ratio and pan."""
        self._manual_zoom(2.0, QPointF(3.0, -2.0))
        self.selector._zoom_to_option(1, True)
        self.assertAlmostEqual(self._scale_ratio(), 2.0, places=3)
        pan = self.selector._view.offset - self.selector._base_option_offset
        self.assertLess(abs(pan.x() - 3.0), 1.0)
        self.assertLess(abs(pan.y() + 2.0), 1.0)

    def test_step_after_zoom_at_cursor_keeps_view_center(self) -> None:
        """Zooming around the cursor and panning doesn't make the next step jump."""
        view = self.selector._view
        view.set_cursor_pos(QPoint(300, 80))
        view.scene_scale = view.scene_scale * 1.5
        view.offset = view.offset + QPointF(40.0, 30.0)

        def local_center() -> QPointF:
            center = view.widget_point_to_scene(view.rect().center())
            return center - QPointF(self.selector._option_items[self.selector._zoom_index].bounds.topLeft())

        before = local_center()
        for index in (1, 2, 0):
            self.selector._zoom_to_option(index, True)
            after = local_center()
            self.assertLess(abs(after.x() - before.x()), 2.0)
            self.assertLess(abs(after.y() - before.y()), 2.0)

    def test_stepping_through_options_does_not_drift(self) -> None:
        """Stepping around the options without touching the view leaves the carried-over pan and zoom unchanged."""
        self._manual_zoom(2.7, QPointF(3.0, -2.0))
        self.selector._zoom_to_option(1, True)
        pan = QPointF(self.selector._option_pos_offset)
        ratio = self.selector._option_scale_ratio
        for step in range(40):
            self.selector._zoom_to_option(step % len(self.selector._option_items), True)
        self.assertEqual(self.selector._option_pos_offset, pan)
        self.assertEqual(self.selector._option_scale_ratio, ratio)

    def test_zoom_ratio_survives_base_scale_change(self) -> None:
        """A change in the fitted scale keeps the chosen zoom ratio, not the scale difference."""
        self._manual_zoom(2.0, QPointF(0.0, 0.0))
        self.selector.resize(800, 600)
        self.selector._zoom_to_option(1, True)
        self.assertAlmostEqual(self._scale_ratio(), 2.0, places=3)

    def test_zoom_to_changes_drops_manual_view(self) -> None:
        """Toggling 'zoom to changes' returns to the fitted view."""
        self._manual_zoom(2.0, QPointF(3.0, -2.0))
        self.selector.zoom_to_changes(not self.selector._zoom_to_changes)
        self.assertAlmostEqual(self._scale_ratio(), 1.0, places=3)
        self.assertEqual(self.selector._view.offset, self.selector._base_option_offset)

    def test_new_options_drops_manual_view(self) -> None:
        """A new batch starts without the old manual view."""
        self._manual_zoom(2.0, QPointF(3.0, -2.0))
        self.selector.start_new_options()
        self.selector._zoom_to_option(0, True)
        self.assertAlmostEqual(self._scale_ratio(), 1.0, places=3)
        self.assertEqual(self.selector._view.offset, self.selector._base_option_offset)


class GeneratedImageSelectorBatchTest(IntraPaintTestCase):
    """Tests the batch snapshot, archiving and re-opening."""

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        # Option images are stored and compared at the generation area's own size, which keeps the pixel assertions
        # below exact:
        cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(200, 10, 10)))
        session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)
        self.selector = GeneratedImageSelector(self.image_stack, session, self.hotkey_filter, lambda: None, self.cache,
                                               self.app_config, self.key_config)
        self.selector.resize(400, 300)

    def _fill_batch(self) -> None:
        """Replaces every loading placeholder with a distinct image, as a completed run does."""
        for idx in range(len(self.selector._option_items) - 1):
            self.selector.add_image_option(_option_image(idx), idx)

    def _record_availability(self) -> list[bool]:
        """Collects the values `previous_options_available` emits for the rest of the test."""
        emissions: list[bool] = []
        self.selector.previous_options_available.connect(emissions.append)
        return emissions

    def test_new_options_snapshots_content_and_placeholders(self) -> None:
        """A new batch starts from the content on the canvas and reserves a placeholder per expected image."""
        self.image_stack.flush_render()
        current = self.image_stack.qimage_generation_area_content()
        self.selector.start_new_options()
        self.assertEqual(self.selector._session.current.option_images[0], current)
        self.assertEqual(len(self.selector._option_items), OPTION_COUNT + 1)
        self.assertFalse(self.selector._session.current.has_results())

    def test_snapshot_uses_generation_area_mask_crop(self) -> None:
        """The batch's mask is the generation area crop, the size the option images are applied at."""
        self.image_stack.generation_area = QRect(QPoint(0, 0), QSize(32, 32))
        select_rect(self.image_stack, QRect(QPoint(4, 4), QSize(8, 8)))
        self.selector.start_new_options()
        batch = self.selector._session.current
        self.assertEqual(batch.mask_image.size(), QSize(32, 32))
        self.assertNotEqual(batch.mask_image.size(), self.image_stack.selection_layer.image.size())

    def test_snapshot_stores_raw_edit_mode(self) -> None:
        """The batch stores the value `Cache.EDIT_MODE` holds, not a translated label."""
        self.assertEqual(self.selector._session.current.edit_mode, self.cache.get(Cache.EDIT_MODE))

    def test_archive_skips_batch_without_results(self) -> None:
        """Archiving a batch of placeholders stores nothing."""
        emissions = self._record_availability()
        self.selector.archive_current_options()
        self.assertIsNone(self.selector._session.previous)
        self.assertFalse(self.selector.can_restore_previous())
        self.assertEqual(emissions, [])

    def test_archive_keeps_completed_batch(self) -> None:
        """Archiving a completed batch stores it, without its placeholders."""
        self._fill_batch()
        batch = self.selector._session.current
        self.selector.archive_current_options()
        self.assertIs(self.selector._session.previous, batch)
        self.assertEqual(len(batch.option_images), OPTION_COUNT + 1)
        self.assertNotIn(batch.loading_image, batch.option_images)

    def test_can_restore_previous_when_batch_no_longer_fits(self) -> None:
        """A stored batch that the image no longer contains cannot be re-opened."""
        self._fill_batch()
        self.selector.archive_current_options()
        self.assertTrue(self.selector.can_restore_previous())
        self.image_stack.size = QSize(16, 16)
        self.assertFalse(self.selector.can_restore_previous())

    def test_load_drops_stored_batch(self) -> None:
        """Loading another image, even at the same size, drops the stored batch."""
        self._fill_batch()
        self.selector.archive_current_options()
        emissions = self._record_availability()
        self.image_stack.load_image(_solid(QColor(0, 0, 255), self.image_stack.size))
        self.assertIsNone(self.selector._session.previous)
        self.assertFalse(self.selector.can_restore_previous())
        self.assertEqual(emissions, [False])

    def test_restore_raises_without_a_stored_batch(self) -> None:
        """Re-opening with nothing stored raises rather than showing an empty screen."""
        with self.assertRaises(RuntimeError):
            self.selector.restore_previous_options()

    def test_restore_starts_on_full_view(self) -> None:
        """Re-opening shows every option unzoomed, whatever zoom state the batch closed with."""
        self._fill_batch()
        self.selector.toggle_zoom(2)
        self.selector._zoom_to_option(2, True)
        self.selector.archive_current_options()

        self.selector.start_new_options()
        self.selector.restore_previous_options()
        self.assertFalse(self.selector._zoomed_in)
        self.assertEqual(self.selector._zoom_index, 0)
        self.assertEqual(self.selector._option_pos_offset, QPointF(0.0, 0.0))
        self.assertEqual(self.selector._option_scale_ratio, 1.0)
        for item in self.selector._option_items:
            self.assertEqual(item.opacity(), 1.0)

    def test_restore_reuses_option_items(self) -> None:
        """Re-opening reuses the stored original and generated items, and builds only the current-content item."""
        self._fill_batch()
        stored_items = list(self.selector._option_items)
        self.selector.archive_current_options()
        self.selector.start_new_options()
        self.image_stack.create_layer(layer_name='new content', image_data=_solid(QColor(0, 200, 0)))
        self.image_stack.flush_render()

        self.selector.restore_previous_options()
        self.assertEqual(self.selector._option_items[1:], stored_items)

    def test_partial_batch_restores_without_placeholders(self) -> None:
        """A batch closed before every image arrived re-opens with only the delivered images, under their labels."""
        self.selector.add_image_option(_option_image(0), 0)
        self.selector.add_image_option(_option_image(2), 2)
        self.selector.toggle_zoom(OPTION_COUNT)  # A placeholder, dropped on archive.
        self.selector.archive_current_options()

        self.selector.restore_previous_options()
        self.assertEqual([item.text for item in self.selector._option_items],
                         [ORIGINAL_CONTENT_LABEL, LABEL_TEXT_IMAGE_OPTION.format(index=1),
                          LABEL_TEXT_IMAGE_OPTION.format(index=3)])
        self.assertEqual(self.selector._session.current.option_images[1:], [_option_image(0), _option_image(2)])

    def test_restore_shows_current_then_original_then_generated(self) -> None:
        """A re-opened batch lists the canvas now, the generation-time original, then the generated options."""
        self._fill_batch()
        original = self.selector._session.current.original_image
        self.selector.archive_current_options()
        self.image_stack.create_layer(layer_name='new content', image_data=_solid(QColor(0, 200, 0)))
        self.image_stack.flush_render()
        current = self.image_stack.qimage_generation_area_content()

        self.selector.restore_previous_options()
        batch = self.selector._session.current
        self.assertEqual(batch.option_images[0], current)
        self.assertEqual(batch.option_images[1], original)
        self.assertEqual(self.selector._option_items[0].image, current)
        self.assertEqual(self.selector._option_items[1].image, original)
        self.assertEqual([item.text for item in self.selector._option_items],
                         [CURRENT_CONTENT_LABEL, ORIGINAL_CONTENT_LABEL]
                         + [LABEL_TEXT_IMAGE_OPTION.format(index=i + 1) for i in range(OPTION_COUNT)])

    def test_restore_of_unchanged_canvas_matches_fresh_layout(self) -> None:
        """With the canvas untouched there is no current-content slot."""
        self._fill_batch()
        self.selector.archive_current_options()
        self.selector.restore_previous_options()
        self.assertEqual(self.selector._option_items[0].text, ORIGINAL_CONTENT_LABEL)
        self.assertEqual(len(self.selector._option_items), OPTION_COUNT + 1)

    def test_restore_is_repeatable(self) -> None:
        """Closing a re-opened batch keeps it stored, so re-opening works again."""
        self._fill_batch()
        self.selector.archive_current_options()
        self.image_stack.create_layer(layer_name='new content', image_data=_solid(QColor(0, 200, 0)))
        self.image_stack.flush_render()
        for _ in range(2):
            self.selector.restore_previous_options()
            self.assertEqual(len(self.selector._option_items), OPTION_COUNT + 2)
            self.selector.archive_current_options()
        self.assertTrue(self.selector.can_restore_previous())

    def test_restore_uses_batch_selection_not_current_selection(self) -> None:
        """Changing the selection after a batch was archived does not reach into the re-opened batch."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self.selector.start_new_options()
        self._fill_batch()
        saved_change_bounds = self.selector._session.current.change_bounds
        self.selector.archive_current_options()

        select_rect(self.image_stack, QRect(QPoint(48, 48), QSize(16, 16)))
        self.selector.restore_previous_options()
        self.assertEqual(self.selector._change_bounds, saved_change_bounds)

    def test_zoom_to_changes_checkbox_shows_only_for_smaller_selection(self) -> None:
        """The "Zoom to changes" checkbox is hidden unless the batch has a selection smaller than the generation area."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self.selector.start_new_options()
        self._fill_batch()
        self.assertIsNotNone(self.selector._change_bounds)
        self.assertFalse(self.selector._top_bar.change_zoom_checkbox.isHidden())
        self.selector.archive_current_options()

        self.selector.start_new_options()
        self.selector._change_bounds = None
        self.selector._update_view_options()
        self.assertTrue(self.selector._top_bar.change_zoom_checkbox.isHidden())

    def _switch_live_mode_to_img2img(self) -> None:
        """Moves the app's current mode away from the batch's inpaint mode."""
        cache = self.cache
        cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)

    def test_rebuild_uses_batch_edit_mode_not_live_cache(self) -> None:
        """Re-opening an inpaint batch keeps its selection controls after the mode was switched away from."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        # The batch captured in setUp saw no selection; re-capture so this one carries the mask and change bounds:
        self.selector.start_new_options()
        self._fill_batch()
        self.selector.archive_current_options()
        self._switch_live_mode_to_img2img()

        self.selector.start_new_options()
        self.assertFalse(self.selector._selection_outline_checkbox.isEnabled())

        self.selector.restore_previous_options()
        self.assertTrue(self.selector._selection_outline_checkbox.isEnabled())
        self.assertEqual(len(self.selector._selections), len(self.selector._option_items))

    def test_apply_uses_batch_edit_mode_and_mask(self) -> None:
        """Applying a re-opened inpaint batch masks with its own mask, even when the app is no longer inpainting."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        # The batch captured in setUp saw no selection; re-capture so this one carries the mask:
        self.selector.start_new_options()
        self._fill_batch()
        batch = self.selector._session.current
        self.selector.archive_current_options()
        self._switch_live_mode_to_img2img()
        self.selector.restore_previous_options()
        self.assertIs(self.selector._session.current, batch)

        applied = Mock()
        with patch('intrapaint.controller.image_generation.apply_option.set_generation_area_content', applied):
            self.selector._session.apply(1, self.image_stack.active_layer, 'Option 1')
        image = applied.call_args.args[1]
        self.assertEqual(image.pixelColor(4, 4).alpha(), 255)
        self.assertEqual(image.pixelColor(40, 40).alpha(), 0)

    def test_apply_clips_with_batch_paste_mask(self) -> None:
        """An inpaint batch started with a paste mask applies options through it, not through the hard selection."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self.selector.start_new_options(_solid(QColor(0, 0, 0, 128)))
        self._fill_batch()
        select_rect(self.image_stack, QRect(QPoint(48, 48), QSize(16, 16)))

        applied = Mock()
        with patch('intrapaint.controller.image_generation.apply_option.set_generation_area_content', applied):
            self.selector._session.apply(1, self.image_stack.active_layer, 'Option 1')
        image = applied.call_args.args[1]
        self.assertEqual(image.pixelColor(4, 4).alpha(), 128)
        self.assertEqual(image.pixelColor(40, 40).alpha(), 128)

    def test_availability_signal_reports_each_change(self) -> None:
        """The signal reports when a batch becomes restorable, and again when it stops fitting the image."""
        emissions = self._record_availability()
        self._fill_batch()
        self.selector.archive_current_options()
        self.selector.restore_previous_options()
        self.image_stack.size = QSize(16, 16)
        self.image_stack.size = QSize(64, 64)
        self.assertEqual(emissions, [True, False, True])

    def test_size_change_reports_lost_batch(self) -> None:
        """Shrinking the image past the stored batch's area reports it unavailable."""
        self._fill_batch()
        self.selector.archive_current_options()
        emissions = self._record_availability()
        self.image_stack.size = QSize(16, 16)
        self.assertEqual(emissions, [False])


class GeneratedImageSelectorWindowTest(IntraPaintTestCase):
    """Tests the re-open flow through MainWindow, which is what decides which batch a showing displays."""

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(200, 10, 10)))
        self.window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.selector: GeneratedImageSelector = self.window._ensure_image_selector()

    def _run_completed_generation(self) -> None:
        """Shows the selector for a generation and delivers every expected image."""
        self.window.show_generated_options()
        for idx in range(len(self.selector._option_items) - 1):
            self.window.load_sample_preview(_option_image(idx), idx)

    def test_reopen_shows_stored_images_not_placeholders(self) -> None:
        """Re-opening shows the stored batch instead of a new batch of loading placeholders."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self._run_completed_generation()
        stored = self.selector._session.current
        self.window.set_image_selector_visible(False)

        self.assertTrue(self.window.can_restore_previous_options())
        self.window.restore_previous_image_selection_options()
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertIs(self.window._image_selector, self.selector)
        self.assertIs(self.selector._session.current, stored)
        self.assertEqual(len(self.selector._option_items), OPTION_COUNT + 1)
        for idx in range(1, len(self.selector._option_items)):
            self.assertEqual(self.selector._option_items[idx].image, _option_image(idx - 1))

    def test_show_generated_options_starts_a_new_batch(self) -> None:
        """Showing the screen for a new generation captures the canvas now, and does not re-show the old batch."""
        self._run_completed_generation()
        self.window.set_image_selector_visible(False)
        self.image_stack.create_layer(layer_name='new content', image_data=_solid(QColor(0, 200, 0)))
        self.image_stack.flush_render()
        current = self.image_stack.qimage_generation_area_content()

        self.window.show_generated_options()
        self.assertEqual(self.selector._session.current.option_images[0], current)
        self.assertIn(self.selector._session.current.loading_image, self.selector._session.current.option_images)

    def test_cancel_keeps_the_batch_reopenable(self) -> None:
        """Closing with the Cancel button keeps the batch, and the tooltip no longer claims it is discarded."""
        self._run_completed_generation()
        self.selector._button_bar.close_button.click()
        self.assertFalse(self.window.is_image_selector_visible())
        self.assertTrue(self.window.can_restore_previous_options())

    def test_escape_keeps_the_batch_reopenable(self) -> None:
        """Closing with Escape keeps the batch too."""
        self._run_completed_generation()
        self.selector._close_and_archive()
        self.assertTrue(self.window.can_restore_previous_options())

    def test_selecting_an_option_keeps_the_batch_reopenable(self) -> None:
        """Applying an option stores the batch, and re-opening shows the canvas it was applied to in the first slot."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self._run_completed_generation()
        self.selector._select_option_and_close(3)
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.flush_render()

        self.window.restore_previous_image_selection_options()
        self.assertFalse(self.selector._zoomed_in)
        canvas = self.image_stack.qimage_generation_area_content()
        self.assertEqual(self.selector._option_items[0].image, canvas)
        # Option index 3 holds the image built for `_option_image(2)`, and its pixels reached the canvas inside the
        # selection:
        self.assertEqual(canvas.pixelColor(4, 4), _option_image(2).pixelColor(4, 4))
        self.assertNotEqual(canvas.pixelColor(40, 40), _option_image(2).pixelColor(40, 40))

    def _press_in_window(self, widget: QWidget, pos: QPoint) -> None:
        """Presses the left button at `pos` in `widget`, letting an ignored press propagate up to the window."""
        global_pos = QPointF(widget.mapToGlobal(pos))
        press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(pos), global_pos, Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, press)

    def test_press_on_top_bar_does_not_select_an_option(self) -> None:
        """A press on empty top bar space reaches the window's filter, and leaves the options on show."""
        self.window.resize(800, 600)
        self.window.show()
        self._run_completed_generation()
        top_bar = self.selector._top_bar
        empty_points = [QPoint(x, top_bar.height() - 2) for x in range(2, top_bar.width(), 4)
                        if top_bar.childAt(QPoint(x, top_bar.height() - 2)) is None]
        self.assertTrue(empty_points)
        for point in empty_points:
            self._press_in_window(top_bar, point)
            self.assertTrue(self.window.is_image_selector_visible())

    def test_press_on_view_selects_the_option_under_it(self) -> None:
        """A press on an option in the view applies it and closes the screen."""
        self.window.resize(800, 600)
        self.window.show()
        self._run_completed_generation()
        view = self.selector._view
        option = self.selector._option_items[2]
        view_point = view.mapFromScene(QPointF(option.bounds.center()))
        self._press_in_window(view, view_point)
        self.assertFalse(self.window.is_image_selector_visible())

    def test_selector_close_from_the_generator_keeps_the_batch(self) -> None:
        """A hide the selector didn't ask for, such as a failed generation, still keeps what was on show."""
        self._run_completed_generation()
        self.window.set_image_selector_visible(False)
        self.assertTrue(self.window.can_restore_previous_options())

    def test_reopen_selection_screen_uses_the_selection_app_state(self) -> None:
        """A re-opened screen is a selection screen, so editing actions follow it."""
        self._run_completed_generation()
        self.window.set_image_selector_visible(False)
        self.assertEqual(self.app_state.app_state(), APP_STATE_EDITING)
        self.window.restore_previous_image_selection_options()
        self.assertEqual(self.app_state.app_state(), APP_STATE_SELECTION)

    def test_window_relists_availability_once_per_change(self) -> None:
        """MainWindow relays re-open availability, including the visibility it adds to the condition."""
        emissions: list[bool] = []
        self.window.previous_options_available.connect(emissions.append)
        self._run_completed_generation()
        self.window.set_image_selector_visible(False)
        self.window.restore_previous_image_selection_options()
        self.window.set_image_selector_visible(False)
        self.assertEqual(emissions, [True, False, True])

    def _deliver_only(self, count: int) -> None:
        """Runs a generation that delivers fewer images than the batch expects."""
        self.window.show_generated_options()
        for idx in range(count):
            self.window.load_sample_preview(_option_image(idx), idx)

    def test_late_preview_after_close_is_dropped(self) -> None:
        """A result that arrives after the screen closed is ignored instead of raising in the delivery timer."""
        self._deliver_only(2)
        self.window.set_image_selector_visible(False)
        stored_images = list(self.selector._session.current.option_images)
        self.window.load_sample_preview(_option_image(4), 4)
        self.assertEqual(self.selector._session.current.option_images, stored_images)

    def test_late_preview_cannot_reach_a_reopened_batch(self) -> None:
        """A late result from an older run has no slot in a re-opened batch, and is ignored rather than raising."""
        self._deliver_only(2)
        self.window.set_image_selector_visible(False)
        self.window.restore_previous_image_selection_options()
        stored_images = list(self.selector._session.current.option_images)
        # The re-opened batch is on screen and shorter than the run's placeholder row:
        self.assertTrue(self.window.is_image_selector_visible())
        self.window.load_sample_preview(_option_image(4), 4)
        self.assertEqual(self.selector._session.current.option_images, stored_images)
        self.assertEqual(len(self.selector._option_items), len(stored_images))


class GeneratedImageSelectorGenerationTest(IntraPaintTestCase):
    """Drives a real generator against a real MainWindow.

    The generator tests hand the window a mock, so a call the window doesn't implement fails only here.
    """

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, OPTION_COUNT)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(10, 20, 30)))
        self.window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.generator = TestGenerator(self.window, self.image_stack, self.app_state, self.cache, self.app_config,
                                       self.key_config)
        # Results reach the window through a main-thread timer, which these tests bypass:
        self.generator._cache_generated_image = self.window.generation_session.store_result  # type: ignore
        start_patch = patch.object(AsyncTask, 'start', AsyncTask.run)
        start_patch.start()
        self.addCleanup(start_patch.stop)

    def _generate(self) -> GeneratedImageSelector:
        """Runs one generation to completion and returns the selection screen it produced."""
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        self.generator.start_and_manage_image_generation()
        selector = self.window._image_selector
        self.assertIsInstance(selector, GeneratedImageSelector)
        return selector

    def test_a_real_generation_fills_the_selection_screen(self) -> None:
        """A completed run leaves real images on screen and no placeholders."""
        selector = self._generate()
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertEqual(len(selector._option_items), OPTION_COUNT + 1)
        self.assertNotIn(selector._session.current.loading_image, selector._session.current.option_images)

    def test_a_failed_generation_closes_the_selection_screen_and_shows_the_error(self) -> None:
        """An error from the backend hides the selection screen, ends loading and opens the error dialog."""
        error = ValueError('bad input')
        self.generator.generate = MagicMock(side_effect=error)  # type: ignore
        with patch('intrapaint.ui.window.main_window.show_error_dialog') as show_error_dialog:
            select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
            self.generator.start_and_manage_image_generation()
        self.assertFalse(self.window.is_image_selector_visible())
        self.assertFalse(self.window._is_loading)
        show_error_dialog.assert_called_once()
        self.assertIs(show_error_dialog.call_args.args[2], error)

    def test_reopening_after_a_real_generation_shows_the_generated_images(self) -> None:
        """The headline regression: closing and re-opening shows the run's images, not a fresh placeholder batch."""
        selector = self._generate()
        generated = list(selector._session.current.option_images)
        batch = selector._session.current
        self.window.set_image_selector_visible(False)

        self.window.restore_previous_image_selection_options()
        self.assertIs(selector._session.current, batch)
        self.assertNotIn(selector._session.current.loading_image, selector._session.current.option_images)
        self.assertEqual(len(selector._option_items), len(generated))
        for idx in range(1, len(generated)):
            self.assertEqual(selector._option_items[idx].image, generated[idx])

    def test_applying_from_a_reopened_batch_is_undoable(self) -> None:
        """Applying an option of a re-opened batch is an ordinary undoable edit."""
        self._generate()
        self.window.set_image_selector_visible(False)
        self.image_stack.flush_render()
        before = self.image_stack.qimage()

        self.window.restore_previous_image_selection_options()
        self.window._image_selector._select_option_and_close(2)
        self.image_stack.flush_render()
        self.assertNotEqual(self.image_stack.qimage(), before)

        self.undo_stack.undo()
        self.image_stack.flush_render()
        self.assertEqual(self.image_stack.qimage(), before)


class _RunScreenTestCase(IntraPaintTestCase):
    """Base for tests that run a generation in a `MainWindow` with a fake backend action.

    The action runs synchronously in place of the background task.
    """

    BATCH = 4

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, self.BATCH)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(10, 20, 30)))
        self.window = MainWindow(self.image_stack, self.app_state, self.hotkey_filter, self.app_config, self.cache,
                                 self.key_config)
        self.session = self.window.generation_session
        self.cancel_requests: list[bool] = []
        self.window.cancel_generation.connect(lambda: self.cancel_requests.append(True))
        start_patch = patch.object(AsyncTask, 'start', AsyncTask.run)
        start_patch.start()
        self.addCleanup(start_patch.stop)

    @property
    def selector(self) -> GeneratedImageSelector:
        """The selection screen the run opened."""
        selector = self.window._image_selector
        assert selector is not None
        return selector

    def _deliver(self, idx: int) -> None:
        """Delivers one result the way a backend does, minus the main-thread timer hop."""
        self.session.store_result(_option_image(idx), idx)
        self.session.deliver_result(idx)

    def _run(self, action, variation: Optional[VariationSweep] = None) -> None:
        select_rect(self.image_stack, QRect(QPoint(0, 0), QSize(16, 16)))
        image = self.image_stack.qimage_generation_area_content()
        self.session.generate(lambda _status, _image, _mask: action(), image, None, None, variation=variation)

class GeneratedImageSelectorRunTest(_RunScreenTestCase):
    """Tests how a run's Cancel, Stop and end close or keep the selection screen.

    The action plays the user's part by clicking the screen's buttons partway through.
    """

    def test_cancel_before_first_result_closes_and_stops(self) -> None:
        """With nothing ready the only exit is Cancel, which stops the backend and returns to the editor."""
        def _action() -> None:
            self.assertTrue(self.window.is_image_selector_visible())
            self.assertEqual(self.selector._button_bar.close_button.text(), CANCEL_BUTTON_TEXT)
            self.assertFalse(self.selector._button_bar.stop_button.isVisibleTo(self.selector))
            self.selector._button_bar.close_button.click()
        self._run(_action)
        self.assertFalse(self.window.is_image_selector_visible())
        self.assertEqual(self.cancel_requests, [True])
        self.assertFalse(self.window.can_restore_previous_options())

    def test_stop_after_two_of_four_keeps_two(self) -> None:
        """Stop ends the run, keeps the two options that arrived, and drops the placeholders for the rest."""
        def _action() -> None:
            self._deliver(0)
            self._deliver(1)
            self.assertEqual(self.selector._button_bar.close_button.text(), CLOSE_BUTTON_TEXT)
            self.assertTrue(self.selector._button_bar.stop_button.isVisibleTo(self.selector))
            self.selector._button_bar.stop_button.click()
        self._run(_action)
        self.assertEqual(self.cancel_requests, [True])
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertEqual(len(self.selector._option_items), 3)
        self.assertNotIn(self.session.current.loading_image, self.session.current.option_images)
        self.assertFalse(self.selector._button_bar.stop_button.isVisibleTo(self.selector))
        self.assertEqual(self.selector._button_bar.close_button.text(), CLOSE_BUTTON_TEXT)

    def test_stop_with_no_results_closes_and_reports(self) -> None:
        """A stopped run that produced nothing closes the screen and says why on the canvas."""
        self._run(self.session.stop)
        self.assertFalse(self.window.is_image_selector_visible())
        self.assertIsNotNone(self.window._toast_message)

    def test_empty_run_closes_and_reports(self) -> None:
        """A run that ends without images closes the screen and says why on the canvas."""
        self._run(lambda: None)
        self.assertFalse(self.window.is_image_selector_visible())
        self.assertIsNotNone(self.window._toast_message)

    def test_failure_with_zero_results_closes(self) -> None:
        """A failure before any image arrived closes the screen, and the error dialog reports it."""
        def _raises() -> None:
            raise ValueError('bad input')
        with patch('intrapaint.ui.window.main_window.show_error_dialog') as show_error_dialog:
            self._run(_raises)
        show_error_dialog.assert_called_once()
        # The recorded exception's traceback holds the task's frames:
        show_error_dialog.reset_mock()
        self.assertFalse(self.window.is_image_selector_visible())

    def test_failure_after_results_keeps_them(self) -> None:
        """A failure after some images arrived reports the error and keeps those options on screen."""
        def _partial() -> None:
            self._deliver(0)
            raise ValueError('bad input')
        with patch('intrapaint.ui.window.main_window.show_error_dialog') as show_error_dialog:
            self._run(_partial)
        # The recorded exception's traceback holds the task's frames:
        show_error_dialog.reset_mock()
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertEqual(len(self.selector._option_items), 2)

    def test_use_button_applies_the_focused_option(self) -> None:
        """The primary button names the focused option and applies it."""
        def _action() -> None:
            for idx in range(self.BATCH):
                self._deliver(idx)
        self._run(_action)
        self.selector._zoom_to_option(3, True)
        self.assertEqual(self.selector._button_bar.use_button.text(), USE_OPTION_BUTTON_TEXT.format(index=3))
        self.selector._button_bar.use_button.click()
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.flush_render()
        canvas = self.image_stack.qimage_generation_area_content()
        self.assertEqual(canvas.pixelColor(4, 4), _option_image(2).pixelColor(4, 4))

    def test_view_modes_and_compare_keep_focus(self) -> None:
        """Switching between grid and single views, and holding the compare modifier, leave the focus in place."""
        def _action() -> None:
            for idx in range(self.BATCH):
                self._deliver(idx)
        self._run(_action)
        selector = self.selector
        selector.toggle_zoom(2)
        selector.toggle_zoom()
        self.assertFalse(selector._zoomed_in)
        self.assertEqual(selector._zoom_index, 2)

        selector._view_mode_changed(VIEW_SINGLE)
        self.assertTrue(selector._zoomed_in)
        self.assertEqual(selector._zoom_index, 2)

        selector.eventFilter(selector._view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Alt,
                                                       Qt.KeyboardModifier.AltModifier))
        self.assertTrue(selector._comparing)
        self.assertTrue(selector._compare_item.isVisible())
        self.assertEqual(selector._zoom_index, 2)
        selector.eventFilter(selector._view, QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Alt,
                                                       Qt.KeyboardModifier.NoModifier))
        self.assertFalse(selector._comparing)
        self.assertFalse(selector._compare_item.isVisible())

        selector._view_mode_changed(VIEW_GRID)
        self.assertFalse(selector._zoomed_in)
        self.assertEqual(selector._zoom_index, 2)

    def test_compare_needs_single_view(self) -> None:
        """Holding the compare modifier in the grid view shows nothing in place of an option."""
        def _action() -> None:
            self._deliver(0)
        self._run(_action)
        self.selector._zoom_index = 1
        self.selector.eventFilter(self.selector._view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Alt,
                                                                 Qt.KeyboardModifier.AltModifier))
        self.assertFalse(self.selector._comparing)


class GeneratedImageSelectorInputTest(_RunScreenTestCase):
    """Tests the keyboard, wheel and mouse handling in `eventFilter`, and the option context menu."""

    def setUp(self) -> None:
        super().setUp()

        def _action() -> None:
            for idx in range(self.BATCH):
                self._deliver(idx)
        self._run(_action)
        self.selector.resize(400, 300)

    def _key(self, key: Qt.Key, text: str = '', event_type: QEvent.Type = QEvent.Type.KeyPress) -> bool:
        event = QKeyEvent(event_type, key, Qt.KeyboardModifier.NoModifier, text)
        return bool(self.selector.eventFilter(self.selector._view, event))

    def _wheel(self, dx: int, source=None) -> bool:
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(dx, 0), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        return bool(self.selector.eventFilter(source or self.selector._view, event))

    def _mouse(self, event_type: QEvent.Type, pos: QPoint, button: Qt.MouseButton = Qt.MouseButton.LeftButton) -> bool:
        event = QMouseEvent(event_type, QPointF(pos), QPointF(pos), button, button, Qt.KeyboardModifier.NoModifier)
        return bool(self.selector.eventFilter(self.selector._view, event))

    def _option_center(self, idx: int) -> QPoint:
        """The view position at the center of an option."""
        return self.selector._view.scene_point_to_widget(self.selector._option_items[idx].bounds.center())

    def test_number_keys_focus_that_option(self) -> None:
        """A digit key focuses the matching option and is consumed; out-of-range digits and other keys are not."""
        self.assertTrue(self._key(Qt.Key.Key_3, '3'))
        self.assertEqual(self.selector._zoom_index, 3)
        self.assertFalse(self._key(Qt.Key.Key_9, '9'))
        self.assertEqual(self.selector._zoom_index, 3)
        self.assertFalse(self._key(Qt.Key.Key_A, 'a'))
        self.assertEqual(self.selector._zoom_index, 3)

    def _wheel_at(self, clock: Mock, ms: float, dx: int) -> bool:
        """Sends a wheel event with the selector's clock reading `ms` milliseconds."""
        clock.return_value = _CLOCK_BASE + ms / 1000
        return self._wheel(dx)

    def test_wheel_steps_through_options(self) -> None:
        """Horizontal wheel motion steps forward or back and is consumed; vertical-only motion is not."""
        self.selector._zoom_to_option(1, True)
        with patch('intrapaint.ui.generated_image_selector.time.time') as clock:
            self.assertTrue(self._wheel_at(clock, 1000, 120))
            self.assertEqual(self.selector._zoom_index, 2)
            self.assertTrue(self._wheel_at(clock, 2000, -120))
            self.assertEqual(self.selector._zoom_index, 1)
            self.assertFalse(self._wheel_at(clock, 3000, 0))
            self.assertEqual(self.selector._zoom_index, 1)

    def test_wheel_steps_are_debounced(self) -> None:
        """Wheel events closer together than SCROLL_DEBOUNCE_MS are consumed without stepping again."""
        self.selector._zoom_to_option(1, True)
        with patch('intrapaint.ui.generated_image_selector.time.time') as clock:
            self._wheel_at(clock, 1000, 120)
            self.assertTrue(self._wheel_at(clock, 1000 + SCROLL_DEBOUNCE_MS - 1, 120))
            self.assertEqual(self.selector._zoom_index, 2)
            self.assertTrue(self._wheel_at(clock, 1000 + SCROLL_DEBOUNCE_MS + 1, 120))
            self.assertEqual(self.selector._zoom_index, 3)

    def test_wheel_from_another_source_does_not_step_again(self) -> None:
        """A wheel event bubbling up from the view is ignored, so it doesn't step twice."""
        self.selector._zoom_to_option(1, True)
        with patch('intrapaint.ui.generated_image_selector.time.time') as clock:
            clock.return_value = _CLOCK_BASE + 1.0
            self.assertFalse(self._wheel(120, source=self.window))
        self.assertEqual(self.selector._zoom_index, 1)

    def test_escape_leaves_single_view_before_closing(self) -> None:
        """Escape returns from the single view to the grid first, and closes the screen from the grid."""
        self.selector.toggle_zoom(2)
        self.assertTrue(self.selector._zoomed_in)
        self.assertTrue(self._key(Qt.Key.Key_Escape))
        self.assertFalse(self.selector._zoomed_in)
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertTrue(self._key(Qt.Key.Key_Escape))
        self.assertFalse(self.window.is_image_selector_visible())

    def test_enter_applies_the_focused_option(self) -> None:
        """Enter applies the focused option and closes the screen."""
        self.selector._zoom_to_option(2, True)
        self.assertTrue(self._key(Qt.Key.Key_Return))
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.flush_render()
        canvas = self.image_stack.qimage_generation_area_content()
        self.assertEqual(canvas.pixelColor(4, 4), _option_image(1).pixelColor(4, 4))

    def test_enter_ignores_an_unfinished_option(self) -> None:
        """Enter on a loading placeholder does nothing."""
        self.session.current.option_images[2] = self.session.current.loading_image
        self.selector._zoom_index = 2
        self.assertTrue(self._key(Qt.Key.Key_Return))
        self.assertTrue(self.window.is_image_selector_visible())

    def test_modifier_release_and_focus_loss_end_comparing(self) -> None:
        """Releasing the compare modifier, or losing focus, stops comparing."""
        self.selector.toggle_zoom(2)
        for end_comparing in (lambda: self._key(Qt.Key.Key_Alt, event_type=QEvent.Type.KeyRelease),
                              lambda: self.selector.eventFilter(self.selector._view, QEvent(QEvent.Type.FocusOut))):
            self.selector.eventFilter(self.selector._view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Alt,
                                                                     Qt.KeyboardModifier.AltModifier))
            self.assertTrue(self.selector._comparing)
            end_comparing()
            self.assertFalse(self.selector._comparing)

    def test_left_click_applies_the_option_under_the_cursor(self) -> None:
        """A left click on a finished option applies it and closes the screen."""
        self.assertEqual(self.selector._option_at(self._option_center(3)), 3)
        self._mouse(QEvent.Type.MouseButtonPress, self._option_center(3))
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.flush_render()
        canvas = self.image_stack.qimage_generation_area_content()
        self.assertEqual(canvas.pixelColor(4, 4), _option_image(2).pixelColor(4, 4))

    def test_click_on_a_placeholder_does_nothing(self) -> None:
        """Clicking an option that is still loading leaves the screen open."""
        self.session.current.option_images[3] = self.session.current.loading_image
        self._mouse(QEvent.Type.MouseButtonPress, self._option_center(3))
        self.assertTrue(self.window.is_image_selector_visible())

    def test_middle_click_and_empty_space_do_nothing(self) -> None:
        """Other buttons, and clicks outside every option, don't apply anything."""
        self._mouse(QEvent.Type.MouseButtonPress, self._option_center(1), Qt.MouseButton.MiddleButton)
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertIsNone(self.selector._option_at(QPoint(-500, -500)))
        self._mouse(QEvent.Type.MouseButtonPress, QPoint(-500, -500))
        self.assertTrue(self.window.is_image_selector_visible())

    def test_hover_follows_the_cursor(self) -> None:
        """Moving over an option sets the hover index, and leaving the view clears it."""
        self._mouse(QEvent.Type.MouseMove, self._option_center(2), Qt.MouseButton.NoButton)
        self.assertEqual(self.selector._hover_index, 2)
        self.selector.eventFilter(self.selector._view, QEvent(QEvent.Type.Leave))
        self.assertIsNone(self.selector._hover_index)

    def test_right_click_opens_the_context_menu(self) -> None:
        """A right click on a finished option opens its context menu without applying it."""
        with patch.object(self.selector, '_show_context_menu') as show_menu:
            self._mouse(QEvent.Type.MouseButtonPress, self._option_center(2), Qt.MouseButton.RightButton)
        show_menu.assert_called_once()
        self.assertEqual(show_menu.call_args.args[0], 2)
        self.assertTrue(self.window.is_image_selector_visible())

    def _open_menu(self, idx: int, trigger: Optional[int] = None) -> int:
        """Opens an option's context menu with `exec` replaced, optionally triggering one action while it is open.

        Returns the number of actions the menu offered.
        """
        captured: dict = {}

        class _RecordingMenu(QMenu):
            def exec(self, *_args) -> None:  # type: ignore[override]
                captured['title'] = self.title()
                actions = self.actions()
                captured['count'] = len(actions)
                if trigger is not None:
                    actions[trigger].trigger()
        with patch('intrapaint.ui.generated_image_selector.QMenu', _RecordingMenu):
            self.selector._show_context_menu(idx, QPoint(5, 5))
        self.assertEqual(captured['title'], ORIGINAL_CONTENT_LABEL if idx == 0
                         else LABEL_TEXT_IMAGE_OPTION.format(index=idx))
        return captured['count']

    def test_context_menu_lists_three_actions(self) -> None:
        """The menu offers select, save and send to a new layer."""
        self.assertEqual(self._open_menu(1), 3)
        self.assertEqual(self._open_menu(0), 3)

    def test_context_menu_select_applies_the_option(self) -> None:
        """The menu's select action applies its option and closes the screen."""
        self._open_menu(4, trigger=0)
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.flush_render()
        canvas = self.image_stack.qimage_generation_area_content()
        self.assertEqual(canvas.pixelColor(4, 4), _option_image(3).pixelColor(4, 4))

    def test_context_menu_save_asks_for_a_path(self) -> None:
        """The menu's save action saves its option to the chosen path."""
        with patch('intrapaint.ui.generated_image_selector.open_image_file',
                   return_value='/tmp/out.png') as open_file, \
                patch.object(self.session, 'save_to_file') as save:
            self._open_menu(2, trigger=1)
        open_file.reset_mock()  # Its recorded call holds the selector, which test/qt_cycles.py would count.
        save.assert_called_once_with(2, '/tmp/out.png')

    def test_context_menu_send_to_new_layer_keeps_the_screen_open(self) -> None:
        """Sending an option to a new layer adds a layer and keeps the selector open."""
        layer_count = len(self.image_stack.layers)
        self._open_menu(2, trigger=2)
        self.assertEqual(len(self.image_stack.layers), layer_count + 1)
        self.assertTrue(self.window.is_image_selector_visible())
        self.assertIsNotNone(self.selector._toast_message)

    def test_save_to_file_saves_the_option(self) -> None:
        """Saving writes the option to the chosen path, and cancelling the dialog writes nothing."""
        with patch('intrapaint.ui.generated_image_selector.open_image_file',
                   return_value='/tmp/out.png') as open_file, \
                patch.object(self.session, 'save_to_file') as save:
            self.selector._save_to_file(2)
        open_file.reset_mock()  # Its recorded call holds the selector, which test/qt_cycles.py would count.
        save.assert_called_once_with(2, '/tmp/out.png')
        with patch('intrapaint.ui.generated_image_selector.open_image_file', return_value=None) as open_file, \
                patch.object(self.session, 'save_to_file') as save:
            self.selector._save_to_file(2)
        open_file.reset_mock()
        save.assert_not_called()
        self.assertIsNotNone(self.selector._toast_message)

    def test_save_and_send_ignore_a_placeholder(self) -> None:
        """An option that hasn't arrived can't be saved or sent to a layer."""
        self.session.current.option_images[2] = self.session.current.loading_image
        layer_count = len(self.image_stack.layers)
        with patch('intrapaint.ui.generated_image_selector.open_image_file') as open_file:
            self.selector._save_to_file(2)
        open_file.assert_not_called()
        self.selector._send_to_new_layer(2)
        self.assertEqual(len(self.image_stack.layers), layer_count)


class GeneratedImageSelectorTypedNumberTest(_RunScreenTestCase):
    """Tests typing option numbers of more than one digit, and number keys reaching the selector through the window."""

    BATCH = 14

    def setUp(self) -> None:
        super().setUp()
        # A dock without content ignores its shortcut, so the panel docks get content:
        for dock in (self.window.dock(DockID.TOOLS), self.window.dock(DockID.GENERATION)):
            dock.set_content(QLabel(dock.windowTitle()))

        def _action() -> None:
            for idx in range(self.BATCH):
                self._deliver(idx)
        self._run(_action)
        self.selector.resize(400, 300)

    def _type(self, *keys: Qt.Key) -> None:
        for key in keys:
            self.selector.eventFilter(self.selector._view, QKeyEvent(QEvent.Type.KeyPress, key,
                                                                     Qt.KeyboardModifier.NoModifier))

    def test_digits_extend_the_typed_number(self) -> None:
        """Each digit focuses its option at once, and the next digit extends the number while it names an option."""
        self._type(Qt.Key.Key_1)
        self.assertEqual(self.selector._zoom_index, 1)
        self._type(Qt.Key.Key_2)
        self.assertEqual(self.selector._zoom_index, 12)
        self._type(Qt.Key.Key_0)
        self.assertEqual(self.selector._zoom_index, 0, '120 names no option, so 0 starts a new number')
        self._type(Qt.Key.Key_1, Qt.Key.Key_4)
        self.assertEqual(self.selector._zoom_index, 14)

    def test_digit_past_the_last_option_starts_a_new_number(self) -> None:
        """A digit that would name a missing option focuses the option it names alone."""
        self._type(Qt.Key.Key_1, Qt.Key.Key_9)
        self.assertEqual(self.selector._zoom_index, 9)

    def test_pause_starts_a_new_number(self) -> None:
        """Once the timer runs out, the next digit starts a new number."""
        self._type(Qt.Key.Key_1)
        self.assertTrue(self.selector._typed_number_timer.isActive())
        self.selector._typed_number_timer.timeout.emit()
        self._type(Qt.Key.Key_2)
        self.assertEqual(self.selector._zoom_index, 2)

    def test_other_keys_start_a_new_number(self) -> None:
        """A key that isn't a digit or a modifier ends the typed number."""
        self._type(Qt.Key.Key_1, Qt.Key.Key_Alt, Qt.Key.Key_1)
        self.assertEqual(self.selector._zoom_index, 11, 'a modifier keeps the typed number')
        self._type(Qt.Key.Key_A, Qt.Key.Key_3)
        self.assertEqual(self.selector._zoom_index, 3)

    def test_grid_hint_names_the_last_option(self) -> None:
        """The grid's key hint runs to the last option's number, past 9."""
        self.assertIn(rich_text_key_hint(str(self.BATCH)), _control_hint(self.key_config, False, self.BATCH + 1))

    def test_panel_shortcut_keys_reach_the_selector(self) -> None:
        """The digits bound to panel shortcuts focus options instead of opening the hidden panels."""
        press_key(self.hotkey_filter, self.window, Qt.Key.Key_1)
        self.assertEqual(self.selector._zoom_index, 1)
        press_key(self.hotkey_filter, self.window, Qt.Key.Key_2)
        self.assertEqual(self.selector._zoom_index, 12)
        self.assertTrue(all(dock.isHidden() for dock in self.window.docks))

    def test_selector_keys_beat_bindings(self) -> None:
        """A digit with a consuming binding focuses its option while the selector is visible, and the binding doesn't
        run."""
        ran: list[str] = []

        def _bound() -> bool:
            ran.append('3')
            return True
        self.hotkey_filter.register_keybinding('selector_test_digit', _bound, QKeySequence(Qt.Key.Key_3))
        self.window.show()
        self.assertTrue(self.selector.isVisible())
        press_key(self.hotkey_filter, self.window, Qt.Key.Key_3)
        self.assertEqual(self.selector._zoom_index, 3)
        self.assertEqual([], ran)


class GeneratedImageSelectorGridLayoutTest(IntraPaintTestCase):
    """Tests how the grid fills the view and leaves room for the bottom row's captions."""

    def _selector(self, option_count: int, width: int = 1600, height: int = 900) -> GeneratedImageSelector:
        image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE, self.undo_stack, self.app_config,
                                 self.cache)
        self.cache.set(Cache.BATCH_SIZE, 1)
        self.cache.set(Cache.BATCH_COUNT, option_count)
        session = GenerationSession(image_stack, self.app_state, self.cache, self.app_config)
        selector = GeneratedImageSelector(image_stack, session, self.hotkey_filter, lambda: None, self.cache,
                                          self.app_config,
                                          self.key_config)
        selector.resize(width, height)
        selector._layout.activate()
        selector._apply_ideal_image_arrangement()
        selector._view.reset_scale()
        return selector

    def test_bottom_captions_fit_under_the_grid(self) -> None:
        """The bottom row's captions fit inside the view, with padding below the images."""
        for count in (5, 11, 39):
            with self.subTest(count=count):
                selector = self._selector(count)
                view = selector._view
                bottom = max(view.scene_rect_to_widget_rect(QRectF(item.bounds)).bottom()
                             for item in selector._option_items)
                self.assertLessEqual(bottom + CAPTION_HEIGHT + 4, view.height())

    def test_many_options_fill_the_view(self) -> None:
        """A large batch is spread over several rows instead of one thin row."""
        selector = self._selector(39)
        rows = {item.pos().y() for item in selector._option_items}
        self.assertGreater(len(rows), 2)
        view = selector._view
        image_height = view.scene_rect_to_widget_rect(QRectF(selector._option_items[0].bounds)).height()
        self.assertGreater(image_height, 40)


class GeneratedImageSelectorVariationTest(_RunScreenTestCase):
    """Tests how a test variations run labels its options and names its parameter and seed."""

    SWEEP = VariationSweep(Cache.GUIDANCE_SCALE, 'CFG scale', (4.0, 7.5, 11.0), 2, 4321, 1)

    def _labels(self) -> list[str]:
        return [item.text for item in self.selector._option_items]

    def test_options_are_labeled_by_value(self) -> None:
        """Each option, and each placeholder while it waits, is captioned with its value, and the header names the
        parameter and the seed."""
        def _action() -> None:
            self.assertEqual(self._labels()[1:], ['CFG scale 4', 'CFG scale 4', 'CFG scale 7.5', 'CFG scale 7.5',
                                                  'CFG scale 11', 'CFG scale 11'])
            for idx in range(self.SWEEP.image_count):
                self._deliver(idx)
        self._run(_action, self.SWEEP)
        self.assertEqual(self._labels(), [ORIGINAL_CONTENT_LABEL, 'CFG scale 4', 'CFG scale 4', 'CFG scale 7.5',
                                          'CFG scale 7.5', 'CFG scale 11', 'CFG scale 11'])
        status = self.selector._top_bar._status_label.text()
        self.assertIn('CFG scale', status)
        self.assertIn('4321', status)

    def test_stop_keeps_finished_labeled_results_and_reopens_with_them(self) -> None:
        """Stopping partway keeps the finished options with their labels, and re-opening the batch keeps both."""
        def _action() -> None:
            for idx in range(3):
                self._deliver(idx)
            self.selector._button_bar.stop_button.click()
        self._run(_action, self.SWEEP)
        expected = [ORIGINAL_CONTENT_LABEL, 'CFG scale 4', 'CFG scale 4', 'CFG scale 7.5']
        self.assertEqual(self._labels(), expected)
        self.assertEqual(self.session.current.option_values, {1: 4.0, 2: 4.0, 3: 7.5})

        self.selector._button_bar.close_button.click()
        self.assertFalse(self.window.is_image_selector_visible())
        self.image_stack.active_layer.image = _solid(QColor(90, 90, 90))
        self.image_stack.flush_render()
        self.window.restore_previous_image_selection_options()
        self.assertEqual(self._labels(), [CURRENT_CONTENT_LABEL] + expected)
        self.assertEqual(self.session.current.option_values, {2: 4.0, 3: 4.0, 4: 7.5})
        self.assertIn('4321', self.selector._top_bar._status_label.text())

    def test_dropdown_options_are_labeled_by_option_name(self) -> None:
        """A dropdown sweep captions each option with the option's name."""
        sweep = VariationSweep(Cache.SAMPLING_METHOD, 'Sampling method', ('Euler a', 'DDIM'), 1, 4321)

        def _action() -> None:
            for idx in range(sweep.image_count):
                self._deliver(idx)
        self._run(_action, sweep)
        self.assertEqual(self._labels(), [ORIGINAL_CONTENT_LABEL, 'Sampling method Euler a', 'Sampling method DDIM'])

    def test_controlnet_options_are_labeled_and_reopen_labeled(self) -> None:
        """A ControlNet sweep captions options and names the header with its unit value, and re-opening the batch
        keeps both."""
        weight = ControlNetTarget(Cache.CONTROLNET_ARGS_0_COMFYUI, 'control_strength')
        weight_sweep = VariationSweep(weight.cache_key, 'ControlNet 1 weight', (0.6, 1.2), 1, 4321, 2, weight)
        invert = ControlNetTarget(Cache.CONTROLNET_ARGS_1_COMFYUI, 'invert', True)
        invert_sweep = VariationSweep(invert.cache_key, 'ControlNet 2 invert', (True, False), 1, 4321, 0, invert,
                                      ((True, 'On'), (False, 'Off')))
        for sweep, captions in ((weight_sweep, ['ControlNet 1 weight 0.6', 'ControlNet 1 weight 1.2']),
                                (invert_sweep, ['ControlNet 2 invert On', 'ControlNet 2 invert Off'])):
            with self.subTest(label=sweep.label):
                def _action(run: VariationSweep = sweep) -> None:
                    for idx in range(run.image_count):
                        self._deliver(idx)
                self._run(_action, sweep)
                self.assertEqual(self._labels(), [ORIGINAL_CONTENT_LABEL, *captions])
                self.assertIn(sweep.label, self.selector._top_bar._status_label.text())

                self.selector._button_bar.close_button.click()
                self.window.restore_previous_image_selection_options()
                self.assertEqual(self._labels()[-2:], captions)
                self.assertIn(sweep.label, self.selector._top_bar._status_label.text())
                self.selector._button_bar.close_button.click()

    def test_normal_run_after_a_sweep_is_unlabeled(self) -> None:
        """The next normal run numbers its options again and expects the cached batch size."""
        self._run(lambda: self._deliver(0), self.SWEEP)
        self.selector._button_bar.close_button.click()

        def _action() -> None:
            self.assertEqual(len(self.selector._option_items), self.BATCH + 1)
            self._deliver(0)
        self._run(_action)
        self.assertIsNone(self.session.current.variation)
        self.assertEqual(self._labels(), [ORIGINAL_CONTENT_LABEL, LABEL_TEXT_IMAGE_OPTION.format(index=1)])


def _gradient(size: QSize = IMAGE_SIZE) -> QImage:
    """An opaque image whose every pixel differs from its neighbours."""
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    for y in range(size.height()):
        for x in range(size.width()):
            image.setPixelColor(x, y, QColor(x * 4 % 256, y * 4 % 256, (x + y) * 2 % 256))
    return image


class GeneratedImageSelectorOverlayTest(IntraPaintTestCase):
    """Tests that inpainted options draw as a shared base with a clipped overlay, and that "Full resolution" swaps a
    limited-context option's overlay for the generator's crop without changing the item's size."""

    GENERATION_SIZE = QSize(128, 128)
    SELECTION = QRect(QPoint(8, 8), QSize(8, 8))

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 2)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE,
                                      self.undo_stack, self.app_config, self.cache)
        self.image_stack.load_image(_gradient())
        select_rect(self.image_stack, self.SELECTION)
        self.session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)
        self.selector = GeneratedImageSelector(self.image_stack, self.session, self.hotkey_filter, lambda: None,
                                               self.cache, self.app_config, self.key_config)
        self.selector.resize(400, 300)
        self.session.generation_started.connect(self.selector.start_new_options)
        self.session.image_ready.connect(self.selector.add_image_option)
        start_patch = patch.object(AsyncTask, 'start', AsyncTask.run)
        start_patch.start()
        self.addCleanup(start_patch.stop)

    def _paste_mask(self) -> QImage:
        """The selection as a paste mask, with a half-covered column beside it so the clip has partial alpha."""
        mask = _solid(QColor(0, 0, 0, 0))
        painter = QPainter(mask)
        painter.fillRect(self.SELECTION, QColor(0, 0, 0))
        painter.fillRect(QRect(self.SELECTION.right() + 1, self.SELECTION.top(), 2, self.SELECTION.height()),
                         QColor(0, 0, 0, 128))
        painter.end()
        return mask

    def _generate(self, full_crops: Optional[list[QImage]] = None) -> None:
        """Runs an inpaint whose two results are solid colors, each with its full crop when given."""
        image = self.image_stack.qimage_generation_area_content()
        mask = self._paste_mask()

        def _action(*_args) -> None:
            for idx in range(2):
                full_crop = None if full_crops is None else full_crops[idx]
                self.session.store_result(_option_image(idx + 1), idx, full_crop=full_crop)
        self.session.generate(_action, image, mask, mask)

    def _render_cell(self, idx: int) -> QImage:
        """Renders option `idx`'s cell of the scene at scale 1, without outlines."""
        for outline in (*self.selector._outlines, *self.selector._selections):
            outline.setVisible(False)
        item = self.selector._option_items[idx]
        rendered = QImage(item.size, QImage.Format.Format_ARGB32_Premultiplied)
        rendered.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rendered)
        scene = self.selector._view.scene()
        assert scene is not None
        scene.render(painter, QRectF(rendered.rect()), QRectF(item.bounds))
        painter.end()
        return rendered

    def test_scaled_options_render_like_their_previews(self) -> None:
        """With "Full resolution" off, each inpainted option's cell matches its composited preview pixel for
        pixel."""
        self._generate()
        batch = self.session.current
        self.assertEqual(len(batch.patches), 2)
        for idx in range(batch.first_generated_index, len(batch.option_images)):
            self.assertTrue(self.selector._option_items[idx].overlay_item.isVisible())
            expected = batch.option_images[idx].convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            self.assertEqual(self._render_cell(idx), expected)

    def test_patched_options_share_one_base(self) -> None:
        """Every option with a patch draws the same base pixmap, the content generation started from."""
        self._generate()
        items = self.selector._option_items
        self.assertEqual(items[1].pixmap().cacheKey(), items[2].pixmap().cacheKey())
        self.assertEqual(items[1].pixmap().toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied),
                         self.session.current.original_image.convertToFormat(
                             QImage.Format.Format_ARGB32_Premultiplied))
        self.assertFalse(items[0].overlay_item.isVisible())

    def _generate_limited_context(self) -> FullResolutionFrame:
        """Runs a limited-context inpaint at `GENERATION_SIZE`, and returns its frame."""
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, self.GENERATION_SIZE)
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.INPAINT_FULL_RES_PADDING, 2)
        self._generate([_solid(QColor(1, 2, 3), self.GENERATION_SIZE), _solid(QColor(4, 5, 6), self.GENERATION_SIZE)])
        frame = self.session.current.full_frame
        assert frame is not None
        return frame

    def test_full_resolution_keeps_the_area_size_and_draws_the_crop_into_its_frame(self) -> None:
        """A limited-context option stays at the generation area's size, and its overlay is the crop at the frame's
        size, covering the frame in scene coordinates."""
        frame = self._generate_limited_context()
        self.app_config.set(AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, True)
        item = self.selector._option_items[1]
        self.assertEqual(item.size, IMAGE_SIZE)
        overlay = item.overlay_item
        self.assertEqual(overlay.pixmap().size(), frame.size)
        self.assertEqual(overlay.sceneBoundingRect(), QRectF(frame.bounds.translated(item.bounds.topLeft())))

    def test_full_resolution_crop_is_clipped_by_the_paste_mask(self) -> None:
        """The crop shows inside the paste mask and is clear outside it, at the mask's own pixel boundary."""
        frame = self._generate_limited_context()
        self.app_config.set(AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, True)
        overlay = self.selector._option_items[1].overlay_item.pixmap().toImage()
        to_overlay = frame.size.width() / frame.bounds.width()
        inside = (self.SELECTION.center() - frame.bounds.topLeft()) * to_overlay
        outside = (QPoint(self.SELECTION.left() - 1, self.SELECTION.top()) - frame.bounds.topLeft()) * to_overlay
        self.assertEqual(overlay.pixelColor(inside), QColor(1, 2, 3))
        self.assertEqual(overlay.pixelColor(outside).alpha(), 0)
        edge = (self.SELECTION.topLeft() - frame.bounds.topLeft()) * to_overlay
        self.assertEqual(overlay.pixelColor(edge), QColor(1, 2, 3))

    def test_leaving_full_resolution_restores_the_scaled_overlay(self) -> None:
        """Turning "Full resolution" off shows the clipped patch over the whole area again, and the item never
        changes size."""
        self._generate_limited_context()
        item = self.selector._option_items[1]
        self.app_config.set(AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, True)
        self.app_config.set(AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, False)
        self.assertEqual(item.size, IMAGE_SIZE)
        self.assertEqual(item.overlay_item.pixmap().size(), IMAGE_SIZE)
        self.assertEqual(item.overlay_item.sceneBoundingRect(), QRectF(item.bounds))

    def test_outlines_and_zoom_use_area_coordinates(self) -> None:
        """Selection outlines and "zoom to changes" place area coordinates at the item's position in both modes."""
        self._generate_limited_context()
        for full_resolution in (False, True):
            self.app_config.set(AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, full_resolution)
            item = self.selector._option_items[1]
            selection = self.selector._selections[1]
            self.assertEqual(selection.scale(), 1.0)
            self.assertEqual(selection.transform().dx(), item.pos().x())
            self.assertEqual(selection.transform().dy(), item.pos().y())
            change_bounds = self.session.current.change_bounds
            assert change_bounds is not None
            with patch.object(self.selector._view, 'zoom_to_bounds') as zoom:
                self.selector._zoom_to_changes = True
                self.selector._zoom_to_option(1, True)
            self.assertEqual(zoom.call_args.args[0], change_bounds.translated(item.bounds.topLeft()))

    def test_save_to_file_keeps_saving_the_crop(self) -> None:
        """"Save to file" saves a limited-context option's crop at the generation size."""
        self._generate_limited_context()
        self.assertEqual(self.session.current.full_image(1), _solid(QColor(1, 2, 3), self.GENERATION_SIZE))


class OverlaySamplingTest(IntraPaintTestCase):
    """Tests that an option's overlay is sampled smoothly below 1:1 and by nearest neighbour at or above it."""

    def test_sampling_switches_at_one_to_one(self) -> None:
        """The sampling mode changes across a device scale of 1."""
        self.assertEqual(overlay_sampling(0.5), Qt.TransformationMode.SmoothTransformation)
        self.assertEqual(overlay_sampling(1.0), Qt.TransformationMode.FastTransformation)
        self.assertEqual(overlay_sampling(4.0), Qt.TransformationMode.FastTransformation)

    def _render_checkerboard(self, target_size: int) -> set[int]:
        """Renders an option whose overlay is a 1px checkerboard into a square of `target_size`, and returns the
        red values drawn."""
        self.cache.set(Cache.EDIT_SIZE, QSize(8, 8))
        checker = QImage(QSize(8, 8), QImage.Format.Format_ARGB32_Premultiplied)
        for y in range(8):
            for x in range(8):
                checker.setPixelColor(x, y, QColor(255, 255, 255) if (x + y) % 2 else QColor(0, 0, 0))
        item = ImageOption(_solid(QColor(0, 0, 0), QSize(8, 8)), '', self.cache, self.app_config, None,
                           OptionOverlay(checker, None, QRect(0, 0, 8, 8)))
        scene = QGraphicsScene()
        scene.addItem(item)
        rendered = QImage(QSize(target_size, target_size), QImage.Format.Format_ARGB32_Premultiplied)
        rendered.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rendered)
        scene.render(painter, QRectF(rendered.rect()), QRectF(0, 0, 8, 8))
        painter.end()
        scene.removeItem(item)
        return {rendered.pixelColor(x, y).red() for y in range(target_size) for x in range(target_size)}

    def test_overlay_is_smooth_below_one_to_one_and_sharp_above(self) -> None:
        """Shrunk, the checkerboard blends to grey; enlarged, it keeps only black and white."""
        self.assertTrue(any(0 < red < 255 for red in self._render_checkerboard(4)))
        self.assertEqual(self._render_checkerboard(32), {0, 255})
