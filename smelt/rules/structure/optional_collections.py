from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class RedundantOptionalCollection(Rule):
    name = "typing/redundant-optional-collection"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A parameter accepts None only to replace it with an empty collection.",
        rationale=(
            "None and an empty collection then mean the same. Callers have to "
            "wonder whether they differ, and the function needs an extra step "
            "before it can use the value. The rule reports a collection parameter "
            "with the default None when every use replaces None with an empty "
            "collection, such as columns or []. It stays quiet when None has its "
            "own meaning in the function, when the function changes the "
            "collection in place, and for methods other than constructors in a "
            "class with a base class, which may dictate the signature. It checks "
            "the function body alone, without following callers."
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
            "Check the public signature and any Protocol first, and trace callers "
            "and fields that forward None. Then use Sequence[T] = (), Mapping[K, "
            "V] = {} or collections.abc.Set[T] = frozenset() and remove the "
            "conversion. If Pylint W0102 flags {}, use MappingProxyType({}). Copy "
            "a value before storing or returning it as mutable."
        ),
        canonical="Use an empty collection default only when the signature and callers permit it",
        config=("rules", "overrides"),
        smell="None and an empty collection mean the same, and the function converts one into the other.",
        no_smell="None means not supplied or unknown, or a framework, base class or Protocol defines the signature.",
        repair="Check callers and fields that forward None before switching to an empty default.",
        subject="{scope}({parameter})",
    )
