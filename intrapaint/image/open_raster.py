"""Provides compatibility between the OpenRaster file format and ImageStack object data.

Open Raster specification:
https://www.openraster.org/baseline/file-layout-spec.html

XML file spec:
https://invent.kde.org/documentation/openraster-org/-/blob/master/openraster-standard/schema.rnc

Data from other programs that IntraPaint doesn't model (unknown attributes, elements, composite ops and archive files)
is carried through a load and save by `intrapaint/image/ora_foreign_data.py`'s records. `stack.xml` is parsed with
ElementTree, which doesn't fetch external entities or DTDs, and foreign XML is copied back without being evaluated.
"""
import copy
import io
import logging
import os.path
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Any, Callable
from xml.etree.ElementTree import ElementTree, Element, iterparse, register_namespace

from PySide6.QtCore import QSize
from PySide6.QtGui import QTransform, QImage, QFontInfo

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.image_metadata import ImageMetadata
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.image_stack import ImageStack
from intrapaint.image.layers.layer import Layer
from intrapaint.image.layers.layer_group import LayerGroup
from intrapaint.image.layers.transform_layer import TransformLayer
from intrapaint.image.layers.non_destructive_layer import NonDestructiveLayer
from intrapaint.image.layers.text_layer import TextLayer, ORA_TEXT_DATA_TAG
from intrapaint.image.ora_extensions import (OraWriteContext, OraReadContext, layer_loaders, document_extensions,
                                      register_layer_loader, EXTENSION_ELEMENT, EXTENSION_TAG_NAME,
                                      EXTENSION_DIRECTORY, METADATA_EXTENSION_NAME, safe_relative_path,
                                      XML_FILE_NAME, EXTENDED_DATA_XML_FILE_NAME, STACK_ELEMENT,
                                      MERGED_IMAGE_FILE_NAME)
from intrapaint.image.ora_foreign_data import (OraArchiveFile, OraForeignDocumentData, OraForeignLayerData,
                                        pixel_fingerprint)
from intrapaint.image.ora_metadata import (XMP_ARCHIVE_PATH, metadata_archive_files, metadata_extension_payload,
                                           encode_dpi, decode_dpi, read_metadata, METADATA_TAG, IMAGE_TAG_XRES,
                                           IMAGE_TAG_YRES)
from intrapaint.image.text_rect import TextRect
from intrapaint.util.visual.geometry_utils import get_scaled_placement
from intrapaint.util.visual.image_utils import read_qimage
from intrapaint.util.visual.text_drawing_utils import font_family_installed

logger = logging.getLogger(__name__)

# Zipped file directory structure:
ORA_FILE_EXTENSION = '.ora'
MIMETYPE_FILE_NAME = 'mimetype'
MIMETYPE_FILE_CONTENT = 'image/openraster'
DATA_DIRECTORY_NAME = 'data'
THUMBNAIL_DIRECTORY_NAME = 'Thumbnails'
THUMBNAIL_FILE_NAME = 'thumbnail.png'

BOOLEAN_TRUE_STR = 'true'
# BOOLEAN_FALSE_STR = 'false'

# XML tags and constants:
ORA_SPEC_VERSION = '0.0.3'

# Dict keys used before converting to xml:
DICT_ELEMENT_NAME = 'ELEMENT'
DICT_NESTED_CONTENT_NAME = 'NESTED'
DICT_FOREIGN_ELEMENTS_NAME = 'FOREIGN_ELEMENTS'

# image XML element tags:
IMAGE_ELEMENT = 'image'
IMAGE_TAG_VERSION = 'version'
IMAGE_TAG_WIDTH = 'w'  # int
IMAGE_TAG_HEIGHT = 'h'  # int
IMAGE_TAG_NAME = 'name'  # str

# layerCommonAttributes XML tags:
ATTR_TAG_NAME = 'name'  # str, optional
ATTR_TAG_COMPOSITE = 'composite-op'  # str, optional
ATTR_TAG_OPACITY = 'opacity'  # str, optional
ATTR_TAG_VISIBILITY = 'visibility'  # str, optional
ATTR_TAG_EDIT_LOCKED = 'edit-locked'  # str, optional (official format extension)
ATTR_TAG_SELECTED = 'selected'  # str, optional (official format extension)
# valid visibility strings:
ATTR_VISIBLE = 'visible'
ATTR_HIDDEN = 'hidden'

# positionAttributes XML tags:
ATTR_TAG_X_POS = 'x'  # int, optional
ATTR_TAG_Y_POS = 'y'  # int, optional

# stack XML element tags:
STACK_TAG_ISOLATION = 'isolation'  # str
# valid isolation strings:
ISOLATION_AUTO = 'auto'
ISOLATION_ISOLATE = 'isolate'
# Also: anything within layerCommonAttributes, positionAttributes

# layer XML element tags
LAYER_ELEMENT = 'layer'
LAYER_TAG_SRC = 'src'  # str
# Also: anything within layerCommonAttributes, positionAttributes

# IntraPaint extensions to the format:

# Extended transformation support:
# Layer and stack elements may include 'transform' tag, a comma-separated list of floating-point matrix elements. If the
# transform tag is provided, a second src_untransformed image tag should be included, pointing to another copy of the
# layer image where those transformations have not been applied. When loading an image with a transform tag, the usual
# position tags can be ignored.
TRANSFORM_TAG = 'transformation'
TRANSFORM_SRC_TAG = 'src_untransformed'
ATTR_TAG_ALPHA_LOCKED = 'alpha-locked'  # str, optional
# Key under which the reader keeps a layer entry's remaining attributes, for layer extension loaders:
EXTENSION_ATTRIBUTES = 'extension_attributes'

