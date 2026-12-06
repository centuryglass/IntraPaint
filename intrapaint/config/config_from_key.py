"""Finds which of the given config objects defines a particular key."""
from intrapaint.config.config import Config


def config_for_key(key: str, *configs: Config) -> Config:
    """Returns the first of `configs` that defines `key`, raising `KeyError` if none does."""
    for config in configs:
        if key in config.get_keys():
            return config
    raise KeyError(f'Config key "{key}" not found in any of the given configs.')
