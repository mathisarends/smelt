from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from smelt.config.composition import compose_config
from smelt.config.source import SourceStore

from .policy_edits import PolicyEdits

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .migrated_files import MigratedFile

_KEY = "mirror_exclude"
_RULE = "tests/misplaced-test"
_UNEXPLAINED = "Moved from tests.mirror_exclude, which took no reason."


class _Exclusion(NamedTuple):
    paths: list[str]
    reason: str


class _Lists(NamedTuple):
    ignores: PolicyEdits | None
    exclusion: _Exclusion | None


def migrate_exclusions(project: Sequence[MigratedFile]) -> None:
    documents = {file.path: PolicyEdits(file.after) for file in project}
    exclusions = {
        doc: _take_exclusion(doc)
        for doc in documents.values()
        if doc.has("tests", _KEY)
    }
    if not exclusions:
        return
    ignores = {doc for doc in documents.values() if doc.has("ignore")}
    written: dict[PolicyEdits, _Lists] = {}
    store = SourceStore()
    for file in project:
        sources = compose_config(file.path, store).files
        chain = [documents[path] for path in reversed(sources)]
        document = chain[0]
        wanted = _Lists(
            next((doc for doc in chain if doc in ignores), None),
            next((exclusions[doc] for doc in chain if doc in exclusions), None),
        )
        inherited = next(
            (written[doc] for doc in chain[1:] if doc in written), _Lists(None, None)
        )
        if wanted != inherited:
            _write_list(document, wanted)
            written[document] = wanted
        file.apply(document.finish())


def _take_exclusion(document: PolicyEdits) -> _Exclusion | None:
    heading = document.take_heading("tests", _KEY)
    removed = document.remove("tests", _KEY)
    if not removed.value:
        return None
    reason = " ".join((*heading, *removed.comments)) or _UNEXPLAINED
    return _Exclusion(list(removed.value), reason)


def _write_list(document: PolicyEdits, wanted: _Lists) -> None:
    if wanted.ignores is not document:
        document.inherit_ignores(wanted.ignores)
    if entry := wanted.exclusion:
        document.ignore(rule=_RULE, paths=entry.paths, reason=entry.reason)
        document.note(
            f"Moved tests.mirror_exclude to an ignore entry for {_RULE}. Review its reason."
        )