# Layer and document extensions (see intrapaint/image/ora_extensions.py):
# A non-destructive layer's stack.xml entry and PNG are written as for any image layer, so other editors see the
# rendered layer. Its extended data entry also holds the attributes from `NonDestructiveLayer.ora_extension_data`, and
# the loader registered for one of those attributes rebuilds the layer. Entries no loader claims load as image layers.
# Document-level data is stored in `<extension name="...">` children of the extended data root.
#
# Text layers store their `TextRect.serialize()` JSON under this attribute. If it can't be parsed, the layer loads as
# an image layer. So does a layer whose font is missing, unless `read_ora_image`'s handler chooses the fallback font.
TEXT_DATA_TAG = ORA_TEXT_DATA_TAG
# Attributes written by this module, which layer extensions can't use:
RESERVED_EXTENDED_TAGS = frozenset({LAYER_TAG_SRC, TRANSFORM_TAG, TRANSFORM_SRC_TAG, ATTR_TAG_ALPHA_LOCKED})

# Attributes IntraPaint reads on each element. Any other attribute is foreign data, kept by `OraForeignLayerData`:
IMAGE_KNOWN_ATTRIBUTES = frozenset({IMAGE_TAG_VERSION, IMAGE_TAG_WIDTH, IMAGE_TAG_HEIGHT, IMAGE_TAG_NAME,
                                    IMAGE_TAG_XRES, IMAGE_TAG_YRES})
_COMMON_KNOWN_ATTRIBUTES = frozenset({ATTR_TAG_NAME, ATTR_TAG_COMPOSITE, ATTR_TAG_OPACITY, ATTR_TAG_VISIBILITY,
                                      ATTR_TAG_EDIT_LOCKED, ATTR_TAG_SELECTED})
STACK_KNOWN_ATTRIBUTES = _COMMON_KNOWN_ATTRIBUTES | {STACK_TAG_ISOLATION}
LAYER_KNOWN_ATTRIBUTES = _COMMON_KNOWN_ATTRIBUTES | {ATTR_TAG_X_POS, ATTR_TAG_Y_POS, LAYER_TAG_SRC}

# Archive members IntraPaint rebuilds on every save, which are never kept as foreign files. 'mergedimage' is the merged
# image's name in files from IntraPaint v1.4.0 and earlier. Another program's XMP packet loads into the metadata.
_REBUILT_ARCHIVE_FILES = frozenset({MIMETYPE_FILE_NAME, XML_FILE_NAME, EXTENDED_DATA_XML_FILE_NAME,
                                    MERGED_IMAGE_FILE_NAME, 'mergedimage', 'mergedimage.png',
                                    f'{THUMBNAIL_DIRECTORY_NAME}/{THUMBNAIL_FILE_NAME}', XMP_ARCHIVE_PATH})
_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'

# `OraSnapshot.layer_image_owners` roles: a layer's flattened image, and its untransformed image when it has one.
LAYER_IMAGE_FLATTENED = 'flattened'
LAYER_IMAGE_UNTRANSFORMED = 'untransformed'

# Layer names become part of the layer's in-archive file name, so characters outside this set are replaced:
_FILE_NAME_UNSAFE_CHARS = re.compile(r'[^\w .-]')
_MAX_FILE_NAME_LENGTH = 50


def _archive_path(*parts: str) -> str:
    """Joins path components into an in-archive path.

    The ORA spec requires '/' separators in zip entry names and in the `src` attributes that refer to them, on every
    platform. Use os.path.join only for paths on the real filesystem.
    """
    return '/'.join(parts)


def _normalize_archive_path(path: str) -> str:
    """Converts a `src` value to '/' separators, since files saved on Windows by older versions use '\\'."""
    return path.replace('\\', '/')


def _load_text_layer(attributes: dict[str, str], context: OraReadContext) -> Optional[Layer]:
    """Builds a text layer from its saved text data, or returns None if the data can't be parsed."""
    try:
        return TextLayer(TextRect.deserialize(attributes[TEXT_DATA_TAG]), context.undo_stack)
    except (ValueError, KeyError, TypeError, AssertionError) as err:
        logger.error(f'Invalid text data, loading the layer as an image layer: {err}')
        return None


register_layer_loader(TEXT_DATA_TAG, _load_text_layer)


class MissingFontChoice(Enum):
    """How `read_ora_image` loads the text layers that use one missing font."""
    RASTERIZE = 'rasterize'
    """Load them as image layers holding the saved rendering, which loses their text data."""
    USE_FALLBACK = 'use_fallback'
    """Load them as editable text layers, re-rendered with the font Qt substitutes."""


@dataclass(frozen=True)
class MissingFontLayer:
    """One text layer whose font is missing, with its saved and re-rendered images, both untransformed."""
    name: str
    saved_image: QImage
    fallback_image: QImage


@dataclass(frozen=True)
class MissingFont:
    """A font family that saved text layers use but that isn't installed, and every layer that uses it."""
    family: str
    fallback_family: str
    """The family Qt draws the text with instead."""
    layers: list[MissingFontLayer]


MissingFontHandler = Callable[[MissingFont], MissingFontChoice]


def _rasterized_text_paths(root_stack_element: Element, extended_data: dict[str, dict[str, Any]], directory: str,
                           missing_font_handler: Optional[MissingFontHandler]) -> set[str]:
    """Returns the `src` paths of text layers whose font is missing and that should load as image layers.

    Each missing family gets one decision, applied to every layer that uses it. Families are offered in sorted order,
    so decisions don't depend on layer order. Without a handler, every such layer is rasterized.
    """
    paths_by_family: dict[str, list[str]] = {}
    layers_by_family: dict[str, list[MissingFontLayer]] = {}
    fallback_families: dict[str, str] = {}
    for element in root_stack_element.iter(LAYER_ELEMENT):
        src = element.get(LAYER_TAG_SRC)
        if src is None:
            continue
        src = _normalize_archive_path(src)
        layer_data = extended_data.get(src)
        if layer_data is None or TEXT_DATA_TAG not in layer_data[EXTENSION_ATTRIBUTES]:
            continue
        try:
            text_rect = TextRect.deserialize(layer_data[EXTENSION_ATTRIBUTES][TEXT_DATA_TAG])
        except (ValueError, KeyError, TypeError, AssertionError):
            continue  # `_load_text_layer` reports it and loads an image layer.
        font = text_rect.font
        if font_family_installed(font):
            continue
        family = font.family()
        paths_by_family.setdefault(family, []).append(src)
        fallback_families.setdefault(family, QFontInfo(font).family())
        if missing_font_handler is not None:
            if TRANSFORM_SRC_TAG in layer_data:
                saved_image = layer_data[TRANSFORM_SRC_TAG]
            else:
                saved_image = read_qimage(os.path.join(directory, src))
            layers_by_family.setdefault(family, []).append(
                MissingFontLayer(element.get(ATTR_TAG_NAME, ''), saved_image, text_rect.render_to_image()))
    rasterized_paths: set[str] = set()
    for family in sorted(paths_by_family):
        if missing_font_handler is not None:
            choice = missing_font_handler(MissingFont(family, fallback_families[family], layers_by_family[family]))
            if choice == MissingFontChoice.USE_FALLBACK:
                logger.info(f'Font "{family}" is missing, text layers using it are drawn with'
                            f' "{fallback_families[family]}"')
                continue
        logger.info(f'Font "{family}" is missing, text layers using it load as image layers')
        rasterized_paths.update(paths_by_family[family])
    return rasterized_paths


