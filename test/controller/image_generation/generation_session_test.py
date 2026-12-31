"""Tests for GenerationSession: current and previous batch ownership, without a selection widget."""
import sys

import tempfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.generated_image_batch import GeneratedImageBatch
from intrapaint.controller.image_generation.generation_session import GenerationSession
from intrapaint.controller.image_generation.result_patch import ResultLayers
from intrapaint.image.layers.image_stack_queries import selection_gen_area
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.controller.image_generation.apply_option import ApplyResult
from intrapaint.image.composite_mode import CompositeMode
from intrapaint.util.application_state import APP_STATE_EDITING, APP_STATE_LOADING, APP_STATE_SELECTION
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT, EDIT_MODE_TXT2IMG
from test.base_test_case import IntraPaintTestCase
from test.image.layers.image_stack_state import select_rect

app = QApplication.instance() or QApplication(sys.argv)

IMAGE_SIZE = QSize(64, 64)


def _solid(color: QColor) -> QImage:
    image = QImage(IMAGE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(color)
    return image


class GenerationSessionTest(IntraPaintTestCase):
    """Tests batch capture, archiving, and re-opening."""

    def setUp(self) -> None:
        super().setUp()
        self.cache.set(Cache.GENERATION_SIZE, IMAGE_SIZE)
        self.cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE, self.undo_stack,
                                      self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(200, 10, 10)))
        self.session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)
        self.availability: list[bool] = []
        self.session.previous_options_available.connect(self.availability.append)

    def _begin_with_results(self) -> None:
        batch = self.session.begin()
        batch.option_images.extend([batch.loading_image, batch.loading_image])
        self.session.add_image(_solid(QColor(0, 255, 0)), 0)

    def test_current_requires_begin(self) -> None:
        """Reading the current batch before any generation raises."""
        with self.assertRaises(RuntimeError):
            _ = self.session.current

    def test_begin_captures_original_content(self) -> None:
        """A new batch starts with the canvas content and accepts results."""
        self.image_stack.flush_render()
        batch = self.session.begin()
        self.assertEqual(batch.option_images, [self.image_stack.qimage_generation_area_content()])
        self.assertTrue(self.session.accepting_results)
        self.assertFalse(batch.has_results())

    def test_finish_current_drops_placeholders_and_stops_accepting(self) -> None:
        """Finishing a run keeps the arrived images, reports their indices, and takes no more results."""
        self._begin_with_results()
        self.assertEqual(self.session.finish_current(), [0, 1])
        self.assertEqual(len(self.session.current.option_images), 2)
        self.assertFalse(self.session.accepting_results)
        self.assertFalse(self.session.add_image(_solid(QColor(9, 9, 9)), 1))

    def test_batch_without_results_is_not_archived(self) -> None:
        """Archiving a batch that only holds placeholders stores nothing."""
        self.session.begin()
        self.assertIsNone(self.session.archive_current())
        self.assertFalse(self.session.can_restore_previous())
        self.assertEqual(self.availability, [])

    def test_archive_drops_placeholders_once(self) -> None:
        """Archiving keeps arrived images, reports their indices, and ignores repeat calls."""
        self._begin_with_results()
        batch = self.session.current
        self.assertEqual(self.session.archive_current(), [0, 1])
        self.assertIs(self.session.previous, batch)
        self.assertEqual(len(batch.option_images), 2)
        self.assertIsNone(self.session.archive_current())
        self.assertEqual(self.availability, [True])

    def _restore_after_edit(self, color: QColor = QColor(1, 2, 3)) -> GeneratedImageBatch:
        """Archives a batch, changes the canvas, and re-opens the batch."""
        self._begin_with_results()
        self.session.archive_current()
        self.session.begin()
        self.image_stack.active_layer.image = _solid(color)
        self.image_stack.flush_render()
        return self.session.restore_previous()

    def test_restore_keeps_original_adds_current_and_stops_accepting(self) -> None:
        """A restored batch offers the canvas as option zero, keeps its original at one, and takes no new results."""
        self._begin_with_results()
        original = self.session.current.original_image
        self.session.archive_current()
        self.session.begin()
        self.image_stack.active_layer.image = _solid(QColor(1, 2, 3))
        self.image_stack.flush_render()
        batch = self.session.restore_previous()
        self.assertEqual(batch.option_images[0], self.image_stack.qimage_generation_area_content())
        self.assertEqual(batch.current_image, batch.option_images[0])
        self.assertEqual(batch.option_images[1], original)
        self.assertEqual(batch.original_image, original)
        self.assertEqual(batch.first_generated_index, 2)
        self.assertEqual(batch.option_images[2], _solid(QColor(0, 255, 0)))
        self.assertFalse(self.session.accepting_results)
        self.assertFalse(self.session.add_image(_solid(QColor(9, 9, 9)), 0))

    def test_restore_twice_does_not_add_slots(self) -> None:
        """Closing and re-opening a batch again replaces the current-content slot."""
        batch = self._restore_after_edit()
        count = len(batch.option_images)
        self.session.archive_current()
        self.assertEqual(len(batch.option_images), count - 1)
        self.image_stack.active_layer.image = _solid(QColor(4, 5, 6))
        self.image_stack.flush_render()
        batch = self.session.restore_previous()
        self.assertEqual(len(batch.option_images), count)
        self.assertEqual(batch.current_image, self.image_stack.qimage_generation_area_content())

    def test_restore_reads_current_content_from_the_batch_area(self) -> None:
        """Moving the generation area before re-opening doesn't change which content the batch compares with."""
        image = _solid(QColor(200, 10, 10))
        image.setPixelColor(0, 0, QColor(1, 2, 3))
        self.image_stack.active_layer.image = image
        self.image_stack.generation_area = QRect(0, 0, 32, 32)
        self.image_stack.flush_render()
        self._begin_with_results()
        self.session.archive_current()
        self.session.begin()
        self.image_stack.generation_area = QRect(32, 32, 32, 32)
        self.assertIsNone(self.session.restore_previous().current_image)

    def test_restore_of_unchanged_canvas_adds_no_slot(self) -> None:
        """When the canvas still matches the original, the batch re-opens as a fresh one looks."""
        self._begin_with_results()
        self.session.archive_current()
        batch = self.session.restore_previous()
        self.assertIsNone(batch.current_image)
        self.assertEqual(batch.first_generated_index, 1)

    def test_choose_current_content_of_restored_batch_applies_nothing(self) -> None:
        """Slot zero of a re-opened batch keeps the canvas as it is."""
        self._restore_after_edit()
        before = self.image_stack.qimage_generation_area_content()
        self.assertIsNone(self.session.choose(0, 'Current'))
        self.assertEqual(self.image_stack.qimage_generation_area_content(), before)

    def test_choose_original_of_restored_batch_writes_it_back(self) -> None:
        """The original slot of a re-opened batch applies the generation-time content."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._restore_after_edit(QColor(1, 2, 3))
        outcome = self.session.choose(1, 'Original')
        self.image_stack.flush_render()
        assert outcome is not None
        self.assertEqual(outcome.result, ApplyResult.APPLIED)
        self.assertEqual(self.image_stack.qimage_generation_area_content().pixelColor(5, 5), QColor(200, 10, 10))

    def test_restore_shifts_patches_with_their_options(self) -> None:
        """A generated option keeps its patch when a current-content slot is added or removed."""
        batch = self._restore_after_edit()
        patch = _solid(QColor(7, 7, 7))
        batch.patches[2] = patch
        batch.set_current_image(None)
        self.assertEqual(batch.patches, {1: patch})
        batch.set_current_image(_solid(QColor(1, 2, 3)))
        self.assertEqual(batch.patches, {2: patch})

    def test_restore_without_batch_raises(self) -> None:
        """Restoring with nothing stored raises."""
        with self.assertRaises(RuntimeError):
            self.session.restore_previous()

    def test_new_document_drops_previous(self) -> None:
        """Loading another document discards the stored batch."""
        self._begin_with_results()
        self.session.archive_current()
        self.image_stack.load_image(_solid(QColor(5, 5, 5)))
        self.assertFalse(self.session.can_restore_previous())
        self.assertEqual(self.availability, [True, False])

    def test_choose_applies_to_active_layer_and_returns_to_editing(self) -> None:
        """Choosing a generated option writes it to the active layer and leaves the selection state."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)  # inpainting would clip the option by the empty selection
        self._begin_with_results()
        self.app_state.set_app_state(APP_STATE_SELECTION)
        outcome = self.session.choose(1, 'Option 1')
        self.image_stack.flush_render()
        assert outcome is not None
        self.assertEqual(outcome.result, ApplyResult.APPLIED)
        self.assertEqual(self.app_state.app_state(), APP_STATE_EDITING)
        self.assertEqual(self.image_stack.qimage_generation_area_content().pixelColor(5, 5), QColor(0, 255, 0))

    def test_choose_original_applies_nothing(self) -> None:
        """Choosing option zero leaves the image alone and still returns to editing."""
        self._begin_with_results()
        self.app_state.set_app_state(APP_STATE_SELECTION)
        self.assertIsNone(self.session.choose(0, 'Original'))
        self.assertEqual(self.app_state.app_state(), APP_STATE_EDITING)

    def test_choose_reports_locked_layer_fallback(self) -> None:
        """A locked target layer sends the option to a new layer and the outcome says why."""
        self._begin_with_results()
        self.image_stack.active_layer.locked = True
        outcome = self.session.choose(1, 'Option 1')
        assert outcome is not None
        self.assertEqual(outcome.result, ApplyResult.BLOCKED_LOCKED)
        self.assertEqual(outcome.layer.name, 'Option 1')

    def test_send_to_new_layer(self) -> None:
        """The option lands on a new layer named for it."""
        self._begin_with_results()
        layer = self.session.send_to_new_layer(1, 'Option 1')
        self.assertEqual(layer.name, 'Option 1')
        self.assertIs(self.image_stack.active_layer, layer)

    def test_send_to_new_layer_moves_to_top_when_a_group_blends(self) -> None:
        """A new layer inside a Multiply group goes to the top of the stack, leaving no empty layer behind."""
        self._begin_with_results()
        group = self.image_stack.create_layer_group('group')
        self.image_stack.active_layer = group
        group.composition_mode = CompositeMode.MULTIPLY
        count = len(self.image_stack.layers)
        layer = self.session.send_to_new_layer(1, 'Option 1')
        self.assertIs(layer.layer_parent, self.image_stack.layer_stack)
        self.assertEqual(self.image_stack.layer_stack.get_layer_index(layer), 0)
        self.assertEqual(len(self.image_stack.layers), count + 1)

    def test_save_to_file_writes_option(self) -> None:
        """Saving passes the chosen option's image and the path on to the image writer."""
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_TXT2IMG)
        self._begin_with_results()
        with patch('intrapaint.controller.image_generation.generation_session.save_image') as save:
            self.session.save_to_file(1, str(Path(tempfile.gettempdir()) / 'option.png'))
        self.assertEqual(save.call_args.args[0].pixelColor(5, 5), QColor(0, 255, 0))


