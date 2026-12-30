from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Integration, Rule, RuleDoc


class MutableFieldInFrozenModel(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic", "pydantic_settings"})
    name = "pydantic/mutable-field-in-frozen-model"
    code = name
    category = Category.PYDANTIC
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A frozen Pydantic model declares a mutable collection field.",
        rationale=(
            "Freezing prevents reassignment. Changing a contained list, dict or "
            "set in place can invalidate a field validator without triggering it "
            "again. The rule reports each field of a frozen model whose type is a "
            "built-in list, dict or set, also in a union or behind a project type "
            "alias. It follows frozen=True through project base classes. External "
            "bases, unresolved configurations, private attributes and nested "
            "collection types are skipped. A mutable payload may be intentional."
        ),
        bad="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: list[str] = Field(default_factory=list)\n    labels: dict[str, str] = Field(default_factory=dict)",
        good="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: tuple[str, ...] = ()\n    labels: Mapping[str, str] = Field(default_factory=dict)",
        fix=(
            "Consider a tuple for a list and a frozenset for a set. For a dict, "
            "annotate the field as Mapping[K, V]: a type checker then rejects "
            "writes, but the value stays a dict at run time. Where writes must "
            "fail at run time, Annotated[Mapping[K, V], "
            "AfterValidator(MappingProxyType)] is stronger, but JSON output then "
            "needs a custom serializer and copy.deepcopy fails. When the finding "
            "names an alias, change the type in the alias."
        ),
        canonical="Use tuples, frozensets and read-only mapping types for frozen Pydantic fields",
        config=("rules", "overrides"),
        smell="A frozen model holds a list, dict or set that callers can still change in place.",
        no_smell="The model deliberately carries a mutable payload.",
        repair="Use a tuple for a list, a frozenset for a set and Mapping[K, V] for a dict. A Mapping stops type-checked writes, but the value stays a dict at run time.",
    )
