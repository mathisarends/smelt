from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class MissingDataclassOption(Rule):
    activation = POLICIES["modeling/missing-dataclass-option"]
    name = "modeling/missing-dataclass-option"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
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
            "Add the missing options to the decorator. For deliberate mutation, "
            "declare frozen=False if Smelt can see the write. Otherwise document "
            "why the record must stay mutable or unslotted. "
            "check --fix --unsafe-fixes skips decorators with **options. "
            "Smelt looks for writes in all analyzed production modules. A write "
            "counts as visible if the receiver has a known class: self, an "
            "annotated parameter, variable, attribute or result, a constructor "
            "call, a module-level instance, or a value taken from a typed "
            "container. A visible write blocks the frozen=True fix and the "
            "finding names its location. It also covers every dataclass above or "
            "below the class, because Python rejects a mix of frozen and mutable "
            "dataclasses. An instance that may reach a write through a union, a "
            "nested container, an unannotated call or a class check blocks the "
            "fix too, but does not document a mutation. "
            "The fix can still add slots=True "
            "for declared fields. For slots=True, "
            "replace vars(instance) and instance.__dict__ with explicit fields. "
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
