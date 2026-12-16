"""Round-trip legacy policy files into version 3 while preserving comments."""

from __future__ import annotations

import io
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.tokens import CommentToken

from smelt.config.errors import ConfigError, ConfigIssue, did_you_mean
from smelt.config.models import (
    ALL_RULES,
    LIMIT_RULES,
    TEST_PARAMETERS,
    UNCOVERED_SOURCE,
    PackageBoundary,
)
from smelt.engine.merge_keys import expand_merge_keys, restore_merge_keys
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import (
    removal_reason,
    replacement_selectors,
    v2_rule_name,
    v2_rule_names,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from smelt.engine.merge_keys import MergeKey
    from smelt.rules.base import RuleContract, RuleSet

_CURRENT_VERSION = 3
_LEVELS = ("off", "hint", "warning", "error")


class RuleEnablement(NamedTuple):
    """A rule a policy enabled implicitly, the rules map path and its severity."""

    path: tuple[str, ...]
    name: str
    severity: str


@dataclass(frozen=True, slots=True)
class Migration:
    text: str
    notes: tuple[str, ...]
    configured_rules: frozenset[str] = frozenset()


class LayerModuleMigration:
    """Rewrite one architecture per inheritance chain, from base to derived."""

    def __init__(self) -> None:
        self._inherited: dict[str, list[str]] = {}

    def migrate(
        self, text: str, effective: Mapping[str, object], *, final: bool
    ) -> Migration:
        raw = effective.get("architecture")
        previous = self._inherited
        self._inherited = _legacy_layer_modules(raw, final=final)
        if (
            not previous
            and not self._inherited
            and (not isinstance(raw, dict) or "modules" not in raw)
        ):
            return Migration(text, ())

        yaml, root = _load(text)
        architecture = root.get("architecture")
        if not isinstance(architecture, CommentedMap):
            return Migration(text, ())
        original = _Original(text, deepcopy(root))
        architecture = _detach_merged_modules(root, architecture)
        legacy = architecture.pop("modules", None)
        if isinstance(legacy, CommentedMap):
            # Even an empty map declared an architecture in a workspace member.
            _mapping(architecture, "layers")
            if comment := architecture.ca.items.pop("modules", None):
                architecture.ca.items.setdefault("layers", comment)
        layers = raw.get("layers", {}) if isinstance(raw, dict) else {}
        if isinstance(layers, dict):
            for layer in dict.fromkeys((*previous, *self._inherited)):
                spec = layers.get(layer)
                if not isinstance(spec, dict):
                    continue
                explicit = spec.get("modules", [])
                if not isinstance(explicit, list):
                    continue
                desired = self._inherited.get(layer, explicit)
                _write_layer_modules(
                    architecture,
                    layer,
                    desired,
                    inherited=previous.get(layer, explicit),
                    legacy=legacy,
                )
        notes = ["Moved architecture.modules to layer modules lists."]
        return _dump(yaml, root, original, notes=notes if root != original.tree else [])


def _detach_merged_modules(
    root: CommentedMap, architecture: CommentedMap
) -> CommentedMap:
    # A merged key would still appear through << after removing the local entry.
    if "modules" not in architecture or not any(
        "modules" in base for base in architecture.merge
    ):
        return architecture
    explicit = CommentedMap(architecture.items())
    explicit.ca.comment = architecture.ca.comment
    explicit.ca.items.update(architecture.ca.items)
    if architecture.fa.flow_style():
        explicit.fa.set_flow_style()
    root["architecture"] = explicit
    return explicit


def _legacy_layer_modules(raw: object, *, final: bool) -> dict[str, list[str]]:
    if not isinstance(raw, dict) or "modules" not in raw:
        return {}
    legacy = raw["modules"]
    if not isinstance(legacy, dict) or any(
        not isinstance(module, str) or not isinstance(layer, str)
        for module, layer in legacy.items()
    ):
        raise ConfigError(
            [ConfigIssue("architecture.modules", "expected a module-to-layer mapping")]
        )
    layers = raw.get("layers", {})
    if not isinstance(layers, dict):
        return {}  # The regular loader diagnoses an invalid layers value.
    converted: dict[str, list[str]] = {}
    for module, layer in legacy.items():
        if layer not in layers:
            if final:
                raise ConfigError(
                    [
                        ConfigIssue(
                            f"architecture.modules.{module}",
                            f'unknown layer "{layer}"{did_you_mean(layer, layers)}',
                        )
                    ]
                )
            continue  # A derived config may declare this layer.
        spec = layers[layer]
        if not isinstance(spec, dict) or not isinstance(
            explicit := spec.get("modules", []), list
        ):
            raise ConfigError(
                [
                    ConfigIssue(
                        f"architecture.layers.{layer}",
                        "expected a layer mapping with a modules list",
                    )
                ]
            )
        modules = converted.setdefault(layer, list(explicit))
        if module not in modules:
            modules.append(module)
    return converted


def _write_layer_modules(
    architecture: CommentedMap,
    layer: str,
    desired: list[str],
    *,
    inherited: list[str],
    legacy: object,
) -> None:
    # A declaration in this file replaces the list, even if the list is empty.
    layers = architecture.get("layers", {})
    spec = layers.get(layer, {}) if isinstance(layers, dict) else {}
    local = spec.get("modules") if isinstance(spec, dict) else None
    if desired == (inherited if local is None else local):
        return
    modules = deepcopy(local) if isinstance(local, CommentedSeq) else CommentedSeq()
    modules.extend(desired[len(modules) :])
    if isinstance(legacy, CommentedMap):
        for index, module in enumerate(modules):
            if comments := legacy.ca.items.get(module):
                modules.ca.items.setdefault(index, [comments[2], None, None, None])
    destinations = _mapping(architecture, "layers")
    destination = deepcopy(_mapping(destinations, layer))
    # Other layer definitions may use the original mapping through a YAML alias.
    destination.yaml_set_anchor(None)
    destination["modules"] = modules
    destinations[layer] = destination


def migrate_policy(
    text: str,
    *,
    inherited_rules: frozenset[str] = frozenset(),
    project_limits: frozenset[str] = frozenset(),
    review: bool = False,
) -> Migration:
    yaml, root = _load(text)
    before = deepcopy(root)
    original = _Original(text, before, expand_merge_keys(root))
    notes: list[str] = []
    if review:
        _v3_layout(root, notes, review=True)
        _split_merged_rules(root)
        return _dump(yaml, root, original, notes=notes)
    _structure(root)
    _coverage(root, notes)
    catalog = build_rule_set(lazy=True)
    for settings in _rule_settings(root):
        _rules(settings, catalog, notes)
    if project_limits and isinstance(rules := root.get("rules"), CommentedMap):
        _preserve_limit_caps(
            rules, catalog, project_limits - inherited_rules, notes=notes
        )
    _limits(root, catalog, notes, inherited_rules=inherited_rules)
    _v3_layout(root, notes)
    if isinstance(ignore := root.get("ignore"), list):
        _ignore_entries(ignore, notes)
    configured = inherited_rules | _configured_rules(root.get("rules"), catalog)
    return replace(
        _dump(yaml, root, original, notes=notes), configured_rules=configured
    )


def drop_removed_rules(text: str) -> Migration:
    """Delete the selectors of removed rules from a current file, changing nothing else."""
    yaml, root = _load(text)
    before = deepcopy(root)
    original = _Original(text, before, expand_merge_keys(root))
    notes: list[str] = []
    for settings in _rule_settings(root):
        _drop_removed_rules(settings, notes)
    if isinstance(ignore := root.get("ignore"), list):
        _drop_removed_ignores(ignore, notes)
    return _dump(yaml, root, original, notes=notes)


def project_limit_rules(texts: Iterable[str]) -> frozenset[str]:
    """Identify the legacy limits that implicitly enabled rules project-wide."""
    codes: set[str] = set()
    for text in texts:
        _, root = _load(text)
        for section in ("style", "structure", "tests"):
            if isinstance(options := root.get(section), dict):
                codes.update(
                    code for key, code in LIMIT_RULES.items() if key in options
                )
    return frozenset(codes)


def enable_rules(text: str, entries: Sequence[RuleEnablement]) -> Migration:
    """Add ``name: severity`` to each rules map, at its path, that lacks the rule.

    A declared policy no longer enables its rule, so a migration names every
    rule the policy used to enable.
    """
    yaml, root = _load(text)
    before = deepcopy(root)
    original = _Original(text, before, expand_merge_keys(root))
    notes: list[str] = []
    for path, name, severity in entries:
        settings = root
        for key in path:
            settings = _mapping(settings, key)
        if name not in settings:
            _append(settings, name, severity)
            notes.append(
                f"Enabled {name} in {'.'.join(path)}; its policy enabled it implicitly before."
            )
    return _dump(yaml, root, original, notes=notes)


def _rule_settings(root: CommentedMap) -> Iterator[Any]:
    """The project rules and the rules of v2 contracts and v3 overrides."""
    yield root.get("rules")
    style = root.get("style")
    scopes = [
        style.get("overrides") if isinstance(style, dict) else None,
        root.get("overrides"),
    ]
    for overrides in scopes:
        if isinstance(overrides, dict):
            for policy in overrides.values():
                if isinstance(policy, dict):
                    yield policy.get("rules")


def _ignore_entries(ignore: list[Any], notes: list[str]) -> None:
    _drop_removed_ignores(ignore, notes)
    for index in reversed(range(len(ignore))):
        entry = ignore[index]
        if not isinstance(entry, dict) or not isinstance(old := entry.get("rule"), str):
            continue
        replacements = replacement_selectors(old)
        if replacements:
            entry["rule"] = replacements[0]
            for new in reversed(replacements[1:]):
                extra = deepcopy(entry)
                extra["rule"] = new
                ignore.insert(index + 1, extra)


def _drop_removed_ignores(ignore: list[Any], notes: list[str]) -> None:
    for index in reversed(range(len(ignore))):
        entry = ignore[index]
        if (
            isinstance(entry, dict)
            and isinstance(old := entry.get("rule"), str)
            and (reason := removal_reason(old))
        ):
            del ignore[index]
            notes.append(
                f"Removed the ignore entry for {old}: the rule was removed because {reason}."
            )


def _v3_layout(root: CommentedMap, notes: list[str], *, review: bool = False) -> None:
    version = root.get("version")
    if version == _CURRENT_VERSION:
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
        _move(style, "overrides", root, new="overrides")
        _parameter(
            style,
            "anonymous_dict_min_keys",
            root,
            destination=("modeling/anonymous-dict-return", "min_keys"),
        )
        if not style:
            del root["style"]
    _nest_overrides(root)
    tests = root.get("tests")
    if isinstance(tests, CommentedMap):
        for option, (name, field) in TEST_PARAMETERS.items():
            _parameter(
                tests,
                option,
                root,
                destination=(name, field),
                passive=not review and field != "repeated_cleanup",
            )
        if not tests:
            del root["tests"]


def _split_merged_rules(root: CommentedMap) -> None:
    """Compare a merged v3 name as each v2 rule it stands for."""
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
                    # A setting of the former rule stays visible as a conflict.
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
                destination=("modeling/anonymous-dict-return", "min_keys"),
            )
            for key in list(entry):
                if key not in {"match", "rules", "style"}:
                    _move(entry, key, _mapping(entry, "style"), new=key)


