"""smelt init: infer a starter policy and write it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.analysis.errors import AnalysisError
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import CONFIG_FILENAME, CONFIG_FILENAMES, load_config
from smelt.config.schema import schema_url
from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions, run_check
from smelt.engine.inference import infer_config
from smelt.engine.schema import SCHEMA_COMMENT, config_json_schema
from smelt.engine.starter_config import LOCAL_SCHEMA, render_config
from smelt.engine.workspace_init import workspace_drafts

if TYPE_CHECKING:
    import argparse

    from smelt.analysis.workspace import WorkspaceMember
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
    if target.is_dir():
        msg = f"{shown} is a directory; pass the path of the config file to write"
        raise CliError(msg, option="--config", value=custom)
    if target.exists() and not args.force:
        msg = f"{shown} already exists (use --force to overwrite)"
        raise CliError(msg, option="--config" if custom else None, value=custom)
    root = target.parent
    if not root.is_dir():
        msg = (
            f"directory {root} does not exist; it would be the project root of {shown}"
        )
        raise CliError(msg, option="--config", value=custom)
    inferred = infer_config(root)
    if inferred is None:
        msg = (
            "no Python package found in this directory, src/, or declared uv workspace members; "
            "run `smelt init` from the project root or configure source_roots manually"
        )
        raise CliError(msg)
    if inferred.members:
        return _init_workspace(args, console, target=target, inferred=inferred)
    schema = _editor_schema(args)
    if args.schema_file:
        _write_schema(root)
    target.write_text(
        render_config(inferred, maintainability=args.maintainability, schema=schema),
        encoding="utf-8",
        newline="\n",
    )
    console.print(f"Wrote {shown}")
    console.print(f"  {_schema_note(schema)}")
    for line in _summary(
        inferred, architecture=not args.maintainability or bool(inferred.layers)
    ):
        console.print(f"  {line}")
    console.print(_violation_summary(target))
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
    schema = _editor_schema(args)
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
        _write_schema(root)
    for name, draft in drafts.items():
        (root / name).write_text(draft, encoding="utf-8", newline="\n")
        console.print(f"Wrote {name}")
    console.print(f"  {_schema_note(schema)}")
    if inferred is not None:
        for line in _summary(inferred, architecture=False):
            if not line.startswith("architecture:"):
                console.print(f"  {line}")
        console.print(
            "  architecture: review the independent drafts in each member's config"
        )
    console.print(_violation_summary(target))
    return EXIT_OK


def _init_target(custom: str | None, cwd: Path) -> tuple[Path, str]:
    """The one file ``init`` writes: ``--config``, else the default config here.

    Only that file is checked and overwritten; a reviewed config elsewhere stays.
    Without ``--config`` an existing config is the target, not a second file.
    """
    if custom is not None:
        path = Path(custom)
        return (path if path.is_absolute() else cwd / path), custom
    existing = next((name for name in CONFIG_FILENAMES if (cwd / name).exists()), None)
    name = existing or CONFIG_FILENAME
    return cwd / name, name


def _summary(inferred: InferredConfig, *, architecture: bool = True) -> list[str]:
    lines = [f"root packages: {', '.join(inferred.root_packages)}"]
    if inferred.members:
        lines.append("workspace members:")
        lines.extend(f"  {_member_status(member)}" for member in inferred.members)
    if architecture:
        lines.extend(_architecture_summary(inferred))
    else:
        lines.append("architecture: not configured; add boundaries when needed")
    mirror = inferred.mirror
    if mirror is None:
        lines.append("tests: no test mirrors a module yet, mirroring is off")
    else:
        lines.append(
            f"tests: mirror {mirror.pattern} "
            f"({mirror.mirrored} of {mirror.total} test files already mirror)"
        )
        if mirror.name_clashes:
            lines.append(
                "mirror not enabled because pytest's default import mode would "
                f"load these test files under duplicate names: {', '.join(mirror.name_clashes)}. "
                "Add --import-mode=importlib to the pytest addopts or use distinct test module names."
            )
        elif mirror.draft_layout == "none":
            lines.append(
                "mirror not enabled because some discovered tests do not follow this layout"
            )
    return lines


def _architecture_summary(inferred: InferredConfig) -> list[str]:
    lines = [
        "boundary coverage: direct imports only; third-party packages allowed (review layers.*.third_party and imports.transitive)"
    ]
    if inferred.features:
        lines.append(f"features: {', '.join(inferred.features)}")
    if inferred.layers:
        lines.append(
            "layers: "
            + ", ".join(f"{layer.name} ({layer.path})" for layer in inferred.layers)
        )
    else:
        lines.append("layers: none detected (see the commented example)")
    if inferred.shared:
        lines.append(f"shared: {', '.join(inferred.shared)}")
    lines.extend(_assembly_summary(inferred))
    if inferred.modules:
        lines.append(
            "central modules: "
            + ", ".join(
                f"{module} ({layer})" for module, layer in inferred.modules.items()
            )
        )
    if inferred.unclassified_roots:
        lines.append(
            f"no layer yet: {', '.join(inferred.unclassified_roots)} "
            "(use the intended layer's modules list)"
        )
    return lines


def _assembly_summary(inferred: InferredConfig) -> list[str]:
    lines: list[str] = []
    if inferred.composition_root:
        lines.append(f"composition root: {', '.join(inferred.composition_root)}")
    if inferred.wiring:
        lines.append(f"wiring: {', '.join(inferred.wiring)}")
    lines.extend(
        f"  {module}: {why}"
        for module, why in inferred.evidence.items()
        if module in inferred.composition_root or module in inferred.wiring
    )
    if inferred.candidates:
        lines.append(
            "composition-root candidates (commented out in the config, review):"
        )
        lines.extend(
            f"  {c.module} ({c.confidence} confidence, {c.reason}): {' → '.join(c.chain)}"
            for c in inferred.candidates
        )
    return lines


def _member_status(member: WorkspaceMember) -> str:
    if member.skipped:
        return f"{member.path}: skipped, {member.skipped}"
    packages = ", ".join(
        f"{name} (namespace package)" if name in member.namespace else name
        for name in member.packages
    )
    return f"{member.path}: {packages} in {member.source_root}"


def _violation_summary(path: Path) -> str:
    try:
        outcome = run_check(load_config(path), CheckOptions(use_debt=False))
    except AnalysisError as exc:
        return f"Could not check the inferred config: {exc}"
    report = outcome.report
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    checked = sum(
        not getattr(rule, "enabled_by_default", False) for rule, _ in outcome.active
    )
    # Silence from the baseline checks alone says nothing about the project.
    scope = (
        f"The inferred config checks {checked} rule{'s' * (checked != 1)} beyond the baseline"
        if checked
        else "The inferred config declares no policy and names no rule, so only the baseline checks run"
    )
    next_step = "`smelt rules --unconfigured` lists the rules left to decide."
    if not errors and not warnings:
        return f"{scope} and yields no violations. {next_step}"
    return (
        f"{scope} and yields {errors} error{'s' * (errors != 1)} and "
        f"{warnings} warning{'s' * (warnings != 1)}. Review {path.name}, then run "
        f"`smelt check`, or `smelt debt` to adopt incrementally. {next_step}"
    )


def _editor_schema(args: argparse.Namespace) -> str:
    """The schema the modeline names: the local copy or the published one."""
    return LOCAL_SCHEMA if args.schema_file else schema_url(__version__)


def _write_schema(root: Path) -> None:
    """Write the local schema copy, refusing to replace a file Smelt did not write."""
    path = root / LOCAL_SCHEMA
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise CliError(f"cannot replace non-Smelt editor schema {path}") from exc
        if not isinstance(existing, dict) or existing.get("$comment") != SCHEMA_COMMENT:
            raise CliError(
                f"{path} already exists and was not generated by Smelt; move it before running init"
            )
    path.write_text(
        json.dumps(config_json_schema(), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _schema_note(schema: str) -> str:
    if schema == LOCAL_SCHEMA:
        return f"Wrote {LOCAL_SCHEMA} for editor completion, validation and hover examples."
    return (
        f"Editor completion, validation and hover examples come from {schema}; "
        "use --schema-file for an offline copy."
    )
