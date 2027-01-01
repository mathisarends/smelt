from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.tokens import CommentToken

from smelt.config.base_versions import CURRENT_VERSION, MIN_VERSION
from smelt.config.errors import invalid
from smelt.config.rule_options import rule_entry, rule_path, style_parameters
from smelt.config.source import legacy_policy_version

from .policy_document import (
    Migration,
    begin_migration,
    load_policy,
    rule_maps,
    write_migration,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import JsonValue

    from smelt.config.documents import JsonObject

    from .migrated_files import MigratedFile


_FACADE = "api/prefer-facade-import"
_COVERAGE = "meta/uncovered-package-facade"


def migrate_styles(project: list[MigratedFile], members: list[MigratedFile]) -> None:
    inherited: dict[str, str] = {}
    _, root = load_policy(project[-1].after)
    current = root.get("version") == CURRENT_VERSION
    for file in project:
        _convert(file, inherited, current=current)
        _keep_project_settings(file)
    for file in members:
        _convert(file, inherited.copy(), current=current, member=True)
    if current or _switch(_COVERAGE, inherited) is not None:
        return
    if _enabled(_FACADE, inherited) or _scoped_facades(project, members):
        _keep_facade_check(project[-1])


def _scoped_facades(project: list[MigratedFile], members: list[MigratedFile]) -> bool:
    for file in (*project, *members):
        if _FACADE not in file.after:
            continue
        _, root = load_policy(file.after)
        for key, rules in rule_maps(root):
            if key == "rules" and file not in members:
                continue
            entry = rules.get(_FACADE)
            if entry == "on" or (
                isinstance(entry, dict) and entry.get("state") != "off"
            ):
                return True
    return False


def _keep_facade_check(file: MigratedFile) -> None:
    yaml, root = load_policy(file.after)
    original = begin_migration(file.after, root)
    root.setdefault("rules", CommentedMap())[_COVERAGE] = "on"
    note = f"Kept {_COVERAGE} enabled for {_FACADE}. New projects opt in."
    file.apply(write_migration(yaml, root, original, notes=[note]))


def _convert(
    file: MigratedFile,
    inherited: dict[str, str],
    *,
    current: bool,
    member: bool = False,
) -> None:
    yaml, root = load_policy(file.after)
    if root.get("version") == CURRENT_VERSION or (current and "version" not in root):
        if isinstance(root.get("rules"), CommentedMap):
            _remember_switches(inherited, root["rules"], current=True)
        return
    original = begin_migration(file.after, root)
    notes: list[str] = []
    moved = _scope(root, inherited, local=member)
    rows = root.get("overrides")
    if isinstance(rows, (dict, list)):
        entries = rows.values() if isinstance(rows, dict) else rows
        for row in entries:
            if isinstance(row, CommentedMap):
                moved += _scope(row, inherited.copy(), local=True)
    if root.get("version") == MIN_VERSION:
        notes.append("Updated configuration to version 6.")
        if original.tree == root:
            text, count = re.subn(
                r"(?m)^(version:[ \t]*)5(?=[ \t]*(?:#.*)?$)",
                r"\g<1>6",
                file.after,
                count=1,
            )
            if count:
                file.apply(Migration(text, tuple(notes)))
                return
        root["version"] = CURRENT_VERSION
    if moved:
        notes.append(f"Moved style settings to {moved} rule entries.")
    file.apply(write_migration(yaml, root, original, notes=notes))


def _scope(scope: CommentedMap, inherited: dict[str, str], *, local: bool) -> int:
    style = scope.get("style", CommentedMap())
    rules = scope.get("rules", CommentedMap())
    if not isinstance(style, CommentedMap):
        invalid("style", "expected a mapping of style options")
    if not isinstance(rules, CommentedMap):
        invalid("rules", "expected a mapping of rule settings")
    parameters = style_parameters(style)
    _merge_entries(rules, parameters, states=inherited, local=local)
    if "style" in scope:
        _keep_comments(scope, rules, style=style)
        position = list(scope).index("style")
        del scope["style"]
        if "rules" not in scope and rules:
            scope.insert(position, "rules", rules)
    return len(parameters)


def _merge_entries(
    rules: CommentedMap,
    parameters: dict[str, JsonObject],
    *,
    states: dict[str, str],
    local: bool,
) -> None:
    inherited = states.copy()
    _remember_switches(inherited, rules, local=local)
    for name in dict.fromkeys((*rules, *parameters)):
        if not isinstance(name, str) or "/" not in name:
            continue
        value = rules.get(name)
        values = parameters.get(name, {})
        disabled = _switch(name, inherited) == "off"
        disabled_parameter = disabled or (
            local and not _enabled(name, states) and name not in parameters
        )
        if isinstance(value, dict) and "state" not in value and disabled_parameter:
            value = CommentedMap(value)
            value["state"] = "off"
            rules[name] = value
        if name not in parameters:
            continue
        if value is None and (disabled or _dormant(name, values, inherited)):
            value = "off"
        entry = rule_entry(value, values)
        if isinstance(entry, dict):
            entry = _mapping(entry)
        rules[name] = entry
    _remember_switches(states, rules, current=True)


def _remember_switches(
    states: dict[str, str],
    rules: CommentedMap,
    *,
    local: bool = False,
    current: bool = False,
) -> None:
    previous = states.copy()
    for key in rules:
        if not isinstance(key, str):
            continue
        selector = key.removesuffix("/")
        if "/" in selector:
            continue
        for previous_key in tuple(states):
            if selector in ("ALL", previous_key.partition("/")[0]):
                del states[previous_key]
        states[selector] = "off"
    for name, value in rules.items():
        if not isinstance(name, str) or "/" not in name.removesuffix("/"):
            continue
        state = value.get("state") if isinstance(value, dict) else value
        if state in ("on", "off"):
            states[name] = state
        elif current or (not local and _switch(name, previous) is None):
            states[name] = "on"


def _switch(name: str, states: dict[str, str]) -> str | None:
    family = name.partition("/")[0]
    return states.get(name, states.get(family, states.get("ALL")))


def _dormant(name: str, parameters: JsonObject, states: dict[str, str]) -> bool:
    if _enabled(name, states):
        return False
    if name == "api/prefer-facade-import":
        return not parameters.get("third_party")
    if name == "layout/forbidden-docstring":
        return "except" not in parameters
    if name == "layout/module-name-convention":
        return (
            not parameters.get("forbidden_names")
            and parameters.get("private_modules") != "forbid"
        )
    return name == "layout/definition-order"


def _enabled(name: str, states: dict[str, str]) -> bool:
    return states.get(name) == "on"


def _mapping(values: JsonObject) -> CommentedMap:
    entry = CommentedMap()
    for key, raw in values.items():
        value = raw
        if isinstance(value, list) and not _commented(value):
            value = CommentedSeq(value)
            value.fa.set_flow_style()
        entry[key] = value
    if not any(isinstance(v, dict) or _commented(v) for v in values.values()):
        entry.fa.set_flow_style()
    return entry


def _commented(value: JsonValue) -> bool:
    if not isinstance(value, CommentedSeq):
        return False
    attached = [value.ca.comment, value.ca.end, *value.ca.items.values()]
    return "#" in "".join(_comment_texts(attached))


def _comment_texts(attached: object) -> Iterator[str]:
    match attached:
        case list():
            for token in attached:
                yield from _comment_texts(token)
        case CommentToken():
            yield attached.value


def _keep_comments(
    scope: CommentedMap, rules: CommentedMap, *, style: CommentedMap
) -> None:
    if "style" in scope.ca.items and "rules" not in scope.ca.items:
        scope.ca.items["rules"] = scope.ca.items.pop("style")
    if style.ca.comment and not rules.ca.comment:
        rules.ca.comment = deepcopy(style.ca.comment)
    for option, comment in style.ca.items.items():
        name = rule_path(f"style.{option}").split(".")[1]
        if name in rules and name not in rules.ca.items:
            rules.ca.items[name] = deepcopy(comment)


def _keep_project_settings(file: MigratedFile) -> None:
    version = legacy_policy_version(file.after)
    if version is None:
        return
    _, _, body = file.after.partition("\n")
    body = body.removeprefix("# Deviations belong in smelt.yml.\n")
    text = f"# Project settings preserved from Smelt Policy {version}.\n{body}"
    note = (
        "Kept the old shared settings and architecture in this project-owned file. "
        "`smelt style sync` manages only .smelt/style.yml. "
        "Review the differences before changing extends."
    )
    file.apply(Migration(text, (note,)))
