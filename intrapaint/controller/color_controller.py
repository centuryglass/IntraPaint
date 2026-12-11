"""Foreground/background color pair operations, and the recent and saved color lists.

The foreground color is `Cache.LAST_BRUSH_COLOR` and the background color is `Cache.BACKGROUND_COLOR`. Every write goes
through `Config.set_color`, so listeners connect to those keys on the `Cache`.

Browsing and choosing are separate: `set_foreground` and `set_background` with `commit=False` only change the color,
while a commit also pushes the color onto `Cache.RECENT_COLORS`. Picker drags write without committing; a finished
choice (dialog OK, eyedropper pick, swatch click) commits.

Saved colors are `AppConfig.SAVED_COLORS`, a user-curated list kept in the order colors were saved, holding at most
MAX_SAVED_COLORS. Entries past the cap in a hand-edited config are ignored, and the next change to the list drops them.
"""
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.util.visual.gradient import Gradient

# `Cache.SHAPE_TOOL_LINE_SOURCE` and `Cache.SHAPE_TOOL_FILL_SOURCE` option values.
SOURCE_FOREGROUND = 'from_foreground'
SOURCE_BACKGROUND = 'from_background'
SOURCE_CUSTOM = 'custom_color'
SOURCE_GRADIENT = 'from_gradient'

MAX_RECENT_COLORS = 16
MAX_SAVED_COLORS = 64
DEFAULT_FOREGROUND = QColor(Qt.GlobalColor.black)
DEFAULT_BACKGROUND = QColor(Qt.GlobalColor.white)


def foreground(cache: Cache) -> QColor:
    """Returns the foreground color."""
    return cache.get_color(Cache.LAST_BRUSH_COLOR, DEFAULT_FOREGROUND)


def background(cache: Cache) -> QColor:
    """Returns the background color."""
    return cache.get_color(Cache.BACKGROUND_COLOR, DEFAULT_BACKGROUND)


def shape_line_gradient(cache: Cache) -> Optional[Gradient]:
    """Returns the secondary gradient if the shape tool's outline uses it, or else None."""
    if cache.get(Cache.SHAPE_TOOL_LINE_SOURCE) == SOURCE_GRADIENT:
        return Gradient.deserialize(cache.get(Cache.GRADIENT_SECONDARY))
    return None


def shape_fill_gradient(cache: Cache) -> Optional[Gradient]:
    """Returns the main gradient if the shape tool's fill uses it, or else None."""
    if cache.get(Cache.SHAPE_TOOL_FILL_SOURCE) == SOURCE_GRADIENT:
        return Gradient.deserialize(cache.get(Cache.GRADIENT))
    return None


def _first_stop_color(cache: Cache, gradient: Gradient) -> QColor:
    return gradient.resolved_stops(foreground(cache), background(cache))[0][1]


def shape_line_color(cache: Cache) -> QColor:
    """Returns the shape tool's outline color: the foreground color, the custom line color, or the first color of the
    secondary gradient."""
    source = cache.get(Cache.SHAPE_TOOL_LINE_SOURCE)
    if source == SOURCE_CUSTOM:
        return cache.get_color(Cache.SHAPE_TOOL_LINE_COLOR, DEFAULT_FOREGROUND)
    gradient = shape_line_gradient(cache)
    if gradient is not None:
        return _first_stop_color(cache, gradient)
    return foreground(cache)


def shape_fill_color(cache: Cache) -> QColor:
    """Returns the shape tool's fill color: the background color, the foreground color, the custom fill color, or the
    first color of the main gradient."""
    source = cache.get(Cache.SHAPE_TOOL_FILL_SOURCE)
    if source == SOURCE_CUSTOM:
        return cache.get_color(Cache.SHAPE_TOOL_FILL_COLOR, DEFAULT_BACKGROUND)
    if source == SOURCE_FOREGROUND:
        return foreground(cache)
    gradient = shape_fill_gradient(cache)
    if gradient is not None:
        return _first_stop_color(cache, gradient)
    return background(cache)


def new_image_color(cache: Cache) -> QColor:
    """Returns the fill color for a new image: the background color if the New Image dialog last chose it, or else the
    dialog's last chosen color."""
    if cache.get(Cache.NEW_IMAGE_USES_BACKGROUND_COLOR):
        return background(cache)
    return cache.get_color(Cache.NEW_IMAGE_BACKGROUND_COLOR, DEFAULT_BACKGROUND)


