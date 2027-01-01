from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import yaml

from smelt.config.base_versions import CURRENT_VERSION
from smelt.config.models import TEST_PARAMETERS
from smelt.config.policy_format import export_policy
from smelt.diagnostics.violation import IMPORT_CYCLE

from .domain_config import domain_view

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from pydantic import JsonValue

    from smelt.config import LoadedConfig
    from smelt.config.documents import JsonObject
    from smelt.config.extended_lists import ExtendedList
    from smelt.config.models import SmeltConfig
    from smelt.config.replaced_lists import DroppedEntries
    from smelt.diagnostics.violation import RuleDomain

    from .rules.dormant import DormantRule
    from .rules.settings import RuleOrigin, RuleSettings


@dataclass(frozen=True, slots=True)
class EffectivePolicy:
    config: Mapping[str, JsonValue]
    rule_sources: Mapping[str, RuleOrigin]
    dropped_entries: tuple[DroppedEntries, ...]
    extended_lists: tuple[ExtendedList, ...] = ()
    dormant_rules: tuple[DormantRule, ...] = ()

    def to_yaml(self) -> str:
        parts = [
            *(f"# {item.summary()}\n" for item in self.dropped_entries),
            *(f"# {item.summary()}\n" for item in self.extended_lists),
            *(f"# {item.summary()}\n" for item in self.dormant_rules),
        ]
        for section, value in self.config.items():
            if section == "rules" and isinstance(value, dict) and value:
                parts.extend(self._rule_lines(value))
            else:
                parts.append(dump_yaml({section: value}))
        return "".join(parts)

    def _rule_lines(self, rules: Mapping[str, JsonValue]) -> Iterator[str]:
        yield "rules:\n"
        for name, setting in rules.items():
            first, *rest = dump_yaml({name: setting}).splitlines()
            origin = self.rule_sources.get(name)
            comment = f"  # {_origin_label(name, origin)}" if origin else ""
            yield f"  {first}{comment}\n"
            yield from (f"  {line}\n" for line in rest)


def effective_policy(
    settings: RuleSettings, *, domain: RuleDomain | None = None
) -> EffectivePolicy:
    config = settings.config
    base = config.declared_workspace_base
    compact = (
        base is not None or config.version == CURRENT_VERSION or domain is not None
    )
    data = (base or config).model_dump(
        mode="json",
        by_alias=True,
        exclude={"members": True, "tests": set(TEST_PARAMETERS)},
        exclude_none=compact,
        exclude_unset=compact,
    )
    data["rules"], sources = _effective_rules(settings, data.get("rules", {}))
    if not compact and IMPORT_CYCLE not in data["rules"]:
        _drop_undeclared_scopes(config, data)
    ordered = {name: data[name] for name in type(config).model_fields if name in data}
    if domain is not None:
        ordered["version"] = CURRENT_VERSION
        rules = settings.rules.in_domain(domain)
        scoped = domain_view(export_policy(ordered), domain, rules=rules)
        owners = {key: item for key, item in sources.items() if rules.lookup(key)}
        waiting = tuple(
            item for key, item in settings.dormant.items() if rules.lookup(key)
        )
        return EffectivePolicy(scoped, owners, (), dormant_rules=waiting)
    return EffectivePolicy(
        export_policy(ordered),
        sources,
        settings.loaded.dropped_entries(),
        settings.loaded.extended_lists(),
        tuple(settings.dormant.values()),
    )


def declared_origins(
    loaded: LoadedConfig, rule_sources: Mapping[str, RuleOrigin]
) -> dict[str, str]:
    origins = {key: file for key, file in loaded.origins.items() if "[" not in key}
    files = {
        loaded.display_source(path.as_posix()): path.as_posix()
        for path in loaded.inputs
    }
    for name, origin in rule_sources.items():
        entry = f"rules.{name}"
        if entry not in origins:
            continue
        if origin.key == entry and origin.file in files:
            origins[entry] = files[origin.file]
        elif origin.source in ("default", "policy"):
            del origins[entry]
    if loaded.uses_rule_options:
        return {loaded.option_path(key): file for key, file in origins.items()}
    return origins


def dump_yaml(data: object) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def _drop_undeclared_scopes(config: SmeltConfig, data: dict[str, Any]) -> None:
    graph = config.architecture.import_graph
    if "cycles" not in graph.model_fields_set:
        del data["architecture"]["import_graph"]["cycles"]


def _effective_rules(
    settings: RuleSettings, declared: Mapping[str, JsonValue]
) -> tuple[JsonObject, dict[str, RuleOrigin]]:
    entries = {
        code: entry
        for key, entry in declared.items()
        if (code := settings.codes.get(key)) is not None
    }
    rules = {key: entry for key, entry in declared.items() if key not in settings.codes}
    sources: dict[str, RuleOrigin] = {}
    for rule in settings.rules.rules:
        origin = settings.origin(rule)
        entry = entries.get(rule.code)
        if origin is not None:
            sources[rule.name] = origin
        elif entry is None or rule.code in settings.dormant:
            continue
        state = settings.global_value(rule) or "off"
        rules[rule.name] = (
            {"state": state} | entry | {"state": state}
            if isinstance(entry, dict)
            else state
        )
    return rules, sources


def _origin_label(name: str, origin: RuleOrigin) -> str:
    if origin.key is None or origin.key == f"rules.{name}":
        return f"{origin.source}: {origin.file}" if origin.file else origin.source
    return f"{origin.source}: {origin.key} in {origin.file}"
