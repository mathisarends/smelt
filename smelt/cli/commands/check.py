from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from smelt.cli.check_output import print_report
from smelt.cli.support import (
    EXIT_OK,
    EXIT_VIOLATIONS,
    CliError,
    Console,
    load_project_config,
)
from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check
from smelt.engine.fixes import apply_fixes, fix_diff
from smelt.engine.paths import project_paths, requested_paths
from smelt.engine.staged import staged_project

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.engine.staged import StagedProject


def check(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.by != "rule" and not args.statistics:
        raise CliError(
            "--by member requires --statistics", option="--by", value=args.by
        )
    if args.fix and args.diff:
        raise CliError(
            "--diff previews the fixes without writing; use either --fix or --diff",
            option="--diff",
            value="--fix",
        )
    if args.suggestions and not args.diff:
        raise CliError(
            "--suggestions previews edits that are never applied; combine it with --diff",
            option="--suggestions",
        )
    if args.staged:
        if args.fix or args.diff:
            option = "--fix" if args.fix else "--diff"
            raise CliError(
                f"--staged cannot be combined with {option}; fix and stage the working files first",
                option=option,
                value="--staged",
            )
        with staged_project(cwd, args.config, base=args.base) as staged:
            return _check_loaded(
                args,
                console,
                cwd,
                loaded=staged.loaded,
                staged=staged,
            )
    loaded = load_project_config(args.config, cwd)
    return _check_loaded(args, console, cwd, loaded=loaded)


def _check_loaded(
    args: argparse.Namespace,
    console: Console,
    cwd: Path,
    *,
    loaded: LoadedConfig,
    staged: StagedProject | None = None,
) -> int:
    original = staged.original_config if staged else None
    index_hash = staged.index_hash if staged else None
    origin = replace(loaded, path=original) if original else loaded
    options = CheckOptions(
        strict_coverage=args.strict_coverage,
        show_coverage=args.show_coverage,
        paths=requested_paths(origin, cwd, args.paths),
        changed=args.changed or args.staged or args.base is not None,
        base=args.base,
        select=_split_selectors(args.select),
        ignore=_split_selectors(args.ignore),
        use_debt=not args.no_debt,
        comparison_root=origin.root if args.staged else None,
        staged=args.staged,
        repository_root=staged.repository if staged else None,
        comparison=staged.comparison if staged else None,
    )
    outcome = run_check(loaded, options)
    if args.diff:
        diff = fix_diff(outcome, unsafe=args.unsafe_fixes, suggestions=args.suggestions)
        console.patch(diff)
        return EXIT_VIOLATIONS if diff else EXIT_OK
    if args.fix:
        outcome, fixes = apply_fixes(
            outcome, partial(run_check, loaded, options), unsafe=args.unsafe_fixes
        )
        fixed = replace(outcome.report, fixes=fixes)
        outcome = replace(outcome, report=fixed)
        if args.format in (None, "text"):
            console.print(
                f"Fixed {_plural(fixes.applied, 'finding')} in {_plural(len(fixes.files), 'file')}; {len(fixes.skipped)} skipped."
            )
            if fixes.pass_limit_reached:
                console.print(
                    "Fix pass limit reached. Review the changes and run --fix again to continue."
                )
    report = outcome.report
    if args.staged:
        report = replace(report, project=project_paths(origin))
        if report.comparison is not None:
            comparison = replace(report.comparison, index_hash=index_hash)
            report = replace(report, comparison=comparison)
        outcome = replace(outcome, report=report)
    print_report(args, console, outcome, loaded=loaded, options=options)
    return EXIT_VIOLATIONS if report.failed else EXIT_OK


def _split_selectors(raw: list[str]) -> tuple[str, ...]:
    names = (name.strip() for name in ",".join(raw).split(","))
    return tuple(name for name in names if name)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
