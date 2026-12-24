from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ExcessBranchStatements(Rule):
    name = "complexity/excess-branch-statements"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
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
            "# With rules: {complexity/excess-branch-statements: {severity: hint, max: 3}}\n"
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
            "Move the branch into a function named after the case it handles. "
            "When the other case is short, handle that one first with an early "
            "exit so the long part stops being a branch. Keep the order of side "
            "effects. Enable rules: {complexity/excess-branch-statements: hint} or "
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
            "Move the branch into a function named after its case, or handle the "
            "shorter case first with an early exit."
        ),
    )
