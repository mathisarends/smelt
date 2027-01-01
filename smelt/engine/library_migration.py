from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml.comments import CommentedMap

from smelt.config import ConfigError, ConfigIssue
from smelt.config.architecture import EVERYWHERE
from smelt.model import is_within

from .policy_edits import comment_before, flow_list

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from .policy_edits import PolicyEdits

_DEFAULT = "default_third_party"
_OPEN = "any"
_SHARED = 2


class ImporterRule(NamedTuple):
    libraries: tuple[str, ...]
    modules: tuple[str, ...]
    comments: tuple[str, ...]

    def joined(self, other: ImporterRule, *, comments: bool) -> ImporterRule:
        return self._replace(
            libraries=(*self.libraries, *other.libraries),
            comments=(*self.comments, *(other.comments if comments else ())),
        )


def take_importers(
    document: PolicyEdits, first_party: Collection[str]
) -> list[ImporterRule]:
    found: list[ImporterRule] = []
    for name in list(document.section("importers")):
        removed = document.remove("architecture", "importers", name)
        policy = removed.value
        libraries = tuple(policy.get("dependencies") or [name])
        own = next(
            (name for name in libraries if name.split(".")[0] in first_party), None
        )
        if own is not None:
            callers = [
                selector.removesuffix(".**") for selector in policy.get("only") or ()
            ]
            excluded = ", ".join(f'"{name}"' for name in dict.fromkeys([own, *callers]))
            message = f'{own} is part of this project, and third_party covers libraries only. Remove this entry and migrate again. If your layers do not limit who imports {own}, give it a layer of its own or forbid imports.to_package("{own}").not_from_package({excluded}) from smelt.architecture in a project rule.'
            raise ConfigError([ConfigIssue(f"architecture.importers.{name}", message)])
        reason = str(policy.get("reason") or "").splitlines()
        modules = tuple(
            selector.removesuffix(".**") for selector in policy.get("only") or ()
        )
        found.append(ImporterRule(libraries, modules, (*removed.comments, *reason)))
    if "importers" in document.architecture:
        document.remove("architecture", "importers")
    return found


def uses_old_format(document: PolicyEdits) -> bool:
    entries = document.section("third_party").values()
    return (
        _DEFAULT in document.architecture
        or "importers" in document.architecture
        or any(isinstance(entry, CommentedMap) for entry in entries)
        or any(entry in ("allow", "deny") for entry in entries)
    )


class LibraryMigration:
    def __init__(
        self,
        documents: Sequence[PolicyEdits],
        *,
        inherited: str,
        places: Mapping[str, set[str]],
        closed: bool = False,
    ) -> None:
        self._documents = documents
        self._places = places
        self._closed = closed
        self._target = _layer_owner(documents)
        self.default = _declared_default(documents) or inherited

    def run(self, rules: Sequence[ImporterRule]) -> None:
        for document in self._documents:
            self._convert(document)
        self._reserve(rules)
        if self.default == "allow" and (self._closed or rules):
            self._open_layers()
        if self._is_only_policy():
            self._share()
            self._drop_empty()

    def _convert(self, document: PolicyEdits) -> None:
        section = document.section("third_party")
        for name in list(section):
            section[name] = self._converted(name, section[name])
        declared = document.architecture.get(_DEFAULT)
        if declared == "deny" and not self._closed and not section:
            document.insert_before(_DEFAULT, "third_party", CommentedMap())
        if declared is not None:
            document.drop(_DEFAULT)
        self._closed = self._closed or "third_party" in document.architecture

    def _converted(self, layer: str, entry: Any) -> Any:
        if isinstance(entry, list) or entry == _OPEN:
            return entry
        policy = entry if isinstance(entry, CommentedMap) else {"default": entry}
        if policy.get("deny"):
            message = "third_party lists what a layer may import and has no deny list. List the allowed libraries or write any, then migrate again."
            raise ConfigError(
                [ConfigIssue(f"architecture.third_party.{layer}", message)]
            )
        if policy.get("default", self.default) == "allow":
            return _OPEN
        return policy.get("allow") or flow_list([])

    def _reserve(self, rules: Iterable[ImporterRule]) -> None:
        entries: dict[str, ImporterRule] = {}
        shared: list[str] = []
        for rule in rules:
            layers = self._owning_layers(rule)
            places = [self._places[layer] for layer in layers]
            covered = set().union(*places)
            self._release(rule.libraries, keep=layers)
            modules = [module for module in rule.modules if module not in covered]
            for index, module in enumerate(modules):
                known = entries.get(module, ImporterRule((), (module,), ()))
                entries[module] = known.joined(rule, comments=index == 0)
            if modules:
                continue
            shared.extend(rule.libraries)
            for comment in rule.comments:
                self._target.note(f"Removed with its importers entry: {comment}")
        if shared:
            self._target.note(
                f"Only layers list {', '.join(shared)} now, so modules outside the layers may import them. List a library for a module to reserve it."
            )
        if not entries:
            return
        section = self._target.open_section("third_party")
        for module, entry in entries.items():
            section[module] = flow_list(dict.fromkeys(entry.libraries))
            if entry.comments:
                comment_before(section, module, entry.comments)

    def _owning_layers(self, rule: ImporterRule) -> list[str]:
        if self.default == "allow":
            return []
        modules = set(rule.modules)
        governed = [
            layer
            for layer, places in self._places.items()
            if places and places <= modules
        ]
        return [layer for layer in governed if self._lists(layer, rule.libraries)]

    def _lists(self, layer: str, libraries: Iterable[str]) -> bool:
        listed: list[str] = []
        for document in self._documents:
            listed.extend(document.section("third_party").get(layer) or ())
        return all(
            any(is_within(library, entry) for entry in listed) for library in libraries
        )

    def _release(self, libraries: Iterable[str], *, keep: Sequence[str]) -> None:
        for document in self._documents:
            for layer, entry in document.section("third_party").items():
                if layer in keep or not isinstance(entry, list):
                    continue
                for listed in list(entry):
                    if any(is_within(listed, library) for library in libraries):
                        entry.remove(listed)

    def _open_layers(self) -> None:
        listed: set[str] = set()
        for document in self._documents:
            listed.update(document.section("third_party"))
        missing = [name for name in self._places if name not in listed]
        if missing:
            section = self._target.open_section("third_party")
            for position, name in enumerate(missing):
                section.insert(position, name, _OPEN)

    def _is_only_policy(self) -> bool:
        return not any(
            document.section("third_party") or document.section("layers")
            for document in self._documents
            if document is not self._target
        )

    def _share(self) -> None:
        section = self._target.section("third_party")
        entries = [section.get(layer, ()) for layer in self._places]
        closed = [entry for entry in entries if entry != _OPEN]
        if len(closed) < _SHARED:
            return
        first, *others = closed
        common = [item for item in first if all(item in entry for entry in others)]
        for library in common:
            for entry in closed:
                entry.remove(library)
        if common:
            section.insert(0, EVERYWHERE, flow_list(common))

    def _drop_empty(self) -> None:
        for layer, entry in list(self._target.section("third_party").items()):
            if entry == []:
                self._target.drop("third_party", layer)


def _layer_owner(documents: Sequence[PolicyEdits]) -> PolicyEdits:
    owners = [document for document in documents if document.section("layers")]
    return owners[-1] if owners else documents[-1]


def _declared_default(documents: Sequence[PolicyEdits]) -> str | None:
    declared = [
        document.architecture[_DEFAULT]
        for document in documents
        if _DEFAULT in document.architecture
    ]
    return declared[-1] if declared else None
