from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class PreferMatchTypeDispatch(Rule):
    activation = POLICIES["idioms/prefer-match-type-dispatch"]
    name = "idioms/prefer-match-type-dispatch"
    code = name
    category = Category.IDIOMS
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Review a same-subject isinstance/elif chain or run of exiting isinstance guards for match/case under an explicit package policy.",
        rationale=(
            "Long type-dispatch chains can be clearer as class patterns and "
            "guards. The rule recognizes isinstance tests over the same simple "
            "name in an if/elif chain, optionally followed by and guards. "
            "Adjacent if statements count as one chain when each body ends in "
            "return or raise and has no elif or else. Each chain is reported "
            "once. It is a readability suggestion, not proof that class patterns "
            "behave the same."
        ),
        bad="if isinstance(event, Started):\n    start(event)\nelif isinstance(event, Delta | Progress):\n    update(event)\nelif isinstance(event, Finished) and event.ok:\n    finish(event)",
        good="match event:\n    case Started():\n        start(event)\n    case Delta() | Progress():\n        update(event)\n    case Finished() if event.ok:\n        finish(event)",
        fix=(
            "Turn each test into a class pattern, keep the order of subclasses "
            "and move the return or raise after a guard chain into case _:. Keep "
            "nested conditions inside their case, because moving them into a case "
            "guard can introduce fallthrough. Custom instance checks and dynamic "
            "type expressions may behave differently. The rule is quiet when the "
            "declared Python minimum is below 3.10."
        ),
        canonical=(
            "Dispatch on the type of one subject with match/case instead of "
            "an isinstance chain"
        ),
        config=(
            "rules.idioms/prefer-match-type-dispatch",
            "overrides",
            "project.python_version",
        ),
    )
