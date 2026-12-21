from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class DuplicateStrEnum(Rule):
    name = "modeling/duplicate-str-enum"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Several StrEnum classes declare the same complete mapping of names to strings.",
        rationale="Adding a member to one class can break conversions into another. This opt-in check compares at least three explicit string members, regardless of order, across project modules. It highlights direct conversions of unchanged typed parameters, with or without .value. Dynamic members and unresolved bases are skipped. Methods, iteration order, schema names and class identities can differ even when the mappings match.",
        bad='class State(StrEnum):\n    NEW = "new"\n    SENT = "sent"\n    LOST = "lost"\n\nclass ReplyState(StrEnum):\n    NEW = "new"\n    SENT = "sent"\n    LOST = "lost"\n\ndef reply(state: State) -> ReplyState:\n    return ReplyState(state.value)',
        good='class State(StrEnum):\n    NEW = "new"\n    SENT = "sent"\n    LOST = "lost"\n\ndef reply(state: State) -> State:\n    return state',
        fix="Share a type only when the contracts, allowed dependencies, behavior and schema permit it. At independently versioned boundaries keep distinct classes and test an explicit mapping for complete coverage.",
        canonical="Review StrEnums with identical explicit member mappings",
        config=("rules", "overrides"),
    )
