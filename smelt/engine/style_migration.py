from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.tokens import CommentToken

from smelt.config.base_versions import CURRENT_VERSION, MIN_VERSION
from smelt.config.errors import invalid
from smelt.config.rule_options import (
    compile_rules,
    rule_entry,
    rule_path,
    style_parameters,
)
from smelt.config.source import legacy_policy_version
from smelt.config.strict_yaml import load_yaml

from .policy_document import (
    Migration,
    begin_migration,
    load_policy,
    rule_maps,
    write_migration,
)
from .rule_activity import RuleActivity, merged_scopes

if TYPE_CHECKING:
    from collections.abc import Iterator

    from pydantic import JsonValue

    from smelt.config.documents import JsonObject

    from .migrated_files import MigratedFile


_FACADE = "api/prefer-facade-import"
_COVERAGE = "meta/uncovered-package-facade"
_FORBIDDEN = "typing/forbidden-future-annotations"
_NAVIGATION = "complexity/excess-attribute-depth"
_REDUNDANT = "typing/redundant-future-annotations"


class PackageScopes:
    def __init__(self, project: RuleActivity) -> None:
        self.project = project
        self._declared: dict[str, JsonObject] = {}

    def declare(self, name: str, scope: JsonObject) -> JsonObject:
        known = self._declared.get(name, {})
        self._declared[name] = merged_scopes(known, scope)
        return self._declared[name]


def migrate_styles(project: list[MigratedFile], members: list[MigratedFile]) -> None:
    _, root = load_policy(project[-1].after)
    current = root.get("version") == CURRENT_VERSION
    resolved = RuleActivity()
    for file in project:
        _declare(file, resolved, current=current)
    earlier = RuleActivity()
    packages = PackageScopes(resolved)
    for file in project:
        declared = earlier.copy()
        _declare(file, declared, current=current)
        is_base = file is not project[-1]
        _convert(file, earlier, packages, current=current, is_base=is_base)
        _keep_project_settings(file)
        earlier = declared
    for file in members:
        _convert(file, resolved, None, current=current)
    if current or resolved.switch(_COVERAGE) is not None:
        return
    if resolved.runs(_FACADE) or _scoped_facades(project, members):
        _keep_facade_check(project[-1])


def _declare(file: MigratedFile, activity: RuleActivity, *, current: bool) -> None:
    root = load_yaml(file.after)
    if not isinstance(root, dict):
        return
    if _is_current(root, current=current):
        root = compile_rules(root, source=None, inherited={"style": activity.style})
    activity.declare(root, local=False)


def _convert(
    file: MigratedFile,
    outer: RuleActivity,
    packages: PackageScopes | None,
    *,
    current: bool,
    is_base: bool = False,
) -> None:
    yaml, root = load_policy(file.after)
    if _is_current(root, current=current):
        return
    original = begin_migration(file.after, root)
    notes: list[str] = []
    local = packages is None
    if packages is None:
        member = outer.copy()
        member.declare(root, local=True)
        packages = PackageScopes(member)
    moved = _scope(root, outer, declared=root, local=local, is_base=is_base)
    moved += _convert_packages(root.get("overrides"), packages)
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


def _is_current(root: JsonObject, *, current: bool) -> bool:
    return root.get("version") == CURRENT_VERSION or (current and "version" not in root)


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


def _convert_packages(rows: object, packages: PackageScopes) -> int:
    scopes: list[tuple[CommentedMap, JsonObject]] = []
    match rows:
        case dict():
            scopes.extend(
                (row, packages.declare(str(name), row))
                for name, row in rows.items()
                if isinstance(row, CommentedMap)
            )
        case list():
            scopes.extend((row, row) for row in rows if isinstance(row, CommentedMap))
    return sum(
        _scope(row, packages.project, declared=declared, local=True)
        for row, declared in scopes
    )


def _scope(
    scope: CommentedMap,
    outer: RuleActivity,
    *,
    declared: JsonObject,
    local: bool,
    is_base: bool = False,
) -> int:
    style = scope.get("style", CommentedMap())
    rules = scope.get("rules", CommentedMap())
    if not isinstance(style, CommentedMap):
        invalid("style", "expected a mapping of style options")
    if not isinstance(rules, CommentedMap):
        invalid("rules", "expected a mapping of rule settings")
    parameters = style_parameters(style)
    activity = outer.copy()
    activity.declare(declared, local=local)
    if activity.style.get("navigation") == {} and _NAVIGATION in parameters:
        known = outer.style.get("navigation")
        names = known if isinstance(known, dict) else {}
        parameters[_NAVIGATION] |= {name: [] for name in names}
    if _FORBIDDEN in parameters and _changes_redundant_imports(outer, activity):
        rules.setdefault(_REDUNDANT, _redundant_entry(parameters[_FORBIDDEN]))
    _merge_entries(rules, parameters, activity, is_base=is_base)
    if "style" in scope:
        _keep_comments(scope, rules, style=style)
        position = list(scope).index("style")
        del scope["style"]
        if "rules" not in scope and rules:
            scope.insert(position, "rules", rules)
    return len(parameters)


def _changes_redundant_imports(outer: RuleActivity, activity: RuleActivity) -> bool:
    match outer.runs(_REDUNDANT), activity.runs(_REDUNDANT):
        case True, False:
            return activity.style.get("future_annotations") == "allow"
        case False, True:
            return outer.switch(_REDUNDANT) is not None
    return False


def _redundant_entry(future: JsonObject) -> JsonValue:
    if future.get("state") != "off":
        return "on"
    return _mapping({"state": "off"} | future) if "reason" in future else "off"


def _merge_entries(
    rules: CommentedMap,
    parameters: dict[str, JsonObject],
    activity: RuleActivity,
    *,
    is_base: bool,
) -> None:
    for name in dict.fromkeys((*rules, *parameters)):
        if not isinstance(name, str) or "/" not in name.removesuffix("/"):
            continue
        entry = rules.get(name)
        runs = activity.runs(name) or (is_base and activity.waits_for_policy(name))
        if name in parameters:
            values = parameters[name].copy()
            if values.pop("state", None) == "off" and runs and entry is None:
                continue
            entry = rule_entry(entry, values)
        if not runs:
            entry = _switched_off(entry)
        if name in parameters and isinstance(entry, dict):
            entry = _mapping(entry)
        rules[name] = entry


def _switched_off(entry: JsonValue) -> JsonValue:
    if not isinstance(entry, dict):
        return entry if entry == "off" else "off"
    if entry.get("state") == "off":
        return entry
    return CommentedMap({"state": "off"} | entry | {"state": "off"})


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
