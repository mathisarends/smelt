from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class MutableFieldInFrozenModel(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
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
            "Smelt follows unambiguous single inheritance from BaseModel across "
            "project modules, including direct imports and package re-exports. "
            "A literal ConfigDict(frozen=True) freezes subclasses until an explicit "
            "frozen=False. Multiple inheritance, external bases and unresolved "
            "configurations stop the check. Smelt inspects the type in Annotated "
            "and checks built-in dict, list and set as the field type "
            "or a member of X | Y, Optional[X] or Union[X, Y]. Each field is "
            "reported once where declared, naming the first mutable member. "
            "Smelt skips private attributes, class variables and abstract or "
            "nested collection types. A mutable payload may be intentional."
        ),
        bad="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: list[str] = Field(default_factory=list)",
        good="class Snapshot(BaseModel):\n    model_config = ConfigDict(frozen=True)\n    items: tuple[str, ...] = ()",
        fix="Review ownership. Consider tuples or frozensets. A Mapping annotation alone cannot enforce immutability. For mappings consider a defensive copy behind a read-only proxy with explicit serialization. Check defaults, copying, schemas and JSON output before changing a public model.",
        canonical="Review mutable collection fields on frozen Pydantic models",
        config=("rules", "overrides"),
    )
