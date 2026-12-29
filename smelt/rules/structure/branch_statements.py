from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ExcessBranchStatements(Rule):
    name = "complexity/excess-branch-statements"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A branch body contains more statements than the configured limit.",
        rationale=(
            "A branch that carries a whole phase of the work hides the shape of "
            "its function: the reader has to hold the condition in mind until the "
            "branch ends. Smelt counts the statements in the body of an `if`, an "
            "`elif`, the `else` of an `if` and a `match` `case` in production "
            "functions and methods. Statements inside nested compound statements "
            "count too. The clauses `elif`, `else`, `except`, `finally` and `case` "
            "are not statements; the statements under them count. A nested function "
            "or class counts as one statement and its body is not counted. Each "
            "branch over the limit is reported, also when it lies inside another "
            "reported branch. Branches at module and class level, loop bodies, "
            "`with` and `try` blocks and the `else` of a loop or `try` are outside "
            "this review. The count does not tell whether the branch is one "
            "cohesive step."
        ),
        bad=(
            "# With rules: {complexity/excess-branch-statements: {state: on, max: 3}}\n"
            "def close_order(order: Order, ledger: Ledger) -> Receipt:\n"
            "    if order.paid:\n"
            "        ledger.record(order.total)\n"
            "        order.status = Status.CLOSED\n"
            "        receipt = Receipt(order.id, order.total)\n"
            "        notify(order.customer, receipt)\n"
            "        return receipt\n"
            "    return refuse(order)"
        ),
        good=(
            "def close_order(order: Order, ledger: Ledger) -> Receipt:\n"
            "    if not order.paid:\n"
            "        return refuse(order)\n"
            "    ledger.record(order.total)\n"
            "    order.status = Status.CLOSED\n"
            "    receipt = Receipt(order.id, order.total)\n"
            "    notify(order.customer, receipt)\n"
            "    return receipt"
        ),
        fix=(
            "Try an early exit for the shorter case first. This keeps the long "
            "part out of the branch without adding a function. Otherwise, extract "
            "a function named after the case it handles. If the module is at its "
            "limit for private definitions, move related functions into their own "
            "module. For several return values, use a named result type. Preserve "
            "the order of side effects. Enable rules: {complexity/excess-branch-statements: on} or "
            "select complexity/excess-branch-statements. Set max on the rule or a "
            "package override (default 10, minimum 1)."
        ),
        canonical=(
            "Keep each branch in a function within the statement limit; move a "
            "longer branch into a named function or exit early"
        ),
        config=("rules", "overrides"),
        smell="One branch of a function holds more statements than the configured maximum.",
        no_smell="A short branch, a loop body, or a branch at module or class level.",
        repair=(
            "Try an early exit for the shorter case first. If you extract a "
            "function, check the module's private definition limit and use a "
            "named result type for multiple return values."
        ),
    )
