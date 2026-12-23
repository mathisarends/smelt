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
            "constructors in a class with a base class. It skips __call__ even without "
            "a base because the callable can implement another signature. For other "
            "methods the rule cannot recognize a Protocol implemented structurally. "
            "It checks the function body alone, without following callers. Type aliases "
            "are not resolved, and tests are not checked."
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
            "Check the public signature and any Protocol first. Keep None if the "
            "contract requires it. Where a Protocol defines the signature, name it "
            "as a base only if that preserves the class layout and behavior. Before "
            "removing None, trace callers, including subclass constructors, and fields "
            "that forward None. Update them together. Omit the argument or use the "
            "same empty default throughout. If None means something to a caller, "
            "handle it there before forwarding the value. Use Sequence[T] = (), "
            "Mapping[K, V] = {} or collections.abc.Set[T] = frozenset(). Ruff B006 "
            "accepts {} for Mapping, but Pylint W0102 flags the mutable default. "
            "Use Mapping[K, V] = MappingProxyType({}) from types for a read-only "
            "default in that case. Remove the conversion of None. Copy a value "
            "before storing or returning it as mutable: list(columns) or dict(headers). "
            "Enable rules: "
            "{typing/redundant-optional-collection: hint}, or select "
            "typing/redundant-optional-collection."
        ),
        canonical="Use an empty collection default only when the signature and callers permit it",
        config=("rules", "overrides"),
        smell="None and an empty collection mean the same, and the function converts one into the other.",
        no_smell="None means not supplied or unknown, or a framework, base class or Protocol defines the signature.",
        repair="Check callers and fields that forward None before switching to an empty default.",
        subject="{scope}({parameter})",
    )
