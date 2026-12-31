from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

    from smelt.cli.support import Console

    from .architecture import architecture_init
    from .check import check
    from .config import config_schema, config_show
    from .discover import context
    from .explain import explain
    from .extensions import extensions
    from .init import init
    from .migrate import config_migrate
    from .rules import rules
    from .skill import skill_install
    from .style import style_sync


__all__ = [
    "architecture_init",
    "check",
    "config_migrate",
    "config_schema",
    "config_show",
    "context",
    "explain",
    "extensions",
    "handler",
    "init",
    "rules",
    "skill_install",
    "style_sync",
]

_MODULES = {
    "architecture_init": "architecture",
    "check": "check",
    "config_migrate": "migrate",
    "config_schema": "config",
    "config_show": "config",
    "context": "discover",
    "explain": "explain",
    "extensions": "extensions",
    "init": "init",
    "style_sync": "style",
    "rules": "rules",
    "skill_install": "skill",
}


def __getattr__(name: str) -> Any:
    if name not in _MODULES:
        raise AttributeError(name)
    target = getattr(import_module(f"smelt.cli.commands.{_MODULES[name]}"), name)
    globals()[name] = target
    return target


def handler(name: str) -> Callable[[argparse.Namespace, Console, Path], int]:

    def dispatch(args: argparse.Namespace, console: Console, cwd: Path) -> int:
        target = __getattr__(name)
        return int(target(args, console, cwd))

    return dispatch
