from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml.comments import CommentedMap

from smelt.config import ConfigError, ConfigIssue
from smelt.config.architecture import PackageBoundary
from smelt.config.models import (
    DICT_KEYS_PARAMETER,
    LIMIT_RULES,
    TEST_PARAMETERS,
    UNCOVERED_SOURCE,
    RuleParameter,
)
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import (
    replacement_selectors,
    v2_rule_name,
    v2_rule_names,
)

from .layer_migration import migrate_architecture, split_layer_settings
from .legacy_bindings import legacy_level
from .limit_migration import (
    configured_rules,
    migrate_limits,
    preserve_limit_caps,
    severity_rank,
)
from .policy_document import (
    Migration,
    ScalarEdit,
    append_entry,
    begin_migration,
    child_mapping,
    drop_removed_rules,
    edit_scalars,
    load_policy,
    move_entry,
    rule_maps,
    write_migration,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from smelt.rules.base import RuleSet

_CATALOG_VERSION = 3
_BINDING_VERSION = 5


class RuleEnablement(NamedTuple):
    path: tuple[str, ...]
    name: str


def migrate_policy(
    text: str,
    *,
    inherited_rules: frozenset[str] = frozenset(),
    project_limits: frozenset[str] = frozenset(),
    review: bool = False,
) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    if review:
        drop_removed_rules(root, notes)
        _v3_layout(root, notes, review=True)
        _split_merged_rules(root)
        return write_migration(yaml, root, original, notes=notes)
    _structure(root)
    _coverage(root, notes)
    drop_removed_rules(root, notes)
    catalog = build_rule_set(lazy=True)
    _rules(root.get("rules"), catalog, notes)
    style = root.get("style")
    if isinstance(style, dict) and isinstance(
        overrides := style.get("overrides"), dict
    ):
        for policy in overrides.values():
            if isinstance(policy, dict):
                _rules(policy.get("rules"), catalog, notes)
    if project_limits and isinstance(rules := root.get("rules"), CommentedMap):
        preserve_limit_caps(
            rules, catalog, project_limits - inherited_rules, notes=notes
        )
    migrate_limits(root, catalog, notes, inherited_rules=inherited_rules)
    _v3_layout(root, notes)
    _split_ignored_selectors(root.get("ignore"))
    configured = inherited_rules | configured_rules(root.get("rules"), catalog)
    return replace(
        write_migration(yaml, root, original, notes=notes), configured_rules=configured
    )


def project_limit_rules(texts: Iterable[str]) -> frozenset[str]:
    codes: set[str] = set()
    for text in texts:
        _, root = load_policy(text)
        for section in ("style", "structure", "tests"):
            if isinstance(options := root.get(section), dict):
                codes.update(
                    code for key, code in LIMIT_RULES.items() if key in options
                )
    return frozenset(codes)


def enable_rules(text: str, entries: Sequence[RuleEnablement]) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    for path, name in entries:
        settings = root
        for key in path:
            settings = child_mapping(settings, key)
        if name not in settings:
            append_entry(settings, name, "on")
            notes.append(
                f"Enabled {name} in {'.'.join(path)}; its policy enabled it implicitly before."
            )
    return write_migration(yaml, root, original, notes=notes)


def binding_policy(
    text: str,
    *,
    legacy_path: str | None = None,
    inherited_layers: set[str] | None = None,
) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    drop_removed_rules(root, notes)
    version = root.get("version")
    if version in (3, 4):
        root["version"] = _BINDING_VERSION
        notes.append(f"Updated version {version} to version {_BINDING_VERSION}.")
    if legacy_path and version != _BINDING_VERSION:
        migrate_architecture(root, legacy_path)
        if root.get("overrides"):
            notes.append(
                "Review overlapping overrides. The later entry now wins tied matches."
            )
    split_layer_settings(root, inherited_layers, notes=notes)
    catalog = build_rule_set(lazy=True)
    for location, rules in rule_maps(root):
        _convert(rules, location, notes, catalog=catalog)
    if not original.merges and root != original.tree:
        candidate = edit_scalars(original.text, _binding_scalars(original.tree))
        if candidate is not None and load_policy(candidate)[1] == root:
            return Migration(candidate, tuple(notes))
    return write_migration(yaml, root, original, notes=notes)


def split_rules(text: str) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    for _, rules in rule_maps(root):
        for old in list(rules):
            if isinstance(old, str) and len(targets := replacement_selectors(old)) > 1:
                _split_rule(rules, old, targets, notes=notes)
    _split_ignored_selectors(root.get("ignore"), splits_only=True)
    return write_migration(yaml, root, original, notes=notes)


def _binding_scalars(tree: CommentedMap) -> Iterator[ScalarEdit]:
    if (version := tree.get("version")) in (3, 4):
        line, column = tree.lc.value("version")
        yield ScalarEdit(line, column, str(version), str(_BINDING_VERSION))
    for _, rules in rule_maps(tree):
        for selector, entry in rules.items():
            if isinstance(entry, CommentedMap):
                if "severity" not in entry:
                    continue
                line, column = entry.lc.key("severity")
                yield ScalarEdit(line, column, "severity", "state")
                if entry["severity"] in ("error", "warning", "hint"):
                    line, column = entry.lc.value("severity")
                    yield ScalarEdit(line, column, entry["severity"], "on")
            elif entry in ("error", "warning", "hint"):
                line, column = rules.lc.value(selector)
                yield ScalarEdit(line, column, entry, "on")


def _split_ignored_selectors(ignore: object, *, splits_only: bool = False) -> None:
    if not isinstance(ignore, list):
        return
    for index in reversed(range(len(ignore))):
        entry = ignore[index]
        if not isinstance(entry, dict) or not isinstance(old := entry.get("rule"), str):
            continue
        replacements = replacement_selectors(old)
        if replacements and (not splits_only or len(replacements) > 1):
            entry["rule"] = replacements[0]
            for new in reversed(replacements[1:]):
                extra = deepcopy(entry)
                extra["rule"] = new
                ignore.insert(index + 1, extra)


def _convert(
    rules: CommentedMap, location: str, notes: list[str], *, catalog: RuleSet
) -> None:
    disabled = legacy_level(rules.get("ALL")) == "off"
    for selector, entry in list(rules.items()):
        level = legacy_level(entry)
        if level is None:
            continue
        key = f"{location}.{selector}"
        if level not in ("hint", "warning", "error", "on", "off"):
            raise ConfigError([ConfigIssue(key, f"unknown rule setting {level!r}")])
        broad = selector == "ALL" or catalog.family_codes(str(selector)) is not None
        if broad and level != "off":
            if disabled or level == "on" or isinstance(entry, dict):
                raise ConfigError(
                    [
                        ConfigIssue(
                            key,
                            "name the affected rules individually before migration. "
                            "A family cap with ALL: off or a reason cannot be dropped safely.",
                        )
                    ]
                )
            del rules[selector]
            notes.append(f"Removed the {level} cap on {key}. It enabled no rules.")
            continue
        state = "off" if level == "off" else "on"
        if isinstance(entry, CommentedMap):
            move_entry(entry, "severity", entry, new="state")
            entry["state"] = state
        elif entry != state:
            rules[selector] = state
        if level in ("hint", "warning"):
            notes.append(f"Review {key}. Its {level} findings become binding.")


def _v3_layout(root: CommentedMap, notes: list[str], *, review: bool = False) -> None:
    version = root.get("version")
    if version == _CATALOG_VERSION:
        return
    if version in (1, 2):
        root["version"] = 3
        notes.append(f"Updated version {version} to version 3.")
    if root.get("suppressions") == {"require_reason": True}:
        del root["suppressions"]
    elif "suppressions" in root:
        raise ConfigError(
            [
                ConfigIssue(
                    "suppressions",
                    "inline exceptions require one full rule name and a reason. Review them before migration.",
                )
            ]
        )
    style = root.get("style")
    if isinstance(style, CommentedMap):
        move_entry(style, "overrides", root, new="overrides")
        _parameter(
            style,
            "anonymous_dict_min_keys",
            root,
            destination=DICT_KEYS_PARAMETER,
        )
        if not style:
            del root["style"]
    _nest_overrides(root)
    tests = root.get("tests")
    if isinstance(tests, CommentedMap):
        for option, parameter in TEST_PARAMETERS.items():
            _parameter(
                tests,
                option,
                root,
                destination=parameter,
                passive=not review and option != "repeated_cleanup",
            )
        if not tests:
            del root["tests"]


def _split_merged_rules(root: CommentedMap) -> None:
    overrides = root.get("overrides")
    scopes = [root, *(overrides.values() if isinstance(overrides, dict) else ())]
    for scope in scopes:
        rules = scope.get("rules") if isinstance(scope, dict) else None
        if not isinstance(rules, CommentedMap):
            continue
        names = [name for name in rules if isinstance(name, str)]
        configured = {v2_rule_name(name) for name in names}
        for name in names:
            sources = v2_rule_names(name)
            if len(sources) > 1:
                value = rules.pop(name)
                for source in sources:
                    if source not in configured:
                        rules[source] = deepcopy(value)


def _nest_overrides(root: CommentedMap) -> None:
    overrides = root.get("overrides")
    if isinstance(overrides, dict):
        for entry in overrides.values():
            if not isinstance(entry, CommentedMap):
                continue
            _parameter(
                entry,
                "anonymous_dict_min_keys",
                entry,
                destination=DICT_KEYS_PARAMETER,
            )
            for key in list(entry):
                if key not in {"match", "rules", "style"}:
                    move_entry(entry, key, child_mapping(entry, "style"), new=key)


def _parameter(
    source: CommentedMap,
    key: str,
    owner: CommentedMap,
    *,
    destination: RuleParameter,
    passive: bool = False,
) -> None:
    if key not in source:
        return
    rule, field = destination
    rules = child_mapping(owner, "rules")
    if rule not in rules:
        for selector in rules:
            if isinstance(selector, str) and replacement_selectors(selector) == (rule,):
                rule = selector
                break
    if passive and rule not in rules:
        raise ConfigError(
            [
                ConfigIssue(
                    key,
                    f"choose on or off for {rule} before moving this passive option",
                )
            ]
        )
    if rule in rules and not isinstance(rules[rule], CommentedMap):
        rules[rule] = CommentedMap([("severity", rules[rule])])
    setting = child_mapping(rules, rule)
    move_entry(source, key, setting, new=field)
    value = setting[field]
    if isinstance(value, dict) and "value" in value and "reason" in value:
        if "reason" in setting and setting["reason"] != value["reason"]:
            raise ConfigError(
                [ConfigIssue(rule, "reconcile the two reasons before migration")]
            )
        setting["reason"] = value["reason"]
        setting[field] = value["value"]


def _coverage(root: CommentedMap, notes: list[str]) -> None:
    project = root.get("project")
    if not isinstance(project, CommentedMap) or "coverage" not in project:
        return
    mode = project.pop("coverage")
    if not project:
        del root["project"]
    if mode != "strict":
        notes.append("Removed project.coverage; configured coverage is the default.")
        return
    rules = child_mapping(root, "rules")
    if UNCOVERED_SOURCE not in rules:
        append_entry(rules, UNCOVERED_SOURCE, "error")
    notes.append(
        f"Replaced project.coverage: strict with rules.{UNCOVERED_SOURCE}: error."
    )


def _structure(root: CommentedMap) -> None:
    architecture = root.get("architecture")
    if isinstance(architecture, CommentedMap):
        move_entry(architecture, "imports", architecture, new="import_graph")
    tests = root.get("tests")
    if isinstance(tests, CommentedMap):
        move_entry(tests, "unmirrored", tests, new="mirror_exclude")
        move_entry(tests, "forbid_mocks_in", tests, new="forbidden_mock_paths")
    move_entry(root, "structure", root, new="style")
    style = root.get("style")
    if not isinstance(style, CommentedMap):
        return
    move_entry(style, "module_import_exempt", style, new="module_import_exemptions")
    if "canonical_exports" in style:
        move_entry(
            style,
            "canonical_exports",
            child_mapping(root, "architecture"),
            new="canonical_exports",
        )
    if "contracts" not in style:
        return
    move_entry(style, "contracts", style, new="overrides")
    overrides = style.get("overrides")
    if not isinstance(overrides, CommentedMap):
        return
    _split_contracts(overrides, root)
    if not overrides:
        del style["overrides"]


def _split_contracts(overrides: CommentedMap, root: CommentedMap) -> None:
    for name, policy in list(overrides.items()):
        if not isinstance(policy, CommentedMap):
            continue
        move_entry(
            policy, "module_import_exempt", policy, new="module_import_exemptions"
        )
        move_entry(policy, "bundle_imports_at", policy, new="min_imports_to_bundle")
        move_entry(policy, "export_at", policy, new="min_importers_to_export")
        boundary = [
            key
            for key in policy
            if key != "match" and key in PackageBoundary.model_fields
        ]
        if not boundary:
            continue
        packages = child_mapping(child_mapping(root, "architecture"), "packages")
        if len(boundary) + int("match" in policy) == len(policy):
            move_entry(overrides, name, packages, new=name)
            continue
        if name in packages:
            raise ConfigError(
                [
                    ConfigIssue(
                        name,
                        "package policy already exists; reconcile the contracts manually",
                    )
                ]
            )
        package = child_mapping(packages, name)
        if "match" in policy:
            package["match"] = policy["match"]
        for key in boundary:
            move_entry(policy, key, package, new=key)


def _rules(settings: Any, catalog: RuleSet, notes: list[str]) -> None:
    if not isinstance(settings, CommentedMap):
        return
    for old in list(settings):
        if not isinstance(old, str) or not (replacements := replacement_selectors(old)):
            continue
        if len(replacements) > 1:
            _split_rule(settings, old, replacements, notes=notes)
            continue
        (key,) = replacements
        rule = catalog.lookup(key)
        if rule is None:
            message = f"unknown replacement {key}; review this selector manually"
            raise ConfigError([ConfigIssue(old, message)])
        new = rule.name
        if new not in settings:
            move_entry(settings, old, settings, new=new)
            continue
        winner = max(
            (settings[new], settings.pop(old)),
            key=lambda v: severity_rank(v, "error"),
        )
        settings[new] = winner
        if (comments := settings.ca.items.get(old)) and (token := comments[2]):
            lines = [
                line.strip().removeprefix("#").lstrip()
                for line in token.value.splitlines()
            ]
            settings.yaml_set_comment_before_after_key(
                new, before="\n".join(lines), indent=settings.lc.col
            )
        notes.append(f"Merged {old} into {new}, retaining severity {winner}.")


def _split_rule(
    rules: CommentedMap, old: str, targets: tuple[str, ...], *, notes: list[str]
) -> None:
    for target in targets:
        if target in rules:
            message = f"{target} is already configured here. Reconcile the entries before migration."
            raise ConfigError([ConfigIssue(old, message)])
    first, *others = targets
    move_entry(rules, old, rules, new=first)
    index = list(rules).index(first)
    for offset, target in enumerate(others, start=1):
        rules.insert(index + offset, target, deepcopy(rules[first]))
    notes.append(f"Split {old} into {', '.join(targets)}.")