def _parameter(
    source: CommentedMap,
    key: str,
    owner: CommentedMap,
    *,
    destination: tuple[str, str],
    passive: bool = False,
) -> None:
    if key not in source:
        return
    rule, field = destination
    rules = _mapping(owner, "rules")
    # The review still needs the original selector to explain its rename.
    # Attach the parameter to that entry instead of selecting the rule twice.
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
                    f"choose a severity or off for {rule} before moving this passive option",
                )
            ]
        )
    if rule in rules and not isinstance(rules[rule], CommentedMap):
        rules[rule] = CommentedMap([("severity", rules[rule])])
    setting = _mapping(rules, rule)
    _move(source, key, setting, new=field)
    value = setting[field]
    if isinstance(value, dict) and "value" in value and "reason" in value:
        if "reason" in setting and setting["reason"] != value["reason"]:
            raise ConfigError(
                [ConfigIssue(rule, "reconcile the two reasons before migration")]
            )
        setting["reason"] = value["reason"]
        setting[field] = value["value"]


def _load(text: str) -> tuple[YAML, CommentedMap]:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 100
    yaml.indent(mapping=2, sequence=4, offset=2)
    try:
        root = yaml.load(text)
    except YAMLError as exc:
        raise ConfigError([ConfigIssue("", str(exc))]) from exc
    if root is None:
        return yaml, CommentedMap()
    if not isinstance(root, CommentedMap):
        raise ConfigError([ConfigIssue("", "expected a YAML mapping")])
    return yaml, root


