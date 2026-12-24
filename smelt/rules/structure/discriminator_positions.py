from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class MisplacedDiscriminator(Rule):
    name = "modeling/misplaced-discriminator"
    code = name
    category = Category.MODELING
    default_severity = Severity.ERROR
    requires = frozenset({Index.FILES, Index.SYNTAX})
    activation = POLICIES["modeling/misplaced-discriminator"]
    doc = RuleDoc(
        summary="A member of a discriminated union declares its discriminator at another place among its fields than configured.",
        rationale=(
            "Set style.discriminator_position to first or last. A package override "
            "can choose the other value. The rule reads the same unions as "
            "modeling/discriminator-name-convention: a literal Pydantic "
            'Field(discriminator="...") on a union written in place, and a '
            "top-level alias whose members are project classes that each declare "
            "the same field with a different single Literal value. The limits of "
            "that rule apply here too.\n\n"
            "Each member class is reported once, at the discriminator, when that "
            "field is not the first or the last of the fields the class declares "
            "in its own body. ClassVar, dataclasses.InitVar and the KW_ONLY marker "
            "are no fields. In a Pydantic model, neither are model_config and "
            "names with a leading underscore. Inherited fields do not count, and a "
            "class with one field is never reported. A member of a declared union "
            "is checked only if it declares the named field itself.\n\n"
            "The rule knows the constructor rule of dataclasses and attrs classes: "
            "a field with a default cannot precede a required field, unless it is "
            "declared with init=False or the field or class is keyword-only. When "
            "the move would break that, the finding says so. It does not know the "
            "same rule of NamedTuple and msgspec.Struct."
        ),
        bad=(
            "# style: {discriminator_position: first}\n"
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
            "# style: {discriminator_position: first}\n"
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
            "required fields only as field(default=..., init=False) or in a "
            "keyword-only class (kw_only=True); a required field can stand after "
            "fields with defaults only in a keyword-only class. Field order is "
            "also the order of positional arguments, class patterns and serialized "
            "output, so check constructor calls, match statements and stored or "
            "compared output. Exclude a package with an override."
        ),
        canonical="Declare the discriminator of a union member at the configured end of its fields",
        config=("style.discriminator_position", "overrides"),
    )
