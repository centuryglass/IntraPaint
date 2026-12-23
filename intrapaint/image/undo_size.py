"""Finds the image buffers an undo step holds, which `UndoStack.commit_action` counts toward its memory limit.

Copied `QImage`s share a buffer until one is written, and so do the tiles of a copied `TiledMask`. Buffers are
identified by `QImage.cacheKey`, so the history counts one that several steps share once.
"""
from typing import Optional

from PySide6.QtGui import QImage

from intrapaint.util.visual.tiled_mask import TiledMask


def held_buffers(*objects: Optional[object]) -> dict[int, int]:
    """Returns the size in bytes of each image buffer the objects hold, by its `QImage.cacheKey`.

    Handles `QImage`, `TiledMask`, saved layer states and layers, including groups and their children. Anything else,
    including `None` and text layers, which rebuild their image from text, holds none.

    Hazard: `QImage.bits` changes an image's key, even when nothing shares its buffer. Read an image that history holds
    through `constBits` only, or the history stops recognizing its buffer as shared.
    """
    # The layer modules import this one to fill in undo sizes:
    # pylint: disable=import-outside-toplevel,cyclic-import
    from intrapaint.image.layers.image_layer import ImageLayer, ImageLayerState
    from intrapaint.image.layers.layer import LayerParent
    from intrapaint.image.layers.layer_group import LayerGroupState
    from intrapaint.image.layers.selection_layer import SelectionLayer
    buffers: dict[int, int] = {}
    for held in objects:
        if isinstance(held, QImage):
            buffers[held.cacheKey()] = held.sizeInBytes()
        elif isinstance(held, TiledMask):
            buffers |= held.buffer_sizes()
        elif isinstance(held, ImageLayerState):
            buffers |= held_buffers(held.image)
        elif isinstance(held, LayerGroupState):
            buffers |= held_buffers(*held.child_states.values())
        elif isinstance(held, SelectionLayer):
            buffers |= held.mask_snapshot().buffer_sizes()
        elif isinstance(held, ImageLayer):
            buffers |= held_buffers(held.get_qimage())
        elif isinstance(held, LayerParent):
            buffers |= held_buffers(*(held.get_layer_by_index(i) for i in range(held.count)))
    return buffers
