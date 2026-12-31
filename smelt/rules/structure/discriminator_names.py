from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class DiscriminatorNameConvention(Rule):
    name = "modeling/discriminator-name-convention"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    activation = POLICIES["modeling/discriminator-name-convention"]
    doc = RuleDoc(
        summary="A union tells its members apart by a field other than the configured name.",
        rationale=(
            "Set rules.modeling/discriminator-name-convention.name to the field name every union should "
            "use, such as type or kind. The rule reads two kinds of unions: a "
            'Pydantic Field(discriminator="...") on a union written in place, and '
            "a module-level alias whose members are project classes that each "
            "declare exactly one common field with a different single Literal "
            "value. It stays silent when another field could also qualify, when a "
            "member is None or a class outside the project, and for unions "
            "written only in an annotation without a Field."
        ),
        bad=(
            "# modeling/discriminator-name-convention: {name: type}\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Started:\n"
            '    kind: Literal["started"] = "started"\n\n'
            "@dataclass(frozen=True, slots=True)\n"
            "class Stopped:\n"
            '    kind: Literal["stopped"] = "stopped"\n\n'
            "type Event = Started | Stopped\n"
            'Message = Annotated[Ping | Pong, Field(discriminator="kind")]'
        ),
        good=(
            "# modeling/discriminator-name-convention: {name: type}\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Started:\n"
            '    type: Literal["started"] = "started"\n\n'
            "@dataclass(frozen=True, slots=True)\n"
            "class Stopped:\n"
            '    type: Literal["stopped"] = "stopped"\n\n'
            "type Event = Started | Stopped\n"
            'Message = Annotated[Ping | Pong, Field(discriminator="type")]'
        ),
        fix=(
            "Rename the field in every member the finding lists, and the "
            "discriminator of a Pydantic Field with it. To keep an external key "
            "on a Pydantic model, give every member the same alias. Stored or "
            "sent data of a dataclass or TypedDict carries the field name, so "
            "migrate it or exclude the protocol with a package override."
        ),
        canonical="Use the configured field name for the discriminator of a union",
        config=("rules.modeling/discriminator-name-convention.name", "overrides"),
    )
