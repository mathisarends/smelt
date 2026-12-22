from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class RedundantOptionalCollection(Rule):
    name = "typing/redundant-optional-collection"
    code = name
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A parameter accepts None only to replace it with an empty collection.",
        rationale=(
            "None and an empty collection then mean the same. Callers have to wonder "
            "whether they differ, and the function needs an extra step before it can "
            "use the value. An immutable empty default says it in the signature. "
            "The rule reports a parameter with the default None whose annotation holds "
            "only collections and None, when every use replaces None with an empty "
            "collection: columns or [], columns if columns is not None else [], or an "
            "assignment such as if columns is None: columns = [] before the first use. "
            "It stays quiet when None has its own meaning anywhere in the function, and "
            "when the function changes the collection in place, because a caller may "
            "rely on that. It also leaves out signatures that something else reads or "
            "defines: parameters with Annotated, functions with other decorators than "
            "staticmethod, classmethod and the contextlib ones, and methods other than "
            "constructors in a class with a base class. A class that implements a Protocol "
            "without naming it as a base is not recognized. Type aliases are not "
            "resolved, and tests are not checked."
        ),
        bad=(
            "def render(rows: list[Row], columns: list[str] | None = None) -> str:\n"
            "    names = columns if columns is not None else []\n"
            "    return table(rows, names)"
        ),
        good=(
            "from collections.abc import Sequence\n\n"
            "def render(rows: list[Row], columns: Sequence[str] = ()) -> str:\n"
            "    return table(rows, columns)"
        ),
        fix=(
            "Remove None from the annotation and use an empty default: Sequence[T] = (), "
            "Mapping[K, V] = {} or collections.abc.Set[T] = frozenset(). The read-only "
            "types keep the shared default safe; Ruff's B006 accepts {} only for a "
            "Mapping. Remove the replacement of None. Where the value is stored or "
            "returned as a mutable collection, copy it: list(columns) or dict(headers). "
            "A caller that passes None now omits the argument. Enable rules: "
            "{typing/redundant-optional-collection: hint}, or select "
            "typing/redundant-optional-collection."
        ),
        canonical="Default an optional collection to an empty immutable one, Sequence[T] = (), instead of None",
        config=("rules", "overrides"),
        smell="None and an empty collection mean the same, and the function converts one into the other.",
        no_smell="None means not supplied or unknown, or a framework, base class or Protocol defines the signature.",
        repair="Use Sequence[T] = () or Mapping[K, V] = {} and remove the conversion.",
        subject="{scope}({parameter})",
    )
