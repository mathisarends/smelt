from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from .violation import Violation


def new_findings(
    baseline: Iterable[str],
    findings: Iterable[Violation],
    snippet: Callable[[Violation], str],
) -> list[Violation]:
    available = Counter(baseline)
    introduced = []
    for finding in findings:
        added = False
        for key in fingerprints(finding, snippet(finding)):
            if available[key]:
                available[key] -= 1
            else:
                added = True
        if added:
            introduced.append(finding)
    return introduced


def fingerprints(violation: Violation, snippet: str) -> list[str]:
    edges = _semantic_edges(violation)
    if edges:
        code = violation.rule
        prefix = (
            code
            if violation.code == "architecture/import-cycle"
            else f"{code}\x1f{violation.path}\x1f{violation.source_module}"
        )
        return [f"{prefix}\x1f{edge}" for edge in edges]
    return [_fingerprint(violation, snippet)]


def _fingerprint(violation: Violation, snippet: str) -> str:
    normalized = "" if violation.target_module else re.sub(r"\s+", " ", snippet).strip()
    payload = "\x1f".join(
        [
            violation.rule,
            violation.path or "",
            violation.source_module or "",
            violation.target_module or "",
            normalized,
        ]
    )
    if violation.code == "idioms/fallback-on-falsy-value" and (
        scope := _scope(violation)
    ):
        payload += f"\x1f{scope}"
    if violation.rule == "visibility/prefer-private-symbol" and (
        violation.expected or {}
    ).get("test_references"):
        payload += "\x1ftest-access"
    return payload


def _scope(violation: Violation) -> str | None:
    expected = violation.expected or {}
    value = expected.get("definition") or expected.get("scope")
    return value if isinstance(value, str) else None


def _semantic_edges(violation: Violation) -> list[str]:
    field = _edge_field(violation)
    if field is None or not violation.expected:
        return []
    return list(violation.expected.get(field, []))


def _edge_field(violation: Violation) -> str | None:
    return {
        "architecture/import-cycle": "cyclic_edges",
        "api/missing-facade-export": "export_edges",
        "complexity/excess-module-imports": "import_edges",
        "layout/definition-order": "ordering_edges",
        "idioms/prefer-match-type-dispatch": "dispatch_edges",
        "typing/duplicate-literal-type": "literal_edges",
        "modeling/parallel-record-fields": "pairing_edges",
        "idioms/loop-invariant-collection": "lookup_edges",
        "complexity/excess-boolean-terms": "condition_edges",
        "complexity/excess-boolean-nesting": "condition_edges",
        "complexity/excess-comprehension-steps": "comprehension_edges",
        "complexity/excess-constructor-decisions": "decision_edges",
        "complexity/excess-private-definitions": "definition_edges",
        "api/deep-reexport": "reexport_edges",
        "api/foreign-reexport": "reexport_edges",
        "tests/excess-patches": "patch_edges",
        "tests/duplicate-test-double": "double_edges",
        "docs/excess-paragraph-words": "paragraph_edges",
        "docs/excess-document-words": "word_edges",
        "docs/excess-instruction-words": "word_edges",
    }.get(violation.code)
