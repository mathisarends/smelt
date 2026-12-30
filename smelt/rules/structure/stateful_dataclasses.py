from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class StatefulDataclass(Rule):
    name = "modeling/dataclass-field-mutation"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A dataclass mutates its own fields after construction.",
        rationale=(
            "A dataclass reads as a value: its generated __init__ is the "
            "constructor and its fields are what callers may rely on. When "
            "methods keep writing to self, callers can construct it in a "
            "half-built state or share instances whose contents change underneath "
            "them. The rule reports a @dataclass without frozen=True when a "
            "method other than __post_init__ assigns, deletes or changes a field "
            "in place. Mutation through other objects, classes that are not "
            "dataclasses and tests are not reported."
        ),
        bad=(
            "@dataclass\n"
            "class InterruptedActivity:\n"
            "    turn: str | None = None\n"
            "    started: set[str] = field(default_factory=set)\n\n"
            "    @classmethod\n"
            "    def scan(cls, events: Iterable[Event]) -> Self:\n"
            "        activity = cls()\n"
            "        for event in events:\n"
            "            activity._observe(event)\n"
            "        return activity\n\n"
            "    def _observe(self, event: Event) -> None:\n"
            "        if isinstance(event, TurnStarted):\n"
            "            self.turn = event.turn_id\n"
            "        elif isinstance(event, ToolStarted):\n"
            "            self.started.add(event.call_id)"
        ),
        good=(
            "@dataclass(frozen=True)\n"
            "class InterruptedActivity:\n"
            "    turn: str | None\n"
            "    started: frozenset[str]\n\n"
            "    @classmethod\n"
            "    def scan(cls, events: Iterable[Event]) -> Self:\n"
            "        turn = None\n"
            "        started: set[str] = set()\n"
            "        for event in events:\n"
            "            if isinstance(event, TurnStarted):\n"
            "                turn = event.turn_id\n"
            "            elif isinstance(event, ToolStarted):\n"
            "                started.add(event.call_id)\n"
            "        return cls(turn=turn, started=frozenset(started))"
        ),
        fix=(
            "Compute the field values first and pass them to the constructor of a "
            "frozen dataclass with immutable field types. When the object "
            "genuinely accumulates state, make it a plain class with private "
            "attributes or move the accumulation into a separate builder."
        ),
        canonical=(
            "Compute dataclass values before construction; do not mutate "
            "fields afterwards"
        ),
        config=("rules",),
    )
