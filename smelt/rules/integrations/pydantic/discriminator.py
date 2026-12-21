from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import Integration, Rule, RuleDoc


class DiscriminatorNameConvention(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/discriminator-name-convention"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.ERROR
    requires = frozenset({Index.SYNTAX})
    activation = POLICIES["pydantic/discriminator-name-convention"]
    doc = RuleDoc(
        summary="A Pydantic union uses a discriminator field other than the configured name.",
        rationale="Set style.discriminator_name to a Python field name such as type or kind. A package override can choose another name. Only literal strings in resolved Pydantic Field calls on explicit unions are checked, including Annotated metadata and annotated field defaults. Callable discriminators, computed names, type aliases hiding a union and shadowed imports are skipped.",
        bad='# style: {discriminator_name: type}\nEvent = Annotated[Started | Stopped, Field(discriminator="kind")]',
        good='# style: {discriminator_name: type}\nclass Started(BaseModel):\n    type: Literal["started"] = Field(alias="kind")\n\nclass Stopped(BaseModel):\n    type: Literal["stopped"] = Field(alias="kind")\n\nEvent = Annotated[Started | Stopped, Field(discriminator="type")]',
        fix="Update every variant and its discriminator together. To keep an external key, use the same alias on every variant as above. Verify validation, by-alias output and generated schema. Exclude incompatible protocols or configure a package override.",
        canonical="Use the configured Python field name for Pydantic union discriminators",
        config=("style.discriminator_name", "overrides"),
    )
