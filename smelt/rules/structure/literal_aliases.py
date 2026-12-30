from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumAlias(Rule):
    name = "modeling/prefer-str-enum-alias"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="One module supplies a raw value of a Literal alias and another compares a different value.",
        rationale=(
            "A Literal alias that producers and consumers share is a closed "
            "vocabulary without names. An event between them that declares state: "
            "str drops the type, and a misspelled comparison then takes the "
            "fallback branch without an error. The rule reports an alias of at "
            "least three strings when one production module supplies one of its "
            "values and another compares a parameter of that type with a "
            "different value. A single check of every allowed value is validation "
            "and does not count. The rule cannot tell that a plain state: str "
            "field carries the same values."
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
            "the alias, keep the exact strings as member values and review str "
            "fields that carry them. StrEnum(value) raises on an unknown string, "
            "so check persisted data and the policy for unknown input first. Keep "
            "the alias where a library or protocol defines the values."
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