class LimitedContextFullImageTest(IntraPaintTestCase):
    """Tests that a limited-context batch's full-resolution images show its crop at the generation resolution."""

    GENERATION_SIZE = QSize(128, 128)

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.GENERATION_SIZE, self.GENERATION_SIZE)
        cache.set(Cache.EDIT_SIZE, IMAGE_SIZE)
        cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        cache.set(Cache.INPAINT_FULL_RES, True)
        cache.set(Cache.INPAINT_FULL_RES_PADDING, 2)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE, self.undo_stack,
                                      self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(200, 10, 10)))
        select_rect(self.image_stack, QRect(QPoint(8, 8), QSize(8, 8)))
        self.session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)

    def _crop(self) -> QRect:
        crop = selection_gen_area(self.image_stack)
        assert crop is not None
        return crop

    def _begin_with_crop(self, full_crop: QImage) -> GeneratedImageBatch:
        """Starts a batch and adds one result whose generator reported `full_crop`."""
        batch = self.session.begin()
        batch.option_images.append(batch.loading_image)
        self.session.store_result(_solid(QColor(0, 255, 0)), 0, full_crop=full_crop)
        self.session.add_image(_solid(QColor(0, 255, 0)), 0)
        return batch

    def test_batch_frames_the_inpaint_crop_at_the_generation_size(self) -> None:
        """The batch's frame is the context crop, relative to the generation area, at `Cache.GENERATION_SIZE`."""
        crop = self._crop()
        self.assertLess(crop.width(), IMAGE_SIZE.width())
        frame = self.session.begin().full_frame
        assert frame is not None
        self.assertEqual(frame.bounds, crop)
        self.assertEqual(frame.size, self.GENERATION_SIZE)

    def test_whole_area_generation_has_no_frame(self) -> None:
        """Without limited context, the full-resolution image shows the whole area."""
        self.cache.set(Cache.INPAINT_FULL_RES, False)
        self.assertIsNone(self.session.begin().full_frame)

    def test_full_image_is_the_reported_crop(self) -> None:
        """A generated option's full image is the generator's crop, not the area image scaled back up."""
        full_crop = QImage(self.GENERATION_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        full_crop.fill(QColor(1, 2, 3))
        batch = self._begin_with_crop(full_crop)
        self.assertEqual(batch.full_image(1), full_crop)

    def test_original_full_image_is_its_crop_at_the_frame_size(self) -> None:
        """Options without a reported crop show the frame's part of their image, so every option lines up."""
        self.image_stack.flush_render()
        batch = self.session.begin()
        original = self.image_stack.qimage_generation_area_content()
        marked = original.copy()
        marked.setPixelColor(self._crop().topLeft(), QColor(0, 0, 255))
        batch.option_images[0] = marked
        full = batch.full_image(0)
        self.assertEqual(full.size(), self.GENERATION_SIZE)
        self.assertEqual(full.pixelColor(0, 0), QColor(0, 0, 255))

    def test_full_crops_shift_with_their_options(self) -> None:
        """A generated option keeps its crop when a current-content slot is added or removed."""
        full_crop = _solid(QColor(1, 2, 3))
        batch = self._begin_with_crop(full_crop)
        batch.set_current_image(_solid(QColor(4, 5, 6)))
        self.assertEqual(batch.full_crops, {2: full_crop})
        batch.set_current_image(None)
        self.assertEqual(batch.full_crops, {1: full_crop})

    def test_save_to_file_writes_the_reported_crop(self) -> None:
        """Saving an option writes the generator's crop at the generation resolution."""
        full_crop = QImage(self.GENERATION_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        full_crop.fill(QColor(1, 2, 3))
        self._begin_with_crop(full_crop)
        with patch('intrapaint.controller.image_generation.generation_session.save_image') as save:
            self.session.save_to_file(1, str(Path(tempfile.gettempdir()) / 'option.png'))
        self.assertEqual(save.call_args.args[0], full_crop)


class GenerationSessionGenerateTest(IntraPaintTestCase):
    """Tests running a backend action as a task and reporting what it produces."""

    def setUp(self) -> None:
        super().setUp()
        cache = self.cache
        cache.set(Cache.BATCH_COUNT, 1)
        cache.set(Cache.BATCH_SIZE, 2)
        self.image_stack = ImageStack(IMAGE_SIZE, IMAGE_SIZE, QSize(8, 8), IMAGE_SIZE, self.undo_stack,
                                      self.app_config, self.cache)
        self.image_stack.load_image(_solid(QColor(200, 10, 10)))
        self.session = GenerationSession(self.image_stack, self.app_state, self.cache, self.app_config)
        self.events: list[str] = []
        self.session.generation_started.connect(lambda _mask: self.events.append('started'))
        self.session.generation_finished.connect(lambda: self.events.append('finished'))
        self.session.generation_failed.connect(lambda _err: self.events.append('failed'))
        self.session.generation_ended.connect(lambda: self.events.append('ended'))
        self.session.stop_requested.connect(lambda: self.events.append('stop'))
        self.session.image_ready.connect(lambda _image, idx: self.events.append(f'image {idx}'))
        # Qt holds the lambdas above, which capture this test case.
        for signal in (self.session.generation_started, self.session.generation_finished,
                       self.session.generation_failed, self.session.generation_ended, self.session.stop_requested,
                       self.session.image_ready):
            self.addCleanup(signal.disconnect)
        start_patch = patch.object(AsyncTask, 'start', AsyncTask.run)
        start_patch.start()
        self.addCleanup(start_patch.stop)

    def _run(self, action) -> bool:
        return self.session.generate(action, _solid(QColor(1, 2, 3)), None, None)

    def test_results_arrive_after_the_task_finishes_and_surplus_images_are_dropped(self) -> None:
        """Only non-null images within BATCH_COUNT * BATCH_SIZE are delivered, after `generation_finished`."""
        def _action(_status, _image, _mask) -> None:
            for idx in (0, 2, 1):
                self.session.store_result(_solid(QColor(0, 255, 0)) if idx != 1 else QImage(), idx)
        self.assertTrue(self._run(_action))
        self.assertEqual(self.events, ['started', 'finished', 'image 0', 'ended'])
        self.assertFalse(self.session.generating)
        self.assertEqual(self.app_state.app_state(), APP_STATE_LOADING)

    def test_failure_is_reported_and_allows_a_new_run(self) -> None:
        """An exception from the action emits `generation_failed`, and the next request starts."""
        def _raises(_status, _image, _mask) -> None:
            raise ValueError('bad')
        self._run(_raises)
        self.assertEqual(self.events, ['started', 'failed', 'finished', 'ended'])
        self.assertTrue(self.session.failed)
        self.assertTrue(self._run(lambda _status, _image, _mask: None))

    def test_duplicate_request_is_ignored(self) -> None:
        """A request made while a task is running starts nothing."""
        def _nested(_status, _image, _mask) -> None:
            self.assertTrue(self.session.generating)
            self.assertFalse(self._run(lambda *_args: None))
        self._run(_nested)
        self.assertEqual(self.events, ['started', 'finished', 'ended'])

    def test_stop_asks_once_and_keeps_arrived_images(self) -> None:
        """Stopping requests a cancel once, and the images stored before it are still delivered."""
        def _action(_status, _image, _mask) -> None:
            self.session.store_result(_solid(QColor(0, 255, 0)), 0)
            self.session.stop()
            self.session.stop()
        self._run(_action)
        self.assertEqual(self.events, ['started', 'stop', 'finished', 'image 0', 'ended'])
        self.assertTrue(self.session.stopped)
        self.assertFalse(self.session.failed)

    def test_stop_does_nothing_when_idle_and_resets_on_the_next_run(self) -> None:
        """Stop outside a run requests nothing, and a new run starts out not stopped."""
        self.session.stop()
        self.assertEqual(self.events, [])
        self._run(lambda _status, _image, _mask: self.session.stop())
        self.assertTrue(self.session.stopped)
        self._run(lambda *_args: None)
        self.assertFalse(self.session.stopped)

    def test_status_updates_record_seeds_and_forward_progress(self) -> None:
        """Seed and subseed reach the cache, and progress text is emitted."""
        progress: list[str] = []
        self.session.progress_changed.connect(progress.append)
        def _action(status, _image, _mask) -> None:
            status.emit({'seed': '12', 'subseed': '3', 'progress': 'step 1'})
        self._run(_action)
        self.assertEqual(self.cache.get(Cache.LAST_SEED), '12')
        self.assertEqual(self.cache.get(Cache.WEBUI_LAST_SUBSEED), '3')
        self.assertEqual(progress, ['step 1'])

    def test_inpaint_previews_restore_document_pixels_outside_the_paste_mask(self) -> None:
        """With a mask, delivered images show the document content where the paste mask is transparent."""
        sent = _solid(QColor(1, 2, 3))
        paste_mask = _solid(QColor(0, 0, 0, 0))
        delivered: list[QImage] = []
        self.session.image_ready.connect(lambda image, _idx: delivered.append(image))
        self.session.generate(lambda *_args: self.session.store_result(_solid(QColor(9, 9, 9)), 0),
                              sent, _solid(QColor(0, 0, 0)), paste_mask)
        self.assertEqual(delivered[0].pixelColor(5, 5), QColor(200, 10, 10))

    def test_inpaint_results_are_stored_as_patches(self) -> None:
        """Inside the paste mask, a result is drawn as a patch that gives the result over the sent image, and the batch
        keeps the patch for applying."""
        sent = _solid(QColor(200, 10, 10))
        result = _solid(QColor(0, 255, 0))
        delivered: list[QImage] = []
        self.session.image_ready.connect(lambda image, _idx: delivered.append(image))
        self.session.generate(lambda *_args: self.session.store_result(result, 0),
                              sent, _solid(QColor(0, 0, 0)), _solid(QColor(0, 0, 0)))
        self.assertEqual(delivered[0].pixelColor(5, 5), QColor(0, 255, 0))
        self.session.begin()
        self.session.current.option_images.append(self.session.current.loading_image)
        self.session.add_image(delivered[0], 0)
        patch = self.session.current.patches[1]
        self.assertEqual(patch.size(), IMAGE_SIZE)
        self.assertEqual(self.session.current.edit_image(1).pixelColor(5, 5), patch.pixelColor(5, 5))

    def _patch_for(self, sent: QImage, result: QImage, layers: ResultLayers) -> QImage:
        """Generates one inpainting result stored with `layers`, and returns the patch the session made for it."""
        self.session.generate(lambda *_args: self.session.store_result(result, 0, layers),
                              sent, _solid(QColor(0, 0, 0)), _solid(QColor(0, 0, 0)))
        return self.session._patches[0]  # pylint: disable=protected-access

    def test_inpaint_results_with_layers_use_the_exact_patch(self) -> None:
        """A result stored with `ResultLayers` becomes the unblended output at the mask's alpha, whatever the blended
        result holds."""
        sent = _solid(QColor(200, 10, 10))
        layers = ResultLayers(_solid(QColor(0, 255, 0)), _solid(QColor(0, 0, 0, 128)))
        patch = self._patch_for(sent, sent.copy(), layers)
        self.assertEqual(patch.pixelColor(5, 5).alpha(), 128)
        self.assertEqual(patch.pixelColor(5, 5).green(), 255)

    def test_inpaint_results_with_mismatched_layers_are_estimated(self) -> None:
        """Layers that don't match the sent image's size are ignored, and the patch comes from the blended result."""
        sent = _solid(QColor(200, 10, 10))
        small = QSize(8, 8)
        uncomposited = QImage(small, QImage.Format.Format_ARGB32_Premultiplied)
        uncomposited.fill(QColor(0, 255, 0))
        patch = self._patch_for(sent, sent.copy(), ResultLayers(uncomposited, uncomposited.copy()))
        self.assertEqual(patch.pixelColor(5, 5).alpha(), 0)
