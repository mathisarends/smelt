"""Update renamed rules in a current policy file without touching its layout."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.diagnostics.legacy_codes import RENAMED_RULES
from smelt.engine.policy_document import Migration

if TYPE_CHECKING:
    from collections.abc import Iterator


def rename_rules(text: str) -> Migration:
    """Replace the names in place, so comments, quotes and anchors stay as written."""
    reader = YAML(typ="rt")
    try:
        root = reader.compose(text)
    except YAMLError as exc:
        raise ConfigError([ConfigIssue("", str(exc))]) from exc
    # An aliased mapping is reachable from several places but written once.
    selectors = {node.start_mark.index: node for node in _retired_selectors(root)}
    notes: list[str] = []
    for start, node in sorted(selectors.items(), reverse=True):
        old, new = node.value, RENAMED_RULES[node.value]
        end = node.end_mark.index
        text = text[:start] + text[start:end].replace(old, new) + text[end:]
        notes.append(f"Renamed {old} to {new}.")
    return Migration(text, tuple(dict.fromkeys(reversed(notes))))


def _retired_selectors(root: Node | None) -> Iterator[ScalarNode]:
    overrides = _child(root, "overrides")
    for scope in (root, *_items(overrides)):
        rules = _child(scope, "rules")
        if not isinstance(rules, MappingNode):
            continue
        names = {key.value for key, _ in rules.value}
        for key, _ in rules.value:
            if key.value not in RENAMED_RULES:
                continue
            if (new := RENAMED_RULES[key.value]) in names:
                message = f"{new} is already configured here; keep one of the entries"
                raise ConfigError([ConfigIssue(f"rules.{key.value}", message)])
            yield key
    for entry in _items(_child(root, "ignore")):
        rule = _child(entry, "rule")
        if isinstance(rule, ScalarNode) and rule.value in RENAMED_RULES:
            yield rule


def _child(node: Node | None, name: str) -> Node | None:
    if not isinstance(node, MappingNode):
        return None
    return next((value for key, value in node.value if key.value == name), None)


def _items(node: Node | None) -> tuple[Node, ...]:
    """The entries of a list, or the values of a mapping with named entries."""
    if isinstance(node, MappingNode):
        return tuple(value for _, value in node.value)
    return tuple(node.value) if isinstance(node, SequenceNode) else ()
