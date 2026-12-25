from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from smelt.analysis.context import AnalysisContext
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import ConfigError
from smelt.config.policy_format import export_policy
from smelt.config.ruff import render_ruff
from smelt.engine.effective_policy import declared_origins, dump_yaml, effective_policy
from smelt.engine.rules.settings import RuleSettings
from smelt.engine.schema import config_json_schema
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.config import LoadedConfig


def config_show(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    if args.format == "ruff":
        console.print(_ruff_toml(loaded, sources=args.sources), end="")
        return EXIT_OK
    try:
        settings = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
        if loaded.config.members or args.sources:
            settings.validate_packages(
                AnalysisContext(loaded.root, loaded.config, store=loaded.source)
            )
    except ConfigError as exc:
        explained = loaded.explain_error(exc)
        if explained is exc:
            raise
        raise explained from exc
    policy = effective_policy(settings)
    data: dict[str, Any] = dict(policy.config)
    text = policy.to_yaml()
    if args.sources:
        config = loaded.config
        data = {
            "config": data,
            "sources": [path.as_posix() for path in loaded.inputs],
            "origins": declared_origins(loaded, policy.rule_sources),
            "rule_selectors": settings.selector_rules,
            "rule_sources": {
                name: origin.to_json() for name, origin in policy.rule_sources.items()
            },
            "dropped_entries": [item.to_json() for item in policy.dropped_entries],
            "extended_lists": [item.to_json() for item in policy.extended_lists],
            "dormant_rules": [item.to_json() for item in policy.dormant_rules],
        }
        if config.project.workspace == "uv":
            data["workspace_members"] = {
                path: export_policy(
                    member.model_dump(mode="json", by_alias=True, exclude_unset=True)
                )
                for path, member in config.members.items()
            }
        if loaded.diagnostics:
            data["diagnostics"] = [str(issue) for issue in loaded.diagnostics]
        text = dump_yaml(data)
    if args.format == "json":
        console.print(json.dumps(data, indent=2))
    else:
        console.print(f"# resolved from {loaded.path.as_posix()}")
        console.print(text, end="")
    return EXIT_OK


def config_schema(args: argparse.Namespace, console: Console, cwd: Path) -> int:  # noqa: ARG001 -- Every command handler has this signature.
    console.print(json.dumps(config_json_schema(), indent=2))
    return EXIT_OK


def _ruff_toml(loaded: LoadedConfig, *, sources: bool) -> str:
    if sources:
        raise CliError("Use --sources with YAML or JSON to trace Ruff settings.")
    if not loaded.config.ruff:
        raise CliError("Declare ruff in smelt.yml or a base before exporting it.")
    return render_ruff(loaded.config.ruff)
