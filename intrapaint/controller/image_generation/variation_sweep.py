"""Describes a fixed-seed test variations run: one generation setting swept across a list of values.

A sweep sets either a `Cache` value or one value of a ControlNet unit (`ControlNetTarget`). A numeric setting's values
are numbers, a `Cache` dropdown's values are its untranslated options, and a ControlNet preprocessor parameter's values
are its own options or bools.

A sweep never writes its values into `Cache`. The generators patch each built request with `apply_sweep_value`
(`sd_adapters/params_adapter.py`), or build each ControlNet value's request with a `UnitOverride`
(`sd_adapters/controlnet_adapter.py`), so normal generation and the panels are untouched by a run. Every value gets the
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

# Why the model dropdown's "Test variations..." entry is disabled, shown in parentheses after its text:
SWEEP_BLOCKED_ONE_MODEL = _tr('needs more than one model')
SWEEP_BLOCKED_BACKEND = _tr('ComfyUI only')

# The most images one sweep may generate, counting every value's images:
MAX_SWEEP_IMAGES = 32

# One swept value: a number for a numeric setting, an untranslated option for a dropdown, or a bool for a ControlNet
# preprocessor checkbox.
SweepValue = bool | int | float | str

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


def model_sweep_blocked_reason(backend_sweeps_models: bool, model_count: int) -> Optional[str]:
    """Returns why a model sweep can't start, given the backend and how many models it lists, or None if it can."""
    if not backend_sweeps_models:
        return SWEEP_BLOCKED_BACKEND
    if model_count < 2:
        return SWEEP_BLOCKED_ONE_MODEL
    return None


def resolve_seed(seed: int | str) -> int:
    """Returns `seed` as an int, with -1 (a random seed) replaced by a random one."""
    seed = int(seed)
    if seed < 0:
        return random.randrange(RANDOM_SEED_LIMIT)
    return seed


@dataclass(frozen=True)
class ControlNetTarget:
    """One value of a saved ControlNet unit that a sweep can set.

    `cache_key` is the unit's `Cache.CONTROLNET_ARGS_*` key. `field` is a `ControlNetUnit` field (`control_strength`,
    `control_start` or `control_end`), or a key of the unit's preprocessor parameters when `preprocessor_parameter` is
    set.
    """

    cache_key: str
    field: str
    preprocessor_parameter: bool = False


# What a "Test variations..." menu entry sweeps: a `Cache` key, or a ControlNet unit's value.
SweepTarget = str | ControlNetTarget


@dataclass(frozen=True)
class VariationSweep:
    """One generation setting's values to test, with the seed and image count every value shares.

    `key` is the `Cache` key the values stand in for, and `label` its display name. A ControlNet sweep sets
    `controlnet`, whose `cache_key` is also `key`, and `option_text`, the display text of each option it can test.
    `seed` is already resolved, never -1. Results are ordered by value, then by image: result `i` is image
    `i % images_per_value` of value `i // images_per_value`, and uses seed `seed + i % images_per_value`.
    """

    key: str
    label: str
    values: tuple[SweepValue, ...]
    images_per_value: int
    seed: int
    decimals: int = 0
    controlnet: Optional[ControlNetTarget] = None
    option_text: tuple[tuple[SweepValue, str], ...] = ()

    def __post_init__(self) -> None:
        if self.controlnet is not None and self.controlnet.cache_key != self.key:
            raise ValueError(f'ControlNet sweep key {self.key} does not match its unit {self.controlnet.cache_key}')

    @property
    def target(self) -> SweepTarget:
        """The `Cache` key or ControlNet value the sweep sets."""
        return self.key if self.controlnet is None else self.controlnet

    @property
    def image_count(self) -> int:
        """The number of images the sweep generates."""
        return len(self.values) * self.images_per_value

    def value_for_result(self, result_index: int) -> SweepValue:
        """Returns the value result `result_index` (zero is the first generated image) was generated with."""
        return self.values[result_index // self.images_per_value]

    def format_value(self, value: SweepValue, config: Optional[Config] = None) -> str:
        """Returns a value as text: a number with the decimals of the setting's step, or an option as its control
        shows it. `config` is the config that holds a swept `Cache` dropdown."""
        for option, text in self.option_text:
            if option == value and type(option) is type(value):
                return text
        if isinstance(value, (str, bool)):
            if config is not None and isinstance(value, str):
                return config.get_option_display(self.key, value)
            return str(value)
        if isinstance(value, int) or self.decimals == 0:
            return str(int(round(value)))
        return f'{value:.{self.decimals}f}'.rstrip('0').rstrip('.')

    def caption(self, value: SweepValue, config: Optional[Config] = None) -> str:
        """Returns the caption of an option generated with `value`, such as "CFG scale 7.5". `config` is the config
        that holds the swept setting."""
        return OPTION_CAPTION.format(parameter=self.label, value=self.format_value(value, config))
