import argparse
import re
from pathlib import Path
from typing import NoReturn

from smelt import __version__
from smelt.diagnostics.violation import RuleDomain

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
    parser.set_defaults(domain=None)
    _add_check(sub)
    _add_discovery(sub)
    _add_explain(sub)
    for domain in RuleDomain:
        group = sub.add_parser(
            domain.value, help=f"check and explore {domain.value} rules"
        )
        group.set_defaults(domain=domain)
        actions = group.add_subparsers(dest="action", required=True, metavar="COMMAND")
        _add_check(actions, domain)
        _add_rules(actions)
        _add_explain(actions)
        _add_domain_settings(actions, domain)
    _add_init(sub)
    _add_rules(sub)
    _add_config(sub)
    _add_legacy_policy(sub)
    _add_extensions(sub)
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


def _add_check(sub: _Subparsers, domain: RuleDomain | None = None) -> None:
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
        "--verbose",
        action="store_true",
        help="print the evidence of every finding, including indirect import "
        "findings, and what each ignore entry hid; with one selected "
        "rule this replaces the rule view",
    )
    check.add_argument(
        "--statistics",
        choices=["rule", "member"],
        help="show finding counts by rule or workspace member",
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
    if domain == RuleDomain.STYLE:
        check.set_defaults(strict_coverage=False)
    else:
        check.add_argument(
            "--strict-coverage",
            action="store_true",
            help="require every production source to be selected or excluded with a reason, "
            "and to have a role where layers or features are declared",
        )
    check.add_argument(
        "--show-coverage",
        action="store_true",
        help="include full policy details, per-file inventory and per-path ignore counts "
        "in JSON, or the inventory and ignore entry counts in text",
    )
    check.set_defaults(handler=commands.handler("check"))


def _add_discovery(sub: _Subparsers) -> None:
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


def _add_explain(sub: _Subparsers) -> None:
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


def _add_init(sub: _Subparsers) -> None:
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
        "--schema-file",
        action="store_true",
        help="write .smelt.schema.json beside the config for offline editors "
        "instead of naming the published schema",
    )
    init.set_defaults(handler=commands.handler("init"))


def _add_rules(sub: _Subparsers) -> None:
    rules = sub.add_parser("rules", help="browse rule families and project status")
    rules.add_argument("--format", choices=["text", "json"], default="text")
    listing = rules.add_mutually_exclusive_group()
    listing.add_argument(
        "--all", action="store_true", help="list every rule with status and integration"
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


def _add_config(sub: _Subparsers) -> None:
    config = sub.add_parser("config", help="inspect and maintain project configuration")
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
        "migrate", help="preview layer, rule and schema updates"
    )
    migrate.add_argument(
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


def _add_domain_settings(actions: _Subparsers, domain: RuleDomain) -> None:
    show = actions.add_parser(
        "show", help=f"print the resolved {domain.value} configuration"
    )
    show.add_argument("--format", choices=["yaml", "json"], default="yaml")
    show.set_defaults(handler=commands.handler("config_show"), sources=False)
    if domain == RuleDomain.STYLE:
        _add_style_sync(actions)
    else:
        init = actions.add_parser(
            "init", help="move project boundaries into .smelt/architecture.yml"
        )
        init.set_defaults(handler=commands.handler("architecture_init"))


def _add_legacy_policy(sub: _Subparsers) -> None:
    policy = sub.add_parser(
        "policy", description="Use smelt style sync to manage the House Style."
    )
    actions = policy.add_subparsers(dest="action", metavar="ACTION", required=True)
    _add_style_sync(actions)
    check = actions.add_parser(
        "check", help="check shared settings, schema references and the installed skill"
    )
    check.add_argument("--active", action="store_true")
    check.set_defaults(handler=commands.handler("style_sync"))
    show = actions.add_parser(
        "show", help="review shared settings and local deviations"
    )
    show.set_defaults(handler=commands.handler("style_sync"), check=False)


def _add_style_sync(actions: _Subparsers) -> None:
    sync = actions.add_parser(
        "sync", help="copy the optional House Style to .smelt/style.yml"
    )
    sync.set_defaults(handler=commands.handler("style_sync"))
    mode = sync.add_mutually_exclusive_group()
    mode.add_argument(
        "--force", action="store_true", help="replace an unrecognized style file"
    )
    mode.add_argument(
        "--check", action="store_true", help="check for drift without writing files"
    )
    sync.add_argument(
        "--active",
        action="store_true",
        help="with --check, also require the project to extend .smelt/style.yml and "
        "report outdated schema lines, an outdated skill and redundant settings",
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
