from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

    from smelt.cli.support import Console

    from .check import check
    from .config import config_schema, config_show
    from .debt import debt
    from .discover import context
    from .explain import explain
    from .extensions import extensions
    from .init import init
    from .migrate import config_migrate
    from .policy import policy
    from .rules import rules
    from .skill import skill_install
    from .version import version


__all__ = [
    "check",
    "config_migrate",
    "config_schema",
    "config_show",
    "context",
    "debt",
    "explain",
    "extensions",
    "handler",
    "init",
    "policy",
    "rules",
    "skill_install",
    "version",
]

_MODULES = {
    "check": "check",
    "config_migrate": "migrate",
    "config_schema": "config",
    "config_show": "config",
    "context": "discover",
    "debt": "debt",
    "explain": "explain",
    "extensions": "extensions",
    "init": "init",
    "policy": "policy",
    "rules": "rules",
    "skill_install": "skill",
    "version": "version",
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
