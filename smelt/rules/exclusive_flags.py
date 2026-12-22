from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class MutuallyExclusiveBooleanParameters(Rule):
    name = "modeling/mutually-exclusive-boolean-parameters"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A function rejects setting two boolean parameters together.",
        rationale="Two flags admit four combinations. A direct guard that raises when both are true rejects one of them. Smelt looks for an exact top-level conjunction of two unchanged bool parameters and a single raise. Nested guards, negations, compound conditions, other branch actions and untyped flags stay quiet. So do flags typed bool | None or Optional[bool], because None can carry its own meaning, such as leaving a value unchanged in a partial update. Public interfaces may intentionally retain flags for compatibility.",
        bad='def write(*, append: bool = False, overwrite: bool = False):\n    if append and overwrite:\n        raise ValueError("Choose one mode")',
        good='class Mode(StrEnum):\n    CREATE = "create"\n    APPEND = "append"\n    OVERWRITE = "overwrite"\n\ndef write(*, mode: Mode = Mode.CREATE):\n    ...',
        fix="Consider a named mode for an internal API. Preserve the default, validation and error semantics. Keep a compatible adapter when callers depend on the public flags. Smelt cannot infer the meaning of the modes.",
        canonical="Review flag pairs explicitly rejected by a guard for a possible named mode",
        config=("rules", "overrides"),
    )
