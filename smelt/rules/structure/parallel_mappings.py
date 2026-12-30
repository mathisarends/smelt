from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ParallelMappingFields(Rule):
    name = "modeling/parallel-mapping-fields"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Mapping fields of one class share a key and are changed by the same methods.",
        rationale=(
            "A registry that stores a device in _devices and its source in "
            "_device_entries has to keep both mappings in step. A later change "
            "that updates one of them leaves a stale entry behind. The rule "
            "reports mapping fields of one class when a method uses them with the "
            "same key and every method outside construction that changes one of "
            "them changes the others in the same ways. Fields that change "
            "differently, such as a cache and its requests in flight, are not "
            "reported. The rule does not see changes made from another class and "
            "cannot prove that the fields form one record."
        ),
        bad=(
            "class Entity:\n"
            "    def __init__(self) -> None:\n"
            "        self.values: dict[str, object] = {}\n"
            "        self.updated_at: dict[str, datetime] = {}\n\n"
            "    def merge(self, payload: Mapping[str, object], at: datetime) -> None:\n"
            "        for key, value in payload.items():\n"
            "            self.values[key] = value\n"
            "            self.updated_at[key] = at"
        ),
        good=(
            "@dataclass(frozen=True, slots=True)\n"
            "class Reading:\n"
            "    value: object\n"
            "    updated_at: datetime\n\n"
            "class Entity:\n"
            "    def __init__(self) -> None:\n"
            "        self.readings: dict[str, Reading] = {}\n\n"
            "    def merge(self, payload: Mapping[str, object], at: datetime) -> None:\n"
            "        for key, value in payload.items():\n"
            "            self.readings[key] = Reading(value, at)"
        ),
        fix=(
            "If the entries share a lifetime, store one record per key in a "
            "single mapping and update every reader and writer in the same "
            "change. Keep the behavior for missing keys and any cleanup of "
            "removed entries. Independent caches and secondary indexes may stay "
            "separate with a reasoned suppression."
        ),
        canonical=(
            "Store values that share a key and change together as one record per key, "
            "not in parallel mappings"
        ),
        config=("rules", "overrides"),
        smell="A later change updates one mapping and leaves a stale entry in the other.",
        no_smell="Keep independent caches and secondary indexes in separate mappings.",
        repair="Store one record per key in a single mapping.",
    )
