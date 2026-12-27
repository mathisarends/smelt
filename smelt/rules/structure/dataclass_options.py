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
            "between @dataclass, @dataclass(frozen=True) and "
            "@dataclass(frozen=True, slots=True) without anyone being able to "
            "tell which deviations are deliberate. A style override lists "
            "dataclass_options, any of frozen, slots and kw_only, and every "
            "production @dataclass in the package must set each of them to "
            "True. Smelt reports missing options and literal False values. "
            "For frozen, an explicit frozen=False together with a visible "
            "write documents an intentionally mutable record. A write alone "
            "still deserves review. A non-literal value is not judged. Missing slots is not reported "
            "when a base class comes from outside the project, such as a "
            "third-party or builtin class without __slots__, because slots "
            "save nothing there; bases from abc and typing still count. It is "
            "also not reported for classes with a functools.cached_property, "
            "which needs an instance __dict__. "
            "Nested packages can set their own list, and [] lifts the "
            "requirement. Tests are not checked."
        ),
        bad=("@dataclass(frozen=True)\nclass Policy:\n    timeout_seconds: float"),
        good=(
            "@dataclass(frozen=True, slots=True)\n"
            "class Policy:\n"
            "    timeout_seconds: float"
        ),
        fix=(
            "Review each option before editing the decorator. Even with "
            "--unsafe-fixes, Smelt leaves dataclass options unchanged. "
            "Check positional callers before enabling kw_only. "
            "Check for dynamic attributes, instance-level method overrides "
            "and uses of vars(instance) or instance.__dict__ before enabling slots. "
            "Keep dataclass bases and subclasses consistently frozen or mutable. "
            "For deliberate mutation, declare frozen=False if Smelt can see "
            "the write. Otherwise document why the record must stay mutable. "
            "Smelt looks for writes in all analyzed production modules. A write "
            "counts as visible if the receiver has a known class: self, an "
            "annotated parameter, variable, attribute or result, a constructor "
            "call, a module-level instance, or a value taken from a typed "
            "container. The hint names the location of a visible write, "
            "including one affecting a related dataclass. Possible writes "
            "through uncertain types warrant review but do not establish "
            "intentional mutation. "
            "Smelt does not see setattr, writes in tests or outside the project, "
            "and values that lose their type, such as the result of an "
            "unannotated function or an unannotated parameter. Review those and "
            "mutable fields manually. Enable it with "
            "style: {dataclass_options: [frozen, slots]}, or for one package "
            "with the same option in a style override."
        ),
        canonical="Set the dataclass options the package requires",
        config=("style.dataclass_options", "overrides"),
    )
