from __future__ import annotations

import difflib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.analysis.context import AnalysisContext
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError
from smelt.config import ConfigError, load_config
from smelt.config.errors import ConfigIssue
from smelt.config.loader import config_files, discover_config, raw_config
from smelt.config.schema import update_schema_url
from smelt.config.source import SourceStore
from smelt.config.workspace import debt_scopes
from smelt.diagnostics.debt import Debt, outdated_violations
from smelt.engine.migration import (
    LayerModuleMigration,
    Migration,
    RuleEnablement,
    drop_removed_rules,
    enable_rules,
    migrate_policy,
    project_limit_rules,
)
from smelt.engine.rule_migration import review_rules
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping

    from smelt.cli.support import Console
    from smelt.config.loader import LoadedConfig
    from smelt.engine.rule_migration import RuleReview


_REVIEW_VERSION = 2
_CURRENT_VERSION = 3


class _InstalledBases(SourceStore):
    """Bases of installed packages, converted in memory for one migration step.

    Their package owns the files. It can be upgraded before or after the project,
    so a base may still use the v2 catalog or already use the v3 catalog.
    """

    def __init__(self, *, review: bool) -> None:
        self._review = review
        self.outdated: set[Path] = set()

    def installed(self) -> SourceStore:
        return self

    def read_bytes(self, path: Path) -> bytes:
        text = super().read_bytes(path).decode("utf-8-sig")
        try:
            converted = migrate_policy(text, review=self._review).text
        except ConfigError as exc:
            raise ConfigError(exc.issues, path.as_posix()) from exc
        if converted != text:
            self.outdated.add(path)
        return converted.encode()


class _Preview(SourceStore):
    def __init__(self, contents: Mapping[Path, bytes], bases: SourceStore) -> None:
        self._contents = contents
        self._bases = bases

    def installed(self) -> SourceStore:
        return self._bases

    def read_bytes(self, path: Path) -> bytes:
        content = self._contents.get(path)
        return content if content is not None else super().read_bytes(path)


def config_migrate(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    path = (cwd / args.config).resolve() if args.config else discover_config(cwd)
    if path is None:
        raise CliError(
            "no smelt.yml found in this directory or its parents", kind="config"
        )
    root_path = config_files(path).project[-1]
    version = raw_config(root_path).get("version")
    if version == _CURRENT_VERSION:
        return _migrate_current(path, console, write=args.write)
    if args.review_v3:
        return _review_v3(path, console)
    if version == _REVIEW_VERSION:
        review = _review(path)
        if review.decisions:
            issues = [
                ConfigIssue("migration", decision) for decision in review.decisions
            ]
            raise ConfigError(issues)
    files = _migrate_files(path)
    bases = _InstalledBases(review=False)
    loaded = load_config(path, store=_preview(files, bases))
    rules = build_rule_set(loaded, lazy=True)
    # A broad selector can depend on an implicit activation we have yet to name.
    settings = RuleSettings(rules, loaded, validate=False)
    root = files.get(loaded.path) or files.setdefault(loaded.path, _File(loaded.path))
    enablements = [
        RuleEnablement(location, rule.name, settings.migration_severity(rule, location))
        for rule, locations in (settings.policy_enablements() if version == 1 else ())
        for location in locations
    ]
    root.apply(
        enable_rules(
            root.after,
            enablements,
        )
    )
    files |= _empty_debt(loaded)
    _print_changes(files, loaded.root, console)
    store = _preview(files, bases)
    loaded = load_config(path, store=store)
    policy = RuleSettings(rules, loaded)
    policy.validate_packages(AnalysisContext(loaded.root, loaded.config, store=store))
    for source in sorted(bases.outdated):
        console.print(
            f"{source.as_posix()}: this installed base still uses version 2 names; "
            "upgrade its package before the next check."
        )
    changed = [file for file in files.values() if file.changed]
    if not changed:
        console.print("Configuration already uses the current keys and selectors.")
    elif args.write:
        for file in changed:
            _replace(file.path, file.original, file.content)
    return EXIT_OK


def _migrate_current(path: Path, console: Console, *, write: bool) -> int:
    """A current file keeps its selectors, except those of removed rules."""
    inputs = config_files(path)
    files = {source: _File(source) for source in (*inputs.project, *inputs.members)}
    for source, file in files.items():
        try:
            file.apply(drop_removed_rules(file.before))
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, _label(source, inputs.project[-1].parent)
            ) from exc
    store = _preview(files, _InstalledBases(review=False))
    loaded = load_config(path, store=store)
    policy = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    policy.validate_packages(AnalysisContext(loaded.root, loaded.config, store=store))
    changed = [file for file in files.values() if file.changed]
    if not changed:
        console.print("Configuration already uses the current keys and selectors.")
        return EXIT_OK
    _print_changes(files, loaded.root, console)
    if write:
        for file in changed:
            _replace(file.path, file.original, file.content)
    return EXIT_OK