class _Original(NamedTuple):
    """A file as loaded: its text, a copy of its tree and the merge keys it used."""

    text: str
    tree: CommentedMap
    merges: tuple[MergeKey, ...] = ()


def _dump(
    yaml: YAML, root: CommentedMap, original: _Original, *, notes: list[str]
) -> Migration:
    if root == original.tree:
        return Migration(original.text, tuple(notes))
    output = _write(yaml, root)
    if original.merges:
        restored = restore_merge_keys(root, original.merges)
        candidate = _write(yaml, root)
        if _resolved(candidate) == _resolved(output):
            output = candidate
            notes.extend(
                f"Wrote out {path} without <<: its anchored source changed shape in version 3."
                for path in restored
            )
        else:
            notes.append(
                "Wrote out every << merge: the restored anchors did not resolve "
                "to the same policy."
            )
    return Migration(output, tuple(notes))


def _write(yaml: YAML, root: CommentedMap) -> str:
    output = io.StringIO()
    yaml.dump(root, output)
    return output.getvalue()


def _resolved(text: str) -> object:
    loader = YAML(typ="safe", pure=True)
    return loader.load(text)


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
    rules = _mapping(root, "rules")
    if UNCOVERED_SOURCE not in rules:
        _append(rules, UNCOVERED_SOURCE, "error")
    notes.append(
        f"Replaced project.coverage: strict with rules.{UNCOVERED_SOURCE}: error."
    )


