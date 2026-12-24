from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class DiscriminatorNameConvention(Rule):
    name = "modeling/discriminator-name-convention"
    code = name
    category = Category.MODELING
    default_severity = Severity.ERROR
    requires = frozenset({Index.FILES, Index.SYNTAX})
    activation = POLICIES["modeling/discriminator-name-convention"]
    doc = RuleDoc(
        summary="A union tells its members apart by a field other than the configured name.",
        rationale=(
            "Set style.discriminator_name to a Python field name such as type or "
            "kind. A package override can choose another name. The rule finds a "
            "discriminator in two ways and reports each union once.\n\n"
            "Declared: a literal string in a resolved Pydantic "
            'Field(discriminator="...") on a union written in place, as Annotated '
            "metadata or as the default of an annotated field. Callable "
            "discriminators, computed names, a Field on an alias of the union and "
            "shadowed imports are skipped.\n\n"
            "Structural: a top-level type statement, TypeAlias or plain assignment "
            "whose value is A | B or Union[A, B], also inside Annotated. A type "
            "statement or TypeAlias may quote it. Every member must be a project class or an alias of such a "
            "union, and exactly one field must be declared in the body of every "
            "member with a single string or enum member in its Literal, different "
            "in each member. This covers dataclasses, models, TypedDicts and plain "
            "classes. The finding is reported at the alias with its members as "
            "evidence.\n\n"
            "The rule stays silent when these facts do not decide: a member that is "
            "None, a builtin, a generic or a class outside the project; a member "
            "name bound twice or a wildcard import in its module; a field inherited "
            "from a base class or declared twice; a Literal with several values, a "
            "number or a boolean; a field with the same value in two members, such "
            'as a protocol constant jsonrpc: Literal["2.0"]; strings in one member '
            "and enum members in another; more than one field that qualifies; and "
            "unions written only in a parameter, return or field annotation. An "
            "alias whose members all belong to another reported union with the same "
            "field, declared or larger, is covered by that finding."
        ),
        bad=(
            "# style: {discriminator_name: type}\n"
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
            "# style: {discriminator_name: type}\n"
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
            "discriminator of a Pydantic Field with it. Update attribute reads, "
            "keyword arguments and match patterns. To keep an external key on a "
            "Pydantic model, give every member the same alias, such as "
            'type: Literal["started"] = Field(alias="kind"), and verify validation, '
            "by-alias output and the generated schema. Stored or sent data of a "
            "dataclass or TypedDict carries the field name, so migrate it or "
            "exclude the protocol with a package override."
        ),
        canonical="Use the configured field name for the discriminator of a union",
        config=("style.discriminator_name", "overrides"),
    )
