import argparse
import re
from pathlib import Path
from typing import NoReturn

from smelt import __version__

from . import commands
from .support import CliError

type _Subparsers = argparse._SubParsersAction[_Parser]

_INVALID_CHOICE = re.compile(r"argument ([^:]+): invalid choice: '([^']*)'")


class ParseError(CliError):
    def __init__(self, parser: argparse.ArgumentParser, message: str) -> None:
        choice = _INVALID_CHOICE.match(message)
        option, value = choice.groups() if choice else (None, None)
        super().__init__(message, option=option, value=value)
        self.parser = parser


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise ParseError(self, message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="smelt",
        description="Check Python code against the project's conventions.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Find a rule      smelt rules  →  smelt explain FAMILY  →  smelt explain RULE\n"
            "Try it           smelt check --select RULE\n"
            "Verify edits     smelt check --changed  →  smelt check --staged\n"
            "Inspect policy   smelt context PATH [PATH ...]\n"
            "Review policy    smelt rules --unconfigured --counts  →  smelt check"
        ),
    )
    parser.add_argument("--version", action="version", version=f"smelt {__version__}")
    parser.add_argument("--config", metavar="PATH", help="path to smelt.yml")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    _add_discovery(sub)
    _add_check(sub)
    _add_policy(sub)
    _add_extensions(sub)
    _add_maintenance(sub)
    _add_config(sub)
    _add_skill(sub)
    for command in sub.choices.values():
        _allow_local_config(command)
    return parser


def _allow_local_config(parser: argparse.ArgumentParser) -> None:
    if "--config" not in parser._option_string_actions:
        parser.add_argument(
            "--config",
            metavar="PATH",
            default=argparse.SUPPRESS,
            help="path to smelt.yml",
        )
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                _allow_local_config(child)


def _add_check(sub: _Subparsers) -> None:
    check = sub.add_parser("check", help="check the project against smelt.yml")
    check.add_argument(
        "paths", nargs="*", metavar="PATHS", help="only report these files"
    )
    scope = check.add_mutually_exclusive_group()
    scope.add_argument(
        "--changed",
        action="store_true",
        help="only report findings introduced since HEAD (incl. uncommitted files)",
    )
    scope.add_argument(
        "--staged",
        action="store_true",
        help="only report findings introduced by the Git index since HEAD",
    )
    check.add_argument(
        "--base",
        metavar="REF",
        help="compare --changed against the merge-base with REF",
    )
    check.add_argument(
        "--format",
        choices=["text", "concise", "json", "sarif", "github"],
        help="compact by default, text for source evidence, concise for one line per finding",
    )
    check.add_argument(
        "--select",
        action="append",
        default=[],
        metavar="CODES",
        help="run only these rule names, families or ALL. Rules that need configuration "
        "still need it in smelt.yml. Selecting meta/unused-suppression alone checks "
        "inline comments only. Run a full check for YAML ignore entries",
    )
    check.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="CODES",
        help="skip rule names, families or ALL; strict coverage remains mandatory",
    )
    check.add_argument(
        "--verbose",
        action="store_true",
        help="print the evidence of every finding, including indirect import "
        "findings, and what each ignore entry hid; with one selected "
        "rule this replaces the rule view",
    )
    check.add_argument(
        "--statistics",
        action="store_true",
        help="show counts per rule instead of each finding",
    )
    check.add_argument("--no-color", action="store_true")
    check.add_argument(
        "--by",
        choices=["rule", "member"],
        default="rule",
        help="group --statistics by rule (default) or workspace member",
    )
    check.add_argument("--no-debt", action="store_true", help="ignore the debt file")
    check.add_argument(
        "--no-cache",
        action="store_true",
        help="has no effect: checks keep no cache (kept for existing scripts)",
    )
    check.add_argument(
        "--fix",
        action="store_true",
        help="apply permitted source fixes, then check again (unsafe fixes need --unsafe-fixes)",
    )
    check.add_argument(
        "--diff",
        action="store_true",
        help="print the permitted fixes as a unified diff without writing; exit 1 when there are any",
    )
    check.add_argument(
        "--unsafe-fixes",
        action="store_true",
        help="with --fix or --diff, also apply fixes marked unsafe because they can change behavior",
    )
    check.add_argument(
        "--suggestions",
        action="store_true",
        help="with --diff, also show suggested edits that --fix never applies",
    )
    check.add_argument(
        "--strict-coverage",
        action="store_true",
        help="require every discovered production source to have a policy or a reasoned exclusion",
    )
    check.add_argument(
        "--show-coverage",
        action="store_true",
        help="include full policy details, per-file inventory and per-path ignore counts "
        "in JSON, or the inventory and ignore entry counts in text",
    )
    check.set_defaults(handler=commands.handler("check"))


