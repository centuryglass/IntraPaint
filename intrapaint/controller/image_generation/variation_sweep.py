"""Describes a fixed-seed test variations run: one generation setting swept across a list of values.

A numeric setting's values are numbers, and a dropdown's values are its untranslated `Cache` options.

A sweep never writes its values into `Cache`. The generators patch each built request with `apply_sweep_value`
(`sd_adapters/params_adapter.py`), so normal generation and the panel are untouched by a run. Every value gets the
same seed sequence: image `n` of each value uses `seed + n`.
"""
import random
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from PySide6.QtWidgets import QApplication

from intrapaint.config.config import Config

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'controller.image_generation.variation_sweep'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


OPTION_CAPTION = _tr('{parameter} {value}', 'Test variations option caption, such as "CFG scale 7.5"')

# The most images one sweep may generate, counting every value's images:
MAX_SWEEP_IMAGES = 32

# One swept value: a number for a numeric setting, an untranslated option for a dropdown.
SweepValue = int | float | str

# A random seed resolved for a sweep stays below this, a limit both the WebUI and ComfyUI accept:
RANDOM_SEED_LIMIT = 2 ** 32


def step_decimals(step: int | float) -> int:
    """Returns the number of decimal places a config step needs, such as 2 for 0.01 and 0 for an int step."""
    if isinstance(step, int):
        return 0
    exponent = Decimal(str(step)).normalize().as_tuple().exponent
    assert isinstance(exponent, int)
    return max(0, -exponent)


def sweep_values(start: int | float, end: int | float, count: int, step: int | float) -> tuple[int | float, ...]:
    """Returns `count` evenly spaced values from `start` to `end` inclusive, rounded to the precision of `step`.

    An int `step` gives int values. Values that round to the same number appear once, so the result can be shorter
    than `count`.
    """
    if count < 1:
        return ()
    if count == 1:
        raw = [start]
    else:
        raw = [start + (end - start) * i / (count - 1) for i in range(count)]
    values: list[int | float] = []
    decimals = step_decimals(step)
    for value in raw:
        rounded: int | float = int(round(value)) if isinstance(step, int) else round(value, decimals)
        if rounded not in values:
            values.append(rounded)
    return tuple(values)


def resolve_seed(seed: int | str) -> int:
    """Returns `seed` as an int, with -1 (a random seed) replaced by a random one."""
    seed = int(seed)
    if seed < 0:
        return random.randrange(RANDOM_SEED_LIMIT)
    return seed


@dataclass(frozen=True)
class VariationSweep:
    """One generation setting's values to test, with the seed and image count every value shares.

    `key` is the `Cache` key the values stand in for, and `label` its display name. `seed` is already resolved, never
    -1. Results are ordered by value, then by image: result `i` is image `i % images_per_value` of value
    `i // images_per_value`, and uses seed `seed + i % images_per_value`.
    """

    key: str
    label: str
    values: tuple[SweepValue, ...]
    images_per_value: int
    seed: int
    decimals: int = 0

    @property
    def image_count(self) -> int:
        """The number of images the sweep generates."""
        return len(self.values) * self.images_per_value

    def value_for_result(self, result_index: int) -> SweepValue:
        """Returns the value result `result_index` (zero is the first generated image) was generated with."""
        return self.values[result_index // self.images_per_value]

    def format_value(self, value: SweepValue, config: Config) -> str:
        """Returns a value as text: a number with the decimals of the setting's step, or an option as its dropdown
        shows it. `config` is the config that holds the swept setting."""
        if isinstance(value, str):
            return config.get_option_display(self.key, value)
        if isinstance(value, int) or self.decimals == 0:
            return str(int(round(value)))
        return f'{value:.{self.decimals}f}'.rstrip('0').rstrip('.')

    def caption(self, value: SweepValue, config: Config) -> str:
        """Returns the caption of an option generated with `value`, such as "CFG scale 7.5". `config` is the config
        that holds the swept setting."""
        return OPTION_CAPTION.format(parameter=self.label, value=self.format_value(value, config))