def _print_changes(files: Mapping[Path, _File], base: Path, console: Console) -> None:
    for file in files.values():
        label = _label(file.path, base)
        for note in file.notes:
            console.print(f"{label}: {note}" if len(files) > 1 else note)
        if file.changed:
            console.print(
                "".join(
                    difflib.unified_diff(
                        file.before.splitlines(keepends=True),
                        file.after.splitlines(keepends=True),
                        fromfile=label,
                        tofile=label,
                    )
                ),
                end="",
            )


def _empty_debt(loaded: LoadedConfig) -> dict[Path, _File]:
    """Baselines that accept nothing, converted because no finding can get lost."""
    files: dict[Path, _File] = {}
    for scope in debt_scopes(loaded.config):
        path = loaded.root / scope.path
        if outdated_violations(path) == []:
            files[path] = _File(path)
            content = json.dumps(Debt([]).to_json(), indent=2) + "\n"
            files[path].apply(
                Migration(content, ("Updated the empty baseline to version 3.",))
            )
    return files


def _review_v3(path: Path, console: Console) -> int:
    review = _review(path)
    console.print("v3 rule review (read-only). Stored debt entries are not converted.")
    if review.changes:
        console.print("Renames and effective merged settings:")
        for change in review.changes:
            console.print(f"  {change}")
    if review.decisions:
        console.print("Review before migration:")
        for decision in review.decisions:
            console.print(f"  {decision}")
        return EXIT_VIOLATIONS
    console.print("No conflicting rule settings found.")
    return EXIT_OK


def _review(path: Path) -> RuleReview:
    files = _migrate_files(path, review=True)
    bases = _InstalledBases(review=True)
    return review_rules(load_config(path, store=_preview(files, bases)))


class _File:
    """One config file of the migration, keeping its encoding and line endings."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.original = path.read_bytes()
        self._encoding = (
            "utf-8-sig" if self.original.startswith(b"\xef\xbb\xbf") else "utf-8"
        )
        text = self.original.decode(self._encoding)
        unified = text.replace("\r\n", "\n")
        # The YAML round trip drops blank lines that end in CRLF.
        self._crlf = "\r\n" in text and unified.count("\n") == text.count("\r\n")
        self.before = unified if self._crlf else text
        self.after = self.before
        self.notes: list[str] = []

    def apply(self, migration: Migration) -> None:
        self.after = migration.text
        self.notes.extend(migration.notes)

    @property
    def content(self) -> bytes:
        after = self.after.replace("\n", "\r\n") if self._crlf else self.after
        return after.encode(self._encoding)

    @property
    def changed(self) -> bool:
        return self.content != self.original


def _migrate_files(path: Path, *, review: bool = False) -> dict[Path, _File]:
    inputs = config_files(path)
    files = {source: _File(source) for source in (*inputs.project, *inputs.members)}
    project_limits = project_limit_rules(
        files[source].before for source in inputs.project
    )
    bases = set(inputs.project[:-1])
    inherited_rules: frozenset[str] = frozenset()
    disk = SourceStore()
    original = _preview(files, disk)
    project_layers = LayerModuleMigration()
    for source, file in files.items():
        layers = project_layers if source in inputs.project else LayerModuleMigration()
        try:
            file.apply(
                layers.migrate(
                    file.before,
                    raw_config(source, store=original),
                    final=source not in bases,
                )
            )
            migration = migrate_policy(
                file.after,
                review=review,
                inherited_rules=inherited_rules,
                project_limits=project_limits if source in bases else frozenset(),
            )
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, _label(source, inputs.project[-1].parent)
            ) from exc
        file.apply(migration)
        file.apply(_updated_schema(file.after))
        if source in inputs.project:
            inherited_rules = migration.configured_rules
    return files


def _updated_schema(text: str) -> Migration:
    """The schema of an earlier release rejects the version the migration writes."""
    updated = update_schema_url(text, __version__)
    notes = () if updated == text else ("Updated the editor schema URL.",)
    return Migration(updated, notes)


def _preview(files: Mapping[Path, _File], bases: SourceStore) -> _Preview:
    contents = {path: file.content for path, file in files.items()}
    return _Preview(contents, bases)


def _label(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


def _replace(path: Path, original: bytes, replacement: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        temporary.write_bytes(replacement)
        temporary.chmod(path.stat().st_mode)
        if path.read_bytes() != original:
            raise CliError(
                "configuration changed while migrating; run the command again",
                kind="config",
            )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
