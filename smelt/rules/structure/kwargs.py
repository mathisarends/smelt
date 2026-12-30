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
            "A caller cannot discover accepted fields or check their types from a "
            "** parameter that is unannotated or annotated with Any or object. "
            "The rule reports such a parameter when the function reads fixed keys "
            "from it; a function that treats the mapping as data or only forwards "
            "it stays quiet. At a call to a project function or class with "
            "declared parameters, it reports ** of a value whose type does not "
            "name its keys, such as Entry(**text.model_dump()). A renamed or "
            "missing field there only fails at run time. A TypedDict names the "
            "keys and stays quiet. Whatever the callee, a single-use dictionary "
            "with fixed keys that is unpacked at once is reported too."
        ),
        bad='def user_name(**fields: object):\n    return fields["name"]',
        good="def user_name(*, name: str) -> str:\n    return name",
        fix=(
            "Use explicit keyword-only parameters or a named options model, or "
            "annotate the ** parameter with Unpack of a TypedDict. At a call, "
            "spell out the keyword arguments, validate raw data with "
            "model_validate, or give the callee the record itself. Where a copy "
            "must follow every field of a growing record, keep it with a reasoned "
            "exception."
        ),
        canonical="Declare accepted keywords explicitly and pass arguments by name instead of unpacking a mapping",
        config=("rules", "overrides"),
    )
