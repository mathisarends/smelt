import argparse
import sys
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path

from . import __version__

_SOURCES = {"smelt.base.yml": "base.yml", "ruff.base.toml": "ruff.toml"}
_DEVIATIONS = {
    "smelt.base.yml": "smelt.yml",
    "ruff.base.toml": "[tool.ruff] in pyproject.toml",
}


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="house-policy",
        description="Keep copies of the shared policy in a project.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser(
        "sync", help="write smelt.base.yml and ruff.base.toml to the project root"
    )
    sync.add_argument(
        "--check",
        action="store_true",
        help="write nothing and fail when a copy is missing or differs",
    )
    arguments = parser.parse_args()
    root = Path.cwd()
    if not (root / "pyproject.toml").is_file():
        print(f"error: {root} has no pyproject.toml", file=sys.stderr)
        return 2
    outdated = _outdated_copies(root)
    if arguments.check:
        return _report(root, outdated)
    for name, text in outdated.items():
        (root / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"Wrote {name}")
    return 0


def _outdated_copies(root: Path) -> dict[str, str]:
    package = files("house_policy")
    copies = {
        name: (
            f"# House Policy {__version__}. `house-policy sync` writes this file.\n"
            f"# Deviations belong in {_DEVIATIONS[name]}.\n\n"
            f"{package.joinpath(source).read_text(encoding='utf-8')}"
        )
        for name, source in _SOURCES.items()
    }
    return {
        name: text
        for name, text in copies.items()
        if not (root / name).is_file()
        or (root / name).read_text(encoding="utf-8") != text
    }


def _report(root: Path, outdated: Mapping[str, str]) -> int:
    if not outdated:
        print(f"The copies match House Policy {__version__}.")
        return 0
    for name in outdated:
        state = "differs from" if (root / name).is_file() else "is missing for"
        print(f"{name} {state} House Policy {__version__}")
    print("Run `house-policy sync` and commit the result.")
    return 1