class _LimitScope(NamedTuple):
    """Where limit options are read and the mapping whose rules receive them."""

    location: str
    options: Any
    owner: CommentedMap


def _limits(
    root: CommentedMap,
    catalog: RuleSet,
    notes: list[str],
    *,
    inherited_rules: frozenset[str],
) -> None:
    """Move each max_* option into the max of its rule entry in the same scope."""
    style = root.get("style")
    scopes = [
        _LimitScope("style", style, root),
        _LimitScope("tests", root.get("tests"), root),
    ]
    if isinstance(style, CommentedMap) and isinstance(
        overrides := style.get("overrides"), CommentedMap
    ):
        scopes.extend(
            _LimitScope(f"style.overrides.{name}", policy, policy)
            for name, policy in overrides.items()
            if isinstance(policy, CommentedMap)
        )
    for location, options, owner in scopes:
        if not isinstance(options, CommentedMap):
            continue
        configured = inherited_rules | _configured_rules(root.get("rules"), catalog)
        for option, key in LIMIT_RULES.items():
            if option not in options:
                continue
            value = options.pop(option)
            reason = None
            if isinstance(value, dict) and "value" in value:
                value, reason = value["value"], value.get("reason")
            rules = _mapping(owner, "rules")
            if key not in rules:
                entry = CommentedMap()
                # An inherited severity, including off, still governs a local limit.
                if key not in configured:
                    rule = catalog.lookup(key)
                    entry["severity"] = (
                        _limit_severity(rule, root.get("rules"), rules)
                        if rule
                        else "warning"
                    )
                entry["max"] = value
                if reason is not None:
                    entry["reason"] = reason
                entry.fa.set_flow_style()
                _append(rules, key, entry)
            elif isinstance(current := rules[key], dict):
                current["max"] = value
            else:
                entry = CommentedMap([("severity", current), ("max", value)])
                entry.fa.set_flow_style()
                rules[key] = entry
            prefix = "" if owner is root else f"{location}."
            notes.append(f"Moved {location}.{option} to {prefix}rules.{key}.max.")
        if not options and owner is root:
            del root[location]


