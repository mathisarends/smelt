from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from smelt.analysis.files import FileIndex

from .check import CheckOptions
from .check_run import run_check

if TYPE_CHECKING:
    from collections.abc import Sequence

    from smelt.config import LoadedConfig
    from smelt.rules.base import RuleContract


def unused_integrations(
    loaded: LoadedConfig, rules: Sequence[RuleContract]
) -> set[str]:
    if not any(rule.integration for rule in rules):
        return set()
    files = FileIndex.discover(
        loaded.root, loaded.config, store=loaded.source, include_imports=True
    )
    return {
        rule.code
        for rule in rules
        if rule.integration is not None
        and rule.import_roots.isdisjoint(
            files.import_roots[getattr(rule, "scope", "source")]
        )
    }


def finding_counts(loaded: LoadedConfig, codes: set[str]) -> dict[str, int]:
    if not codes:
        return {}
    outcome = run_check(
        loaded, CheckOptions(select=tuple(sorted(codes)), use_debt=False)
    )
    found = Counter(v.code for v in outcome.unfiltered if v.code in codes)
    return {code: found[code] for code in codes}
