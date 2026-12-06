"""One batch of generated image options, with the generation context needed to apply or re-open them later.

Options are applied with the batch's own mask, generation area and edit mode, so changing the selection or edit
mode after generating doesn't change what an option inserts.
"""
from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt, QPoint, QRect, QSize
from PySide6.QtGui import QImage, QPainter, QTransform

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.variation_sweep import SweepValue, VariationSweep
from intrapaint.image.layers.image_stack_queries import selection_gen_area
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.util.shared_constants import EDIT_MODE_INPAINT
from intrapaint.util.visual.geometry_utils import map_rect_precise
from intrapaint.util.visual.pil_image_utils import pil_image_scaling


@dataclass(frozen=True)
class FullResolutionFrame:
    """The part of the generation area a limited-context inpaint generates, and the size it generates it at.

    `bounds` is relative to the generation area. The generator scales the context crop to `size`, so a full-resolution
    view draws that many pixels into `bounds`, and saving an option saves just that part.
    """
    bounds: QRect
    size: QSize

    def source_bounds(self, image: QImage, area_size: QSize) -> QRect:
        """Returns `bounds` scaled into `image`, an image of the whole generation area of `area_size`."""
        if image.size() == area_size:
            return QRect(self.bounds)
        transform = QTransform.fromScale(image.width() / area_size.width(), image.height() / area_size.height())
        return map_rect_precise(self.bounds, transform).toAlignedRect().intersected(image.rect())


def generation_area_size_image(cache: Cache, app_config: AppConfig, image: QImage) -> QImage:
    """Returns `image` at `Cache.EDIT_SIZE`, the resolution generated content is applied at."""
    return pil_image_scaling(app_config, image, cache.get(Cache.EDIT_SIZE))


def full_size_image(cache: Cache, app_config: AppConfig, image: QImage,
                    frame: Optional[FullResolutionFrame] = None) -> QImage:
    """Returns the largest version of an option, built from `image`, an image of the whole generation area.

    With a `frame`, returns the frame's part of `image` at the frame's size. Otherwise returns `image` itself, or
    `image` scaled up to `Cache.GENERATION_SIZE` when it is at `Cache.EDIT_SIZE`.
    """
    if frame is not None:
        area = image.copy(frame.source_bounds(image, cache.get(Cache.EDIT_SIZE)))
        return area if area.size() == frame.size else pil_image_scaling(app_config, area, frame.size)
    if image.size() == cache.get(Cache.EDIT_SIZE):
        return pil_image_scaling(app_config, image, cache.get(Cache.GENERATION_SIZE))
    return image


def framed_full_image(app_config: AppConfig, full_crop: QImage, frame: FullResolutionFrame) -> QImage:
    """Returns a generator's full-resolution crop at `frame.size`, so it lines up with the frame's other options."""
    return full_crop if full_crop.size() == frame.size else pil_image_scaling(app_config, full_crop, frame.size)


def clip_to_mask(image: QImage, mask: QImage) -> QImage:
    """Returns a copy of `image` keeping only the pixels `mask` covers, with `mask` scaled to fit by nearest neighbour.

    This is the clip applying an inpainted option uses, so previews built from it show what applying draws.
    """
    # Painting detaches the converted image, so `image` is unchanged even when it already has this format:
    clipped = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(clipped)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    painter.drawImage(QRect(QPoint(), clipped.size()), mask)
    painter.end()
    return clipped