def _preserve_limit_caps(
    rules: CommentedMap, catalog: RuleSet, codes: frozenset[str], *, notes: list[str]
) -> None:
    """Name an implicit rule in the base where a cap first applied to it."""
    pending = codes - _configured_rules(rules, catalog)
    for rule in catalog.rules:
        if rule.code in pending and _limit_cap(rule, rules) is not None:
            severity = _limit_severity(rule, rules)
            key = rule.name
            if isinstance(entry := rules.get(key), dict):
                entry["severity"] = severity
            else:
                _append(rules, key, severity)
            notes.append(
                f"Preserved {rule.name} severity {severity} from a broad selector."
            )


def _limit_severity(rule: RuleContract, *layers: object) -> str:
    """Keep the caps that applied before the limit's rule was named."""
    default = rule.default_severity.value
    rank = _severity(default, default)
    for settings in layers:
        if not isinstance(settings, dict):
            continue
        cap = _limit_cap(rule, settings)
        if cap is not None:
            rank = min(rank, _severity(cap, default))
    return _LEVELS[rank]


def _limit_cap(rule: RuleContract, rules: dict[str, object]) -> object:
    return rules.get(rule.category.value, rules.get(ALL_RULES))


def _configured_rules(settings: Any, catalog: RuleSet) -> set[str]:
    if not isinstance(settings, dict):
        return set()
    return {
        rule.code
        for key, value in settings.items()
        if (value.get("severity") if isinstance(value, dict) else value) is not None
        if isinstance(key, str) and (rule := catalog.lookup(key)) is not None
    }


def _structure(root: CommentedMap) -> None:
    architecture = root.get("architecture")
    if isinstance(architecture, CommentedMap):
        _move(architecture, "imports", architecture, new="import_graph")
    tests = root.get("tests")
    if isinstance(tests, CommentedMap):
        _move(tests, "unmirrored", tests, new="mirror_exclude")
        _move(tests, "forbid_mocks_in", tests, new="forbidden_mock_paths")
    _move(root, "structure", root, new="style")
    style = root.get("style")
    if not isinstance(style, CommentedMap):
        return
    _move(style, "module_import_exempt", style, new="module_import_exemptions")
    if "canonical_exports" in style:
        _move(
            style,
            "canonical_exports",
            _mapping(root, "architecture"),
            new="canonical_exports",
        )
    if "contracts" not in style:
        return
    _move(style, "contracts", style, new="overrides")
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
        _move(policy, "module_import_exempt", policy, new="module_import_exemptions")
        _move(policy, "bundle_imports_at", policy, new="min_imports_to_bundle")
        _move(policy, "export_at", policy, new="min_importers_to_export")
        boundary = [
            key
            for key in policy
            if key != "match" and key in PackageBoundary.model_fields
        ]
        if not boundary:
            continue
        packages = _mapping(_mapping(root, "architecture"), "packages")
        if len(boundary) + int("match" in policy) == len(policy):
            _move(overrides, name, packages, new=name)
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
        package = _mapping(packages, name)
        if "match" in policy:
            package["match"] = policy["match"]
        for key in boundary:
            _move(policy, key, package, new=key)


