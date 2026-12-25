from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from pydantic import ValidationError

from smelt.config import ConfigError, load_config
from smelt.config.composition import compose_config
from smelt.config.extended_lists import EXTENDABLE_LISTS
from smelt.config.models import RuleOverride
from smelt.config.workspace import member_config_files
from smelt.rules.registry import build_rule_set

from .config_drafts import ConfigDrafts
from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.config.composition import ConfigComposition
    from smelt.config.documents import JsonObject
    from smelt.config.models import RuleSetting

type Location = tuple[Any, ...]

_UNCOMPARED = frozenset({"version", "extends", "project", "rules"})


class SettingsReview(NamedTuple):
    redundant: dict[Path, tuple[Location, ...]]
    bases: tuple[Path, ...]
    source_roots: tuple[str, ...]
    inherited: dict[Path, list[str]]
    dropped: dict[Location, JsonObject]
    extensions: dict[Location, list[str]]


def review_settings(config: Path) -> SettingsReview:
    find = _FindRedundant(config)
    inherited = find.inherited_layers()
    base = find.base_options()
    dropped = _dropped_options(base, find.document)
    extensions = _extensions(base, find.document)
    found: dict[Path, list[Location]] = {file: [] for file in find.files}
    for file, location in find():
        found[file].append(location)
    repeated = {file: tuple(locations) for file, locations in found.items()}
    return SettingsReview(
        repeated,
        tuple(base.files[:-1]),
        find.source_roots,
        inherited,
        dropped,
        extensions,
    )


def _dropped_options(
    base: ConfigComposition, document: JsonObject
) -> dict[Location, JsonObject]:
    inherited = base.raw.get("rules")
    rules = document.get("rules")
    if not isinstance(inherited, dict) or not isinstance(rules, dict):
        return {}
    found: dict[Location, JsonObject] = {}
    for name, value in rules.items():
        prior = inherited.get(name)
        if value == "on" and isinstance(prior, dict):
            options = {k: v for k, v in prior.items() if k not in {"state", "reason"}}
            if options:
                found["rules", name] = options
    return found


def _extensions(
    base: ConfigComposition, document: JsonObject
) -> dict[Location, list[str]]:
    found: dict[Location, list[str]] = {}
    for key in EXTENDABLE_LISTS:
        path = tuple(key.split("."))
        inherited = _at(base.raw, path)
        local = _at(document, path)
        if not isinstance(inherited, list) or not isinstance(local, list):
            continue
        if inherited and local[: len(inherited)] == inherited:
            additions = local[len(inherited) :]
            if additions and len(set(local)) == len(local):
                found[path] = additions
    return found


def _at(value: object, path: Location) -> object:
    for name in path:
        if not isinstance(value, dict):
            return None
        value = value.get(name)
    return value


class _Entry(NamedTuple):
    file: Path
    location: Location


class _Resolved(NamedTuple):
    options: object
    rules: Mapping[tuple[str | None, str], object]
    scoped: object


