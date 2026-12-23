from importlib import import_module
from typing import TYPE_CHECKING, Any

from .errors import ConfigError, ConfigIssue

if TYPE_CHECKING:
    from .loaded import LoadedConfig
    from .loader import load_config
    from .locations import CONFIG_FILENAME, CONFIG_FILENAMES, discover_config
    from .models import SmeltConfig
    from .parsing import parse_config


__all__ = [
    "CONFIG_FILENAME",
    "CONFIG_FILENAMES",
    "ConfigError",
    "ConfigIssue",
    "LoadedConfig",
    "SmeltConfig",
    "discover_config",
    "load_config",
    "parse_config",
]

_MODULES = {
    "CONFIG_FILENAME": "locations",
    "CONFIG_FILENAMES": "locations",
    "LoadedConfig": "loaded",
    "SmeltConfig": "models",
    "discover_config": "locations",
    "load_config": "loader",
    "parse_config": "parsing",
}


def __getattr__(name: str) -> Any:
    if name not in _MODULES:
        raise AttributeError(name)
    return getattr(import_module(f"smelt.config.{_MODULES[name]}"), name)
