from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class MutableFieldInFrozenModel(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic", "pydantic_settings"})
    name = "pydantic/mutable-field-in-frozen-model"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A frozen Pydantic model declares a mutable collection field.",
        rationale=(
            "Freezing prevents reassignment. Changing a contained list, dict or set "
            "in place can invalidate a field validator without triggering it again. "
            "Smelt follows inheritance from BaseModel and BaseSettings across project modules, "
            "including direct imports and package re-exports. "
            "A literal ConfigDict(frozen=True) or SettingsConfigDict(frozen=True) freezes subclasses until an explicit "
            "frozen=False. With several bases, the last one that sets frozen decides, "
            "as in Pydantic. External bases, including Generic and ABC, and unresolved "
            "configurations stop the check. Smelt inspects the type in Annotated "
            "and checks built-in dict, list and set as the field type "
            "or a member of X | Y, Optional[X] or Union[X, Y], also behind a type alias "
            "that a project module defines once at its top level. External, generic and "
            "recursive aliases are skipped. Each field is "
            "reported once where declared, naming the first mutable member. "
            "This includes a field that a frozen model with several bases inherits from "
            "a mixin that is not frozen: the finding is in the mixin and names the first "
            "such model. A field that the bases declare differently is skipped. "
            "Smelt skips private attributes, class variables and abstract or "
            "nested collection types. A mutable payload may be intentional."
        ),
        bad="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: list[str] = Field(default_factory=list)\n    labels: dict[str, str] = Field(default_factory=dict)",
        good="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: tuple[str, ...] = ()\n    labels: Mapping[str, str] = Field(default_factory=dict)",
        fix=(
            "Review ownership. Consider a tuple for a list and a frozenset for a set. "
            "For a dict, annotate the field as Mapping[K, V] first, also for a JSON "
            "payload: Pydantic copies the input during validation and a type checker "
            "rejects writes, but the value stays a dict at run time. Where writes must "
            "fail at run time, Annotated[Mapping[K, V], AfterValidator(MappingProxyType)] "
            "is stronger. It has a cost on a Pydantic model: JSON output needs a custom "
            "serializer, and copy.deepcopy fails. Check defaults, copying, schemas and "
            "JSON output before changing a public model. When the finding names an alias, "
            "change the type in the alias, which repairs every field that uses it."
        ),
        canonical="Use tuples, frozensets and read-only mapping types for frozen Pydantic fields",
        config=("rules", "overrides"),
        smell="A frozen model holds a list, dict or set that callers can still change in place.",
        no_smell="The model deliberately carries a mutable payload.",
        repair="Use a tuple for a list, a frozenset for a set and Mapping[K, V] for a dict. A Mapping stops type-checked writes, but the value stays a dict at run time.",
    )
