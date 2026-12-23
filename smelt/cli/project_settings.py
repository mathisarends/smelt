from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config import ConfigError, discover_config
from smelt.engine.rules.settings import RuleSettings
from smelt.rules.registry import build_rule_set

from .support import CliError, load_project_config

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def project_settings(
    args: argparse.Namespace, cwd: Path, *, required: bool
) -> RuleSettings | None:
    config = getattr(args, "config", None)
    if not required and config is None and discover_config(cwd) is None:
        return None
    try:
        loaded = load_project_config(config, cwd)
        return RuleSettings(build_rule_set(loaded), loaded)
    except (ConfigError, CliError):
        if required:
            raise
        return None
