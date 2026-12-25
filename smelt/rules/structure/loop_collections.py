from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class LoopInvariantCollection(Rule):
    name = "idioms/loop-invariant-collection"
    code = name
    category = Category.IDIOMS
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A membership lookup set is rebuilt in a loop from stable immutable inputs.",
        rationale=(
            "Repeated lookup-set construction can turn one validation pass into "
            "quadratic work and obscure a shared domain set. Smelt checks "
            "homogeneous immutable tuple "
            "literals, tuple[T, ...] annotations, or tuple fields of frozen "
            "standard-library or Pydantic dataclasses in the same module. "
            "Use frozen=True on the decorator. Scalar projections "
            "may read directly declared fields of those frozen records. Annotations "
            "are assumed to describe standard builtin values and these concrete "
            "record types; runtime subclass overrides or frozen-state bypasses "
            "are not proved safe. This is not a runtime immutability proof. "
            "Records with bases, extra decorators or custom attribute access are "
            "excluded, as are descriptors, unknown fields and imported record types. "
            "Minimum snapshot evidence is a local @dataclass(frozen=True) record "
            "with a plain id: str field and a tuple[Record, ...] input; the outer "
            "iteration must also be a known tuple. For scalar fields, "
            "Annotated[int, Field(ge=0)] and other literal Pydantic bounds "
            "(ge, gt, le, lt) preserve the field type. Other metadata is skipped. "
            "Only direct for loops with a simple name target in functions or "
            "ordinary methods are reviewed; while and async loops are not inferred. "
            "The body must consist of passive scalar/tuple expressions, simple "
            "local assignments, conditionals, returns, breaks/continues or literal "
            "builtin error raises. Unknown calls, mutation through aliases, "
            "properties, nested loops/scopes, await/yield and uncertain operations "
            "make it stay quiet. A single-generator set comprehension must produce "
            "known builtin scalar values and appear on the right of in/not in. "
            "Equivalent projections are grouped per loop, including renamed "
            "comprehension variables. Tests are ignored."
        ),
        bad=(
            "def validate(wanted: tuple[str, ...], available: tuple[str, ...]):\n"
            "    for name in wanted:\n"
            "        if name not in {item for item in available}:\n"
            '            raise ValueError("Unknown name")'
        ),
        good=(
            "def validate(wanted: tuple[str, ...], available: tuple[str, ...]):\n"
            "    # Evaluate at the first required check if earlier evaluation matters.\n"
            "    names = set(available)\n"
            "    for name in wanted:\n"
            "        if name not in names:\n"
            '            raise ValueError("Unknown name")'
        ),
        fix=(
            "Build the lookup set once and reuse it. Preserve the "
            "empty-loop case, guards, exception timing and evaluation order. "
            "Moving construction before a loop or guard can evaluate code that "
            "previously never ran. Keep lazy initialization at the first required "
            "check when necessary."
        ),
        canonical="Build a lookup set from stable inputs once, outside the loop",
        config=("rules", "overrides"),
    )
