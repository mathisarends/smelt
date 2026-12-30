from smelt.analysis.context import Index
from smelt.diagnostics.fixes import (
    FixAvailability,
)
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ExcessPositionalParameters(Rule):
    name = "complexity/excess-positional-parameters"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.FILES, Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        before_edit=True,
        summary="A function accepts more positional parameters than its package allows.",
        smell="A call passes several bare positional values, so it does not show which value is which.",
        no_smell="Dunder methods, overloads, overrides, pack-declared HTTP handlers and test code are exempt. self and cls do not count.",
        repair="Make parameters beyond the limit keyword-only with * and update all callers.",
        rationale=(
            "Call sites such as connect(user, run, tab, True) do not say which "
            "value is which, and swapping two arguments of the same type still "
            "type-checks. The rule reports a function with more positional "
            "parameters than max (5 when omitted), so that calls name the rest. "
            "self, cls, *args and **kwargs do not count. Signatures dictated "
            "elsewhere are exempt, such as dunder methods and @override "
            "definitions, and tests are not checked. When every method of a "
            "project Protocol matches, the finding belongs to the Protocol alone."
        ),
        bad=(
            "def connect(user_id: UUID, run_id: UUID, tab_id: UUID) -> None:\n    ..."
        ),
        good=(
            "def connect(user_id: UUID, *, run_id: UUID, tab_id: UUID) -> None:\n"
            "    ..."
        ),
        fix=(
            "Insert * after the last allowed positional parameter, then pass the "
            "remaining arguments by keyword at every call site. check --diff "
            "--suggestions shows the insertion; --fix never applies it because "
            "call sites must change too. Keep a callback whose signature a "
            "framework fixes with a reasoned suppression."
        ),
        canonical=(
            "Keep positional parameters within the package limit; make the "
            "rest keyword-only with *"
        ),
        config=("rules", "overrides"),
    )
