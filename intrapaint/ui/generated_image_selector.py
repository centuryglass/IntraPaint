"""
Provides an interface for choosing between AI-generated changes to selected image content.

The selector is a view of the `GenerationSession`'s current batch: it shows the options, tracks which one has focus,
and turns clicks and keys into session calls. It never leaves the user on a page that holds only the original image:
while nothing has arrived it offers only Cancel, and a run that ends with nothing closes it.
"""
import logging
import math
import sys
import time
from typing import Callable, Optional, cast
from weakref import ref

from PySide6.QtCore import Qt, QRect, QSizeF, QRectF, QEvent, Signal, QPointF, QObject, QPoint, QTimer, \
    QVariantAnimation
from PySide6.QtGui import QImage, QResizeEvent, QPixmap, QWheelEvent, QMouseEvent, QKeyEvent, QPolygonF, \
    QSinglePointEvent, QAction
from PySide6.QtWidgets import QApplication, QMenu, QGraphicsItem, QWidget, QGraphicsPixmapItem, QVBoxLayout

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.config.key_config import KeyConfig
from intrapaint.controller.image_generation.apply_option import ApplyOutcome, ApplyResult
from intrapaint.controller.image_generation.generated_image_batch import GeneratedImageBatch, generation_area_size_image
from intrapaint.controller.image_generation.generation_session import GenerationSession
from intrapaint.hotkey_filter import HotkeyFilter
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.ui.generated_option_view import CAPTION_HEIGHT, GeneratedOptionView, ImageOption, OptionOverlay, \
    OverlayState
from intrapaint.ui.generated_selector_bars import (ButtonBarState, ButtonLabel, SelectorButtonBar, SelectorTopBar,
                                                   VIEW_GRID, VIEW_SINGLE)
from intrapaint.ui.graphics_items.outline import Outline
from intrapaint.ui.graphics_items.selection_outline import SelectionOutline
from intrapaint.ui.graphics_items.toast_message import ToastMessageItem
from intrapaint.ui.loading.loading_design import LoadingDesign
from intrapaint.ui.loading.loading_designs import default_loading_designs, pick_design
from intrapaint.ui.modal.modal_utils import open_image_file, SAVE_IMAGE_MODE, show_warning_dialog
from intrapaint.ui.widget.option_filmstrip import OptionFilmstrip, THUMB_SIZE
from intrapaint.util.shared_constants import TIMELAPSE_MODE_FLAG, EDIT_MODE_INPAINT
from intrapaint.util.validation import assert_valid_index
from intrapaint.util.visual.key_hint_text import key_hint_text
from intrapaint.util.rich_text import rich_text_format

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.generated_image_selector'

logger = logging.getLogger(__name__)


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


READY_COUNT = _tr('{ready} of {total} ready')
READY_COUNT_WITH_PROGRESS = _tr('{ready} of {total} ready - {progress}')
VARIATION_STATUS = _tr('Testing {parameter}, seed {seed} - {status}',
                       'Selection screen header while showing a test variations run')
REASON_NOT_INPAINTED = _tr('Only inpainted options have a selection.')

ORIGINAL_CONTENT_LABEL = _tr('Original image content')
CURRENT_CONTENT_LABEL = _tr('Current image content')
LABEL_TEXT_IMAGE_OPTION = _tr('Option {index}')

MENU_ACTION_SELECT = _tr('Select this option')
MENU_ACTION_SAVE_TO_FILE = _tr('Save to new file')
MENU_ACTION_SEND_TO_NEW_LAYER = _tr('Send to new layer')

TOAST_MESSAGE_SAVED = _tr('Saved image option to {image_path}')
TOAST_MESSAGE_LAYER_CREATED = _tr('Created new layer "{layer_name}"')
TOAST_MESSAGE_SAVE_CANCELED = _tr('Cancelled saving image option to file.')

WARNING_TITLE_INSERT_FAILED = _tr('Failed to insert into layer "{layer_name}"')
WARNING_MESSAGE_1_LAYER_LOCKED = _tr('Changes were blocked because the layer is locked. ')
WARNING_MESSAGE_1_LAYER_HIDDEN = _tr('Changes were blocked because the layer is hidden. ')
WARNING_MESSAGE_1_NOT_IMAGE = _tr('The active layer is not an image layer, image content cannot be inserted. ')
WARNING_MESSAGE_1_LAYER_BLENDING = _tr('The layer or a group around it uses a blend mode, opacity or isolation that '
                                       'would change how the result looks. ')
WARNING_MESSAGE_1_LAYER_COVERED = _tr('A layer above it draws over the edited area, which would show the result '
                                      'twice. ')
WARNING_MESSAGE_2_CREATED_NEW = _tr('Image content was added as new layer "{new_layer_name}" at the top of the '
                                    'layer stack')

VIEW_MARGIN = 6
IMAGE_MARGIN_FRACTION = 1 / 6
SCROLL_DEBOUNCE_MS = 100
# After this long without a digit key, the next digit starts a new option number:
TYPED_NUMBER_TIMEOUT_MS = 1000
# Viewport pixels kept clear under the grid for the bottom row's captions, and their padding:
GRID_CAPTION_RESERVE = CAPTION_HEIGHT + 8
FILMSTRIP_SMALL_THUMB_SIZE = 44
# Below this selector height, filmstrip thumbnails use the small size:
FILMSTRIP_SMALL_HEIGHT = 720


_MODIFIER_KEYS = {Qt.KeyboardModifier.AltModifier: Qt.Key.Key_Alt,
                  Qt.KeyboardModifier.ControlModifier: Qt.Key.Key_Control,
                  Qt.KeyboardModifier.ShiftModifier: Qt.Key.Key_Shift,
                  Qt.KeyboardModifier.MetaModifier: Qt.Key.Key_Meta}