def set_foreground(cache: Cache, color: QColor, commit: bool = True) -> None:
    """Sets the foreground color, adding it to the recent colors if `commit` is true."""
    cache.set_color(Cache.LAST_BRUSH_COLOR, color)
    if commit:
        commit_color(cache, color)


def set_background(cache: Cache, color: QColor, commit: bool = True) -> None:
    """Sets the background color, adding it to the recent colors if `commit` is true."""
    cache.set_color(Cache.BACKGROUND_COLOR, color)
    if commit:
        commit_color(cache, color)


def swap(cache: Cache) -> None:
    """Exchanges the foreground and background colors.

    This is two cache writes, so foreground listeners briefly see the foreground equal to the background.
    """
    old_foreground = foreground(cache)
    set_foreground(cache, background(cache), commit=False)
    set_background(cache, old_foreground, commit=False)


def reset(cache: Cache) -> None:
    """Sets the foreground color to black and the background color to white."""
    set_foreground(cache, DEFAULT_FOREGROUND, commit=False)
    set_background(cache, DEFAULT_BACKGROUND, commit=False)


def recent_colors(cache: Cache) -> list[QColor]:
    """Returns the recent colors, newest first, skipping any saved value that isn't a valid color."""
    return [QColor(color_str) for color_str in cache.get(Cache.RECENT_COLORS) if QColor(color_str).isValid()]


def updated_recent_colors(recent: list[str], color: QColor) -> list[str]:
    """Returns a recent colors list with `color` moved or added to the front, without duplicates, capped at
    MAX_RECENT_COLORS."""
    color_str = color.name(QColor.NameFormat.HexArgb)
    others = [entry for entry in recent if QColor(entry).isValid()
              and QColor(entry).name(QColor.NameFormat.HexArgb) != color_str]
    return [color_str, *others][:MAX_RECENT_COLORS]


def commit_color(cache: Cache, color: QColor) -> None:
    """Records a chosen color at the front of the recent colors list."""
    recent = cache.get(Cache.RECENT_COLORS)
    updated = updated_recent_colors(recent, color)
    if updated != recent:
        cache.set(Cache.RECENT_COLORS, updated)


def saved_colors(app_config: AppConfig) -> list[QColor]:
    """Returns the first MAX_SAVED_COLORS saved colors in the order they were saved, skipping invalid values."""
    colors = [QColor(color_str) for color_str in app_config.get(AppConfig.SAVED_COLORS) if QColor(color_str).isValid()]
    return colors[:MAX_SAVED_COLORS]


def _set_saved_colors(app_config: AppConfig, colors: list[QColor]) -> None:
    app_config.set(AppConfig.SAVED_COLORS, [color.name(QColor.NameFormat.HexArgb) for color in colors])


def saved_color_index(app_config: AppConfig, color: QColor) -> int:
    """Returns a color's index in `saved_colors()`, or -1 if it isn't saved."""
    color_str = color.name(QColor.NameFormat.HexArgb)
    for index, saved in enumerate(saved_colors(app_config)):
        if saved.name(QColor.NameFormat.HexArgb) == color_str:
            return index
    return -1


def saved_colors_full(app_config: AppConfig) -> bool:
    """Returns whether the saved colors hold MAX_SAVED_COLORS, so no new color can be saved."""
    return len(saved_colors(app_config)) >= MAX_SAVED_COLORS


def save_color(app_config: AppConfig, color: QColor) -> bool:
    """Adds a color to the end of the saved colors. Returns false if it was already saved or the list is full."""
    if saved_color_index(app_config, color) >= 0 or saved_colors_full(app_config):
        return False
    _set_saved_colors(app_config, [*saved_colors(app_config), color])
    return True


def insert_saved_color(app_config: AppConfig, color: QColor, index: int) -> bool:
    """Puts a color into the saved colors before an index into `saved_colors()`, moving it there if it is already
    saved. Returns false, changing nothing, if it is a new color and the list is full."""
    colors = saved_colors(app_config)
    saved_index = saved_color_index(app_config, color)
    if saved_index >= 0:
        del colors[saved_index]
        if saved_index < index:
            index -= 1
    elif len(colors) >= MAX_SAVED_COLORS:
        return False
    colors.insert(max(0, min(index, len(colors))), QColor(color))
    _set_saved_colors(app_config, colors)
    return True


def remove_saved_color(app_config: AppConfig, index: int) -> None:
    """Removes the saved color at an index into `saved_colors()`."""
    colors = saved_colors(app_config)
    if 0 <= index < len(colors):
        del colors[index]
        _set_saved_colors(app_config, colors)
