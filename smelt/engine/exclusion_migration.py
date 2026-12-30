from __future__ import annotations

from typing import TYPE_CHECKING

from .policy_edits import PolicyEdits

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .migrated_files import MigratedFile

_KEY = "mirror_exclude"
_RULE = "tests/misplaced-test"
_UNEXPLAINED = "Moved from tests.mirror_exclude, which took no reason."


def migrate_exclusions(project: Sequence[MigratedFile]) -> None:
    documents = [PolicyEdits(file.after) for file in project]
    owners = [document for document in documents if document.has("tests", _KEY)]
    if not owners:
        return
    ignores = [document for document in documents if document.has("ignore")]
    target = ignores[-1] if ignores else owners[-1]
    for owner in owners:
        heading = owner.take_heading("tests", _KEY)
        removed = owner.remove("tests", _KEY)
        if owner is owners[-1] and removed.value:
            target.ignore(
                rule=_RULE,
                paths=list(removed.value),
                reason=" ".join((*heading, *removed.comments)) or _UNEXPLAINED,
            )
            target.note(
                f"Moved tests.mirror_exclude to an ignore entry for {_RULE}. Review its reason."
            )
    for file, document in zip(project, documents, strict=True):
        file.apply(document.finish())
