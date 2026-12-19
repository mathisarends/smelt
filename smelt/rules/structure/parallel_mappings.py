from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ParallelMappingFields(Rule):
    name = "modeling/parallel-mapping-fields"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Mapping fields of one class share a key and are changed by the same methods.",
        rationale=(
            "A registry that stores a device in _devices and its source in "
            "_device_entries has to keep both mappings in step. A later change that "
            "updates one of them leaves a stale entry behind. This opt-in design "
            "review needs two facts. One method uses the fields with the same key: a "
            "name bound once in the method, in self._x[key], get(key), pop(key), "
            "setdefault(key, ...) or as the key of a loop over self._x.items(). And "
            "every method outside __init__ and __post_init__ that changes one field "
            "changes the others in the same ways, which are setting a key, "
            "setdefault, removing a key, update, clear and replacing the mapping. "
            "A branch of such a method may still change only one of them. "
            "The fields are annotated as a dict or Mapping in the class body or on "
            "self, also through a project alias. Each group of fields is reported "
            "once, at its first declaration. Fields that change differently, such as "
            "a cache and its requests in flight or a table of locks filled with "
            "setdefault, fields that no method changes, keys with the same spelling "
            "but separate bindings, other receivers than self and tests are not "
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
            "Review whether the entries share a lifetime. If they do, store one "
            "record per key in a single mapping and update every reader and writer "
            "in the same change. Keep the behavior for missing keys, the order of "
            "updates and any cleanup of removed entries. Move only the reported "
            "fields: whether another mapping with the same keys belongs to the record "
            "is a separate decision. Independent caches and secondary indexes may "
            "stay separate with a reasoned suppression. No automatic rewrite is "
            "performed."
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