def _add_discovery(sub: _Subparsers) -> None:
    version = sub.add_parser(
        "version", help="identify the installed checker and bundled policy"
    )
    version.add_argument("--format", choices=["text", "json"], default="text")
    version.set_defaults(handler=commands.handler("version"))

    rules = sub.add_parser("rules", help="browse rule families and project status")
    rules.add_argument("--format", choices=["text", "json"], default="text")
    listing = rules.add_mutually_exclusive_group()
    listing.add_argument(
        "--all", action="store_true", help="list every rule and its status"
    )
    listing.add_argument(
        "--integrations",
        action="store_true",
        help="list library-specific rules by integration",
    )
    listing.add_argument(
        "--unconfigured",
        action="store_true",
        help="list rules without an explicit setting or policy activation",
    )
    rules.add_argument(
        "--counts",
        action="store_true",
        help="with --unconfigured: check those rules once and order them by findings",
    )
    rules.set_defaults(handler=commands.handler("rules"))

    explain = sub.add_parser(
        "explain", help="find a smell in a family or see how to fix it"
    )
    explain.add_argument("rule", metavar="RULE|FAMILY")
    explain.add_argument("--format", choices=["text", "json"], default="text")
    explain.add_argument(
        "--verbose",
        action="store_true",
        help="include rationale, examples and configuration",
    )
    explain.set_defaults(handler=commands.handler("explain"))

    context = sub.add_parser(
        "context",
        help="show which policy applies to a feature, module or path",
    )
    context.add_argument("targets", nargs="*", metavar="FEATURE|MODULE|PATH")
    context.add_argument("--format", choices=["text", "json"], default="text")
    detail = context.add_mutually_exclusive_group()
    detail.add_argument(
        "--verbose",
        action="store_true",
        help="analyze current findings and show the full architecture briefing",
    )
    detail.add_argument(
        "--guide",
        action="store_true",
        help="print one instruction per active rule for writing the target "
        "and its tests; skips analysis",
    )
    context.set_defaults(handler=commands.handler("context"))


def _add_maintenance(sub: _Subparsers) -> None:
    init = sub.add_parser("init", help="write a starter smelt.yml")
    init.add_argument(
        "--config",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="write the config here (default: smelt.yml); its directory is the project root",
    )
    init.add_argument(
        "--force", action="store_true", help="overwrite the target if it exists"
    )
    init.add_argument(
        "--member",
        metavar="PATH",
        help="draft only this declared uv member; requires an existing root config",
    )
    init.add_argument(
        "--maintainability",
        action="store_true",
        help="write explicit source and test review rules into the starter",
    )
    init.add_argument(
        "--schema-file",
        action="store_true",
        help="write .smelt.schema.json beside the config for offline editors "
        "instead of naming the published schema",
    )
    init.set_defaults(handler=commands.handler("init"))

    debt = sub.add_parser("debt", help="record current violations as known debt")
    action = debt.add_mutually_exclusive_group()
    action.add_argument(
        "--prune", action="store_true", help="only remove resolved entries"
    )
    action.add_argument(
        "--show",
        action="store_true",
        help="inspect the stored baseline without changing it",
    )
    debt.add_argument(
        "paths", nargs="*", metavar="PATHS", help="filter --show by file or directory"
    )
    debt.add_argument(
        "--format",
        choices=["text", "json"],
        help="output format for --show (default: text)",
    )
    debt.set_defaults(handler=commands.handler("debt"))


