from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumDiscriminator(Rule):
    name = "modeling/prefer-str-enum-discriminator"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Prefer StrEnum members for string tags in discriminated unions.",
        rationale=(
            "Discriminated union variants often repeat protocol strings in "
            "Literal annotations, field defaults and dispatch code. A shared "
            "StrEnum gives those values one named definition while "
            "Literal[EventType.MEMBER] preserves each variant's narrow type. The "
            "rule requires a resolved union of at least two project classes. "
            "An explicit Field(discriminator=...) names the tag. A top-level "
            "union alias can also establish it through one shared field with "
            "distinct single-value Literal annotations. A field named type, "
            "kind or tag alone is insufficient. Requires Python 3.11 or later."
        ),
        bad=(
            'from typing import Literal\n\nclass Started:\n    kind: Literal["started"]\n\n'
            'class Finished:\n    kind: Literal["finished"]\n\nEvent = Started | Finished'
        ),
        good=(
            "from enum import StrEnum\nfrom typing import Literal\n\n"
            'class EventKind(StrEnum):\n    STARTED = "started"\n    FINISHED = "finished"\n\n'
            "class Started:\n    kind: Literal[EventKind.STARTED]\n\n"
            "class Finished:\n    kind: Literal[EventKind.FINISHED]\n\nEvent = Started | Finished"
        ),
        fix=(
            "For variants in one protocol, define or reuse a shared StrEnum and "
            "use the same member in the annotation and the default. Keep explicit "
            "string values, because auto() may change the wire contract. If the "
            "variants belong to different features that each own one value, keep "
            "the literal with a reasoned suppression: a shared enum would force "
            "the core to list every feature."
        ),
        canonical="Use StrEnum members for the string tags of discriminated unions",
        config=("rules", "overrides", "project.python_version"),
    )