class _FindRedundant:
    def __init__(self, config: Path) -> None:
        self._drafts = ConfigDrafts()
        loaded = load_config(config, store=self._drafts)
        self._loaded = loaded
        self.document = self._drafts.document(loaded.path)
        self.source_roots: tuple[str, ...] = ()
        self._path = loaded.path
        self._catalog = build_rule_set(loaded, lazy=True)
        self._codes = RuleSettings(self._catalog, loaded).codes
        self._resolved = self._resolve(loaded)
        self.files: dict[Path, str | None] = {loaded.path: None}
        if loaded.config.project.workspace == "uv":
            self.source_roots = loaded.config.project.source_roots
            members = member_config_files(loaded.root, store=self._drafts)
            self.files |= {file: member for member, file in members.items()}

    def __call__(self) -> list[_Entry]:
        root, *members = self.files
        sections = [
            _Entry(root, (key,))
            for key in self._drafts.document(root)
            if key not in _UNCOMPARED
        ]
        default = ("architecture", "default_third_party")
        inherited = (
            _at(compose_config(root, self._drafts).raw, default) if members else None
        )
        if inherited is not None:
            sections.extend(
                _Entry(file, default)
                for file in members
                if _at(self._drafts.document(file), default) == inherited
            )
        return self._each(sections) + self._rules([root]) + self._rules(members)

    def base_options(self) -> ConfigComposition:
        before = self._drafts.without(
            (self._path, (key,)) for key in self.document if key != "extends"
        )
        try:
            return compose_config(self._path, self._drafts)
        finally:
            self._drafts.restore(before)

    def inherited_layers(self) -> dict[Path, list[str]]:
        loaded = self._loaded
        source = loaded.origins.get("architecture.default_third_party")
        notes: dict[Path, list[str]] = {}
        if source is None:
            return notes
        for file, member in self.files.items():
            prefix = f"members.{member}." if member else ""
            if file.as_posix() == source:
                continue
            if member and f"{prefix}architecture.default_third_party" in loaded.origins:
                continue
            arch = (
                loaded.config.members[member].architecture
                if member
                else loaded.config.architecture
            )
            if arch is None:
                continue
            for name, layer in arch.layers.items():
                if (
                    f"{prefix}architecture.layers.{name}.third_party"
                    not in loaded.origins
                ):
                    notes.setdefault(file, []).append(
                        f"{name} inherits default_third_party: {layer.third_party.default} from {loaded.display_source(source)}"
                    )
        return notes

    def _rules(self, files: Iterable[Path]) -> list[_Entry]:
        entries: list[_Entry] = []
        for file in files:
            document = self._drafts.document(file)
            rules = document.get("rules") if isinstance(document, dict) else None
            if isinstance(rules, dict):
                entries.extend(_Entry(file, ("rules", name)) for name in rules)
        likely = self._inherited(entries)
        parts: list[_Entry] = []
        for entry in entries:
            if entry not in likely:
                parts.extend(self._parts(entry))
        return self._halves(likely) + self._each(parts)

    def _inherited(self, entries: list[_Entry]) -> list[_Entry]:
        broad = {file for file, (_, name) in entries if name not in self._codes}
        before = self._drafts.without(entries)
        try:
            loaded = load_config(self._path, store=self._drafts)
            rules = self._resolve(loaded, validate=False).rules
        except ConfigError:
            return entries
        finally:
            self._drafts.restore(before)
        likely = []
        for entry in entries:
            key = (self.files[entry.file], self._codes.get(entry.location[-1], ""))
            if entry.file in broad or rules[key] == self._resolved.rules[key]:
                likely.append(entry)
        return likely

    def _halves(self, entries: Sequence[_Entry]) -> list[_Entry]:
        if len(entries) <= 1:
            return self._each(entries)
        if self._removes(entries):
            return list(entries)
        middle = len(entries) // 2
        first = self._halves(entries[:middle])
        return first + self._halves(entries[middle:])

    def _each(self, entries: Iterable[_Entry]) -> list[_Entry]:
        found: list[_Entry] = []
        for entry in entries:
            if self._removes([entry]):
                found.append(entry)
            else:
                found.extend(self._each(self._parts(entry)))
        return found

    def _parts(self, entry: _Entry) -> list[_Entry]:
        file, location = entry
        value = self._drafts.value(file, location)
        if not isinstance(value, dict):
            return []
        return [
            _Entry(file, (*location, key))
            for key in value
            if location[0] != "rules" or _valid_without(value, key)
        ]

    def _removes(self, entries: Iterable[_Entry]) -> bool:
        before = self._drafts.without(entries)
        if self._unchanged():
            return True
        self._drafts.restore(before)
        return False

    def _unchanged(self) -> bool:
        try:
            loaded = load_config(self._path, store=self._drafts)
            return (
                _options(loaded) == self._resolved.options
                and self._resolve(loaded) == self._resolved
            )
        except ConfigError:
            return False

    def _resolve(self, loaded: LoadedConfig, *, validate: bool = True) -> _Resolved:
        settings = RuleSettings(self._catalog, loaded, validate=validate)
        config = loaded.config
        shared = _parameters(config.rules, settings)
        rules: dict[tuple[str | None, str], object] = {}
        for rule in self._catalog.rules:
            code = rule.code
            value = settings.global_value(rule) or "off"
            rules[None, code] = (value, shared.get(code))
        for path, member in config.members.items():
            own = shared | _parameters(member.rules, settings)
            for rule in self._catalog.rules:
                value = settings.member_value(rule, path) or "off"
                rules[path, rule.code] = (value, own.get(rule.code))
        scoped = {
            rule.code: locations
            for rule, locations in settings.policy_enablements()
            if locations != (("rules",),)
        }
        return _Resolved(_options(loaded), rules, scoped)


def _options(loaded: LoadedConfig) -> object:
    config = loaded.config
    return [
        config.model_dump(mode="json", exclude={"version", "rules", "members"}),
        config.architecture.has_layout,
        {
            path: (
                member.model_dump(mode="json", exclude={"rules"}),
                member.governs_architecture,
            )
            for path, member in config.members.items()
        },
    ]


def _parameters(rules: Mapping[str, RuleSetting], settings: RuleSettings) -> JsonObject:
    found: JsonObject = {}
    for key, entry in rules.items():
        if isinstance(entry, RuleOverride):
            options = entry.model_dump(exclude={"state"}, exclude_none=True)
            if options:
                found[settings.codes.get(key, key)] = options
    return found


def _valid_without(entry: Mapping[str, object], key: str) -> bool:
    rest = {name: value for name, value in entry.items() if name != key}
    try:
        RuleOverride.model_validate(rest)
    except ValidationError:
        return False
    return True
