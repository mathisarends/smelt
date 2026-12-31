from __future__ import annotations

from copy import deepcopy

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from smelt.config import ConfigError, ConfigIssue
from smelt.config.parsing import OUTDATED_VERSION
from smelt.rules.renames import replacement_selectors

from .policy_document import (
    Migration,
    begin_migration,
    drop_removed_rules,
    load_policy,
    move_entry,
    rule_maps,
    write_migration,
)

_LAYER_SECTIONS = {
    "feature_path": "feature_paths",
    "root_path": "root_paths",
    "modules": "layer_modules",
    "third_party": "third_party",
}


def migrate_policy(text: str, *, inherited_layers: set[str] | None = None) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    if root.get("version") in (1, 2, 3, 4):
        raise ConfigError([ConfigIssue("version", OUTDATED_VERSION)])
    docs = root.get("docs")
    if isinstance(docs, CommentedMap) and "budgets" in docs:
        move_entry(docs, "budgets", docs, new="prose_budgets")
        notes.append("Renamed docs.budgets to docs.prose_budgets.")
    drop_removed_rules(root, notes)
    _split_layer_settings(root, inherited_layers, notes=notes)
    for _, rules in rule_maps(root):
        for old in list(rules):
            if isinstance(old, str) and len(targets := replacement_selectors(old)) > 1:
                _split_rule(rules, old, targets, notes=notes)
    _split_ignored_selectors(root.get("ignore"))
    return write_migration(yaml, root, original, notes=notes)


def _split_layer_settings(
    root: CommentedMap, inherited: set[str] | None, *, notes: list[str]
) -> None:
    arch = root.get("architecture")
    if not isinstance(arch, CommentedMap):
        return
    layers = arch.get("layers")
    if not isinstance(layers, CommentedMap):
        return
    inline = [
        (name, row) for name, row in layers.items() if isinstance(row, CommentedMap)
    ]
    for name, row in inline:
        spec = _split_layer(arch, name, row=row)
        if "may_depend_on" in spec:
            layers[name] = spec["may_depend_on"]
            if comment := spec.ca.items.get("may_depend_on"):
                layers.ca.items.setdefault(name, comment)
        elif inherited is not None and name in inherited:
            del layers[name]
        else:
            layers[name] = CommentedSeq()
    if inherited is not None:
        inherited.update(layers)
    if inline:
        if not layers:
            del arch["layers"]
        notes.append(
            "Separated layer dependencies from paths, module bindings and third-party policies."
        )


def _split_layer(arch: CommentedMap, name: str, *, row: CommentedMap) -> CommentedMap:
    spec = deepcopy(row)
    for key, section in _LAYER_SECTIONS.items():
        if key in spec:
            move_entry(spec, key, _child_mapping(arch, section), new=name)
    if unknown := spec.keys() - {"may_depend_on"}:
        key = next(iter(unknown))
        raise ConfigError(
            [ConfigIssue(f"architecture.layers.{name}.{key}", "unknown layer setting")]
        )
    return spec


def _child_mapping(parent: CommentedMap, name: str) -> CommentedMap:
    if name not in parent:
        parent.insert(_section_position(parent), name, CommentedMap())
    value = parent[name]
    if not isinstance(value, CommentedMap):
        raise ConfigError(
            [ConfigIssue(name, "expected a mapping; migrate this section manually")]
        )
    return value


def _section_position(arch: CommentedMap) -> int:
    present = [
        index
        for index, name in enumerate(arch)
        if name in ("layers", *_LAYER_SECTIONS.values())
    ]
    return max(present) + 1


def _split_ignored_selectors(ignore: object) -> None:
    if not isinstance(ignore, list):
        return
    for index in reversed(range(len(ignore))):
        entry = ignore[index]
        if not isinstance(entry, dict) or not isinstance(old := entry.get("rule"), str):
            continue
        replacements = replacement_selectors(old)
        if len(replacements) > 1:
            entry["rule"] = replacements[0]
            for new in reversed(replacements[1:]):
                extra = deepcopy(entry)
                extra["rule"] = new
                ignore.insert(index + 1, extra)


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
