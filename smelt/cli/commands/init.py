from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.cli.editor_schema import editor_schema, schema_note, write_schema
from smelt.cli.init_summary import inference_summary, violation_summary
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import CONFIG_FILENAME, CONFIG_FILENAMES
from smelt.engine.inference import infer_config
from smelt.engine.starter_config import render_config
from smelt.engine.workspace_init import workspace_drafts

if TYPE_CHECKING:
    import argparse

    from smelt.engine.inferred_config import InferredConfig


def init(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.member is not None:
        loaded = load_project_config(args.config, cwd)
        if loaded.config.project.workspace != "uv":
            raise CliError(
                "--member requires a root config with project.workspace: uv",
                option="--member",
                value=args.member,
            )
        return _init_workspace(args, console, target=loaded.path)
    custom: str | None = args.config
    target, shown = _init_target(custom, cwd)
    if target.exists() and not target.is_dir() and not args.force:
        msg = f"{shown} already exists (use --force to overwrite)"
        raise CliError(msg, option="--config" if custom else None, value=custom)
    root = _project_root(target, shown, custom=custom)
    inferred = infer_config(root)
    if inferred is None:
        msg = (
            "no Python package found in this directory, src/, or declared uv workspace members; "
            "run `smelt init` from the project root or configure source_roots manually"
        )
        raise CliError(msg)
    if inferred.members:
        return _init_workspace(args, console, target=target, inferred=inferred)
    schema = editor_schema(args)
    if args.schema_file:
        write_schema(root)
    target.write_text(
        render_config(inferred, maintainability=args.maintainability, schema=schema),
        encoding="utf-8",
        newline="\n",
    )
    console.print(f"Wrote {shown}")
    console.print(f"  {schema_note(schema)}")
    for line in inference_summary(
        inferred, architecture=not args.maintainability or bool(inferred.layers)
    ):
        console.print(f"  {line}")
    console.print(violation_summary(target))
    if target.name not in CONFIG_FILENAMES:
        console.print(
            f"smelt only finds {' or '.join(CONFIG_FILENAMES)} on its own; "
            f"pass --config {shown} to every command."
        )
    return EXIT_OK


def _init_workspace(
    args: argparse.Namespace,
    console: Console,
    *,
    target: Path,
    inferred: InferredConfig | None = None,
) -> int:
    root = target.parent
    schema = editor_schema(args)
    try:
        drafts = workspace_drafts(
            target,
            schema=schema,
            maintainability=args.maintainability,
            member=args.member,
            workspace=inferred,
        )
    except AnalysisError as exc:
        raise CliError(str(exc), option="--member", value=args.member) from exc
    for path in [root / name for name in drafts]:
        if path.is_dir() or (path.exists() and not args.force):
            raise CliError(
                f"{path.relative_to(root).as_posix()} already exists (use --force to overwrite)"
            )
    if args.schema_file:
        write_schema(root)
    for name, draft in drafts.items():
        (root / name).write_text(draft, encoding="utf-8", newline="\n")
        console.print(f"Wrote {name}")
    console.print(f"  {schema_note(schema)}")
    if inferred is not None:
        for line in inference_summary(inferred, architecture=False):
            if not line.startswith("architecture:"):
                console.print(f"  {line}")
        console.print(
            "  architecture: review the independent drafts in each member's config"
        )
    console.print(violation_summary(target))
    return EXIT_OK


def _project_root(target: Path, shown: str, *, custom: str | None) -> Path:
    root = target.parent
    if target.is_dir():
        msg = f"{shown} is a directory; pass the path of the config file to write"
    elif not root.is_dir():
        msg = (
            f"directory {root} does not exist; it would be the project root of {shown}"
        )
    else:
        return root
    raise CliError(msg, option="--config", value=custom)


def _init_target(custom: str | None, cwd: Path) -> tuple[Path, str]:
    if custom is not None:
        path = Path(custom)
        return (path if path.is_absolute() else cwd / path), custom
    existing = next((name for name in CONFIG_FILENAMES if (cwd / name).exists()), None)
    name = existing or CONFIG_FILENAME
    return cwd / name, name
