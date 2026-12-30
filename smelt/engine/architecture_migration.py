from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING

from smelt.config.discovery import packages_in

from .library_migration import LibraryMigration, take_importers, uses_old_format
from .placement_migration import layer_places, migrate_placement
from .policy_edits import PolicyEdits

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from .library_migration import ImporterRule
    from .migrated_files import MigratedFile


def migrate_architectures(
    project: Sequence[MigratedFile], members: Sequence[MigratedFile]
) -> None:
    root = [PolicyEdits(file.after) for file in project]
    local = {file.path: PolicyEdits(file.after) for file in members}
    outdated = any(map(uses_old_format, root))
    first_party = _first_party([*root, *local.values()])
    rules = list(
        chain.from_iterable(take_importers(document, first_party) for document in root)
    )
    own, handed_down = _by_owner(rules, tuple(local))
    default = "deny" if any(map(_lists_libraries, root)) else "allow"
    if outdated:
        migration = LibraryMigration(root, inherited=default, places=layer_places(root))
        migration.run(own)
        default = migration.default
    closed = any("third_party" in document.architecture for document in root)
    for path, document in local.items():
        old = outdated or uses_old_format(document)
        member_rules = [
            *handed_down.get(path, ()),
            *take_importers(document, first_party),
        ]
        if old or member_rules:
            places = layer_places([document])
            migration = LibraryMigration(
                [document], inherited=default, closed=closed, places=places
            )
            migration.run(member_rules)
        migrate_placement([document])
    migrate_placement(root)
    documents = [*root, *local.values()]
    for file, document in zip([*project, *members], documents, strict=True):
        file.apply(document.finish())


def _lists_libraries(document: PolicyEdits) -> bool:
    return "third_party" in document.architecture and not uses_old_format(document)


def _first_party(documents: Iterable[PolicyEdits]) -> frozenset[str]:
    packages: set[str] = set()
    for document in documents:
        packages.update(document.root_packages)
        selectors = chain.from_iterable(
            policy.get("only") or ()
            for policy in document.section("importers").values()
        )
        packages.update(selector.split(".")[0] for selector in selectors)
    return frozenset(packages)


def _by_owner(
    rules: Iterable[ImporterRule], members: Iterable[Path]
) -> tuple[list[ImporterRule], Mapping[Path, list[ImporterRule]]]:
    own: list[ImporterRule] = []
    handed_down: dict[Path, list[ImporterRule]] = {}
    for rule in rules:
        owners = {module: _owner(module, members) for module in rule.modules}
        for path in dict.fromkeys(owners.values()):
            modules = tuple(name for name, owner in owners.items() if owner == path)
            target = own if path is None else handed_down.setdefault(path, [])
            target.append(rule._replace(modules=modules))
        if not owners:
            own.append(rule)
    return own, handed_down


def _owner(module: str, members: Iterable[Path]) -> Path | None:
    name = module.split(".", maxsplit=1)[0]
    namesake = None
    for config in members:
        for folder in (config.parent, config.parent / "src"):
            if any(package.name == name for package in packages_in(folder)):
                return config
            if (folder / name).is_dir() or (folder / f"{name}.py").is_file():
                namesake = namesake or config
    return namesake
