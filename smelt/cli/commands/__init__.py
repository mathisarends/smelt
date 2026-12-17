"""Load only the command being executed, after argument parsing."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable
    from pathlib import Path

    from smelt.cli.commands.check import check
    from smelt.cli.commands.debt import debt
    from smelt.cli.commands.discover import context
    from smelt.cli.commands.info import config_schema, config_show, explain, rules
    from smelt.cli.commands.init import init
    from smelt.cli.commands.migrate import config_migrate
    from smelt.cli.commands.skill import skill_install
    from smelt.cli.support import Console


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


def __getattr__(name: str) -> Any:
    if name not in _MODULES:
        raise AttributeError(name)
    target = getattr(import_module(f"smelt.cli.commands.{_MODULES[name]}"), name)
    # Importing the check submodule also assigns package.check to the module.
    # Preserve the previously exported callable after either import path.
    globals()[name] = target
    return target


def handler(name: str) -> Callable[[argparse.Namespace, Console, Path], int]:
    """Resolve command imports only when the parsed handler is called."""

    def dispatch(args: argparse.Namespace, console: Console, cwd: Path) -> int:
        target = __getattr__(name)
        return int(target(args, console, cwd))

    return dispatch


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
