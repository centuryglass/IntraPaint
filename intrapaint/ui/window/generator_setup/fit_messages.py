"""The text that warns when this computer is a poor fit for a local image generator.

`InstallPlanPage` shows `plan_page_message` for every verdict that isn't `FitLevel.FINE`, and `AddBackendPage` shows
`add_page_message` only for `FitLevel.NOT_ENOUGH_MEMORY`. Sizes in the text come from the verdict's thresholds.
"""
import math
from typing import NamedTuple, Optional

from PySide6.QtWidgets import QApplication

from intrapaint.controller.image_generation.hardware_fit import FitLevel, FitReason, FitVerdict

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.fit_messages'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


class FitMessage(NamedTuple):
    """A warning's title and detail."""
    title: str
    detail: str


SLOW_TITLE = _tr('Generation will be slow')
MEMORY_SIZE = _tr('{size} GB')
FIT_MESSAGES = {
    FitReason.CPU: FitMessage(_tr('Generation will be very slow'), _tr('On the CPU, each image can take minutes.')),
    FitReason.INTEGRATED_GPU: FitMessage(
        SLOW_TITLE, _tr('Integrated graphics are much slower than a separate graphics card.')),
    FitReason.LOW_VRAM: FitMessage(
        SLOW_TITLE,
        _tr('This graphics card has less than {size} of memory, so models may not fit on it.')),
    FitReason.LOW_RAM: FitMessage(
        _tr('This computer may not have enough memory'),
        _tr('ComfyUI needs about {size} of RAM. With less, it can fail to load a model or crash.')),
}
ADD_PAGE_LOW_RAM = _tr('This computer may not have enough memory to run it. ComfyUI needs about {size} of RAM.')


def plan_page_message(verdict: FitVerdict) -> Optional[FitMessage]:
    """Returns the warning for a verdict, or None if it is `FitLevel.FINE`. Low RAM is shown over any other reason,
    because it can stop generation entirely."""
    if verdict.level == FitLevel.FINE:
        return None
    reason = FitReason.LOW_RAM if FitReason.LOW_RAM in verdict.reasons else verdict.reasons[0]
    message = FIT_MESSAGES[reason]
    threshold = verdict.requirements.fast_reported_vram_gib if reason == FitReason.LOW_VRAM \
        else verdict.requirements.min_reported_ram_gib
    return FitMessage(message.title, message.detail.format(size=sold_size(threshold)))


def add_page_message(verdict: FitVerdict) -> str:
    """Returns the reason the add page puts "Install ComfyUI" last, or '' unless the verdict is
    `FitLevel.NOT_ENOUGH_MEMORY`."""
    if verdict.level != FitLevel.NOT_ENOUGH_MEMORY:
        return ''
    return ADD_PAGE_LOW_RAM.format(size=sold_size(verdict.requirements.min_reported_ram_gib))


def sold_size(reported_gib: float) -> str:
    """Returns the size memory is sold in that a reported-size threshold stands for: the next power of two, in GB. A
    no-break space keeps the number and unit on one line."""
    return MEMORY_SIZE.format(size=2 ** math.ceil(math.log2(reported_gib))).replace(' ', '\u00a0')
