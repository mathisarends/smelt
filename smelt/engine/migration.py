from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from ruamel.yaml.comments import CommentedMap


def split_rules(text: str) -> Migration:
    yaml, root = load_policy(text)
    original = begin_migration(text, root)
    notes: list[str] = []
    if root.get("version") in (1, 2, 3, 4):
        raise ConfigError([ConfigIssue("version", OUTDATED_VERSION)])
    drop_removed_rules(root, notes)
    for _, rules in rule_maps(root):
        for old in list(rules):
            if isinstance(old, str) and len(targets := replacement_selectors(old)) > 1:
                _split_rule(rules, old, targets, notes=notes)
    _split_ignored_selectors(root.get("ignore"))
    return write_migration(yaml, root, original, notes=notes)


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