class GeneratedImageBatch:
    """The options from one generation, captured against the image state at the time it started.

    `option_images` holds the reference images first, then the generated options or `loading_image` placeholders
    from `first_generated_index` on. Index 0 is the no-op choice: the original content on a fresh batch, and the
    canvas content at the time of re-opening on a re-opened one (`set_current_image`). A re-opened batch keeps the
    generation-time content as `original_image`, at index 1, and choosing it writes it back like a generated option.
    Like generated options, the original is a composite of the visible layers, so choosing it bakes other visible
    layers' content inside the area into the target layer.

    `variation` is the test variations run the batch came from, or None for normal generation, and `option_values`
    holds each generated option's swept value by option index. Both stay with the batch when it is re-opened.

    Each patch goes over `original_image`, the content the generation started from, clipped by `mask_image`.

    `edit_mode` is the untranslated value `Cache.EDIT_MODE` holds. `mask_image` is the generator's paste
    mask when one is given, and the selection mask otherwise. `change_bounds` is relative to the generation area, or
    None when the whole area changed.
    """

    def __init__(self, image_stack: ImageStack, cache: Cache, app_config: AppConfig,
                 paste_mask: Optional[QImage] = None, variation: Optional[VariationSweep] = None) -> None:
        self._cache = cache
        self._app_config = app_config
        self.option_images: list[QImage] = [image_stack.qimage_generation_area_content()]
        self._has_current_image = False
        # Inpainting results as patches over the image sent to the backend, by option index. See `make_result_patch`:
        self.patches: dict[int, QImage] = {}
        self.variation = variation
        self.option_values: dict[int, SweepValue] = {}
        # Limited-context results as generated, before scaling to fit the crop, by option index. See `full_frame`:
        self.full_crops: dict[int, QImage] = {}
        self.generation_area = image_stack.generation_area
        self.selection_polys = image_stack.selection_layer.outline
        self.mask_image = paste_mask if paste_mask is not None else image_stack.selection_layer.mask_image
        self.edit_mode = cache.get(Cache.EDIT_MODE)
        change_bounds = selection_gen_area(image_stack, True)
        if change_bounds is None or change_bounds == self.generation_area:
            # The whole generation area changed, so "zoom to changes" has nothing smaller to zoom to.
            self.change_bounds: Optional[QRect] = None
        else:
            # Relative to the generation area, the coordinate space of the option images:
            self.change_bounds = change_bounds.translated(-self.generation_area.x(), -self.generation_area.y())
        self.full_frame = self._limited_context_frame(image_stack)

        # The selection screen draws the loading state over this blank stand-in:
        self.loading_image = QImage(self.generation_area.size(), QImage.Format.Format_ARGB32_Premultiplied)
        self.loading_image.fill(Qt.GlobalColor.black)

    def _limited_context_frame(self, image_stack: ImageStack) -> Optional[FullResolutionFrame]:
        """Returns the inpaint context crop as a frame, or None when the whole generation area is generated.

        Matches the crop `SDGenerator._inpaint_gen_area_crop_bounds` sends, which generators scale to
        `Cache.GENERATION_SIZE`.
        """
        cache = self._cache
        if self.edit_mode != EDIT_MODE_INPAINT or not cache.limited_context_in_effect():
            return None
        crop = selection_gen_area(image_stack)
        if crop is None or crop.size() == self.generation_area.size():
            return None
        return FullResolutionFrame(crop.translated(-self.generation_area.x(), -self.generation_area.y()),
                                   cache.get(Cache.GENERATION_SIZE))

    @property
    def original_image(self) -> QImage:
        """The content of the generation area when the batch started."""
        return self.option_images[self.reference_count - 1]

    @property
    def current_image(self) -> Optional[QImage]:
        """The canvas content captured when the batch was re-opened, or None on a fresh batch."""
        return self.option_images[0] if self._has_current_image else None

    @property
    def reference_count(self) -> int:
        """The number of leading entries of `option_images` that are not generated options."""
        return 2 if self._has_current_image else 1

    @property
    def first_generated_index(self) -> int:
        """The index in `option_images` of the first generated option or placeholder."""
        return self.reference_count

    def set_current_image(self, image: Optional[QImage]) -> None:
        """Sets the canvas content offered as the no-op choice, replacing any earlier one.

        The original stays put. None, or an image equal to the original, leaves the batch without a current-content
        entry. Indices of generated options, and their patches and full crops, shift with the entry.
        """
        if image is not None and image == self.original_image:
            image = None
        if image is None:
            if self._has_current_image:
                del self.option_images[0]
                self._has_current_image = False
                self._shift_option_entries(-1)
        elif self._has_current_image:
            self.option_images[0] = image
        else:
            self.option_images.insert(0, image)
            self._has_current_image = True
            self._shift_option_entries(1)

    def _shift_option_entries(self, offset: int) -> None:
        """Moves every option's patch, swept value and full crop `offset` places, as when the current-content entry
        comes or goes."""
        self.patches = {i + offset: patch for i, patch in self.patches.items()}
        self.option_values = {i + offset: value for i, value in self.option_values.items()}
        self.full_crops = {i + offset: crop for i, crop in self.full_crops.items()}

    def edit_image(self, option_index: int) -> QImage:
        """Returns what applying option `option_index` draws, at the resolution it is applied at: the option's patch
        if it has one, and the option image otherwise."""
        patch = self.patches.get(option_index)
        if patch is not None:
            return generation_area_size_image(self._cache, self._app_config, patch)
        return generation_area_size_image(self._cache, self._app_config, self.option_images[option_index])

    def clipped_patch(self, option_index: int) -> Optional[QImage]:
        """Returns option `option_index`'s patch clipped by `mask_image`, at the patch's size, or None without a
        patch."""
        patch = self.patches.get(option_index)
        return None if patch is None else clip_to_mask(patch, self.mask_image)

    def clipped_full_crop(self, option_index: int) -> Optional[QImage]:
        """Returns the generator's crop of option `option_index` at `full_frame.size`, clipped by the frame's part of
        `mask_image`, or None without a frame or crop.

        The mask is scaled up by nearest neighbour, so the clip has the pixel boundary applying the option uses. The
        clip is needed because the whole crop differs from the source, not just its masked part.
        """
        full_crop = self.full_crops.get(option_index)
        frame = self.full_frame
        if full_crop is None or frame is None:
            return None
        mask_bounds = frame.source_bounds(self.mask_image, self.generation_area.size())
        mask = self.mask_image.copy(mask_bounds).scaled(frame.size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                         Qt.TransformationMode.FastTransformation)
        return clip_to_mask(framed_full_image(self._app_config, full_crop, frame), mask)

    def full_image(self, option_index: int) -> QImage:
        """Returns option `option_index` at the largest resolution available, as saved to a file.

        With a `full_frame`, that is the frame's part of the option: the generator's crop when it reported one.
        """
        full_crop = self.full_crops.get(option_index)
        if full_crop is not None and self.full_frame is not None:
            return framed_full_image(self._app_config, full_crop, self.full_frame)
        return full_size_image(self._cache, self._app_config, self.option_images[option_index], self.full_frame)

    def has_results(self) -> bool:
        """Returns whether at least one generated image has replaced its loading placeholder."""
        return any(image is not self.loading_image for image in self.option_images[self.first_generated_index:])

    def discard_placeholders(self) -> list[int]:
        """Removes loading placeholders from `option_images`, returning the indices of the images that remain."""
        kept = [i for i, image in enumerate(self.option_images)
                if i < self.reference_count or image is not self.loading_image]
        self.option_images = [self.option_images[i] for i in kept]
        self.patches = {new: self.patches[old] for new, old in enumerate(kept) if old in self.patches}
        self.option_values = {new: self.option_values[old] for new, old in enumerate(kept) if old in self.option_values}
        self.full_crops = {new: self.full_crops[old] for new, old in enumerate(kept) if old in self.full_crops}
        return kept