def _rules(settings: Any, catalog: RuleSet, notes: list[str]) -> None:
    if not isinstance(settings, CommentedMap):
        return
    _drop_removed_rules(settings, notes)
    for old in list(settings):
        if not isinstance(old, str) or not (replacements := replacement_selectors(old)):
            continue
        value = settings[old]
        for key in replacements:
            rule = catalog.lookup(key)
            if rule is None:
                raise ConfigError(
                    [
                        ConfigIssue(
                            old,
                            f"unknown replacement {key}; review this selector manually",
                        )
                    ]
                )
            new = rule.name
            if new in settings:
                winner = max(
                    (settings[new], value),
                    key=lambda v: _severity(v, rule.default_severity.value),
                )
                settings[new] = winner
                # ruamel attaches inline and following comment lines to the value.
                if (
                    key == replacements[0]
                    and (comments := settings.ca.items.get(old))
                    and (token := comments[2])
                ):
                    lines = [
                        line.strip().removeprefix("#").lstrip()
                        for line in token.value.splitlines()
                    ]
                    settings.yaml_set_comment_before_after_key(
                        new, before="\n".join(lines), indent=settings.lc.col
                    )
                notes.append(f"Merged {old} into {new}, retaining severity {winner}.")
            elif key == replacements[0]:
                _move(settings, old, settings, new=new)
            else:
                settings[new] = deepcopy(value)
        settings.pop(old, None)


def _drop_removed_rules(settings: Any, notes: list[str]) -> None:
    if not isinstance(settings, CommentedMap):
        return
    for old in list(settings):
        if isinstance(old, str) and (reason := removal_reason(old)):
            del settings[old]
            notes.append(f"Removed rules.{old}: the rule was removed because {reason}.")


def _severity(setting: Any, default: str) -> int:
    value = setting.get("severity") if isinstance(setting, dict) else setting
    if value == "on":
        value = default
    if value not in _LEVELS:
        raise ConfigError(
            [ConfigIssue("rules", f"cannot merge unknown severity {value!r}")]
        )
    return _LEVELS.index(value)


def _append(mapping: CommentedMap, key: str, value: object) -> None:
    """Append a key, keeping the blank lines and comments that close the mapping after it."""
    last = next(reversed(mapping), None) if mapping else None
    comments = mapping.ca.items.get(last) if last is not None else None
    token = comments[2] if comments and len(comments) > 2 else None  # noqa: PLR2004 - ruamel keeps the value comment third
    mapping[key] = value
    if token is None:
        return
    # An inline comment stays with its entry; the lines after it close the mapping.
    inline, newline, closing = token.value.partition("\n")
    if not inline.strip():
        mapping.ca.items[key] = mapping.ca.items.pop(last)
        return
    if not closing:
        return
    token.value = inline + newline
    mapping.ca.items[key] = [
        None,
        None,
        CommentToken(newline + closing, token.start_mark),
        None,
    ]


def _mapping(parent: CommentedMap, name: str) -> CommentedMap:
    value = parent.setdefault(name, CommentedMap())
    if not isinstance(value, CommentedMap):
        raise ConfigError(
            [ConfigIssue(name, "expected a mapping; migrate this section manually")]
        )
    return value


def _move(source: CommentedMap, old: str, target: CommentedMap, *, new: str) -> None:
    if old not in source:
        return
    if new in target:
        raise ConfigError(
            [
                ConfigIssue(
                    old,
                    f"destination {new} already exists; reconcile the entries manually",
                )
            ]
        )
    index = list(source).index(old) if source is target else len(target)
    comment = source.ca.items.pop(old, None)
    target.insert(index, new, source.pop(old))
    if comment is not None:
        target.ca.items[new] = comment
