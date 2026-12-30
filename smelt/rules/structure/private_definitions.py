from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ExcessPrivateDefinitions(Rule):
    name = "complexity/excess-private-definitions"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module contains more private definitions than the configured limit.",
        rationale=(
            "A growing collection of private models and helpers can make a "
            "module's responsibility harder to understand. The rule counts the "
            "private classes, functions and type aliases directly in a production "
            "module body. Private constants are listed but never count, and "
            "methods and nested definitions are excluded. A larger cohesive model "
            "tree or parser may be intentional, because the count does not "
            "measure cohesion."
        ),
        bad=(
            "# With rules: {complexity/excess-private-definitions: {state: on, max: 2}}\n"
            "class _Cookie: pass\n"
            "class _StorageItem: pass\n"
            "def _merge(existing, incoming): ...\n"
            "class AuthenticationState: ..."
        ),
        good=(
            "# A small local model stays beside its consumer.\n"
            "class _Cookie: pass\n"
            "class AuthenticationState: ..."
        ),
        fix=(
            "Look for a cohesive group among the listed definitions that deserves "
            "its own module, and move its constants and validators with it. Do "
            "not make helpers public or extract arbitrary fragments merely to "
            "lower the count. Set max on the rule entry to change the limit of "
            "12."
        ),
        canonical=(
            "Keep private definitions per module within the limit; split "
            "cohesive groups out"
        ),
        config=("rules", "overrides"),
    )
