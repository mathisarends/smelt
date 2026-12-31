from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class AnonymousTupleType(Rule):
    name = "modeling/anonymous-tuple-record"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A fixed-length tuple type leaves its fields unnamed.",
        rationale=(
            "dict[UUID, tuple[UUID, UUID, BrowserConnection]] does not say which "
            "UUID is which; readers decode entry[0] and entry[1] from call sites, "
            "and swapping them still type-checks. The rule checks fixed-length "
            "tuple types in annotations and type aliases starting at min_items "
            "(default 3, minimum 2). A pair such as tuple[int, int] is a common "
            "shape for dimensions and coordinates. Public "
            "functions, methods and constructors can accept plain tuples without "
            "narrowing their callers' types. The check still covers return types, "
            "aliases, fields, variables and parameters of private or nested functions. "
            "Public here means no leading underscore on the function or enclosing class. "
            "Variadic tuple[X, ...], empty tuples, "
            "quoted annotations, other dunder methods, "
            "@override/@overload signatures (dictated elsewhere) and tests are "
            "not reported."
        ),
        bad=(
            "class Connections:\n"
            "    def __init__(self) -> None:\n"
            "        self._by_tab: dict[UUID, tuple[UUID, UUID, Connection]] = {}"
        ),
        good=(
            "class Route(NamedTuple):\n"
            "    user_id: UUID\n"
            "    run_id: UUID\n"
            "    connection: Connection\n\n"
            "class Connections:\n"
            "    def __init__(self) -> None:\n"
            "        self._by_tab: dict[UUID, Route] = {}"
        ),
        fix=(
            "Introduce a NamedTuple (keeps unpacking and indexing) or a frozen "
            "dataclass that names each field, and use it in place of the tuple. "
            "Keep a tuple whose shape an external API dictates with a reasoned "
            "suppression. A public constructor needs a caller migration; where "
            "callers must keep passing a plain tuple, convert it to the record "
            "inside __init__. No automatic rewrite is performed. Enable rules: "
            "{modeling/anonymous-tuple-record: on}, or select modeling/anonymous-tuple-record."
        ),
        canonical=(
            "Name the fields of fixed-length tuples with a NamedTuple or "
            "frozen dataclass"
        ),
        config=(
            "rules",
            "rules.modeling/anonymous-tuple-record.min_items",
            "overrides",
        ),
    )
