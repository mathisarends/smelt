from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class MissingDataclassOption(Rule):
    activation = POLICIES["modeling/missing-dataclass-option"]
    name = "modeling/missing-dataclass-option"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        before_edit=True,
        summary="A dataclass does not set an option its package requires.",
        rationale=(
            "Whether a dataclass is frozen, uses slots or takes keyword-only "
            "arguments changes how callers may use it, yet codebases drift "
            "between the forms without anyone being able to tell which deviations "
            "are deliberate. rules.modeling/missing-dataclass-option.required lists the options, any of "
            "frozen, slots and kw_only, that every production @dataclass in the "
            "package must set to True. An explicit frozen=False documents an "
            "intentionally mutable record when Smelt sees a write that reaches "
            "an instance or may reach one: the receiver comes from an "
            "expression that names the class, such as a factory call or a "
            "union, and the class declares the attribute. A field name alone "
            "is no evidence. Missing slots is not reported when a base class "
            "comes from outside the project or the class has a "
            "functools.cached_property. The hint names the write, but Smelt "
            "does not see setattr, writes in tests or outside the project, and "
            "untyped parameters."
        ),
        bad=("@dataclass(frozen=True)\nclass Policy:\n    timeout_seconds: float"),
        good=(
            "@dataclass(frozen=True, slots=True)\n"
            "class Policy:\n"
            "    timeout_seconds: float"
        ),
        fix=(
            "Review each option before editing the decorator; no fix is applied "
            "automatically. Check positional callers before kw_only, and dynamic "
            "attributes and uses of instance.__dict__ before slots. Keep "
            "dataclass bases and subclasses consistently frozen or mutable. For "
            "deliberate mutation, declare frozen=False if the hint names a "
            "write; otherwise document why the record must stay mutable."
        ),
        canonical="Set the dataclass options the package requires",
        config=("rules.modeling/missing-dataclass-option.required", "overrides"),
    )
