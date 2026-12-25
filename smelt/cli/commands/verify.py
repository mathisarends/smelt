from __future__ import annotations

import os
import shutil
import subprocess
import sysconfig
from pathlib import Path
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.policy_files import (
    detached_copies,
    outdated_skill,
    policy_copies,
    policy_drift,
    project_config,
    ruff_settings,
)
from smelt.cli.support import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_VIOLATIONS,
    CliError,
    Console,
    load_project_config,
)
from smelt.config.errors import ConfigError
from smelt.diagnostics.render.machine import render_github
from smelt.diagnostics.render.text import render_concise
from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check

from .policy import report_drift, report_ruff_overrides

if TYPE_CHECKING:
    import argparse


def verify(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    github = args.format == "github"
    console.print(f"Smelt {__version__}")
    try:
        loaded = load_project_config(str(config), cwd)
    except ConfigError as exc:
        if not config.is_file() and not args.config:
            console.error("Create smelt.yml with `smelt init`.")
        elif any(_missing_base(str(issue)) for issue in exc.issues):
            copies = policy_copies(config.parent)
            report_drift(policy_drift(config, copies), console)
        _ruff(config.parent, console, github=github)
        raise
    try:
        policy = _policy(loaded.path, loaded.inputs, console, github=github)
    except (CliError, OSError, UnicodeError) as exc:
        _result(console, "Policy", EXIT_ERROR, detail=str(exc))
        policy = EXIT_ERROR
    ruff = _ruff(loaded.root, console, github=github, policy_failed=policy != EXIT_OK)
    report = run_check(loaded, CheckOptions()).report
    smelt = EXIT_VIOLATIONS if report.failed else EXIT_OK
    unit = "module" if report.modules == 1 else "modules"
    detail = "failed" if report.failed else f"{report.modules} {unit}"
    _result(console, "Smelt", smelt, detail=detail)
    if report.failed:
        console.print(
            render_github(report) if github else render_concise(report), end=""
        )
    status = max(policy, ruff, smelt)
    if status == EXIT_OK:
        console.print("All checks passed.")
    return status


def _missing_base(issue: str) -> bool:
    normalized = issue.replace("\\\\", "/").replace("\\", "/")
    return ".smelt/base.yml" in normalized or "smelt.base.yml" in normalized


def _policy(
    config: Path, inputs: tuple[Path, ...], console: Console, *, github: bool
) -> int:
    copies = policy_copies(config.parent)
    if not any(copy.managed for copy in copies):
        if skill := outdated_skill(config.parent):
            _result(console, "Policy", EXIT_VIOLATIONS, detail="out of date")
            return report_drift(skill, console)
        console.print("  - Policy       no managed copies")
        return EXIT_OK
    if drift := policy_drift(config, copies):
        _result(console, "Policy", EXIT_VIOLATIONS, detail="out of date")
        return report_drift(drift, console)
    ruff = ruff_settings(config.parent)
    if issues := detached_copies(config, inputs, ruff, copies=copies):
        _result(console, "Policy", EXIT_VIOLATIONS, detail="inactive copies")
        for issue in issues:
            console.print(f"    {issue}")
        return EXIT_VIOLATIONS
    failed = bool(ruff.overrides)
    status = EXIT_VIOLATIONS if failed else EXIT_OK
    detail = "Ruff rules overridden" if failed else "up to date"
    _result(console, "Policy", status, detail=detail)
    report_ruff_overrides(ruff, console, github=github)
    return status


def _ruff(
    root: Path, console: Console, *, github: bool, policy_failed: bool = False
) -> int:
    executable = _ruff_executable()
    if executable is None:
        console.error(
            'Ruff is missing. Install it with `uv add --dev "smelt-cli[policy]"` '
            f'or run `uvx --from "smelt-cli[policy]=={__version__}" --with "ruff==0.17.8" smelt verify` outside the application lockfile.'
        )
        return EXIT_ERROR
    output = "github" if github else "concise"
    status = EXIT_OK
    for label, options in (
        ("Ruff", ("check", "--no-fix", "--no-fix-only")),
        ("Formatting", ("format", "--check")),
    ):
        try:
            result = subprocess.run(
                [executable, *options, "--output-format", output, "--no-cache"],
                cwd=root,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            console.error(f"Could not run Ruff: {exc}")
            return EXIT_ERROR
        code = result.returncode
        if code not in {EXIT_OK, EXIT_VIOLATIONS}:
            code = EXIT_ERROR
        status = max(status, code)
        detail = "0 violations" if label == "Ruff" else "up to date"
        if policy_failed and label == "Ruff":
            detail += " with current settings"
        if code:
            detail = "failed"
        _result(console, label, code, detail=detail)
        if code and result.stdout:
            console.print(result.stdout, end="")
        if result.stderr:
            console.err.write(result.stderr)
    return status


def _ruff_executable() -> str | None:
    scripts = Path(sysconfig.get_path("scripts"))
    for directory in (scripts, *map(Path, os.get_exec_path())):
        if directory.is_absolute() and (tool := shutil.which(str(directory / "ruff"))):
            return tool
    return None


def _result(console: Console, label: str, code: int, *, detail: str) -> None:
    mark = "✓" if code == EXIT_OK else "✗"
    console.print(f"  {mark} {label:<12} {detail}")
