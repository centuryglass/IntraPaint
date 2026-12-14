"""Measures the image data an undo step holds, for the sizes `UndoStack.commit_action` counts toward its memory limit.

Shared memory is counted in full: `TiledMask.copy` shares tiles, and copied `QImage`s can share a buffer until one is
written. The overcount only trims history a little early.
"""
from typing import Optional

from PySide6.QtGui import QImage

from intrapaint.util.visual.tiled_mask import TiledMask


def held_bytes(*objects: Optional[object]) -> int:
    """Returns the image memory the objects hold, summed.

    Handles `QImage`, `TiledMask`, saved layer states and layers, including groups and their children. Anything else,
    including `None` and text layers, which rebuild their image from text, counts as zero.
    """
    # The layer modules import this one to fill in undo sizes:
    # pylint: disable=import-outside-toplevel,cyclic-import
    from intrapaint.image.layers.image_layer import ImageLayer, ImageLayerState
    from intrapaint.image.layers.layer import LayerParent
    from intrapaint.image.layers.layer_group import LayerGroupState
    from intrapaint.image.layers.selection_layer import SelectionLayer
    total = 0
    for held in objects:
        if isinstance(held, QImage):
            total += held.sizeInBytes()
        elif isinstance(held, TiledMask):
            total += held.byte_count()
        elif isinstance(held, ImageLayerState):
            total += held_bytes(held.image)
        elif isinstance(held, LayerGroupState):
            total += held_bytes(*held.child_states.values())
        elif isinstance(held, SelectionLayer):
            total += held.mask_snapshot().byte_count()
        elif isinstance(held, ImageLayer):
            total += held.get_qimage().sizeInBytes()
        elif isinstance(held, LayerParent):
            total += held_bytes(*(held.get_layer_by_index(i) for i in range(held.count)))
    return total
