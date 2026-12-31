from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class MisplacedDiscriminator(Rule):
    name = "modeling/misplaced-discriminator"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    activation = POLICIES["modeling/misplaced-discriminator"]
    doc = RuleDoc(
        summary="A member of a discriminated union declares its discriminator at another place among its fields than configured.",
        rationale=(
            "Set rules.modeling/misplaced-discriminator.position to first or last. The rule reads "
            "the same unions as modeling/discriminator-name-convention and "
            "reports each member class once when its discriminator is not at that "
            "end of the fields declared in its own body. ClassVar, InitVar and "
            "model_config are no fields, and a class with one field is never "
            "reported. When the move would put a default before a required field "
            "in a dataclass or attrs class, the finding says so."
        ),
        bad=(
            "# modeling/misplaced-discriminator: {position: first}\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Started:\n"
            "    sensor: str\n"
            '    kind: Literal["started"] = field(default="started", init=False)\n\n'
            "@dataclass(frozen=True, slots=True)\n"
            "class Stopped:\n"
            "    reason: str\n"
            '    kind: Literal["stopped"] = field(default="stopped", init=False)\n\n'
            "type Event = Started | Stopped"
        ),
        good=(
            "# modeling/misplaced-discriminator: {position: first}\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Started:\n"
            '    kind: Literal["started"] = field(default="started", init=False)\n'
            "    sensor: str\n\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Stopped:\n"
            '    kind: Literal["stopped"] = field(default="stopped", init=False)\n'
            "    reason: str\n\n"
            "type Event = Started | Stopped"
        ),
        fix=(
            "Move the discriminator to the configured end of the class's own "
            "fields. In a dataclass, a field with a default can stand before "
            "required fields only with init=False or in a keyword-only class. "
            "Field order is also the order of positional arguments, class "
            "patterns and serialized output, so check those uses."
        ),
        canonical="Declare the discriminator of a union member at the configured end of its fields",
        config=("rules.modeling/misplaced-discriminator.position", "overrides"),
    )
