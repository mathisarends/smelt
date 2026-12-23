from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, Self

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .violation import ImportLink, Violation


type GroupKind = Literal[
    "facade", "edge", "cycle", "test_move", "ordering", "shared_helper", "cause"
]


@dataclass(frozen=True, slots=True)
class ImportCounts:
    direct: int
    transitive: int
    edges: tuple[str, ...] | None = None
    cause: str | None = None

    @classmethod
    def of(cls, found: Sequence[Violation]) -> Self:
        transitive = sum(violation.is_transitive for violation in found)
        return cls(len(found) - transitive, transitive)

    def to_json(self) -> dict[str, int | str | list[str]]:
        data: dict[str, int | str | list[str]] = {
            "direct": self.direct,
            "transitive": self.transitive,
        }
        if self.edges is not None:
            data["edges"] = list(self.edges)
        if self.cause is not None:
            data["cause"] = self.cause
        return data


@dataclass(frozen=True, slots=True)
class CycleWitness:
    links: tuple[ImportLink, ...]
    type_checking_only: bool

    @classmethod
    def of(cls, violation: Violation) -> Self:
        expected = violation.expected or {}
        return cls(
            violation.import_chain,
            type_checking_only=bool(expected.get("type_checking_only")),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "witness": [link.to_json() for link in self.links],
            "type_checking_only": self.type_checking_only,
        }


@dataclass(frozen=True, slots=True)
class AffectedTest:
    test: str
    call_line: int | None
    call_lines: tuple[int, ...]
    violation: str

    @classmethod
    def of(cls, violation: Violation) -> Self:
        expected = violation.expected or {}
        helper = expected["helper"]
        return cls(
            expected["test"],
            helper["call_line"],
            tuple(helper["call_lines"]),
            violation.finding_id,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "test": self.test,
            "call_line": self.call_line,
            "call_lines": list(self.call_lines),
            "violation": self.violation,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class SharedHelper:
    operation: str
    path: str | None
    line: int
    column: int
    name: str
    definition_line: int
    repair: str | None
    tests: tuple[AffectedTest, ...]

    @classmethod
    def of(cls, found: Sequence[Violation]) -> Self:
        first = found[0]
        expected = first.expected or {}
        location, helper = expected["operation_location"], expected["helper"]
        tests = [AffectedTest.of(violation) for violation in found]
        tests.sort(key=lambda test: (test.call_line or 0, test.test, test.violation))
        return cls(
            operation=expected["operation"],
            path=first.path,
            line=location["line"],
            column=location["column"],
            name=helper["name"],
            definition_line=helper["definition_line"],
            repair=first.hint,
            tests=tuple(tests),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "location": {"path": self.path, "line": self.line, "column": self.column},
            "helper": {"name": self.name, "definition_line": self.definition_line},
            "repair": self.repair,
            "affected_tests": [test.to_json() for test in self.tests],
        }


@dataclass(frozen=True, slots=True)
class FindingGroup:
    kind: GroupKind
    key: str
    rules: tuple[str, ...]
    violations: tuple[str, ...]
    evidence: ImportCounts | CycleWitness | SharedHelper | None = None

    @classmethod
    def of(cls, kind: GroupKind, key: str, found: Sequence[Violation]) -> Self:
        codes = {violation.code for violation in found}
        identities = [violation.finding_id for violation in found]
        evidence: ImportCounts | CycleWitness | SharedHelper | None = None
        match kind:
            case "facade":
                edges = {violation.edge for violation in found if violation.edge}
                evidence = replace(ImportCounts.of(found), edges=tuple(sorted(edges)))
            case "edge":
                evidence = ImportCounts.of(found)
            case "cause":
                evidence = replace(ImportCounts.of(found), cause=identities[0])
            case "cycle":
                evidence = CycleWitness.of(found[0])
            case "shared_helper":
                evidence = SharedHelper.of(found)
                identities.sort()
        return cls(kind, key, tuple(sorted(codes)), tuple(identities), evidence)

    @property
    def count(self) -> int:
        return len(self.violations)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "kind": self.kind,
            "key": self.key,
            "count": self.count,
            "rules": list(self.rules),
            "violations": list(self.violations),
        }
        if self.evidence is not None:
            data.update(self.evidence.to_json())
        return data
