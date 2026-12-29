from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ImplicitKeywordContract(Rule):
    name = "typing/implicit-keyword-contract"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A definition or call site hides its keyword contract.",
        rationale=(
            "A caller cannot discover accepted fields or check their types from "
            "an unannotated ** parameter or one annotated with Any or object. "
            "This opt-in rule recognizes unshadowed imports and aliases. It skips "
            "concrete value types, Unpack and ParamSpec annotations, dunder methods, "
            "stub bodies and decorators other than classmethod and staticmethod. "
            "When the mapping itself is data, as in emit(metric, labels), arbitrary "
            "names are intentional. Literal lookups, match keys, comparisons with "
            "literal names and forwarding keyword arguments alongside other "
            "uses reveal a contract, also through a plain alias or in a closure. "
            "Copying the mapping into a dictionary or adding a key does not. "
            "A wrapper that only forwards "
            "the parameter with ** stays quiet at the definition. Its call is still checked. "
            "Nested definitions are reviewed separately. At a call site, the rule "
            "reports ** when the callee is a project function, method or class "
            "whose parameters or fields are all declared and the type of the "
            "unpacked value does not name its keys: Entry(**text.model_dump()), "
            "Request(**json.loads(line)), connect(**options). The type checker "
            "cannot compare such a mapping with the callee, so a renamed, missing "
            "or superfluous field only fails at run time. Re-exports, inherited "
            "methods and constructors, cls and self are followed to their "
            "definition. Methods on unchanged parameters annotated with a project "
            "class or a pack-declared wrapper around that class are checked too. Ambiguous names, "
            "unions, other wrappers and external methods are skipped. "
            "The dump of a record is also reported where the project "
            "class derives from a library class. A TypedDict, as the annotation of "
            "the mapping or the result type of the function that builds it, names "
            "the keys and stays quiet. That function can also be a method, called "
            "on self, on a variable annotated with a project class, on a new "
            "instance or on the class itself. Also quiet are callees that are only "
            "known at run "
            "time or come from a library, callees with an open ** parameter of "
            "their own, which the definition is reported for, and models with "
            "extra='allow'. Whatever the callee, a single-use dictionary with "
            "fixed identifier keys unpacked immediately into one call hides its "
            "keyword arguments. Literals passed directly with ** belong to Ruff's "
            "PIE804, and conditional dictionary construction is a separate rule."
        ),
        bad='def user_name(**fields: object):\n    return fields["name"]',
        good="def user_name(*, name: str) -> str:\n    return name",
        fix="Use explicit keyword-only parameters or a named options model. For an existing keyword contract, declare the keys that callers pass in a TypedDict with total=False, so that an omitted key stays distinct from False, and annotate the ** parameter with Unpack; a call that forwards it is then covered too. At a call, spell out the keyword arguments and preserve evaluation order, validate raw data with model_validate, or give the callee the record itself instead of a copy of its fields. Where a copy must follow every field of a growing record, keep it with a reasoned exception: an explicit list would silently drop a new field that has a default. Review callers before changing a public signature.",
        canonical="Declare accepted keywords explicitly and pass arguments by name instead of unpacking a mapping",
        config=("rules", "overrides"),
    )
