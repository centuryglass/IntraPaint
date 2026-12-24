"""The types of action the undo history records, and the translated name that each one shows in the History panel."""
from enum import StrEnum, auto
from typing import Optional

from PySide6.QtWidgets import QApplication

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'undo_actions'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


class UndoAction(StrEnum):
    """Every action type that code under `intrapaint/` passes to `intrapaint.undo_stack.UndoStack`.

    A new member needs a name in `undo_action_names`. Two members can share a name: `UndoStack.begin_gesture` and
    merging tell actions apart by type.
    """
    APPLY_GENERATED_IMAGE = auto()
    GENERATED_IMAGE_TO_LAYER = auto()
    UPSCALE = auto()
    UPSCALE_RESIZE = auto()
    DESCRIBE_IMAGE = auto()
    CONTEXT_PINS = auto()
    FILTER = auto()
    RESIZE_CANVAS = auto()
    FLIP_IMAGE = auto()
    ROTATE_IMAGE = auto()
    TRANSFORM_IMAGE = auto()
    SCALE_IMAGE = auto()
    GENERATION_AREA = auto()
    GENERATION_AREA_TOOL_DRAG = auto()
    GENERATION_AREA_PANEL_DRAG = auto()
    CREATE_LAYER = auto()
    CREATE_TEXT_LAYER = auto()
    CREATE_LAYER_GROUP = auto()
    DUPLICATE_LAYER = auto()
    DELETE_LAYER = auto()
    REPLACE_LAYER = auto()
    MOVE_LAYER = auto()
    ACTIVATE_LAYER = auto()
    DUPLICATE_SELECTED_LAYERS = auto()
    SELECTED_LAYERS_OPACITY = auto()
    SELECTED_LAYERS_BLEND_MODE = auto()
    GROUP_SELECTED_LAYERS = auto()
    MERGE_SELECTED_LAYERS = auto()
    DELETE_SELECTED_LAYERS = auto()
    MOVE_SELECTED_LAYERS = auto()
    UNLOCK_SELECTED_LAYERS = auto()
    LAYER_OPACITY_DRAG = auto()
    RENAME_LAYER = auto()
    LAYER_LOCKED = auto()
    LAYER_ALPHA_LOCKED = auto()
    LAYER_OPACITY = auto()
    LAYER_BLEND_MODE = auto()
    LAYER_VISIBLE = auto()
    LAYER_GROUP_ISOLATE = auto()
    TRANSFORM_LAYER = auto()
    TRANSFORM_LAYER_GROUP = auto()
    TRANSFORM_PANEL_DRAG = auto()
    TRANSFORM_OUTLINE_DRAG = auto()
    TEXT_PLACEMENT_DRAG = auto()
    FLIP_GROUP_HORIZONTAL = auto()
    FLIP_GROUP_VERTICAL = auto()
    CUT_GROUP_CONTENT = auto()
    CROP_GROUP_TO_CONTENT = auto()
    CROP_LAYER_TO_CONTENT = auto()
    CROP_LAYER_TO_SELECTION = auto()
    LAYER_TO_IMAGE_SIZE = auto()
    MERGE_LAYER_DOWN = auto()
    MERGE_GROUP = auto()
    MERGE_VISIBLE = auto()
    FLATTEN_LAYER = auto()
    PASTE = auto()
    CLEAR_SELECTED = auto()
    FILL_SELECTION = auto()
    STROKE_SELECTION = auto()
    GENERATION_AREA_CONTENT = auto()
    LAYER_IMAGE = auto()
    LAYER_IMAGE_REGION = auto()
    LAYER_BOUNDS = auto()
    SELECT_ALL = auto()
    INVERT_SELECTION = auto()
    RESIZE_SELECTION = auto()
    CLEAR_SELECTION = auto()
    CHANGE_SELECTION = auto()
    BRUSH_STROKE = auto()
    COLOR_FILL = auto()
    DRAW_SHAPE = auto()
    FREE_SELECTION = auto()
    ADD_PATH_POINT = auto()
    CLEAR_PATH_POINTS = auto()
    TEXT_TOOL_CREATE_LAYER = auto()
    TEXT_TOOL_EDIT = auto()
    TEXT_LAYER_TEXT = auto()
    RESET_PANEL_DEFAULTS = auto()


