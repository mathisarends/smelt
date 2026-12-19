from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumAlias(Rule):
    name = "modeling/prefer-str-enum-alias"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="One module supplies a raw value of a Literal alias and another compares a different value.",
        rationale=(
            "A Literal alias that producers and consumers share is a closed "
            "vocabulary without names. An event between them that declares "
            "state: str drops the type, and a misspelled comparison then takes the "
            "fallback branch without an error. This opt-in review reports a "
            "top-level alias once, at its definition, when it holds at least three "
            "distinct strings and nothing else. One production module must "
            "supply a literal from the alias as a parameter default, an annotated "
            "assignment or a direct return from a function with that return type. "
            "Another production module must compare a parameter of that type "
            "with a different value from the alias in the parameter's own function. "
            "The rule recognizes ==, !=, in, not in and match cases. A collection "
            "in a membership test or alternatives in one case must name a proper "
            "subset of the alias using only known string literals. A single check "
            "of every allowed value is validation. Separate cases may cover all "
            "values together. The rule accepts quoted annotations and unions "
            "with None. It skips parameters rebound in the function and does "
            "not follow values through assignments, calls or attributes. "
            "It reads type statements, explicit TypeAlias "
            "annotations and plain assignments of Literal from typing or "
            "typing_extensions. A use is a parameter, return, variable or field "
            "annotation, also quoted, inside another type or in another type alias, "
            "and it is followed through imports and re-exports. The defining module "
            "counts only if it uses the alias this way. Imports, re-exports, "
            "renames, runtime uses such as get_args and tests do not count. "
            "Literals that hold other values or enum members, unions with str, "
            "Annotated and generic aliases, names bound twice in a module, "
            "wildcard imports and declared Python minima before 3.11, which have no "
            "StrEnum, are excluded. An alias with exactly the values of a StrEnum "
            "in the same root package is left to typing/literal-duplicates-enum. "
            "Evidence names both modules and lists defaults, returns and comparisons separately. "
            "The rule cannot tell that a plain "
            "state: str field carries the same values, and it does not find raw "
            "string comparisons that remain after a migration."
        ),
        bad=(
            "# contracts.py\n"
            "type ExportState = Literal['queued', 'running', 'finished', 'failed']\n\n"
            "# worker.py\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Export:\n"
            "    state: ExportState = 'queued'\n\n"
            "# display.py\n"
            "def is_ready(state: ExportState) -> bool:\n"
            "    return state == 'finished'"
        ),
        good=(
            "# contracts.py\n"
            "class ExportState(StrEnum):\n"
            "    QUEUED = 'queued'\n"
            "    RUNNING = 'running'\n"
            "    FINISHED = 'finished'\n"
            "    FAILED = 'failed'\n\n"
            "# worker.py\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Export:\n"
            "    state: ExportState = ExportState.QUEUED\n\n"
            "# display.py\n"
            "def is_ready(state: ExportState) -> bool:\n"
            "    return state == ExportState.FINISHED"
        ),
        fix=(
            "If the project owns these values, name them in a StrEnum in place of "
            "the alias, annotate with it and compare with its members. Also review "
            "fields declared as str that carry the same values. Keep the exact "
            "strings as member values. Check defaults, constructors, persisted "
            "events, configuration schemas and the policy for unknown input before "
            "changing a public type. An annotation does not convert an incoming "
            "string, and StrEnum(value) raises on an unknown one. Keep the alias "
            "where a library or protocol defines the values, where they are the "
            "names of attributes, or where the boundary must accept future ones. "
            "A library parameter typed as its own Literal may reject the enum. "
            "No automatic rewrite is performed."
        ),
        canonical=(
            "Consider a StrEnum when one module supplies a project-owned Literal "
            "value and another compares a different value of that alias"
        ),
        config=("rules", "overrides", "project.python_version"),
        smell="The project owns the values, and modules that share them spell them as raw strings.",
        no_smell="Keep aliases used only to pass values through or to describe library and protocol contracts.",
        repair="Name the values in a shared StrEnum, annotate with it and compare with its members.",
    )
