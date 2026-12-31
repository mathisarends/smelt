from __future__ import annotations

from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from smelt.config import load_config
from smelt.config.errors import invalid
from smelt.diagnostics.violation import RuleDomain
from smelt.rules.registry import build_rule_set

from .migrated_files import MigratedFile, MigrationPreview
from .policy_document import begin_migration, load_policy, move_entry, write_migration
from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.rules.base import RuleSet

ARCHITECTURE_FILE = ".smelt/architecture.yml"
_START = """# Project import boundaries. Only this project owns these settings.
version: 6
"""
_EXAMPLES = """
# Uncomment individual checks to opt in.
# rules:
#   architecture/import-cycle: on
#   architecture/unclassified-module: on
#   architecture/uncovered-source: on
"""


def extract_architecture(loaded: LoadedConfig) -> tuple[MigratedFile, bytes]:
    if not loaded.uses_rule_options:
        invalid(
            "version",
            "run `smelt config migrate --write` before extracting architecture",
        )
    project = MigratedFile(loaded.path)
    yaml, root = load_policy(project.before)
    original = begin_migration(project.before, root)
    writer, draft = load_policy(_START)
    new = begin_migration(_START, draft)
    _keep_nested_comments(root)
    move_entry(root, "architecture", draft, new="architecture")
    if "architecture" not in draft:
        draft["architecture"] = CommentedMap()
    catalog = build_rule_set(loaded, lazy=True)
    _move_rules(root, draft, catalog=catalog)
    _extend(root)
    project.apply(write_migration(yaml, root, original, notes=[]))
    rendered = write_migration(writer, draft, new, notes=[]).text
    if "rules" not in draft:
        rendered = rendered.rstrip("\n") + "\n" + _EXAMPLES
    content = rendered.encode("utf-8")
    target = loaded.root / ARCHITECTURE_FILE
    _verify(loaded, project, target=target, content=content)
    return project, content


def _keep_nested_comments(root: CommentedMap) -> None:
    comments = root.ca.items.get("architecture")
    if not comments or not comments[1]:
        return
    names = list(root)
    index = names.index("architecture")
    previous = root[names[index - 1]] if index else None
    if not isinstance(previous, (CommentedMap, CommentedSeq)):
        return
    nested = [token for token in comments[1] if token.column > root.lc.col]
    if nested:
        comments[1] = [token for token in comments[1] if token not in nested]
        previous.ca.comment = previous.ca.comment or [None, None]
        previous.ca.end.extend(nested)


def _move_rules(root: CommentedMap, draft: CommentedMap, *, catalog: RuleSet) -> None:
    entries = root.get("rules")
    if not isinstance(entries, CommentedMap):
        return
    covered: set[str] = set()
    for selector in entries:
        if catalog.lookup(selector) is None:
            covered.update(catalog.matching_codes(selector))
    selected = CommentedMap()
    for name in tuple(entries):
        rule = catalog.lookup(name)
        if rule is None or rule.domain != RuleDomain.ARCHITECTURE:
            continue
        if rule.code in covered:
            continue
        move_entry(entries, name, selected, new=name)
    if selected:
        draft["rules"] = selected
    if not entries:
        del root["rules"]


def _extend(root: CommentedMap) -> None:
    match root.get("extends"):
        case list() as bases:
            bases.append(ARCHITECTURE_FILE)
        case str() as path:
            root["extends"] = CommentedSeq([path, ARCHITECTURE_FILE])
        case _:
            index = list(root).index("version") + 1 if "version" in root else 0
            root.insert(index, "extends", CommentedSeq([ARCHITECTURE_FILE]))


def _verify(
    original: LoadedConfig, project: MigratedFile, *, target: Path, content: bytes
) -> None:
    preview = MigrationPreview({project.path: project.content, target: content})
    loaded = load_config(project.path, store=preview)
    if original.config.model_dump() != loaded.config.model_dump() or _states(
        original
    ) != _states(loaded):
        invalid(
            "architecture",
            "extracting this configuration would change effective settings",
        )


def _states(loaded: LoadedConfig) -> dict[str, str | None]:
    policy = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    return {rule.name: policy.global_value(rule) for rule in policy.rules.rules}
