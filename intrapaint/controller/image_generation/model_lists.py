"""Model lists read from a Stable Diffusion backend without reconnecting, and how they are written to `Cache`."""
from dataclasses import dataclass, field
from typing import Any, Optional

from sd_backend_client import ControlTypeDef

from intrapaint.config.cache import Cache
from intrapaint.util.parameter import TYPE_LIST


@dataclass(frozen=True)
class ModelLists:
    """Model lists read from a backend for `SDGenerator.refresh_model_lists`.

    `options` maps each `Cache` key to its new values. `controlnet_models` and `controlnet_types` are None when the
    refresh skipped ControlNet. `backend_data` is whatever the generator's `_store_backend_data` keeps.
    """
    options: dict[str, list[Any]]
    controlnet_models: Optional[list[str]] = None
    controlnet_types: Optional[dict[str, ControlTypeDef]] = None
    backend_data: Any = field(default=None)


def set_backend_options(cache: Cache, cache_key: str, values: list[Any]) -> None:
    """Writes option values read from a backend to `cache`, sorting strings case-insensitively.

    A list key takes the values as its value. A string key takes its definition's default options followed by the
    values as its options, and keeps its value when the new options still include it.
    """
    values = [*values]
    if len(values) > 0 and isinstance(values[0], str):
        values.sort(key=lambda value: str(value).lower())
    if cache.get_data_type(cache_key) == TYPE_LIST:
        cache.set(cache_key, values)
        return
    options = cache.get_entry(cache_key).default_options() or []
    options.extend(value for value in values if value not in options)
    cache.update_options(cache_key, options)
