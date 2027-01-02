"""Owns the open document's generated image batches, the edits that apply an option, and the task that generates.

The session holds the current and previous batch of generated image options, the edits that write an option out of a
batch, and the background task that produces a batch.

The selection screen shows whichever batch the session holds. The session lives on the main thread and opens no
dialogs: `apply` and `choose` return an outcome for the caller to report, and generation reports through signals.
"""
import logging
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, QSize, Signal, SignalInstance
from PySide6.QtGui import QImage, QPainter

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.apply_option import apply_generated_image, ApplyOutcome, ApplyResult, \
    blocking_result, create_top_layer
from intrapaint.controller.image_generation.generated_image_batch import clip_to_mask, GeneratedImageBatch
from intrapaint.controller.image_generation.result_patch import make_exact_result_patch, make_result_patch, ResultLayers
from intrapaint.controller.image_generation.variation_sweep import VariationSweep
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.undo_actions import UndoAction
from intrapaint.util.application_state import AppStateTracker, APP_STATE_EDITING, APP_STATE_LOADING
from intrapaint.util.async_task import AsyncTask
from intrapaint.util.visual.image_format_utils import save_image
from intrapaint.util.visual.pil_image_utils import pil_image_scaling

GenerateAction = Callable[[SignalInstance, QImage, Optional[QImage]], None]
"""The backend's `ImageGenerator.generate`: takes a status signal, the source image and the inpainting mask."""

logger = logging.getLogger(__name__)


