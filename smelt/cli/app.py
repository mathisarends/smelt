import argparse
import itertools
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from smelt.analysis.errors import AnalysisError, InvalidOptionError
from smelt.config.errors import ConfigError
from smelt.engine.native_git import check_scope

from .parser import ParseError, build_parser
from .support import (
    EXIT_ERROR,
    CliError,
    Console,
    configure_streams,
)

type _Handler = Callable[[argparse.Namespace, Console, Path], int]


def main(argv: Sequence[str] | None = None) -> int:
    configure_streams()
    console = Console(sys.stdout, sys.stderr)
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        args = parser.parse_args(raw)
    except ParseError as exc:
        if _asks_for_json(raw):
            console.print(_error_json(exc), end="")
        else:
            exc.parser.print_usage(console.err)
            console.err.write(f"{exc.parser.prog}: error: {exc}\n")
        return EXIT_ERROR
    handler: _Handler | None = getattr(args, "handler", None)
    if handler is None:
        parser.print_help(sys.stderr)
        return EXIT_ERROR
    with check_scope(enabled=True):
        return _run(args, console, handler)


def _run(args: argparse.Namespace, console: Console, handler: _Handler) -> int:
    try:
        return handler(args, console, Path.cwd())
    except (
        AnalysisError,
        CliError,
        ConfigError,
        json.JSONDecodeError,
        OSError,
        UnicodeError,
    ) as exc:
        if getattr(args, "format", None) == "json":
            console.print(_error_json(exc), end="")
        elif isinstance(exc, ConfigError):
            console.err.write(f"{exc}\n")
        else:
            console.error(_message(exc))
    return EXIT_ERROR


def _asks_for_json(argv: list[str]) -> bool:
    pairs = itertools.pairwise(argv)
    return "--format=json" in argv or ("--format", "json") in pairs


def _error_json(exc: Exception) -> str:
    from smelt.diagnostics.render.machine import (  # smelt: ignore[architecture/forbidden-local-import] -- Only a failed JSON command renders an error document.
        render_error_json,
    )

    if isinstance(exc, ConfigError):
        header, *_ = str(exc).splitlines()
        issues = []
        for issue in exc.issues:
            detail = {"location": issue.path or None, "message": issue.message}
            if issue.source:
                detail["file"] = issue.source
            issues.append(detail)
        return render_error_json(
            "config", header, config={"file": exc.source, "issues": issues}
        )
    kind, option, value = "analysis", None, None
    match exc:
        case CliError():
            kind, option, value = exc.kind, exc.option, exc.value
        case InvalidOptionError():
            kind, option, value = "usage", exc.option, exc.value
    given = (
        {"option": option, "value": value}
        if option is not None and value is not None
        else None
    )
    return render_error_json(kind, _message(exc), invalid_input=given)


def _message(exc: Exception) -> str:
    return f"invalid JSON: {exc}" if isinstance(exc, json.JSONDecodeError) else str(exc)
