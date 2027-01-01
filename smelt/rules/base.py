from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, runtime_checkable

from smelt.diagnostics.fixes import Fix, FixAvailability
from smelt.diagnostics.violation import (
    Category,
    ImportLink,
    RuleDomain,
    Violation,
    docs_url,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from smelt.analysis.context import Index

    from .activation import PolicyActivation


@dataclass(frozen=True, slots=True)
class RuleDoc:
    summary: str
    rationale: str
    bad: str
    good: str
    fix: str
    canonical: str
    config: tuple[str, ...] = ()
    example_language: str = "python"
    smell: str = ""
    no_smell: str = ""
    repair: str = ""
    group_by: tuple[str, ...] = ()
    subject: str = ""
    before_edit: bool = False


class Integration(StrEnum):
    DISHKA = "dishka"
    PYDANTIC = "pydantic"
    PYTEST = "pytest"


_AUDITS_OF_PROJECT_RULES = frozenset(
    {
        "meta/empty-project-rule-scope",
        "meta/empty-project-rule-target",
        "meta/unknown-project-rule-package",
        "meta/unused-project-rule-exclusion",
    }
)


@runtime_checkable
class RuleContract(Protocol):
    """Rule metadata and guidance, including lazy rule implementations.

    The native core finds the violations of every built-in rule.
    """

    code: str
    name: str
    category: Category
    domain: RuleDomain
    requires: frozenset[Index]

    import_roots: frozenset[str]

    @property
    def integration(self) -> str | None:
        """The name of a library integration or a loaded rule pack."""

    @property
    def enabled_by_default(self) -> bool:
        """Whether the rule runs in a minimal project."""

    @property
    def summary(self) -> str:
        """The one-line description in reports and rule listings."""

    @property
    def config(self) -> tuple[str, ...]:
        """The `smelt.yml` paths that configure the rule."""

    def explain(self) -> RuleDoc:
        """Return the documentation shown by `smelt explain` and the rule pages."""


class Rule:
    code: str
    name: str
    category: Category
    domain: RuleDomain
    requires: frozenset[Index] = frozenset()
    integration: Integration | None = None
    import_roots: frozenset[str] = frozenset()
    enabled_by_default: ClassVar[bool] = False
    activation: ClassVar[PolicyActivation | None] = None
    scope: ClassVar[str] = "source"
    fix_availability: ClassVar[FixAvailability] = FixAvailability.NONE
    architecture_scoped: ClassVar[bool] = False
    doc: ClassVar[RuleDoc]

    @property
    def summary(self) -> str:
        return self.doc.summary

    @property
    def config(self) -> tuple[str, ...]:
        return self.doc.config

    def explain(self) -> RuleDoc:
        return self.doc

    def violation(  # noqa: PLR0913 - mirrors the Violation fields
        self,
        message: str,
        *,
        path: str | None = None,
        line: int | None = None,
        column: int | None = None,
        end_line: int | None = None,
        end_column: int | None = None,
        source_module: str | None = None,
        target_module: str | None = None,
        import_chain: Iterable[ImportLink] = (),
        feature: str | None = None,
        layer: str | None = None,
        expected: Mapping[str, Any] | None = None,
        hint: str | None = None,
        edge: str | None = None,
        fix: Fix | None = None,
    ) -> Violation:
        if end_line is None and column:
            end_line = line
        return Violation(
            code=self.code,
            rule=self.name,
            message=message,
            path=path,
            line=line,
            column=column,
            end_line=end_line,
            end_column=end_column,
            source_module=source_module,
            target_module=target_module,
            import_chain=tuple(import_chain),
            feature=feature,
            layer=layer,
            expected=expected,
            hint=hint,
            edge=edge,
            docs_url=docs_url(self.code),
            category=self.category,
            fix=fix,
        )


@dataclass(frozen=True, slots=True)
class RuleSet:
    rules: tuple[RuleContract, ...] = ()

    def __post_init__(self) -> None:
        _reject_duplicate_rules(self.rules)

    def in_domain(self, domain: RuleDomain | None) -> RuleSet:
        if domain is None:
            return self
        return RuleSet(tuple(rule for rule in self.rules if rule.domain == domain))

    def checked_in(self, domain: RuleDomain | None) -> RuleSet:
        if domain is None:
            return self
        return RuleSet(
            tuple(
                rule
                for rule in self.rules
                if rule.domain == domain or rule.code in _AUDITS_OF_PROJECT_RULES
            )
        )

    def selectors(self) -> dict[str, str]:
        return {rule.name: rule.code for rule in self.rules}

    def by_code(self, code: str) -> RuleContract | None:
        return next((r for r in self.rules if r.code == code), None)

    def lookup(self, code_or_name: str) -> RuleContract | None:
        wanted = code_or_name.strip()
        return next(
            (r for r in self.rules if wanted.upper() == r.code or wanted == r.name),
            None,
        )

    def family_codes(self, selector: str) -> tuple[str, ...] | None:
        wanted = selector.strip().lower().removesuffix("/")
        codes = tuple(
            rule.code
            for rule in self.rules
            if rule.category == wanted or rule.code.partition("/")[0] == wanted
        )
        return codes if codes or wanted in Category else None

    def matching_codes(self, selector: str) -> tuple[str, ...]:
        wanted = selector.strip()
        if (family := self.family_codes(wanted)) is not None:
            return family
        if rule := self.lookup(wanted.lower()):
            return (rule.code,)
        return tuple(rule.code for rule in self.rules if wanted.upper() == "ALL")


def _reject_duplicate_rules(rules: Iterable[RuleContract]) -> None:
    codes: set[str] = set()
    names: set[str] = set()
    for rule in rules:
        if rule.code in codes:
            raise ValueError(f"duplicate rule code: {rule.code}")
        if rule.name in names:
            raise ValueError(f"duplicate rule name: {rule.name}")
        codes.add(rule.code)
        names.add(rule.name)