def _layer_file_stem(layer: Layer) -> str:
    """Returns a file name base for a layer's image files, unique per layer and safe for any layer name.

    The layer's real name is stored in stack.xml. This name only has to be a single valid path component: path
    separators and '..' in a layer name would otherwise write outside the data directory or into a missing one.
    """
    safe_name = _FILE_NAME_UNSAFE_CHARS.sub('_', layer.name)[:_MAX_FILE_NAME_LENGTH]
    return f'{safe_name}_{layer.id}'


@dataclass(frozen=True)
class _ForeignLayerPlan:
    """How `save_ora_image` writes one layer's `OraForeignLayerData`."""

    record: OraForeignLayerData
    keep_foreign: bool
    """Whether the layer is unedited since load, so its attributes, elements and files are written."""

    src: Optional[str]
    """The record's `src`, when the layer keeps it. Otherwise the layer gets a new file name."""


def _plan_foreign_layers(layer_stack: LayerGroup, claimed_paths: set[str]) -> dict[int, _ForeignLayerPlan]:
    """Returns a plan for each layer with foreign data, keyed by layer id, adding the paths they keep to claimed_paths.

    An edited layer drops its foreign data (see `intrapaint/image/ora_foreign_data.py`). It keeps its `src` only when
    that is a PNG, since its new pixels are written as one.
    """
    plans: dict[int, _ForeignLayerPlan] = {}
    for layer in layer_stack.recursive_child_layers:
        record = layer.ora_foreign_data
        if record is None:
            continue
        keep_foreign = record.fingerprint is None or (
            isinstance(layer, TransformLayer)
            and pixel_fingerprint(layer.get_qimage(), layer.transform) == record.fingerprint)
        src = None
        if record.src is not None and (keep_foreign or record.source is None) and record.src not in claimed_paths:
            src = record.src
            claimed_paths.add(src)
        plans[layer.id] = _ForeignLayerPlan(record, keep_foreign, src)
    for plan in plans.values():
        if plan.keep_foreign:
            claimed_paths.update(plan.record.files)
    return plans


def _unique_archive_path(stem: str, suffix: str, claimed_paths: set[str]) -> str:
    """Returns an unclaimed path in the data directory for a new layer file, and claims it."""
    path = _archive_path(DATA_DIRECTORY_NAME, f'{stem}{suffix}')
    duplicate_count = 0
    while path in claimed_paths:
        duplicate_count += 1
        path = _archive_path(DATA_DIRECTORY_NAME, f'{stem}-{duplicate_count}{suffix}')
    claimed_paths.add(path)
    return path


def _add_foreign_xml(element_data: dict[str, Any], record: OraForeignLayerData, keep_foreign: bool,
                     composition_mode: CompositeMode) -> None:
    """Adds a record's foreign attributes and elements to an element's data dict.

    An unsupported composite op loaded as Normal, so it is written back while the layer is still Normal.
    """
    if record.composite_op is not None and composition_mode == CompositeMode.NORMAL:
        element_data[ATTR_TAG_COMPOSITE] = record.composite_op
    if keep_foreign:
        element_data.update(record.attributes)
        element_data[DICT_FOREIGN_ELEMENTS_NAME] = record.copy_elements()


@dataclass
class OraSnapshot:
    """Everything `write_ora_snapshot` needs to write an .ora file, held as plain data.

    Built on the GUI thread by `capture_ora_image`, so the write can run on a worker without touching `Layer` or
    `ImageStack` objects. Every `QImage` is an unshared copy, so later edits neither change the file nor force a
    full-layer copy when the next stroke starts.
    """
    file_path: str
    image_data: dict[str, Any]
    extended_data: dict[str, dict[str, str]]
    metadata: Optional[ImageMetadata]
    """A copy of the image metadata, or None to write none. `ora_xml_files` writes it into both XML files, and its
    archive files are in `extension_files`."""
    layer_images: dict[str, QImage]
    """Layer PNGs by archive path. A path in `layer_image_owners` is missing when `capture_pixels` skipped it."""
    extension_payloads: dict[str, str]
    extension_files: dict[str, bytes]
    """Files that IntraPaint writes besides layer images: document extension and metadata files, by archive path."""
    merged_image: Optional[QImage]
    """None when captured without it, which `write_ora_snapshot` can't write."""
    foreign_files: dict[str, OraArchiveFile]
    """Other programs' archive files, written as stored. See `intrapaint/image/ora_foreign_data.py`."""
    layer_image_owners: dict[str, tuple[int, str]]
    """The layer id and role (`LAYER_IMAGE_FLATTENED` or `LAYER_IMAGE_UNTRANSFORMED`) of every layer image path."""


def _get_transform_str(transform: QTransform) -> str:
    return (f'{transform.m11()},{transform.m12()},{transform.m13()},'
            f'{transform.m21()},{transform.m22()},{transform.m23()},'
            f'{transform.m31()},{transform.m32()},{transform.m33()}')


