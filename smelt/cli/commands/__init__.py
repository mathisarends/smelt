from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

    from smelt.cli.support import Console

    from .check import check
    from .debt import debt
    from .discover import context
    from .info import config_schema, config_show, explain, rules
    from .init import init
    from .migrate import config_migrate
    from .skill import skill_install


__all__ = [
    "check",
    "config_migrate",
    "config_schema",
    "config_show",
    "context",
    "debt",
    "explain",
    "handler",
    "init",
    "rules",
    "skill_install",
]

_MODULES = {
    "check": "check",
    "config_migrate": "migrate",
    "config_schema": "info",
    "config_show": "info",
    "context": "discover",
    "debt": "debt",
    "explain": "info",
    "init": "init",
    "rules": "info",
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