class GenerationSession(QObject):
    """Tracks the batch being generated or reviewed, and the last batch that was closed with results.

    `archive_current` stores the current batch for `restore_previous`, until another document is loaded.
    """

    previous_options_available = Signal(bool)
    """Emitted when `can_restore_previous` changes."""

    generation_started = Signal(object)
    """Emitted when `generate` starts a task, with the paste mask (QImage or None) options are applied with."""

    image_ready = Signal(QImage, int)
    """Emitted on the main thread with a generated image and its index (zero is the first generated image)."""

    progress_changed = Signal(str)
    """Emitted with the backend's progress text."""

    generation_finished = Signal()
    """Emitted when the task ends, before `image_ready` delivers the images that arrived."""

    generation_failed = Signal(object)
    """Emitted with the exception when the backend raises, before `generation_finished`."""

    generation_ended = Signal()
    """Emitted last when a task ends, after `generation_finished` and the `image_ready` deliveries it makes, so the
    current batch holds every image the run produced. `stopped` and `failed` say how the run ended."""

    stop_requested = Signal()
    """Emitted when `stop` asks the backend to cancel the running task."""

    def __init__(self, image_stack: ImageStack, app_state: AppStateTracker, cache: Cache,
                 app_config: AppConfig) -> None:
        super().__init__()
        self._image_stack = image_stack
        self._app_state = app_state
        self._cache = cache
        self._app_config = app_config
        self._current: Optional[GeneratedImageBatch] = None
        self._previous: Optional[GeneratedImageBatch] = None
        self._previous_available = False
        # True once `archive_current` has stored the current batch:
        self._current_archived = False
        # False while a re-opened batch is current, which has no placeholders left to fill:
        self._accepting_results = False
        self._generating = False
        self._stopped = False
        self._failed = False
        # The test variations run the last `generate` call started, or None for normal generation:
        self._variation: Optional[VariationSweep] = None
        self._results: list[QImage] = []
        # The backend's unblended output and blend mask for results that have them, by result index:
        self._result_layers: dict[int, ResultLayers] = {}
        # Patches for the results of the last task, by result index. See `make_result_patch`:
        self._patches: dict[int, QImage] = {}
        # Limited-context results as generated, by result index. See `GeneratedImageBatch.full_crops`:
        self._full_crops: dict[int, QImage] = {}
        image_stack.size_changed.connect(self._on_image_stack_resized)
        image_stack.document_changed.connect(self._on_document_changed)

    @property
    def current(self) -> GeneratedImageBatch:
        """The batch being shown. Raises RuntimeError before the first `begin`."""
        if self._current is None:
            raise RuntimeError('No generation batch has been started.')
        return self._current

    @property
    def previous(self) -> Optional[GeneratedImageBatch]:
        """The stored batch `restore_previous` would re-open, if any."""
        return self._previous

    @property
    def accepting_results(self) -> bool:
        """Whether the current batch still has placeholders for new images to fill."""
        return self._accepting_results

    @property
    def generating(self) -> bool:
        """Whether a task started by `generate` has not finished."""
        return self._generating

    @property
    def variation(self) -> Optional[VariationSweep]:
        """The test variations run the last `generate` call started, or None if it started normal generation."""
        return self._variation

    @property
    def expected_count(self) -> int:
        """The number of images the last `generate` call asked for: the sweep's image count during a test variations
        run, and `Cache.BATCH_COUNT` x `Cache.BATCH_SIZE` otherwise. Backends route results past it elsewhere, such as
        ControlNet previews."""
        if self._variation is not None:
            return self._variation.image_count
        return self._cache.get(Cache.BATCH_COUNT) * self._cache.get(Cache.BATCH_SIZE)

    @property
    def stopped(self) -> bool:
        """Whether `stop` was called during the last task `generate` started."""
        return self._stopped

    @property
    def failed(self) -> bool:
        """Whether the backend raised during the last task `generate` started."""
        return self._failed

    def stop(self) -> None:
        """Asks the backend to cancel the running task. Images that already arrived stay in the batch.

        Does nothing unless a task is running. The task still ends through `generation_finished` and
        `generation_ended`.
        """
        if self._generating and not self._stopped:
            self._stopped = True
            self.stop_requested.emit()

    def generate(self, action: GenerateAction, image: QImage, mask: Optional[QImage],
                 paste_mask: Optional[QImage], blend_estimate: Optional[QImage] = None,
                 source_alpha: Optional[QImage] = None, variation: Optional[VariationSweep] = None) -> bool:
        """Runs `action(status_signal, image, mask)` in a background task and reports through the session's signals.

        `action` passes each image it produces to `store_result` from the worker thread, then `deliver_result` on the
        main thread. In inpainting mode, `paste_mask` clips the previews shown and the options applied, and each
        result becomes a patch over `image`. A result stored with `ResultLayers` uses `make_exact_result_patch`, and
        any other uses `make_result_patch`, which explains `blend_estimate` and `source_alpha`. Pass `variation` when
        `action` runs a test variations sweep, so the batch labels each option with its value. Returns False without
        starting anything if a task is already running.
        """
        if self._generating:
            logger.error('Caught and ignored duplicate image generation request.')
            return False
        self._variation = variation
        self._results.clear()
        self._result_layers.clear()
        self._patches.clear()
        self._full_crops.clear()
        self._generating = True
        self._stopped = False
        self._failed = False

        # Previews show the patch over the current content, clipped by the mask that clips it when applied:
        preview_base: Optional[QImage] = None
        clip_mask: Optional[QImage] = None
        if mask is not None and paste_mask is not None:
            preview_base = self._image_stack.qimage_generation_area_content()
            if preview_base.size() != image.size():
                preview_base = pil_image_scaling(self._app_config, preview_base, image.size())
            preview_base = preview_base.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            clip_mask = paste_mask

        class _AsyncInpaintTask(AsyncTask):
            status_signal = Signal(dict)
            error_signal = Signal(Exception)

            def signals(self) -> list[SignalInstance]:
                return [self.status_signal, self.error_signal]

        def _do_inpaint(status_signal: SignalInstance, error_signal: SignalInstance) -> None:
            try:
                action(status_signal, image, mask)
            except (IOError, ValueError, RuntimeError) as err:
                error_signal.emit(err)
            except Exception as unexpected_err:
                logger.error(f'Unexpected error: {unexpected_err}')
                error_signal.emit(unexpected_err)

        inpaint_task = _AsyncInpaintTask(_do_inpaint)

        def _handle_error(err: BaseException) -> None:
            self._generating = False
            self._failed = True
            self.generation_failed.emit(err)

        def _finished() -> None:
            self._generating = False
            self.generation_finished.emit()
            # Disconnecting by slot would make this closure refer to itself, a cycle that holds the task:
            for signal in (inpaint_task.error_signal, inpaint_task.status_signal, inpaint_task.finish_signal):
                signal.disconnect()
            expected_count = self.expected_count
            for idx, result in enumerate(self._results):
                if result.isNull() or idx >= expected_count:
                    continue
                if preview_base is not None and clip_mask is not None and preview_base.size() == result.size():
                    layers = self._result_layers.get(idx)
                    if layers is not None and layers.uncomposited.size() == image.size() \
                            and layers.compositing_mask.size() == image.size():
                        patch = make_exact_result_patch(layers, image, source_alpha)
                    else:
                        patch = make_result_patch(result, image, blend_estimate, source_alpha)
                    self._patches[idx] = patch
                    result = self._preview_with_patch(preview_base, patch, clip_mask)
                self.image_ready.emit(result, idx)
            self.generation_ended.emit()

        inpaint_task.error_signal.connect(_handle_error)
        inpaint_task.status_signal.connect(self._apply_status_update)
        inpaint_task.finish_signal.connect(_finished)

        self.generation_started.emit(paste_mask)
        self._app_state.set_app_state(APP_STATE_LOADING)
        inpaint_task.start()
        return True

    @staticmethod
    def _preview_with_patch(base: QImage, patch: QImage, clip_mask: QImage) -> QImage:
        """Returns a copy of `base` with `patch` drawn over it, clipped by `clip_mask`. See `clip_to_mask`."""
        clipped = clip_to_mask(patch, clip_mask)
        preview = base.copy()
        painter = QPainter(preview)
        painter.drawImage(QPoint(), clipped)
        painter.end()
        return preview

    def store_result(self, image: QImage, index: int, layers: Optional[ResultLayers] = None,
                     full_crop: Optional[QImage] = None) -> None:
        """Stores a generated image at `index`, padding skipped indices with null images. Safe on any thread.

        `layers` holds the backend's unblended output and blend mask for an inpainting result, when it reports them.
        `full_crop` holds a limited-context result as generated, before it was scaled to fit its crop.
        """
        if layers is None:
            self._result_layers.pop(index, None)
        else:
            self._result_layers[index] = layers
        if full_crop is None:
            self._full_crops.pop(index, None)
        else:
            self._full_crops[index] = full_crop
        while len(self._results) < index:
            self._results.append(QImage())
        if len(self._results) > index:
            self._results.pop(index)
        self._results.insert(index, image)

    def result(self, index: int) -> QImage:
        """Returns the image stored at `index` by `store_result`. Raises IndexError if there is none."""
        return self._results[index]

    def deliver_result(self, index: int) -> None:
        """Emits `image_ready` for a stored image, unless it is null."""
        image = self._results[index]
        if not image.isNull():
            self.image_ready.emit(image, index)

    def _apply_status_update(self, status_dict: dict[str, str]) -> None:
        """Records the seeds a backend reports and forwards its progress text."""
        if 'seed' in status_dict:
            self._cache.set(Cache.LAST_SEED, str(status_dict['seed']))
        if 'subseed' in status_dict:
            self._cache.set(Cache.WEBUI_LAST_SUBSEED, str(status_dict['subseed']))
        if 'progress' in status_dict:
            self.progress_changed.emit(status_dict['progress'])

    def begin(self, paste_mask: Optional[QImage] = None) -> GeneratedImageBatch:
        """Starts a batch from the current image content, with placeholders for the images to come.

        Inpainted options are clipped by `paste_mask` when they are applied, or by the selection if it is None. The
        batch takes `variation` from the last `generate` call.
        """
        self._accepting_results = True
        self._current_archived = False
        self._current = GeneratedImageBatch(self._image_stack, self._cache, self._app_config, paste_mask,
                                            self._variation)
        return self._current

    def add_image(self, image: QImage, idx: int) -> bool:
        """Stores a generated image in the current batch's slot `idx` (zero is the first generated image).

        Returns False if the batch is a re-opened one that takes no more results.
        """
        if not self._accepting_results:
            logger.info(f'Ignored image option {idx}: the batch showing was re-opened')
            return False
        batch = self.current
        slot = idx + batch.first_generated_index
        patch = self._patches.get(idx)
        if patch is not None:
            batch.patches[slot] = patch
        else:
            batch.patches.pop(slot, None)
        full_crop = self._full_crops.get(idx)
        if full_crop is not None:
            batch.full_crops[slot] = full_crop
        else:
            batch.full_crops.pop(slot, None)
        if batch.variation is not None and idx < batch.variation.image_count:
            batch.option_values[slot] = batch.variation.value_for_result(idx)
        if slot == len(batch.option_images):
            batch.option_images.append(image)
        else:
            batch.option_images[slot] = image
        return True

    def finish_current(self) -> list[int]:
        """Stops the current batch taking results and drops its remaining placeholders.

        Call it once a run has delivered its last image. Returns the indices of the options that were kept, from
        before the placeholders were dropped.
        """
        self._accepting_results = False
        return self.current.discard_placeholders()

    def archive_current(self) -> Optional[list[int]]:
        """Stores the current batch for `restore_previous` if any of its images arrived.

        Only the first call for each batch stores anything, so every path that closes the selection screen can call
        it. A re-opened batch is stored without its current-content entry. Returns the indices of the options that
        were kept, from before the placeholders and that entry were dropped, or None if nothing was stored.
        """
        kept: Optional[list[int]] = None
        batch = self._current
        if batch is not None and not self._current_archived and batch.has_results():
            kept = batch.discard_placeholders()
            batch.set_current_image(None)
            self._previous = batch
            self._current_archived = True
        self._report_previous_available()
        return kept

    def can_restore_previous(self) -> bool:
        """Returns whether a batch is stored and its generation area is still within the image."""
        if self._previous is None:
            return False
        return self._image_stack.bounds.contains(self._previous.generation_area)

    def restore_previous(self) -> GeneratedImageBatch:
        """Makes the stored batch current again, offering the current canvas content as its first option.

        The content comes from the batch's own generation area, wherever the generation area is. The batch keeps
        its generation-time original. See `GeneratedImageBatch.set_current_image`.
        """
        if not self.can_restore_previous():
            raise RuntimeError('No previous options found!')
        batch = self._previous
        assert batch is not None
        self._accepting_results = False
        self._current_archived = False
        batch.set_current_image(self._image_stack.qimage_area(batch.generation_area))
        self._current = batch
        return batch

    def apply(self, option_index: int, layer: Layer, layer_name: str, clear_context_pins: bool = False) -> ApplyOutcome:
        """Writes an option of the current batch into `layer`, using the batch's own mask, area and edit mode.

        `layer_name` names the layer created if `layer` can't take the content. See `apply_generated_image`.
        """
        batch = self.current
        return apply_generated_image(self._image_stack, batch.edit_image(option_index), layer, batch.generation_area,
                                     batch.edit_mode, batch.mask_image, layer_name, self._app_config,
                                     clear_context_pins)

    def choose(self, option_index: int, layer_name: str) -> Optional[ApplyOutcome]:
        """Finishes the selection: applies the option to the active layer unless it is the no-op choice, clears
        context pins per `AppConfig.CLEAR_CONTEXT_PINS_AFTER_GENERATING`, and returns to the editing state.

        Returns None when index 0 was chosen (the original content, or the current content of a re-opened batch) and
        nothing was applied.
        """
        outcome = None
        if option_index != 0:
            outcome = self.apply(option_index, self._image_stack.active_layer, layer_name, True)
        self._app_state.set_app_state(APP_STATE_EDITING)
        return outcome

    def send_to_new_layer(self, option_index: int, layer_name: str) -> Layer:
        """Applies an option of the current batch to a new layer and returns that layer.

        The layer goes above the active layer, or at the top of the stack when its place above the active layer
        wouldn't display the option correctly. See `blocking_result`.
        """
        area = self.current.generation_area
        with self._image_stack.undo_stack.combining_actions(UndoAction.GENERATED_IMAGE_TO_LAYER):
            new_layer = self._image_stack.create_layer(layer_name=layer_name)
            if blocking_result(new_layer, area) is not ApplyResult.APPLIED:
                self._image_stack.remove_layer(new_layer)
                new_layer = create_top_layer(self._image_stack, layer_name)
            return self.apply(option_index, new_layer, layer_name).layer

    def save_to_file(self, option_index: int, path: str) -> None:
        """Saves an option of the current batch to `path` at its largest available resolution."""
        save_image(self.current.full_image(option_index), path)

    def _on_document_changed(self) -> None:
        """Drops the stored batch, which belongs to the replaced document."""
        self._previous = None
        self._report_previous_available()

    def _on_image_stack_resized(self, _size: QSize) -> None:
        """Re-checks `can_restore_previous`, which a resize can change."""
        self._report_previous_available()

    def _report_previous_available(self) -> None:
        available = self.can_restore_previous()
        if available != self._previous_available:
            self._previous_available = available
            self.previous_options_available.emit(available)