def capture_ora_image(image_stack: ImageStack, file_path: str, metadata: Optional[ImageMetadata],
                      capture_pixels: Optional[Callable[[Layer], bool]] = None,
                      include_merged_image: bool = True) -> OraSnapshot:
    """Reads everything an .ora file needs from the image stack, for `write_ora_snapshot`.

    Runs on the GUI thread, and not while a brush stroke is in progress, since that stroke's content isn't in its
    layer's image until it ends. Raises ValueError or TypeError if a layer can't be saved.

    `capture_pixels`, when set, decides per layer whether to copy its images. A skipped layer's paths stay in
    `OraSnapshot.layer_image_owners` but not in `layer_images`, so the caller supplies them. A snapshot that skips
    pixels or the merged image is only for `intrapaint/image/recovery_files.py`.
    """
    image_stack.flush_render()

    # Plan which archive paths foreign data keeps, so new layer files avoid them:
    foreign_document = image_stack.ora_foreign_data
    claimed_paths: set[str] = set(_REBUILT_ARCHIVE_FILES)
    foreign_files: dict[str, OraArchiveFile] = {}
    if foreign_document is not None:
        foreign_files.update(foreign_document.files)
        claimed_paths.update(foreign_document.files)
    foreign_plans = _plan_foreign_layers(image_stack.layer_stack, claimed_paths)
    for foreign_plan in foreign_plans.values():
        if foreign_plan.keep_foreign:
            foreign_files.update(foreign_plan.record.files)

    extended_data: dict[str, dict[str, str]] = {}
    layer_images: dict[str, QImage] = {}
    layer_image_owners: dict[str, tuple[int, str]] = {}
    write_context = OraWriteContext()

    def encode_image_layer(layer: ImageLayer | NonDestructiveLayer) -> dict[str, Any]:
        """Encode an ImageLayer as image data."""
        layer_data: dict[str, Any] = {
            DICT_ELEMENT_NAME: LAYER_ELEMENT,
            IMAGE_TAG_NAME: layer.name
        }
        composite_op_type = layer.composition_mode
        if composite_op_type is not None:
            layer_data[ATTR_TAG_COMPOSITE] = composite_op_type.openraster_composite_mode()
        if layer.locked:
            layer_data[ATTR_TAG_EDIT_LOCKED] = BOOLEAN_TRUE_STR
        if layer == image_stack.active_layer:
            layer_data[ATTR_TAG_SELECTED] = BOOLEAN_TRUE_STR
        layer_data[ATTR_TAG_OPACITY] = layer.opacity
        layer_data[ATTR_TAG_VISIBILITY] = ATTR_VISIBLE if layer.visible else ATTR_HIDDEN
        foreign_plan = foreign_plans.get(layer.id)
        if foreign_plan is not None and foreign_plan.src is not None:
            image_path = foreign_plan.src
        else:
            image_path = _unique_archive_path(_layer_file_stem(layer), '.png', claimed_paths)
        copy_pixels = capture_pixels is None or capture_pixels(layer)
        flattened_image: Optional[QImage] = None
        if copy_pixels:
            flattened_image, offset_transform = layer.transformed_image()
        else:
            # The translation `transformed_image` returns, without rendering the image:
            offset = layer.transformed_bounds.topLeft()
            offset_transform = QTransform.fromTranslate(offset.x(), offset.y())
        layer_data[ATTR_TAG_X_POS] = round(offset_transform.dx())
        layer_data[ATTR_TAG_Y_POS] = round(offset_transform.dy())
        layer_data[LAYER_TAG_SRC] = image_path
        if foreign_plan is not None:
            _add_foreign_xml(layer_data, foreign_plan.record, foreign_plan.keep_foreign, layer.composition_mode)
        source = None if foreign_plan is None or image_path != foreign_plan.src else foreign_plan.record.source
        if source is not None:
            foreign_files[image_path] = source
        else:
            layer_image_owners[image_path] = (layer.id, LAYER_IMAGE_FLATTENED)
            if flattened_image is not None:
                layer_images[image_path] = flattened_image  # Already unshared: `transformed_image` returns a copy.

        # Store untransformed images and transformations in a separate extended data section:
        layer_transform = layer.transform
        is_alpha_locked = isinstance(layer, ImageLayer) and layer.alpha_locked
        layer_extension_data = layer.ora_extension_data(write_context) if isinstance(layer, NonDestructiveLayer) else {}
        reserved = RESERVED_EXTENDED_TAGS.intersection(layer_extension_data)
        if len(reserved) > 0:
            raise ValueError(f'{type(layer).__name__} extension data uses reserved attributes {sorted(reserved)}')
        if layer_transform != offset_transform or is_alpha_locked or len(layer_extension_data) > 0:
            extended_layer_data: dict[str, str] = dict(layer_extension_data)
            if is_alpha_locked:
                extended_layer_data[ATTR_TAG_ALPHA_LOCKED] = BOOLEAN_TRUE_STR
            if layer_transform != offset_transform:
                layer_untransformed_path = _unique_archive_path(_layer_file_stem(layer), '-untransformed.png',
                                                                claimed_paths)
                layer_image_owners[layer_untransformed_path] = (layer.id, LAYER_IMAGE_UNTRANSFORMED)
                if copy_pixels:
                    layer_images[layer_untransformed_path] = layer.image
                extended_layer_data[TRANSFORM_SRC_TAG] = layer_untransformed_path
                extended_layer_data[TRANSFORM_TAG] = _get_transform_str(layer_transform)
            extended_data[image_path] = extended_layer_data
        return layer_data

    def encode_layer_group(layer: LayerGroup) -> dict[str, Any]:
        """Encode a LayerGroup as stack data."""
        stack_data: dict[str, Any] = {
            DICT_ELEMENT_NAME: STACK_ELEMENT,
            ATTR_TAG_NAME: layer.name
        }
        composite_op_type = layer.composition_mode.openraster_composite_mode()
        if composite_op_type is not None:
            stack_data[ATTR_TAG_COMPOSITE] = composite_op_type
        if layer.locked:
            stack_data[ATTR_TAG_EDIT_LOCKED] = BOOLEAN_TRUE_STR
        if layer == image_stack.active_layer:
            stack_data[ATTR_TAG_SELECTED] = BOOLEAN_TRUE_STR
        stack_data[ATTR_TAG_OPACITY] = layer.opacity
        stack_data[ATTR_TAG_VISIBILITY] = ATTR_VISIBLE if layer.visible else ATTR_HIDDEN
        stack_data[STACK_TAG_ISOLATION] = ISOLATION_ISOLATE if layer.isolate else ISOLATION_AUTO
        if layer is image_stack.layer_stack:
            stack_record = None if foreign_document is None else foreign_document.root
        else:
            stack_record = layer.ora_foreign_data
        if stack_record is not None:
            _add_foreign_xml(stack_data, stack_record, True, layer.composition_mode)
        stack_data[DICT_NESTED_CONTENT_NAME] = []
        for child_layer in layer.child_layers:
            if isinstance(child_layer, LayerGroup):
                stack_data[DICT_NESTED_CONTENT_NAME].append(encode_layer_group(child_layer))
            elif isinstance(child_layer, (ImageLayer, NonDestructiveLayer)):
                stack_data[DICT_NESTED_CONTENT_NAME].append(encode_image_layer(child_layer))
            else:
                # Saving another layer type as an image layer would lose its data without warning.
                raise TypeError(f'Saving {type(child_layer).__name__} layers to .ora is not supported')
        return stack_data

    image_name = os.path.basename(file_path)
    if file_path.endswith(ORA_FILE_EXTENSION):
        image_name = image_name[:-len(ORA_FILE_EXTENSION)]
    else:
        file_path += ORA_FILE_EXTENSION

    # encode_layer_group calls itself through its closure cell, a cycle that would hold `image_stack` until a garbage
    # collection. Deleting the name empties the cell, even when encoding raises.
    try:
        layer_stack_data = encode_layer_group(image_stack.layer_stack)
    finally:
        del encode_layer_group
    image_data: dict[str, Any] = {
        DICT_ELEMENT_NAME: IMAGE_ELEMENT,
        IMAGE_TAG_VERSION: ORA_SPEC_VERSION,
        IMAGE_TAG_WIDTH: image_stack.width,
        IMAGE_TAG_HEIGHT: image_stack.height,
        IMAGE_TAG_NAME: image_name,
        DICT_NESTED_CONTENT_NAME: [layer_stack_data]
    }
    if foreign_document is not None:
        image_data.update(foreign_document.image_attributes)
        image_data[DICT_FOREIGN_ELEMENTS_NAME] = [(index, copy.deepcopy(element))
                                                  for index, element in foreign_document.image_elements]
        for prefix, uri in foreign_document.namespaces.items():
            try:
                register_namespace(prefix, uri)
            except ValueError:
                logger.warning(f'Namespace prefix "{prefix}" can\'t be kept, ElementTree will write its own')
    extension_payloads: dict[str, str] = {}
    for extension_name, extension in document_extensions().items():
        payload = extension.save(image_stack, write_context.for_extension(extension_name))
        if payload is not None:
            extension_payloads[extension_name] = payload
    merged_image = image_stack.qimage(True).copy() if include_merged_image else None
    extension_files = dict(write_context.files)
    metadata_copy = None if metadata is None else metadata.copy()
    if metadata_copy is not None:
        extension_files.update(metadata_archive_files(metadata_copy))
    return OraSnapshot(file_path, image_data, extended_data, metadata_copy, layer_images, extension_payloads,
                       extension_files, merged_image, foreign_files, layer_image_owners)


