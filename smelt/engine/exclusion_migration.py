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
    base: PolicyEdits | None = None
    paths: list[str] = []
    reason = _UNEXPLAINED
    shadowed = False
    for file in project:
        document = PolicyEdits(file.after)
        if document.has("ignore"):
            base = document
            shadowed = bool(paths)
        if document.has("tests", _KEY):
            heading = document.take_heading("tests", _KEY)
            removed = document.remove("tests", _KEY)
            overrides_paths = paths and not shadowed
            if base is not document and (overrides_paths or removed.value):
                document.inherit_ignores(base)
            paths = list(removed.value)
            reason = " ".join((*heading, *removed.comments)) or _UNEXPLAINED
            shadowed = False
        elif file is not project[-1] or not shadowed:
            continue
        elif base is not document:
            document.inherit_ignores(base)
        if paths:
            document.ignore(rule=_RULE, paths=paths, reason=reason)
            document.note(
                f"Moved tests.mirror_exclude to an ignore entry for {_RULE}. Review its reason."
            )
        file.apply(document.finish())
