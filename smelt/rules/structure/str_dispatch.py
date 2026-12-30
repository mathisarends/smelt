from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumDispatch(Rule):
    name = "modeling/prefer-str-enum-dispatch"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Branches compare an input with strings also spelled elsewhere in the package.",
        rationale=(
            "A decoder that checks relative == 'bridge/devices', 'bridge/groups' "
            "and 'bridge/state' spells protocol values that a publisher spells "
            "again. When one side changes, a typo drops the message into the "
            "fallback branch without an error. The rule reports an if/elif chain, "
            "a run of guards that each exit, or a match that compares one input "
            "with at least three strings. The same root package must also hold a "
            "StrEnum with every value, another dispatch on the same set, or calls "
            "in another module that pass all the values. Spelling alone cannot "
            "prove who owns the values. An input annotated with a Literal or an "
            "enum already names its values and is not reported."
        ),
        bad=(
            "# publisher.py\n"
            "def subscribe():\n"
            "    listen('bridge/devices')\n"
            "    listen('bridge/groups')\n"
            "    listen('bridge/state')\n\n"
            "# decoder.py\n"
            "def route(relative: str, payload: bytes) -> list[Event]:\n"
            "    if relative == 'bridge/devices':\n"
            "        return devices(payload)\n"
            "    if relative == 'bridge/groups':\n"
            "        return groups(payload)\n"
            "    if relative == 'bridge/state':\n"
            "        return state(payload)\n"
            "    return []"
        ),
        good=(
            "# topics.py\n"
            "class BridgeTopic(StrEnum):\n"
            "    DEVICES = 'bridge/devices'\n"
            "    GROUPS = 'bridge/groups'\n"
            "    STATE = 'bridge/state'\n\n"
            "# publisher.py\nfrom .topics import BridgeTopic\n\n"
            "def subscribe():\n"
            "    listen(BridgeTopic.DEVICES)\n"
            "    listen(BridgeTopic.GROUPS)\n"
            "    listen(BridgeTopic.STATE)\n\n"
            "# decoder.py\nfrom .topics import BridgeTopic\n\n"
            "def route(relative: str, payload: bytes) -> list[Event]:\n"
            "    match relative:\n"
            "        case BridgeTopic.DEVICES:\n"
            "            return devices(payload)\n"
            "        case BridgeTopic.GROUPS:\n"
            "            return groups(payload)\n"
            "        case BridgeTopic.STATE:\n"
            "            return state(payload)\n"
            "    return []"
        ),
        fix=(
            "If the project owns these values, name them in a StrEnum, or use the "
            "one the finding names, and let the code that produces the values use "
            "the same members. Keep the exact strings as member values and the "
            "branch for other input, because StrEnum(value) raises on an unknown "
            "value. Keep strings when a third-party contract requires them."
        ),
        canonical="Consider a shared StrEnum when dispatch repeats project-owned strings used elsewhere",
        config=("rules", "overrides", "project.python_version"),
        smell="A misspelled protocol value falls through to the fallback branch without an error.",
        no_smell="Keep one-off dispatches and strings required by an external contract.",
        repair="Name the compared values in a StrEnum and compare with its members.",
    )