def _create_element(data_dict: dict[str, Any]) -> Element:
    new_element = Element(data_dict[DICT_ELEMENT_NAME])
    for key, value in data_dict.items():
        if key == DICT_ELEMENT_NAME:
            continue
        if key == DICT_NESTED_CONTENT_NAME:
            assert isinstance(value, list)
            for child_dict in value:
                assert isinstance(child_dict, dict)
                new_element.append(_create_element(child_dict))
        elif key != DICT_FOREIGN_ELEMENTS_NAME:
            new_element.set(key, str(value))
    # Foreign elements go back at their loaded positions, after the layers are in place:
    for index, foreign_element in data_dict.get(DICT_FOREIGN_ELEMENTS_NAME, []):
        new_element.insert(min(index, len(new_element)), foreign_element)
    return new_element


def ora_xml_files(snapshot: OraSnapshot) -> dict[str, bytes]:
    """Returns the contents of a snapshot's `stack.xml` and `extended_data.xml`, keyed by archive path.

    Touches no `Layer` or Qt widget objects, so it is safe to run on a worker thread.
    """
    extended_xml_root = Element(STACK_ELEMENT)
    for image_file_path, layer_extended_data in snapshot.extended_data.items():
        extended_layer = Element(LAYER_ELEMENT)
        extended_layer.set(LAYER_TAG_SRC, image_file_path)
        for extension_tag, extension_value in layer_extended_data.items():
            extended_layer.set(extension_tag, extension_value)
        extended_xml_root.append(extended_layer)
    image_root = _create_element(snapshot.image_data)
    extension_payloads = dict(snapshot.extension_payloads)
    if snapshot.metadata is not None:
        metadata_json = snapshot.metadata.to_ora_json()
        if metadata_json is not None:
            extended_xml_root.set(METADATA_TAG, metadata_json)
        metadata_payload = metadata_extension_payload(snapshot.metadata)
        if metadata_payload is not None:
            extension_payloads[METADATA_EXTENSION_NAME] = metadata_payload
        dpi = encode_dpi(snapshot.metadata)
        if dpi is not None:
            image_root.set(IMAGE_TAG_XRES, str(dpi[0]))
            image_root.set(IMAGE_TAG_YRES, str(dpi[1]))
    for extension_name, payload in extension_payloads.items():
        extension_element = Element(EXTENSION_ELEMENT)
        extension_element.set(EXTENSION_TAG_NAME, extension_name)
        extension_element.text = payload
        extended_xml_root.append(extension_element)
    xml_files: dict[str, bytes] = {}
    for archive_path, root in ((XML_FILE_NAME, image_root),
                               (EXTENDED_DATA_XML_FILE_NAME, extended_xml_root)):
        buffer = io.BytesIO()
        ElementTree(root).write(buffer)
        xml_files[archive_path] = buffer.getvalue()
    return xml_files


