from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ConditionalDictUnpacking(Rule):
    code = "IDM010"
    name = "idioms/conditional-dict-unpacking"
    category = Category.IDIOMS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A dictionary unpacks a conditional expression with **.",
        rationale=(
            "Optional fields are easy to miss among conditional expansions. "
            "This opt-in rule reports a dictionary literal once, at its first "
            "conditional expansion, even when both branches supply fields. "
            "Ordinary merges, conditional values of named keys and call "
            "arguments are outside its scope."
        ),
        bad='payload = {"id": key, **({"age": age} if age is not None else {})}',
        good='payload = {"id": key}\nif age is not None:\n    payload["age"] = age',
        fix=(
            "Use explicit branches or a model serializer with the same omission "
            "semantics. Preserve evaluation order, duplicate key precedence and "
            "the distinction between missing, None and falsy values."
        ),
        canonical="Build optional dictionary fields explicitly or use a model serializer",
        config=("rules", "style.overrides"),
        smell="Readers have to reconstruct which fields exist from conditional ** expansions.",
        no_smell="Keep a required single expression with a reasoned local exception.",
        repair="Express optional fields explicitly and preserve key precedence and omission semantics.",
        subject="conditional expansions in one dictionary ({count})",
    )


class ImplicitKeywordArguments(Rule):
    code = "IDM011"
    name = "idioms/implicit-keyword-arguments"
    category = Category.IDIOMS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A one-use local dictionary hides fixed keyword arguments.",
        rationale=(
            "Name the arguments where readers see the call. This opt-in rule checks "
            "a single local assignment immediately followed by a call, optionally "
            "awaited, returned or assigned. The dictionary must have a single read, "
            "distinct keys usable as keywords and no named record annotation. "
            "It skips computed keys, other expansions in the call, collisions with "
            "explicit arguments and reused mappings. Ruff PIE804 covers literals "
            "unpacked directly at the call."
        ),
        bad='def open_client(client):\n    options = {"retries": 3, "secure": True}\n    return client.connect(**options)',
        good="def open_client(client):\n    return client.connect(retries=3, secure=True)",
        fix="Pass the fields by keyword or change the interface to accept an options model. Keep temporaries if moving expressions would change evaluation order.",
        canonical="Pass fixed arguments by keyword instead of unpacking a one-use local dictionary",
        config=("rules", "style.overrides"),
        smell="An intermediate dictionary hides arguments used by exactly one call.",
        no_smell="Keep an intentional mapping boundary with a reasoned local exception.",
        repair="Name the arguments at the call and preserve the original order of evaluation.",
        subject="**{name}",
    )
