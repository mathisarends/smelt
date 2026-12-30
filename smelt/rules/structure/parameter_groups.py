from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class DuplicateParameterGroup(Rule):
    name = "complexity/duplicate-parameter-group"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A group of parameter names travels together through several functions.",
        rationale=(
            "When the same values are passed together through several functions, "
            "each caller repeats the whole list and adding a field means editing "
            "every signature. The rule reports a group of at least 5 parameter "
            "names shared by at least 3 production functions once, at its first "
            "definition, with every location. Methods with the same name count as "
            "one family, and so do wrappers that forward the parameters; a group "
            "must span at least 2 families. Matching on names cannot prove that "
            "the values mean the same thing."
        ),
        bad=(
            "def listen(event_name, event_type, max_queue_size, overflow, timeout_seconds): ...\n"
            "def listen_all(event_name, event_type, max_queue_size, overflow, timeout_seconds): ...\n"
            "def subscribe(event_name, event_type, max_queue_size, overflow, timeout_seconds): ..."
        ),
        good=(
            "@dataclass(frozen=True, slots=True)\n"
            "class Subscription:\n"
            "    event_name: str\n"
            "    event_type: type[Event]\n"
            "    max_queue_size: int\n"
            "    overflow: Overflow\n"
            "    timeout_seconds: float\n\n"
            "def listen(subscription: Subscription): ...\n"
            "def listen_all(subscription: Subscription): ...\n"
            "def subscribe(subscription: Subscription): ..."
        ),
        fix=(
            "Review the locations together. If the names describe one concept, "
            "introduce a value object such as a frozen dataclass and pass it "
            "instead, starting at the outermost caller. Keep separate parameters "
            "when the values only share names."
        ),
        canonical="Pass a group of values that travel together as one named value object",
        config=("rules",),
        smell="The same five or more parameters are passed together through several unrelated functions.",
        no_smell="Parameters that only share their names and do not form one concept; keep them separate with a reasoned suppression.",
        repair="Name the concept as one value object, such as a frozen dataclass, and pass it instead, starting at the outermost caller.",
    )