def write_ora_snapshot(snapshot: OraSnapshot) -> None:
    """Writes a captured document to its .ora file, through a temporary file that replaces the target on success.

    Touches no `Layer` or Qt widget objects, so it is safe to run on a worker thread. The snapshot must hold its
    merged image and every layer image.
    """
    if snapshot.merged_image is None or not set(snapshot.layer_image_owners).issubset(snapshot.layer_images):
        raise ValueError('Snapshot was captured without the merged image or some layer images')
    tmpdir = tempfile.mkdtemp()
    tmp_save_path = snapshot.file_path + '.tmp'
    try:
        os.mkdir(os.path.join(tmpdir, DATA_DIRECTORY_NAME))
        os.mkdir(os.path.join(tmpdir, THUMBNAIL_DIRECTORY_NAME))
        for archive_path, layer_image in snapshot.layer_images.items():
            full_path = os.path.join(tmpdir, *archive_path.split('/'))
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            if not layer_image.save(full_path, 'PNG'):
                raise IOError(f'failed to write to {full_path}')

        # Non-standard layer info (transformations, untransformed layers) goes in a different xml file:
        xml_files = ora_xml_files(snapshot)

        # Archive as .ora:
        with zipfile.ZipFile(tmp_save_path, 'w', compression=zipfile.ZIP_STORED) as zip_file:
            # Write mandatory MIMETYPE file:
            zip_file.writestr(MIMETYPE_FILE_NAME, MIMETYPE_FILE_CONTENT)

            # Create merged image file:
            tmp_merged_path = os.path.join(tmpdir, 'merged.png')
            snapshot.merged_image.save(tmp_merged_path)
            zip_file.write(tmp_merged_path, MERGED_IMAGE_FILE_NAME)

            # Create thumbnail:
            thumbnail_size = get_scaled_placement(QSize(256, 256), snapshot.merged_image.size()).size()
            thumbnail = snapshot.merged_image.scaled(thumbnail_size)
            tmp_thumbnail_path = os.path.join(tmpdir, THUMBNAIL_FILE_NAME)
            thumbnail.save(tmp_thumbnail_path)
            zip_file.write(tmp_thumbnail_path, _archive_path(THUMBNAIL_DIRECTORY_NAME, THUMBNAIL_FILE_NAME))

            for xml_path, xml_data in xml_files.items():
                zip_file.writestr(xml_path, xml_data)
            for layer_file_path in snapshot.layer_images:
                zip_file.write(os.path.join(tmpdir, *layer_file_path.split('/')), layer_file_path)
            for extension_file_path, extension_file_data in snapshot.extension_files.items():
                zip_file.writestr(extension_file_path, extension_file_data)
            for foreign_file_path, foreign_file in snapshot.foreign_files.items():
                file_info = zipfile.ZipInfo(foreign_file_path, foreign_file.date_time)
                file_info.compress_type = foreign_file.compress_type
                zip_file.writestr(file_info, foreign_file.data)
        shutil.move(tmp_save_path, snapshot.file_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        if os.path.exists(tmp_save_path):
            os.remove(tmp_save_path)


def save_ora_image(image_stack: ImageStack, file_path: str, metadata: Optional[ImageMetadata]) -> None:
    """Save image layers in an editable state using the Open Raster specification, on the calling thread."""
    write_ora_snapshot(capture_ora_image(image_stack, file_path, metadata))


def read_ora_image(image_stack: ImageStack, file_path: str,
                   missing_font_handler: Optional[MissingFontHandler] = None) -> ImageMetadata:
    """Read a .ora file into the image stack, returning its metadata.

    Text layers whose font isn't installed load as image layers holding their saved rendering, unless
    `missing_font_handler` returns `MissingFontChoice.USE_FALLBACK` for that font. The handler is called once per
    missing font family, before any layer is loaded.
    """
    tmpdir = tempfile.mkdtemp()
    try:
        return _read_ora_image(image_stack, file_path, tmpdir, missing_font_handler)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class _OraStackParser:
    """Builds the layer tree from one extracted .ora archive's stack XML, recording what IntraPaint doesn't understand.

    `_read_ora_image` drops the parser when it returns. Its methods recurse through `self`, so they hold no reference
    cycle that would keep the read context, or Qt objects reached from it, alive until a garbage collection.
    """

    def __init__(self, directory: str, archive_entries: dict[str, zipfile.ZipInfo], read_context: OraReadContext,
                 extended_data: dict[str, dict[str, Any]], consumed_paths: set[str],
                 rasterized_paths: set[str]) -> None:
        self._directory = directory
        # `src` paths of layers that load as image layers, skipping their layer loaders:
        self._rasterized_paths = rasterized_paths
        self._archive_entries = archive_entries
        self._read_context = read_context
        self._extended_data = extended_data
        self.consumed_paths = consumed_paths
        self.foreign_records: list[OraForeignLayerData] = []

    def archive_file(self, archive_path: str) -> Optional[OraArchiveFile]:
        """Returns an archive member's content and zip settings, or None if it's missing or its path is unsafe."""
        entry = self._archive_entries.get(archive_path)
        data = self._read_context.read_file(archive_path)
        if entry is None or data is None:
            return None
        return OraArchiveFile(data, entry.compress_type, entry.date_time)

    def _capture_foreign_data(self, element: Element, known_attributes: frozenset[str],
                              known_children: frozenset[str]) -> OraForeignLayerData:
        """Returns a record of an element's unrecognized attributes and children."""
        record = OraForeignLayerData(
            attributes={key: value for key, value in element.attrib.items() if key not in known_attributes},
            elements=[(index, child) for index, child in enumerate(element) if child.tag not in known_children])
        self.foreign_records.append(record)
        return record

    @staticmethod
    def _parse_common_attributes(layer: Layer, element: Element, record: OraForeignLayerData) -> bool:
        """Parse shared attributes, return whether this layer is selected. An unsupported composite op is kept in
        the layer's foreign data record."""
        layer_name = element.get(ATTR_TAG_NAME, 'layer')
        layer.set_name(layer_name)
        if ATTR_TAG_VISIBILITY in element.keys():
            visible = element.get(ATTR_TAG_VISIBILITY) == ATTR_VISIBLE
            layer.set_visible(visible)
        if element.get(ATTR_TAG_EDIT_LOCKED) == BOOLEAN_TRUE_STR:
            layer.set_locked(True)
        if ATTR_TAG_OPACITY in element.keys():
            opacity = float(str(element.get(ATTR_TAG_OPACITY)))
            layer.set_opacity(opacity)
        if ATTR_TAG_COMPOSITE in element.keys():
            composite_op = str(element.get(ATTR_TAG_COMPOSITE))
            try:
                comp_mode = CompositeMode.from_ora_name(composite_op)
                if comp_mode is None:
                    logger.error(f'Unsupported layer composite mode {composite_op} ignored')
                else:
                    layer.set_composition_mode(comp_mode)
            except ValueError:
                logger.warning(f'Unsupported layer composite mode {composite_op} rendered as Normal')
                record.composite_op = composite_op
        return element.get(ATTR_TAG_SELECTED) == BOOLEAN_TRUE_STR

    @staticmethod
    def _attach_foreign_data(layer: Layer, record: OraForeignLayerData) -> None:
        """Stores the record on the layer if it holds anything foreign."""
        if (len(record.attributes) > 0 or len(record.elements) > 0 or record.composite_op is not None
                or record.source is not None):
            layer.ora_foreign_data = record

    def _claim_with_loader(self, extension_attributes: dict[str, str], layer_name: Optional[str]) -> Optional[Layer]:
        """Returns the layer built by the first registered loader whose attribute is present, if any."""
        for attribute_tag, loader in layer_loaders().items():
            if attribute_tag in extension_attributes:
                try:
                    return loader(extension_attributes, self._read_context)
                except (ValueError, KeyError, TypeError, AssertionError) as err:
                    logger.error(f'Invalid "{attribute_tag}" data for layer "{layer_name}", loading it as an image'
                                 f' layer: {err}')
                    return None
        return None

    def _parse_image_element(self, element: Element) -> tuple[ImageLayer | Layer, bool]:
        """Load a layer from its saved XML definition, return whether this layer is selected."""
        assert element.tag == LAYER_ELEMENT
        base_image_path = element.get(LAYER_TAG_SRC)
        assert base_image_path is not None
        base_image_path = _normalize_archive_path(base_image_path)
        self.consumed_paths.add(base_image_path)
        record = self._capture_foreign_data(element, LAYER_KNOWN_ATTRIBUTES, frozenset())
        try:
            # A kept path is written under the save's temporary directory, so it must stay inside it:
            if safe_relative_path(base_image_path) == base_image_path:
                record.src = base_image_path
        except ValueError:
            pass
        source_file = self.archive_file(base_image_path)
        if source_file is not None and not source_file.data.startswith(_PNG_SIGNATURE):
            record.source = source_file
        layer_image = QImage()
        layer_transform = QTransform()
        alpha_locked = None
        extension_attributes: dict[str, str] = {}
        if base_image_path in self._extended_data:
            extended_layer_load_data = self._extended_data[base_image_path]
            if TRANSFORM_SRC_TAG in extended_layer_load_data:
                layer_image = extended_layer_load_data[TRANSFORM_SRC_TAG]
                layer_transform = extended_layer_load_data[TRANSFORM_TAG]
            if ATTR_TAG_ALPHA_LOCKED in extended_layer_load_data:
                alpha_locked = extended_layer_load_data[ATTR_TAG_ALPHA_LOCKED]
            extension_attributes = extended_layer_load_data[EXTENSION_ATTRIBUTES]
        layer: Optional[Layer] = None
        if base_image_path not in self._rasterized_paths:
            layer = self._claim_with_loader(extension_attributes, element.get(ATTR_TAG_NAME))
        if layer is None:
            if layer_image.isNull():
                layer_image = read_qimage(os.path.join(self._directory, base_image_path))
            layer = ImageLayer(layer_image, '', self._read_context.undo_stack)
        is_active = self._parse_common_attributes(layer, element, record)
        if isinstance(layer, ImageLayer) and alpha_locked == BOOLEAN_TRUE_STR:
            layer.set_alpha_locked(True)
        assert isinstance(layer, TransformLayer)
        if not layer_transform.isIdentity():
            layer.set_transform(layer_transform)
        elif ATTR_TAG_X_POS in element.keys() and ATTR_TAG_Y_POS in element.keys():
            x = float(str(element.get(ATTR_TAG_X_POS)))
            y = float(str(element.get(ATTR_TAG_Y_POS)))
            layer_transform = QTransform.fromTranslate(x, y)
            layer.set_transform(layer_transform)
        record.fingerprint = pixel_fingerprint(layer.get_qimage(), layer.transform)
        self._attach_foreign_data(layer, record)
        return layer, is_active

    def parse_stack_element(self, element: Element) -> tuple[LayerGroup, Optional[Layer]]:
        """Load a layer group from its saved XML definition, return the selected layer (if found)"""
        assert element.tag == STACK_ELEMENT
        layer = LayerGroup('', self._read_context.undo_stack)
        active_layer = None
        record = self._capture_foreign_data(element, STACK_KNOWN_ATTRIBUTES, frozenset({STACK_ELEMENT, LAYER_ELEMENT}))
        if self._parse_common_attributes(layer, element, record):
            active_layer = layer
        if STACK_TAG_ISOLATION in element.keys() and element.get(STACK_TAG_ISOLATION) == ISOLATION_ISOLATE:
            layer.isolate = True
        for child_element in element:
            is_active = False
            if child_element.tag == STACK_ELEMENT:
                child_layer, nested_active_layer = self.parse_stack_element(child_element)
                if nested_active_layer is not None:
                    active_layer = nested_active_layer
            elif child_element.tag == LAYER_ELEMENT:
                child_layer, is_active = self._parse_image_element(child_element)
            else:
                continue
            if is_active:
                active_layer = child_layer
            layer.insert_layer(child_layer, layer.count)
        self._attach_foreign_data(layer, record)
        return layer, active_layer


def _read_ora_image(image_stack: ImageStack, file_path: str, tmpdir: str,
                    missing_font_handler: Optional[MissingFontHandler]) -> ImageMetadata:
    """Extracts a .ora file into `tmpdir` and loads it. Nothing may read from `tmpdir` after this returns."""
    with zipfile.ZipFile(file_path) as zip_file:
        zip_file.extractall(tmpdir)
        archive_entries = {info.filename: info for info in zip_file.infolist() if not info.is_dir()}
    read_context = OraReadContext(tmpdir, image_stack.undo_stack)
    # Archive paths that IntraPaint reads itself, which aren't kept as foreign files:
    consumed_paths: set[str] = set(_REBUILT_ARCHIVE_FILES)
    extended_xml_path = os.path.join(tmpdir, EXTENDED_DATA_XML_FILE_NAME)
    metadata_json = None
    extended_data: dict[str, dict[str, Any]] = {}
    document_payloads: dict[str, str] = {}
    if os.path.isfile(extended_xml_path):
        extended_xml_root = ElementTree().parse(extended_xml_path)
        metadata_json = extended_xml_root.get(METADATA_TAG)
        for extended_layer in extended_xml_root:
            if extended_layer.tag == EXTENSION_ELEMENT:
                extension_name = extended_layer.get(EXTENSION_TAG_NAME)
                if extension_name is not None:
                    document_payloads[extension_name] = extended_layer.text or ''
                continue
            if extended_layer.tag != LAYER_ELEMENT:
                continue
            extended_layer_data: dict[str, Any] = {}
            flattened_image_path = extended_layer.get(LAYER_TAG_SRC)
            assert flattened_image_path is not None
            flattened_image_path = _normalize_archive_path(flattened_image_path)
            transform_image_path = extended_layer.get(TRANSFORM_SRC_TAG)
            if transform_image_path is not None:
                transform_image_path = _normalize_archive_path(transform_image_path)
                consumed_paths.add(transform_image_path)
                transform_image_full_path = os.path.join(tmpdir, transform_image_path)
                assert os.path.isfile(transform_image_full_path), f'missing file: {transform_image_full_path}'
                transform_image = read_qimage(transform_image_full_path)
                assert not transform_image.isNull(), f'loading failed: {transform_image_full_path}'
                extended_layer_data[TRANSFORM_SRC_TAG] = transform_image
                matrix_elements = [float(elem) for elem in str(extended_layer.get(TRANSFORM_TAG)).split(',')]
                # noinspection PyArgumentList
                transform = QTransform(*matrix_elements)
                extended_layer_data[TRANSFORM_TAG] = transform
            extended_layer_data[ATTR_TAG_ALPHA_LOCKED] = extended_layer.get(ATTR_TAG_ALPHA_LOCKED)
            extended_layer_data[EXTENSION_ATTRIBUTES] = {key: value for key, value in extended_layer.attrib.items()
                                                         if key not in RESERVED_EXTENDED_TAGS}
            extended_data[flattened_image_path] = extended_layer_data

    xml_path = os.path.join(tmpdir, XML_FILE_NAME)
    namespaces: dict[str, str] = {}
    xml_events = iterparse(xml_path, events=('start-ns',))
    for _, (namespace_prefix, namespace_uri) in xml_events:
        namespaces[namespace_prefix] = namespace_uri
    xml_root = xml_events.root  # type: ignore[attr-defined]
    assert xml_root.tag == IMAGE_ELEMENT, f'Unexpected tag "{xml_root.tag}"'
    img_size = QSize(int(str(xml_root.get(IMAGE_TAG_WIDTH))), int(str(xml_root.get(IMAGE_TAG_HEIGHT))))
    root_stack_element = xml_root.find(STACK_ELEMENT)
    assert root_stack_element is not None, 'No root stack element'
    rasterized_paths = _rasterized_text_paths(root_stack_element, extended_data, tmpdir, missing_font_handler)
    parser = _OraStackParser(tmpdir, archive_entries, read_context, extended_data, consumed_paths, rasterized_paths)
    image_record = OraForeignLayerData(
        attributes={key: value for key, value in xml_root.attrib.items() if key not in IMAGE_KNOWN_ATTRIBUTES},
        elements=[(index, child) for index, child in enumerate(xml_root) if child is not root_stack_element])
    layer_stack, saved_active_layer = parser.parse_stack_element(root_stack_element)
    root_record = layer_stack.ora_foreign_data or OraForeignLayerData()
    layer_stack.ora_foreign_data = None

    # A file named by a foreign layer or stack attribute belongs to that element. Other files nobody reads, including
    # files named by `<image>` attributes, belong to the document:
    owned_paths: set[str] = set()
    for foreign_record in parser.foreign_records:
        for value in foreign_record.attributes.values():
            owned_path = _normalize_archive_path(value)
            if owned_path in consumed_paths:
                continue
            owned_file = parser.archive_file(owned_path)
            if owned_file is not None:
                foreign_record.files[owned_path] = owned_file
                owned_paths.add(owned_path)
    foreign_document = OraForeignDocumentData(image_attributes=image_record.attributes,
                                              image_elements=image_record.elements,
                                              root=root_record,
                                              namespaces=namespaces)
    for archive_path in archive_entries:
        if archive_path in consumed_paths or archive_path in owned_paths \
                or archive_path.startswith(f'{EXTENSION_DIRECTORY}/'):
            continue
        foreign_file = parser.archive_file(archive_path)
        if foreign_file is not None:
            foreign_document.files[archive_path] = foreign_file
    image_stack.load_layer_stack(layer_stack, img_size, saved_active_layer)
    image_stack.ora_foreign_data = foreign_document
    for extension_name, extension in document_extensions().items():
        if extension_name in document_payloads:
            extension.load(image_stack, document_payloads[extension_name], read_context)
    return read_metadata(metadata_json, document_payloads.get(METADATA_EXTENSION_NAME),
                         decode_dpi(xml_root.get(IMAGE_TAG_XRES), xml_root.get(IMAGE_TAG_YRES)), read_context)