def _add_config(sub: _Subparsers) -> None:
    config = sub.add_parser("config", help="show the resolved config or its schema")
    config_sub = config.add_subparsers(dest="config_command", metavar="ACTION")
    show = config_sub.add_parser("show", help="print the resolved config")
    show.add_argument("--format", choices=["yaml", "json"], default="yaml")
    show.add_argument(
        "--sources",
        action="store_true",
        help="include inherited input files and the origin of explicit settings",
    )
    show.set_defaults(handler=commands.handler("config_show"))
    migrate = config_sub.add_parser(
        "migrate", help="preview an upgrade to the current configuration format"
    )
    mode = migrate.add_mutually_exclusive_group()
    mode.add_argument(
        "--review-v5",
        action="store_true",
        help="preview binding rules and count findings that would start failing the default check",
    )
    mode.add_argument(
        "--review-v3",
        action="store_true",
        help="review v2 rule selections against the proposed v3 catalog without writing files",
    )
    mode.add_argument(
        "--write", action="store_true", help="apply the validated migration"
    )
    migrate.set_defaults(handler=commands.handler("config_migrate"))
    schema = config_sub.add_parser("schema", help="print the JSON schema")
    schema.set_defaults(handler=commands.handler("config_schema"))


def _add_extensions(sub: _Subparsers) -> None:
    packs = sub.add_parser(
        "extensions", help="build, synchronize and check static rule packs"
    )
    actions = packs.add_subparsers(dest="action", metavar="ACTION", required=True)
    build = actions.add_parser(
        "build", help="compile a Python rule pack without importing it"
    )
    build.add_argument(
        "source",
        nargs="?",
        type=Path,
        default=Path(".smelt/pack.py"),
        help="declaration file (default .smelt/pack.py)",
    )
    build.add_argument(
        "-o",
        "--output",
        type=Path,
        metavar="FILE",
        help="JSON file (default [src/]PACKAGE/smelt/NAMESPACE.json)",
    )
    build.add_argument(
        "--check",
        action="store_true",
        help="report missing or stale JSON without writing",
    )
    build.set_defaults(handler=commands.handler("extensions"))
    for action, help_text in (
        ("sync", "copy configured packs into .smelt/extensions"),
        ("check", "check that committed packs match installed distributions"),
    ):
        command = actions.add_parser(action, help=help_text)
        command.set_defaults(handler=commands.handler("extensions"))


def _add_policy(sub: _Subparsers) -> None:
    policy = sub.add_parser(
        "policy",
        help="manage shared Smelt settings",
        description="Manage the optional Smelt base beside pyproject.toml.",
    )
    actions = policy.add_subparsers(dest="action", metavar="ACTION", required=True)
    for action, help_text in (
        ("sync", "write .smelt/base.yml and update schema references"),
        ("check", "check the shared base, schema references and installed skill"),
        ("show", "show policy versions, sources and project settings"),
    ):
        command = actions.add_parser(action, help=help_text, description=help_text)
        command.set_defaults(handler=commands.handler("policy"))
        if action == "sync":
            command.add_argument(
                "--force", action="store_true", help="replace an unrecognized base file"
            )
        elif action == "check":
            command.add_argument(
                "--active",
                action="store_true",
                help="also require the project to extend the managed base",
            )


def _add_skill(sub: _Subparsers) -> None:
    skill = sub.add_parser("skill", help="install the official bundled Smelt skill")
    actions = skill.add_subparsers(dest="skill_command", metavar="ACTION")
    install = actions.add_parser("install", help="install or refresh the bundled skill")
    install.add_argument(
        "--destination",
        type=Path,
        default=Path(".agents/skills/smelt"),
        metavar="PATH",
        help="exact skill directory (default: .agents/skills/smelt)",
    )
    install.add_argument(
        "--force",
        action="store_true",
        help="replace the entire skill directory, including local edits",
    )
    install.set_defaults(handler=commands.handler("skill_install"))