def undo_action_names() -> dict[str, str]:
    """Returns each action type's translated name, in the application's current language."""
    return {
        UndoAction.APPLY_GENERATED_IMAGE: _tr('Apply generated image'),
        UndoAction.GENERATED_IMAGE_TO_LAYER: _tr('Generated image to new layer'),
        UndoAction.UPSCALE: _tr('AI upscale'),
        UndoAction.UPSCALE_RESIZE: _tr('AI upscale'),
        UndoAction.DESCRIBE_IMAGE: _tr('Set prompt from image'),
        UndoAction.CONTEXT_PINS: _tr('Change context pins'),
        UndoAction.FILTER: _tr('Filter'),
        UndoAction.RESIZE_CANVAS: _tr('Resize canvas'),
        UndoAction.FLIP_IMAGE: _tr('Flip image'),
        UndoAction.ROTATE_IMAGE: _tr('Rotate image'),
        UndoAction.TRANSFORM_IMAGE: _tr('Transform image'),
        UndoAction.SCALE_IMAGE: _tr('Scale image'),
        UndoAction.GENERATION_AREA: _tr('Change generation area'),
        UndoAction.GENERATION_AREA_TOOL_DRAG: _tr('Change generation area'),
        UndoAction.GENERATION_AREA_PANEL_DRAG: _tr('Change generation area'),
        UndoAction.CREATE_LAYER: _tr('New layer'),
        UndoAction.CREATE_TEXT_LAYER: _tr('New text layer'),
        UndoAction.CREATE_LAYER_GROUP: _tr('New layer group'),
        UndoAction.DUPLICATE_LAYER: _tr('Duplicate layer'),
        UndoAction.DELETE_LAYER: _tr('Delete layer'),
        UndoAction.REPLACE_LAYER: _tr('Convert layer to image'),
        UndoAction.MOVE_LAYER: _tr('Move layer'),
        UndoAction.ACTIVATE_LAYER: _tr('Select layer'),
        UndoAction.DUPLICATE_SELECTED_LAYERS: _tr('Duplicate layers'),
        UndoAction.SELECTED_LAYERS_OPACITY: _tr('Change opacity of layers'),
        UndoAction.SELECTED_LAYERS_BLEND_MODE: _tr('Change blend mode of layers'),
        UndoAction.GROUP_SELECTED_LAYERS: _tr('Group layers'),
        UndoAction.MERGE_SELECTED_LAYERS: _tr('Merge layers'),
        UndoAction.DELETE_SELECTED_LAYERS: _tr('Delete layers'),
        UndoAction.MOVE_SELECTED_LAYERS: _tr('Move layers'),
        UndoAction.UNLOCK_SELECTED_LAYERS: _tr('Unlock layers'),
        UndoAction.LAYER_OPACITY_DRAG: _tr('Change layer opacity'),
        UndoAction.RENAME_LAYER: _tr('Rename layer'),
        UndoAction.LAYER_LOCKED: _tr('Change layer lock'),
        UndoAction.LAYER_ALPHA_LOCKED: _tr('Change transparency lock'),
        UndoAction.LAYER_OPACITY: _tr('Change layer opacity'),
        UndoAction.LAYER_BLEND_MODE: _tr('Change layer blend mode'),
        UndoAction.LAYER_VISIBLE: _tr('Change layer visibility'),
        UndoAction.LAYER_GROUP_ISOLATE: _tr('Change group isolation'),
        UndoAction.TRANSFORM_LAYER: _tr('Transform layer'),
        UndoAction.TRANSFORM_LAYER_GROUP: _tr('Transform layers'),
        UndoAction.TRANSFORM_PANEL_DRAG: _tr('Transform layers'),
        UndoAction.TRANSFORM_OUTLINE_DRAG: _tr('Transform layers'),
        UndoAction.TEXT_PLACEMENT_DRAG: _tr('Move text'),
        UndoAction.FLIP_GROUP_HORIZONTAL: _tr('Mirror layer horizontally'),
        UndoAction.FLIP_GROUP_VERTICAL: _tr('Mirror layer vertically'),
        UndoAction.CUT_GROUP_CONTENT: _tr('Clear selected content'),
        UndoAction.CROP_GROUP_TO_CONTENT: _tr('Crop layer to content'),
        UndoAction.CROP_LAYER_TO_CONTENT: _tr('Crop layer to content'),
        UndoAction.CROP_LAYER_TO_SELECTION: _tr('Crop layer to selection'),
        UndoAction.LAYER_TO_IMAGE_SIZE: _tr('Layer to image size'),
        UndoAction.MERGE_LAYER_DOWN: _tr('Merge layer down'),
        UndoAction.MERGE_GROUP: _tr('Merge group'),
        UndoAction.MERGE_VISIBLE: _tr('Merge visible'),
        UndoAction.FLATTEN_LAYER: _tr('Flatten layer'),
        UndoAction.PASTE: _tr('Paste'),
        UndoAction.CLEAR_SELECTED: _tr('Clear selected content'),
        UndoAction.FILL_SELECTION: _tr('Fill selection'),
        UndoAction.STROKE_SELECTION: _tr('Stroke selection'),
        UndoAction.GENERATION_AREA_CONTENT: _tr('Insert image in generation area'),
        UndoAction.LAYER_IMAGE: _tr('Edit layer content'),
        UndoAction.LAYER_IMAGE_REGION: _tr('Edit layer content'),
        UndoAction.LAYER_BOUNDS: _tr('Resize layer'),
        UndoAction.SELECT_ALL: _tr('Select all'),
        UndoAction.INVERT_SELECTION: _tr('Invert selection'),
        UndoAction.RESIZE_SELECTION: _tr('Grow or shrink selection'),
        UndoAction.CLEAR_SELECTION: _tr('Deselect all'),
        UndoAction.CHANGE_SELECTION: _tr('Change selection'),
        UndoAction.BRUSH_STROKE: _tr('Brush'),
        UndoAction.COLOR_FILL: _tr('Color fill'),
        UndoAction.DRAW_SHAPE: _tr('Draw shape'),
        UndoAction.FREE_SELECTION: _tr('Free selection'),
        UndoAction.ADD_PATH_POINT: _tr('Add selection point'),
        UndoAction.CLEAR_PATH_POINTS: _tr('Clear selection points'),
        UndoAction.TEXT_TOOL_CREATE_LAYER: _tr('New text layer'),
        UndoAction.TEXT_TOOL_EDIT: _tr('Edit text'),
        UndoAction.TEXT_LAYER_TEXT: _tr('Edit text'),
        UndoAction.RESET_PANEL_DEFAULTS: _tr('Reset panel to defaults'),
    }