def _typed_digit(event: QKeyEvent) -> Optional[int]:
    """Returns the digit a key press types, or None if it types something else.

    The key code covers events without text. The text covers layouts that type digits with Shift held.
    """
    text = event.text()
    if len(text) == 1 and text in '0123456789':
        return int(text)
    if Qt.Key.Key_0 <= event.key() <= Qt.Key.Key_9:
        return event.key() - Qt.Key.Key_0
    return None


class GeneratedImageSelector(QWidget):
    """Shows all images from an image generation operation, and lets the user use one, or close without choosing.

    The batches belong to the `GenerationSession`. Closing the selector stores the batch it showed if any images
    arrived, and `restore_previous_options` shows it again until another document is loaded. Callers pick the batch
    before showing the selector, with `start_new_options` or `restore_previous_options`, and call
    `finish_generation` when the run that fills it ends.

    One option always has focus. The primary button, Enter and the compare modifier act on it. The grid view shows
    every option, and the single view zooms to the focused one.
    """

    previous_options_available = Signal(bool)
    """Emitted when `can_restore_previous` changes."""

    def __init__(self,
                 image_stack: ImageStack,
                 session: GenerationSession,
                 hotkey_filter: HotkeyFilter,
                 close_selector: Callable,
                 cache: Cache,
                 app_config: AppConfig,
                 key_config: KeyConfig,
                 loading_designs: Optional[tuple[LoadingDesign, ...]] = None) -> None:
        """Builds the selector around a session.

        `loading_designs` are the designs placeholder cells pick from, every design `default_loading_designs` finds by
        default.
        """
        super().__init__(None)
        self._cache = ConfigRef(cache)
        self._app_config = ConfigRef(app_config)
        self._key_config = ConfigRef(key_config)
        self._image_stack = image_stack
        self._session = session
        # Scene items for the session's previous batch, by option index. Re-opening reuses them, because building an
        # item rescales its image.
        self._prev_option_items: list[ImageOption] = []
        session.previous_options_available.connect(self.previous_options_available)
        image_stack.document_changed.connect(self._on_document_changed)

        self._close_selector = close_selector
        self._option_items: list[ImageOption] = []
        self._outlines: list[Outline] = []
        self._selections: list[SelectionOutline] = []
        self._zoomed_in = False
        self._zoom_to_changes = app_config.get(AppConfig.SELECTION_SCREEN_ZOOMS_TO_CHANGED)
        self._zoom_index = 0
        self._hover_index: Optional[int] = None
        self._comparing = False
        self._progress_text = ''
        # The region "zoom to changes" zooms to in the batch showing, or None when it has none:
        self._change_bounds: Optional[QRect] = None
        self._last_scroll_time = time.time() * 1000
        self._toast_message: Optional[ToastMessageItem] = None
        # Digits typed so far toward an option number, see `_type_digit`:
        self._typed_number = ''
        self._typed_number_timer = QTimer(self)
        self._typed_number_timer.setSingleShot(True)
        self._typed_number_timer.setInterval(TYPED_NUMBER_TIMEOUT_MS)
        self._typed_number_timer.timeout.connect(self._clear_typed_number)

        self._base_option_offset = QPointF(0.0, 0.0)
        self._base_option_scale = 0.0
        self._option_scale_ratio = 1.0
        self._option_pos_offset = QPointF(0.0, 0.0)
        # The viewport center and scale as read back right after the option showing was displayed, including any
        # carried-over manual view. None when nothing has been displayed:
        self._applied_center: Optional[QPointF] = None
        self._applied_scale = 0.0

        self._loading_designs = loading_designs if loading_designs is not None else default_loading_designs()
        self._loading_design = self._loading_designs[0]
        self._loading_phase = 0.0
        self._loading_animation = QVariantAnimation(self)
        self._loading_animation.setStartValue(0.0)
        self._loading_animation.setEndValue(1.0)
        self._loading_animation.setLoopCount(-1)
        self._loading_animation.valueChanged.connect(self._set_loading_phase)

        self._layout = QVBoxLayout(self)

        self._top_bar = SelectorTopBar(app_config, key_config, self)
        self._top_bar.view_mode_changed.connect(self._view_mode_changed)
        self._selection_outline_checkbox = self._top_bar.selection_outline_checkbox
        app_config.connect(self, AppConfig.SHOW_SELECTIONS_IN_GENERATION_OPTIONS, self.set_selection_outline_visibility)
        app_config.connect(self, AppConfig.SELECTION_SCREEN_ZOOMS_TO_CHANGED, self.zoom_to_changes)
        app_config.connect(self, AppConfig.SHOW_OPTIONS_FULL_RESOLUTION, self._set_full_resolution)
        self._layout.addWidget(self._top_bar)

        # Setup main option view widget:
        self._view = GeneratedOptionView(hotkey_filter, app_config)
        self._view.set_options(self._option_items)
        self._view.setMouseTracking(True)
        self._view.installEventFilter(self)
        self._register_key_claim(hotkey_filter)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        # The batch the shared base pixmap was made for, and the pixmap. See `_patch_base_pixmap`:
        self._patch_base: Optional[tuple[GeneratedImageBatch, QPixmap]] = None
        # Shows the original in place of the focused option while the compare modifier is held:
        self._compare_item = QGraphicsPixmapItem()
        self._compare_item.setVisible(False)
        scene = self._view.scene()
        assert scene is not None
        scene.addItem(self._compare_item)

        def _selection_scroll(dx, dy):
            if dx > 0:
                self._zoom_next()
            elif dx < 0:
                self._zoom_prev()
            if dy != 0 and (dy > 0) == self._zoomed_in:
                self.toggle_zoom(debounce=True)

        self._view.content_scrolled.connect(_selection_scroll)
        self._view.zoom_toggled.connect(self.toggle_zoom)
        self._layout.addWidget(self._view, stretch=255)

        self._filmstrip = OptionFilmstrip()
        self._filmstrip.option_clicked.connect(lambda idx: self._zoom_to_option(idx, True))
        self._filmstrip.hide()
        self._layout.addWidget(self._filmstrip)

        self._button_bar = SelectorButtonBar(key_config, self)
        self._button_bar.close_requested.connect(self._close)
        self._button_bar.stop_requested.connect(self.stop_generation)
        self._button_bar.previous_requested.connect(self._zoom_prev)
        self._button_bar.next_requested.connect(self._zoom_next)
        self._button_bar.send_requested.connect(lambda: self._send_to_new_layer(self._zoom_index))
        self._button_bar.save_requested.connect(lambda: self._save_to_file(self._zoom_index))
        self._button_bar.use_requested.connect(lambda: self._select_option_and_close(self._zoom_index))
        self._layout.addWidget(self._button_bar)

        key_config.connect(self, KeyConfig.ZOOM_TOGGLE, lambda _: self._update_controls())
        key_config.connect(self, KeyConfig.COMPARE_ORIGINAL_MODIFIER, lambda _: self._update_controls())
        self.start_new_options()

    def _rebuild_scene(self, include_loading_images: bool, reused_items: Optional[list[ImageOption]] = None) -> None:
        """Rebuilds the view's scene items, view options and zoom state from the session's current batch.

        Parameters
        ----------
        include_loading_images : bool
            Whether to add placeholders up to the expected batch size.
        reused_items : list[ImageOption], optional
            Existing items for the batch's options, by index. An index without an item gets a new one.
        """
        # Clear old scene:
        scene = self._view.scene()
        assert scene is not None
        batch = self._session.current
        for scene_item_list in (self._selections, self._outlines, self._option_items):
            assert isinstance(scene_item_list, list)
            while len(scene_item_list) > 0:
                scene_item = scene_item_list.pop()
                self._remove_scene_item(scene_item)

        # Configure view options and change bounds from the batch's own generation context:
        self._change_bounds = batch.change_bounds if batch.edit_mode == EDIT_MODE_INPAINT else None
        self._update_view_options()

        # Add an item for each image the batch already holds. `add_image_option` would also append the image to the
        # batch, duplicating it.
        assert len(batch.option_images) > 0, 'option_data should always have an initial image!'
        for i, image in enumerate(batch.option_images):
            if reused_items is not None and i < len(reused_items):
                self._add_option_item(reused_items[i])
            else:
                self._add_option_item(self._new_option_item(image, i))

        if include_loading_images:
            expected_count = self._session.expected_count
            for i in range(len(self._option_items), expected_count + 1):
                self.add_image_option(batch.loading_image, i - 1)
            self._loading_design = pick_design(self._loading_designs, self._loading_design)
            self._loading_design.next_loop()
        self._progress_text = ''
        self._clear_typed_number()

        # Every showing starts on the full view of all options, focused on the original so the first step forward
        # opens option 1:
        self._zoom_index = 0
        self._hover_index = None
        self._set_comparing(False)
        self._clear_manual_view()
        self._zoomed_in = False
        self._apply_ideal_image_arrangement()
        if TIMELAPSE_MODE_FLAG in sys.argv:
            self._zoom_to_option(0)
        else:
            self._view.reset_scale()
        self._update_controls()

    def _new_option_item(self, image: QImage, idx: int) -> ImageOption:
        """Returns a new item for option `idx` of the current batch, showing `image`."""
        return ImageOption(image, self._option_label(idx), self._cache(), self._app_config(),
                           *self._option_layers(image, idx))

    def _option_layers(self, image: QImage, idx: int) -> tuple[Optional[QPixmap], Optional[OptionOverlay]]:
        """Returns the base pixmap and overlay `ImageOption` shows for option `idx` of the current batch.

        An option with a patch shows the batch's shared base with its clipped patch over it. With a full frame and a
        crop from the generator, the full-resolution overlay is that crop drawn into the frame. An option without a
        patch shows its own image, with its full-size image as the full-resolution overlay when it is bigger.
        """
        batch = self._session.current
        area = QRect(QPoint(), batch.generation_area.size())
        patch = batch.clipped_patch(idx)
        full_crop = batch.clipped_full_crop(idx)
        frame = batch.full_frame
        base: Optional[QPixmap] = None
        if patch is not None:
            base = self._patch_base_pixmap()
        if full_crop is not None and frame is not None:
            scaled = None if patch is None else generation_area_size_image(self._cache(), self._app_config(), patch)
            return base, OptionOverlay(scaled, full_crop, frame.bounds)
        if patch is not None:
            return base, OptionOverlay(generation_area_size_image(self._cache(), self._app_config(), patch),
                                       None if patch.size() == area.size() else patch, area)
        if image.size() != area.size():
            return None, OptionOverlay(None, image, area)
        return None, None

    def _patch_base_pixmap(self) -> QPixmap:
        """Returns the current batch's `original_image` as a pixmap, shared by every option with a patch."""
        batch = self._session.current
        if self._patch_base is None or self._patch_base[0] is not batch:
            base = generation_area_size_image(self._cache(), self._app_config(), batch.original_image)
            self._patch_base = (batch, QPixmap.fromImage(base))
        return self._patch_base[1]

    def _option_label(self, idx: int) -> str:
        """Returns the label of the batch's option `idx`: the current or original content, the swept value of a test
        variations option, or "Option n"."""
        batch = self._session.current
        if idx == 0 and batch.current_image is not None:
            return CURRENT_CONTENT_LABEL
        if idx < batch.reference_count:
            return ORIGINAL_CONTENT_LABEL
        if batch.variation is not None and idx in batch.option_values:
            return batch.variation.caption(batch.option_values[idx], self._cache())
        return LABEL_TEXT_IMAGE_OPTION.format(index=idx - batch.first_generated_index + 1)

    def _button_label(self, idx: int) -> ButtonLabel:
        """Returns which Use button text option `idx` gets."""
        batch = self._session.current
        if idx == 0:
            return ButtonLabel.KEEP_ORIGINAL if batch.current_image is None else ButtonLabel.KEEP_CURRENT
        return ButtonLabel.USE_ORIGINAL if idx < batch.reference_count else ButtonLabel.USE_OPTION

    def _remove_scene_item(self, scene_item: QGraphicsItem) -> None:
        scene = self._view.scene()
        assert scene is not None
        if isinstance(scene_item, SelectionOutline):
            scene_item.animated_outline = False
            scene_item.animated_fill = False
        if scene_item in scene.items():
            scene.removeItem(scene_item)

    def start_new_options(self, paste_mask: Optional[QImage] = None) -> None:
        """Begins a batch: captures the current image content and shows placeholders for the images to come.

        Inpainted options are clipped by paste_mask when they are applied, or by the selection if it is None.
        """
        self._session.begin(paste_mask)
        self._rebuild_scene(include_loading_images=True)

    def finish_generation(self) -> bool:
        """Ends the run that fills the batch showing: drops the placeholders no image arrived for.

        Returns whether any generated option arrived. When none did, the caller closes the selector and says why.
        """
        if not self._session.accepting_results:
            return True
        had_results = self._session.current.has_results()
        kept = self._session.finish_current()
        focused_item = self._option_items[self._zoom_index]
        removed = [i for i in range(len(self._option_items)) if i not in kept]
        for i in reversed(removed):
            for item_list in (self._option_items, self._outlines, self._selections):
                if i < len(item_list):
                    self._remove_scene_item(cast(list, item_list).pop(i))
        self._zoom_index = self._option_items.index(focused_item) if focused_item in self._option_items \
            else len(self._option_items) - 1
        self._hover_index = None
        self._progress_text = ''
        self._apply_ideal_image_arrangement()
        if self._zoomed_in:
            self._zoom_to_option(self._zoom_index, True)
        self._update_controls()
        return had_results

    def set_progress_text(self, text: str) -> None:
        """Shows a backend's progress text beside the ready count."""
        self._progress_text = text
        self._update_status_text()

    def stop_generation(self) -> None:
        """Asks the session to stop the running generation, keeping the options that arrived."""
        self._session.stop()
        self._update_controls()

    def archive_current_options(self) -> None:
        """Stores the batch that is showing for `restore_previous_options`, if any of its images arrived.

        Only the first call for each showing stores anything, so every path that closes the selector can call it.
        """
        # `_option_items` still matches the batch's images index for index until the placeholders are dropped:
        had_current = self._session.current.current_image is not None
        kept = self._session.archive_current()
        if kept is not None:
            items = [self._option_items[i] for i in kept]
            # The session drops a re-opened batch's current-content entry, so its item goes too:
            self._prev_option_items = items[1:] if had_current else items

    def can_restore_previous(self) -> bool:
        """Returns whether a batch is stored and its generation area is still within the image."""
        return self._session.can_restore_previous()

    def restore_previous_options(self) -> None:
        """Shows the stored batch again."""
        batch = self._session.restore_previous()
        reused_items = list(self._prev_option_items)
        if batch.current_image is not None:
            reused_items.insert(0, ImageOption(batch.current_image, CURRENT_CONTENT_LABEL, self._cache(),
                                               self._app_config()))
        self._rebuild_scene(include_loading_images=False, reused_items=reused_items)

    def _on_document_changed(self) -> None:
        """Drops the scene items of the stored batch, which belongs to the replaced document."""
        self._prev_option_items = []

    def _close_and_archive(self) -> None:
        """Stores the batch that is showing, then closes the selector."""
        self._set_comparing(False)
        self.archive_current_options()
        self._close_selector()

    def _close(self) -> None:
        """Stops any generation still running, then closes without applying anything."""
        self._session.stop()
        self._close_and_archive()

    def _generating(self) -> bool:
        """Returns whether a run is still filling the batch showing."""
        return self._session.generating and self._session.accepting_results

    def _is_ready(self, option_index: int) -> bool:
        """Returns whether an option holds an image, not a loading placeholder."""
        batch = self._session.current
        return 0 <= option_index < len(batch.option_images) \
            and batch.option_images[option_index] is not batch.loading_image

    def _update_view_options(self) -> None:
        """Disables "Show selection" for batches that weren't inpainted, and shows "Zoom to changes" only when the
        selection was smaller than the generation area."""
        inpainted = self._session.current.edit_mode == EDIT_MODE_INPAINT
        self._top_bar.set_option_availability('' if inpainted else REASON_NOT_INPAINTED,
                                              inpainted and self._change_bounds is not None)
        self._fit_bars()

    def _update_status_text(self) -> None:
        batch = self._session.current
        if self._generating():
            first = batch.first_generated_index
            total = len(self._option_items) - first
            ready = sum(1 for i in range(first, len(self._option_items)) if self._is_ready(i))
            if self._progress_text != '':
                text = READY_COUNT_WITH_PROGRESS.format(ready=ready, total=total, progress=self._progress_text)
            else:
                text = READY_COUNT.format(ready=ready, total=total)
        else:
            text = _tr('{mode}, {width} x {height}, %n option(s)', None, len(self._option_items) - batch.reference_count
                       ).format(mode=self._cache().get_option_display(Cache.EDIT_MODE,
                                                                              batch.edit_mode),
                                width=batch.generation_area.width(), height=batch.generation_area.height())
        if batch.variation is not None:
            text = VARIATION_STATUS.format(parameter=batch.variation.label, seed=batch.variation.seed, status=text)
        self._top_bar.set_status(text)

    def _update_controls(self) -> None:
        """Updates the buttons, status text, hints and filmstrip for the batch, run state and focused option."""
        if len(self._option_items) == 0:
            return
        self._button_bar.set_state(ButtonBarState(generating=self._generating(),
                                                  has_results=self._session.current.has_results(),
                                                  stopped=self._session.stopped,
                                                  focus_index=self._zoom_index,
                                                  focus_ready=self._is_ready(self._zoom_index),
                                                  focus_label=self._button_label(self._zoom_index),
                                                  focus_number=self._zoom_index
                                                  - self._session.current.first_generated_index + 1,
                                                  option_count=len(self._option_items),
                                                  single_view=self._zoomed_in))
        self._top_bar.set_view_mode(VIEW_SINGLE if self._zoomed_in else VIEW_GRID)
        self._update_status_text()
        self._filmstrip.setVisible(self._zoomed_in)
        self._filmstrip.set_options([item.image for item in self._option_items],
                                    [self._is_ready(i) for i in range(len(self._option_items))], self._zoom_index)
        if any(not self._is_ready(i) for i in range(len(self._option_items))):
            if not self._app_config().get(AppConfig.STATIC_LOADING_INDICATOR):
                self._loading_animation.setDuration(self._loading_design.duration_ms)
                if self._loading_animation.state() != QVariantAnimation.State.Running:
                    self._loading_animation.start()
            else:
                self._loading_phase = self._loading_design.rest_phase
        else:
            self._loading_animation.stop()
        self._fit_bars()
        self._update_overlay()

    def _fit_bars(self) -> None:
        """Folds bar controls into popovers and menus when the selector is too narrow for them."""
        margins = self._layout.contentsMargins()
        width = self.width() - margins.left() - margins.right()
        self._button_bar.fit(width)
        self._top_bar.fit(width)
        small = self.height() < FILMSTRIP_SMALL_HEIGHT
        self._filmstrip.set_thumb_size(FILMSTRIP_SMALL_THUMB_SIZE if small else THUMB_SIZE)

    def _add_option_selection_outline(self, idx: int) -> None:
        if len(self._option_items) <= idx:
            raise IndexError(f'Invalid option index {idx}')
        if len(self._selections) != idx:
            raise RuntimeError(f'Generating selection outline {idx}, unexpected outline count {len(self._selections)}'
                               f' found.')
        selection_crop = QPolygonF(QRectF(self._session.current.generation_area))
        origin = self._session.current.generation_area.topLeft()
        selection_polys = (poly.intersected(selection_crop).translated(-origin.x(), -origin.y())
                           for poly in self._session.current.selection_polys)
        polys = [QPolygonF(poly) for poly in selection_polys]
        outline = SelectionOutline(self._view, self._app_config(), polys)
        outline.show_overlay = False
        outline.setScale(self._image_stack.width / self._session.current.generation_area.width())
        outline.setVisible(self._app_config().get(AppConfig.SHOW_SELECTIONS_IN_GENERATION_OPTIONS))
        self._selections.append(outline)

    def _add_option_item(self, new_option: ImageOption) -> None:
        """Adds an option's item to the end of the scene's option list, with its outlines."""
        scene = self._view.scene()
        assert scene is not None, 'Scene should have been created automatically and never cleared'
        new_option.setOpacity(1.0)
        new_option.refresh_pixmap()
        scene.addItem(new_option)
        self._option_items.append(new_option)
        idx = len(self._option_items) - 1
        # Add selections if the batch was inpainted:
        if self._session.current.edit_mode == EDIT_MODE_INPAINT:
            self._add_option_selection_outline(idx)
        assert len(self._outlines) == len(self._option_items) - 1
        self._outlines.append(Outline(scene, self._view))
        self._outlines[idx].outlined_region = self._option_items[idx].bounds

    def add_image_option(self, image: QImage, idx: int) -> None:
        """Add an image to the list of generated image options."""
        if not self._session.accepting_results:
            # A re-opened batch has no placeholders, so this is a late result from an earlier run.
            logger.info(f'Ignored image option {idx}: the batch showing was re-opened')
            return
        if not 0 <= idx < len(self._option_items):
            raise IndexError(f'invalid index {idx}, max is {len(self._option_items)}')
        idx += 1  # Original image gets index zero
        assert len(self._session.current.option_images) == len(self._option_items)
        self._session.add_image(image, idx - 1)
        if idx == len(self._option_items):
            self._add_option_item(self._new_option_item(image, idx))
        else:
            self._option_items[idx].set_image(image, *self._option_layers(image, idx))
            self._outlines[idx].outlined_region = self._option_items[idx].bounds
        self._apply_ideal_image_arrangement()
        self._update_controls()

    def toggle_zoom(self, zoom_index: Optional[int] = None, debounce: bool = False) -> None:
        """Toggle between the single view of the focused option and the grid of all of them.

        With `debounce`, a return to the grid soon after the last step is ignored, so a held key or a scroll gesture
        doesn't undo the step it made.
        """
        if zoom_index is not None:
            self._zoom_index = zoom_index
        if self._zoomed_in and debounce and not self._scroll_debounce_finished():
            return
        self._zoomed_in = not self._zoomed_in
        if self._zoomed_in:
            self._zoom_to_option(self._zoom_index, True)
        else:
            self._set_comparing(False)
            self._view.reset_scale()
            self._clear_manual_view()
            for option in self._option_items:
                option.setOpacity(1.0)
        self.resizeEvent(None)
        self._update_controls()

    def _view_mode_changed(self, value: str) -> None:
        if (value == VIEW_SINGLE) != self._zoomed_in:
            self.toggle_zoom()

    def zoom_to_changes(self, should_zoom: bool) -> None:
        """Zoom in to the updated area when inpainting small sections."""
        self._zoom_to_changes = should_zoom
        self._clear_manual_view()
        if self._zoom_to_changes:
            if not self._zoomed_in:
                self.toggle_zoom()
            self._zoom_to_option(self._zoom_index, True)
        elif self._zoomed_in:
            self._zoom_to_option(self._zoom_index, True)

    def set_selection_outline_visibility(self, show_selections: bool) -> None:
        """Set whether selection outlines are drawn."""
        for selection_outline in self._selections:
            selection_outline.setVisible(show_selections)

    def _set_full_resolution(self, _full_resolution: bool) -> None:
        """Shows the overlays `AppConfig.SHOW_OPTIONS_FULL_RESOLUTION` picks. Item sizes don't change."""
        for item in self._option_items:
            item.refresh_pixmap()

    def resizeEvent(self, unused_event: Optional[QResizeEvent]):
        """Recalculate all bounds on resize and update view scale."""
        self._apply_ideal_image_arrangement()
        if self._zoomed_in:
            self._zoom_to_option(self._zoom_index, True)
        self._fit_bars()

    def _update_overlay(self) -> None:
        """Passes the focus, hover, compare and loading state to the view's overlays."""
        count = len(self._option_items)
        ready = [self._is_ready(i) for i in range(count)]
        # A placeholder generates while its backend batch is the first one with unfilled options:
        variation = self._session.current.variation
        batch_size = max(self._cache().get(Cache.BATCH_SIZE) if variation is None else variation.images_per_value, 1)
        first = self._session.current.first_generated_index
        waiting = [i for i in range(first, count) if not ready[i]]
        running = bool(waiting) and self._generating() and not self._session.stopped
        running_batch = (waiting[0] - first) // batch_size if running else None
        generating = [not ready[i] and i >= first and (i - first) // batch_size == running_batch
                      for i in range(count)]
        compare_key = key_hint_text(self._key_config().get(KeyConfig.COMPARE_ORIGINAL_MODIFIER))
        self._view.set_overlay_state(OverlayState(focus_index=self._zoom_index, single_view=self._zoomed_in,
                                                  hover_index=self._hover_index, comparing=self._comparing,
                                                  ready=ready, generating=generating, compare_key=compare_key,
                                                  loading_design=self._loading_design,
                                                  loading_phase=self._loading_phase,
                                                  reference_count=self._session.current.reference_count,
                                                  margin_fraction=IMAGE_MARGIN_FRACTION))

    def _set_loading_phase(self, phase: float) -> None:
        if phase < self._loading_phase:
            self._loading_design.next_loop()
        self._loading_phase = phase
        self._update_overlay()

    def _set_comparing(self, comparing: bool) -> None:
        """Shows or hides the original in place of the focused option. Only the single view compares."""
        comparing = comparing and self._zoomed_in and 0 < self._zoom_index < len(self._option_items)
        if comparing == self._comparing and not comparing:
            return
        self._comparing = comparing
        if comparing:
            focused = self._option_items[self._zoom_index]
            original = self._option_items[0]
            self._compare_item.setPixmap(original.pixmap())
            self._compare_item.setPos(focused.pos())
            self._compare_item.setZValue(focused.zValue() + 0.5)
        self._compare_item.setVisible(comparing)
        self._update_overlay()

    def _show_context_menu(self, idx: int, pos: QPoint) -> None:
        menu = QMenu()
        menu.setTitle(self._option_label(idx))

        def _add_action(name: str, action_callback: Callable[..., None]) -> QAction:
            action = menu.addAction(name)
            assert action is not None
            action.triggered.connect(action_callback)
            return action
        _add_action(MENU_ACTION_SELECT, lambda: self._select_option_and_close(idx))
        _add_action(MENU_ACTION_SAVE_TO_FILE, lambda: self._save_to_file(idx))
        _add_action(MENU_ACTION_SEND_TO_NEW_LAYER, lambda: self._send_to_new_layer(idx))
        menu.exec(self.mapToGlobal(pos))

    def _save_to_file(self, idx: int) -> None:
        """Asks for a path and saves an option there, at its largest resolution."""
        if not self._is_ready(idx):
            return
        self.setUpdatesEnabled(False)
        save_path = open_image_file(self, SAVE_IMAGE_MODE)
        self.setUpdatesEnabled(True)
        if save_path is not None:
            self._session.save_to_file(idx, save_path)
            self._toast_message = ToastMessageItem(TOAST_MESSAGE_SAVED.format(image_path=save_path), self._view)
        else:
            self._toast_message = ToastMessageItem(TOAST_MESSAGE_SAVE_CANCELED, self._view)

    def _send_to_new_layer(self, idx: int) -> None:
        """Copies an option into a new layer, and keeps the selector open."""
        if not self._is_ready(idx):
            return
        new_layer = self._session.send_to_new_layer(idx, self._option_items[idx].text)
        self._toast_message = ToastMessageItem(TOAST_MESSAGE_LAYER_CREATED.format(layer_name=new_layer.name),
                                               self._view)

    def _compare_key_event(self, event: QKeyEvent) -> None:
        """Starts or stops comparing as the compare modifier is pressed or released."""
        modifier = self._key_config().get_modifier(KeyConfig.COMPARE_ORIGINAL_MODIFIER)
        modifiers = modifier if isinstance(modifier, list) else [modifier]
        keys = [_MODIFIER_KEYS[mod] for mod in modifiers if mod in _MODIFIER_KEYS]
        if event.key() in keys:
            self._set_comparing(event.type() == QEvent.Type.KeyPress)
        elif event.type() == QEvent.Type.KeyPress:
            self._set_comparing(self._key_config().modifier_held(KeyConfig.COMPARE_ORIGINAL_MODIFIER,
                                                                 held_modifiers=event.modifiers()))

    def _type_digit(self, digit: int) -> bool:
        """Focuses the option numbered by the digits typed so far, and returns whether the digit was used.

        Each digit focuses its option right away. A digit extends the typed number when the result still names an
        option, so 1 then 2 focuses option 12. Otherwise it starts a new number, as does any digit typed after a
        `TYPED_NUMBER_TIMEOUT_MS` pause.
        """
        number = int(self._typed_number + str(digit)) if self._typed_number != '' else digit
        if number >= len(self._option_items):
            number = digit
        if number >= len(self._option_items):
            self._clear_typed_number()
            return False
        self._typed_number = str(number)
        self._typed_number_timer.start()
        self._zoom_to_option(number, True)
        return True

    def _clear_typed_number(self) -> None:
        """Makes the next digit key start a new option number."""
        self._typed_number = ''
        self._typed_number_timer.stop()

    def _option_at(self, view_pos: QPoint) -> Optional[int]:
        scene_pos = self._view.widget_point_to_scene(view_pos).toPoint()
        for i, option in enumerate(self._option_items):
            if option.bounds.contains(scene_pos):
                return i
        return None

    def _register_key_claim(self, hotkey_filter: HotkeyFilter) -> None:
        """Keeps digits, Esc and Enter/Return, with any modifiers, from bindings while the selector is visible, so
        `eventFilter` gets them. The claim holds the selector weakly, and goes away with it."""
        selector_ref = ref(self)

        def _claims(event: QKeyEvent) -> bool:
            selector = selector_ref()
            if selector is None or not selector.isVisible():
                return False
            return (event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Enter, Qt.Key.Key_Return)
                    or _typed_digit(event) is not None)
        claim_id = f'GeneratedImageSelector_{id(self)}_keys'
        hotkey_filter.register_key_claim(claim_id, _claims)
        self.destroyed.connect(lambda: hotkey_filter.remove_keybinding(claim_id))

    def eventFilter(self, source: Optional[QObject], event: Optional[QEvent]):
        """Use horizontal scroll to move through selections, select items when clicked."""
        assert event is not None
        if event.type() == QEvent.Type.Wheel:
            if source is not self._view:
                # The view already handled this event. An ignored wheel event bubbles up to the main window,
                # which installs this same filter; without this check it would step a second time.
                return False
            event = cast(QWheelEvent, event)
            if event.angleDelta().x() > 0:
                self._zoom_next()
            elif event.angleDelta().x() < 0:
                self._zoom_prev()
            return event.angleDelta().x() != 0
        if event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.FocusOut):
            self._set_comparing(False)
            return False
        if event.type() == QEvent.Type.KeyRelease:
            self._compare_key_event(cast(QKeyEvent, event))
            return False
        if event.type() == QEvent.Type.KeyPress:
            event = cast(QKeyEvent, event)
            self._compare_key_event(event)
            if event.key() == Qt.Key.Key_Escape:
                if self._zoomed_in:
                    self.toggle_zoom()
                else:
                    self._close()
            elif event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                if self._is_ready(self._zoom_index):
                    self._select_option_and_close(self._zoom_index)
            else:
                digit = _typed_digit(event)
                if digit is not None:
                    return self._type_digit(digit)
                if event.key() not in _MODIFIER_KEYS.values():
                    self._clear_typed_number()
                return False
            return True
        if event.type() == QEvent.Type.MouseButtonPress:
            event = cast(QMouseEvent, event)
            view_pos = self._view.mapFromGlobal(event.globalPosition()).toPoint()
            self._view.set_cursor_pos(view_pos)
            # The main window also installs this filter, and gets the presses that the bars and filmstrip leave
            # unhandled. Only a press on the view selects an option.
            if source is not self._view:
                return False
            if self._view.pan_key_held:
                return False  # A click with the pan key held is for panning, don't select options
            if event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                return False
            idx = self._option_at(view_pos)
            if idx is not None and self._is_ready(idx):
                if event.button() == Qt.MouseButton.LeftButton:
                    self._select_option_and_close(idx)
                elif event.button() == Qt.MouseButton.RightButton:
                    self._show_context_menu(idx, event.pos())
                event.accept()
        if event.type() in (QEvent.Type.Enter, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            event = cast(QSinglePointEvent, event)
            view_pos = self._view.mapFromGlobal(event.globalPosition()).toPoint()
            self._view.set_cursor_pos(view_pos)
            if source == self._view:
                self._set_hover_index(self._option_at(view_pos))
            return False
        if event.type() == QEvent.Type.Leave:
            self._view.set_cursor_pos(None)
            if source == self._view:
                self._set_hover_index(None)
        return False

    def _set_hover_index(self, idx: Optional[int]) -> None:
        if idx != self._hover_index:
            self._hover_index = idx
            self._update_overlay()

    def _view_center(self) -> QPointF:
        """Returns the scene point at the center of the view."""
        return self._view.widget_point_to_scene(self._view.rect().center())

    def _capture_manual_view(self) -> None:
        """Adds the pan and zoom the user made since the option showing was displayed to the manual view.

        Read from where the view is shown. Only the change from the view as last read back is added, because the
        view places content in whole widget pixels, so an absolute reading differs from the value applied. Re-deriving
        the manual view from absolute readings would compound that error on every step.
        """
        if self._applied_center is None or self._applied_scale <= 0:
            return
        self._option_pos_offset += self._view_center() - self._applied_center
        self._option_scale_ratio *= self._view.scene_scale / self._applied_scale

    def _clear_manual_view(self) -> None:
        """Discards the manual pan and zoom, which are only meaningful in the frame they were made in."""
        self._option_pos_offset = QPointF(0.0, 0.0)
        self._option_scale_ratio = 1.0
        self._applied_center = None
        self._applied_scale = 0.0

    def _warn_if_blocked(self, outcome: ApplyOutcome, requested_layer: Layer, new_layer_name: str) -> None:
        """Warns that an option went to a new layer because `requested_layer` couldn't take it."""
        if outcome.result is ApplyResult.APPLIED:
            return
        warning_message = {ApplyResult.BLOCKED_NOT_IMAGE_LAYER: WARNING_MESSAGE_1_NOT_IMAGE,
                           ApplyResult.BLOCKED_LOCKED: WARNING_MESSAGE_1_LAYER_LOCKED,
                           ApplyResult.BLOCKED_HIDDEN: WARNING_MESSAGE_1_LAYER_HIDDEN,
                           ApplyResult.NEEDS_TOP_LAYER_BLENDING: WARNING_MESSAGE_1_LAYER_BLENDING,
                           ApplyResult.NEEDS_TOP_LAYER_COVERED: WARNING_MESSAGE_1_LAYER_COVERED}[outcome.result]
        warning_message += rich_text_format(WARNING_MESSAGE_2_CREATED_NEW, new_layer_name=new_layer_name)
        show_warning_dialog(None, WARNING_TITLE_INSERT_FAILED.format(layer_name=requested_layer.name),
                            warning_message, AppConfig.WARN_WHEN_LOCK_FORCES_LAYER_CREATE,
                            self._app_config())

    def _select_option_and_close(self, option_index: int) -> None:
        """Insert the selection and close this selector. A generation still running stops first."""
        self._session.stop()
        requested_layer = self._image_stack.active_layer
        new_layer_name = self._option_items[option_index].text
        outcome = self._session.choose(option_index, new_layer_name)
        if outcome is not None:
            self._warn_if_blocked(outcome, requested_layer, new_layer_name)
        self._close_and_archive()

    def _scroll_debounce_finished(self) -> bool:
        ms_time = time.time() * 1000
        if ms_time > self._last_scroll_time + SCROLL_DEBOUNCE_MS:
            self._last_scroll_time = ms_time
            return True
        return False

    def _zoom_to_option(self, option_index: Optional[int] = None, ignore_debounce: bool = False) -> None:
        assert_valid_index(option_index, self._option_items)
        if not ignore_debounce and not self._scroll_debounce_finished():
            return
        if not self._zoomed_in:
            self._zoomed_in = True
        if option_index is not None:
            self._zoom_index = option_index
        self._capture_manual_view()
        if self._zoom_to_changes and self._change_bounds is not None:
            bounds = self._change_bounds.translated(self._option_items[self._zoom_index].bounds.topLeft())
        else:
            bounds = self._option_items[self._zoom_index].bounds
        self._view.zoom_to_bounds(bounds)
        self._base_option_offset = self._view.offset
        self._base_option_scale = self._view.scene_scale
        self._view.offset = self._base_option_offset + self._option_pos_offset
        self._view.scale_without_fixed_scene_point(self._base_option_scale * self._option_scale_ratio)
        if not self._view.visible_scene_bounds.intersects(QRectF(bounds)):
            # The carried-over pan/zoom leaves the new option entirely off-screen: discard it instead.
            self._clear_manual_view()
            self._view.offset = self._base_option_offset
            self._view.scale_without_fixed_scene_point(self._base_option_scale)
        self._applied_center = self._view_center()
        self._applied_scale = self._view.scene_scale
        for i, option in enumerate(self._option_items):
            option.setOpacity(1.0 if not self._zoomed_in or i == self._zoom_index else 0.5)
        # A held compare modifier keeps comparing on the newly focused option:
        self._set_comparing(self._key_config().modifier_held(KeyConfig.COMPARE_ORIGINAL_MODIFIER))
        self._update_controls()

    def _zoom_prev(self):
        idx = len(self._option_items) - 1 if self._zoom_index <= 0 else self._zoom_index - 1
        self._zoom_to_option(idx)

    def _zoom_next(self):
        idx = 0 if self._zoom_index >= len(self._option_items) - 1 else self._zoom_index + 1
        self._zoom_to_option(idx)

    def _apply_ideal_image_arrangement(self) -> None:
        """Arranges the options in the grid whose rows and columns make the images largest on screen.

        The bottom row's captions sit under the images, so the layout reserves `GRID_CAPTION_RESERVE` viewport pixels
        below the grid. Margins between images are in scene units, and the reserve is in viewport pixels, so the
        scale each grid shape allows is solved for, not assumed.
        """
        if len(self._option_items) == 0:
            return
        border = self._view.border_size
        avail_width = max(self._view.width() - border * 2, 1)
        avail_height = max(self._view.height() - border * 2, 1)
        # All options should have matching sizes:
        image_size = self._option_items[0].size
        option_count = len(self._option_items)
        image_margin = int(min(image_size.width(), image_size.height()) * IMAGE_MARGIN_FRACTION)

        def grid_size(rows: int) -> QSizeF:
            columns = math.ceil(option_count / rows)
            return QSizeF(columns * (image_size.width() + image_margin) - image_margin + VIEW_MARGIN * 2,
                          rows * (image_size.height() + image_margin) - image_margin + VIEW_MARGIN * 2)

        def scale_for_rows(rows: int) -> float:
            """Returns the viewport scale at which a grid of this many rows and its caption reserve fit."""
            size = grid_size(rows)
            return min(avail_width / size.width(), (avail_height - GRID_CAPTION_RESERVE) / size.height())

        num_rows = max(range(1, option_count + 1), key=scale_for_rows)
        num_columns = math.ceil(option_count / num_rows)
        scale = max(scale_for_rows(num_rows), 0.01)
        grid = grid_size(num_rows)
        reserve = GRID_CAPTION_RESERVE / scale
        # The scene matches the view's aspect ratio, so the view's fit scales it by exactly `scale`:
        scene_size = QSizeF(max(grid.width(), math.ceil(avail_width / scale)),
                            max(grid.height() + reserve, math.ceil(avail_height / scale)))
        scene_x0 = VIEW_MARGIN + int((scene_size.width() - grid.width()) / 2)
        scene_y0 = VIEW_MARGIN + int((scene_size.height() - grid.height() - reserve) / 2)

        self._view.content_size = scene_size.toSize()
        for idx in range(option_count):
            row = idx // num_columns
            col = idx % num_columns
            x = scene_x0 + (image_size.width() + image_margin) * col
            y = scene_y0 + (image_size.height() + image_margin) * row
            self._option_items[idx].setPos(x, y)
            self._outlines[idx].outlined_region = self._option_items[idx].bounds
            if len(self._selections) > idx:
                selection = self._selections[idx]
                item = self._option_items[idx]
                selection.setZValue(item.zValue() + 1)
                selection.setScale(1.0)
                selection.move_to(item.pos())
        if self._comparing:
            self._compare_item.setPos(self._option_items[self._zoom_index].pos())
