from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferStrEnumDiscriminator(Rule):
    name = "modeling/prefer-str-enum-discriminator"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Prefer StrEnum members for single-string class discriminator fields.",
        rationale=(
            "Discriminated union variants often repeat protocol strings in "
            "Literal annotations, field defaults and dispatch code. A shared "
            "StrEnum gives those values one named definition while "
            "Literal[EventType.MEMBER] preserves each variant's narrow type. The "
            "rule reports class fields named type, kind or tag whose Literal "
            "contains exactly one raw string, in dataclasses, models and "
            "TypedDicts. The field shape is a review candidate, not proof of "
            "union membership. The rule is quiet when the declared Python minimum "
            "is below 3.11."
        ),
        bad='from dataclasses import dataclass, field\nfrom typing import Literal\n\n@dataclass\nclass CheckpointExtension:\n    tag: str\n    data: dict[str, object]\n    type: Literal["checkpoint.extension"] = field(default="checkpoint.extension", kw_only=True)',
        good='from dataclasses import dataclass, field\nfrom enum import StrEnum\nfrom typing import Literal\n\nclass EventType(StrEnum):\n    CHECKPOINT_EXTENSION = "checkpoint.extension"\n\n@dataclass\nclass CheckpointExtension:\n    tag: str\n    data: dict[str, object]\n    type: Literal[EventType.CHECKPOINT_EXTENSION] = field(default=EventType.CHECKPOINT_EXTENSION, kw_only=True)',
        fix=(
            "For variants in one protocol, define or reuse a shared StrEnum and "
            "use the same member in the annotation and the default. Keep explicit "
            "string values, because auto() may change the wire contract. If the "
            "variants belong to different features that each own one value, keep "
            "the literal with a reasoned suppression: a shared enum would force "
            "the core to list every feature."
        ),
        canonical="Use StrEnum members for string discriminator fields",
        config=("rules", "overrides", "project.python_version"),
    )
