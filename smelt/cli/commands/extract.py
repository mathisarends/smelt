from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.cli.file_replacement import replace_file
from smelt.cli.support import EXIT_OK, CliError
from smelt.config import discover_config
from smelt.engine.architecture_migration import extract_architecture

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.cli.support import Console
    from smelt.engine.architecture_migration import ArchitectureExtraction


def config_extract_architecture(
    args: argparse.Namespace, console: Console, cwd: Path
) -> int:
    path = (cwd / args.config).resolve() if args.config else discover_config(cwd)
    if path is None or not path.is_file():
        raise CliError(
            "no smelt.yml found. Select a policy with --config", kind="config"
        )
    extraction = extract_architecture(path)
    if args.write:
        _write(extraction)
        console.print(f"Created {extraction.target} and updated {path}.")
    else:
        console.print(extraction.text, end="")
    return EXIT_OK


def _write(extraction: ArchitectureExtraction) -> None:
    policy = extraction.policy
    target = extraction.target
    content = extraction.text.encode("utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        stream = target.open("xb")
    except FileExistsError as exc:
        raise CliError(
            f"{target} already exists. No files changed.", kind="config"
        ) from exc
    try:
        with stream:
            stream.write(content)
        replace_file(policy.path, policy.original, policy.content)
    except (OSError, CliError):
        if target.is_file() and target.read_bytes() == content:
            target.unlink()
        raise
