from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumDispatch(Rule):
    name = "modeling/prefer-str-enum-dispatch"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Branches compare an input with strings also spelled elsewhere in the package.",
        rationale=(
            "A decoder that checks relative == 'bridge/devices', 'bridge/groups' and "
            "'bridge/state' spells protocol values that a publisher spells again. "
            "When one side changes, a typo drops the message into the fallback "
            "branch without an error. This opt-in review reports one finding at the "
            "first branch when at least three distinct string literals are compared "
            "with == against the same name or attribute chain, such as relative or "
            "self.kind. It reads one if/elif chain, consecutive if guards without "
            "elif or else whose body ends in return, raise, continue or break, and "
            "a match statement with string literals in at least two cases. "
            "One case accepting every value together stays quiet. Any other "
            "statement, test or subject ends a run of guards, and so does a guard "
            "that can fall through. Dispatches on the same set of values in one "
            "module share a finding at the first site, with the other lines listed "
            "in source order. The same root package must also contain "
            "one StrEnum covering every value, a dispatch on exactly the same "
            "set in another function or module, or calls in another module "
            "that pass all the values in one positional slot. The enum must be "
            "local or already available through a direct, unconditional module-level "
            "import of the type or its module. Ambiguous matches, missing imports "
            "and imports blocked by layer, feature, composition, importer or "
            "package rules end the search. Calls must share a module, enclosing "
            "class and dotted callee spelling. A literal or a complete "
            "path after the same interpolated base and slash counts. Spelling "
            "alone cannot prove the callee or who owns the values. "
            "Prefix and suffix tests, membership tests, "
            "comparisons with enum members and subjects that are not a name are "
            "not counted. A parameter or self attribute annotated with anything "
            "but str, such as a Literal or an enum, already names its values and is "
            "not reported. Where typing/prefer-narrow-string-parameter reports the "
            "compared parameter, that rule gives the advice instead. Declared Python "
            "minima before 3.11, which have no StrEnum, are excluded, and tests are "
            "not reported."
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
            "If the project owns these values, name them in "
            "a StrEnum next to the protocol or model that owns them, compare with its "
            "members and let the code that produces the values use the same members. "
            "When the finding names an existing StrEnum that holds every value, "
            "compare with its members. Keep the exact strings as member values and "
            "keep the parameter a str when it receives open input. StrEnum(value) "
            "raises on an unknown value, so keep the branch for other input and the "
            "order of the tests. A member compares equal to its string, so the "
            "dispatch keeps its behavior. Check the other site before sharing a "
            "type. Keep strings when a third-party contract requires them. "
            "No automatic rewrite is performed."
        ),
        canonical="Consider a shared StrEnum when dispatch repeats project-owned strings used elsewhere",
        config=("rules", "overrides", "project.python_version"),
        smell="A misspelled protocol value falls through to the fallback branch without an error.",
        no_smell="Keep one-off dispatches and strings required by an external contract.",
        repair="Name the compared values in a StrEnum and compare with its members.",
    )
