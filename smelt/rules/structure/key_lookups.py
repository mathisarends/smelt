from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ExcessLiteralKeyLookups(Rule):
    name = "modeling/excess-literal-key-lookups"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A call fills three or more named arguments with get() reads of one mapping.",
        rationale=(
            "PowerMeter(power_key=key_of(found.get('power')), ...) names its fields, "
            "but the input schema lives in the string keys. A typo such as "
            "found.get('voltge') yields None and silently drops the value, and a "
            "type checker cannot check the spelling. This opt-in review reports a "
            "call when at least three of its keyword arguments read at least three "
            "distinct string literal keys from the same name with found.get('power'), "
            "directly, as alternatives of or, or as the only argument of another "
            "call. Every binding of the name in the function must show that it holds "
            "a mapping: a parameter or variable annotated as a dict or Mapping, also "
            "through a project alias, a dict display, comprehension or constructor, "
            "or the value in a loop over .items() or .values() of a mapping annotated "
            "with mapping values. A get method on any other object is not evidence. "
            "Every qualifying mapping of a call is part of one finding. "
            "found['power'], which raises on a misspelled key, a TypedDict, which "
            "already names its keys, **kwargs, dynamic keys, repeated reads of one "
            "key, positional arguments, lambdas and comprehensions inside the call, "
            "and tests are not reported."
        ),
        bad=(
            "def meter(found: dict[str, NumericExpose]) -> PowerMeter:\n"
            "    return PowerMeter(\n"
            "        power_key=key_of(found.get('power')),\n"
            "        energy_key=key_of(found.get('energy')),\n"
            "        voltage_key=key_of(found.get('voltage')),\n"
            "    )"
        ),
        good=(
            "class PowerFeatures(BaseModel):\n"
            "    power: NumericExpose | None = None\n"
            "    energy: NumericExpose | None = None\n"
            "    voltage: NumericExpose | None = None\n\n"
            "def meter(features: PowerFeatures) -> PowerMeter:\n"
            "    return PowerMeter(\n"
            "        power_key=key_of(features.power),\n"
            "        energy_key=key_of(features.energy),\n"
            "        voltage_key=key_of(features.voltage),\n"
            "    )"
        ),
        fix=(
            "Name the known keys once where the input is decoded, in a model, "
            "dataclass or TypedDict the project already uses for input, and read "
            "them as fields. A producer that builds the mapping itself can build "
            "the record directly. Read a key the input always carries as "
            "found['power'], so that a wrong name fails. Keep which inputs qualify, "
            "unknown keys, aliases, defaults and the order of or alternatives as "
            "they are. An adapter for an external format may already be the one "
            "place that names its optional keys: review the spelling against the "
            "format and suppress the finding with a reason. No automatic rewrite is "
            "performed."
        ),
        canonical=(
            "Decode a mapping with known keys into a record once; do not fill a call "
            "with get() reads of its string keys"
        ),
        config=("rules", "overrides"),
        smell="A misspelled key silently yields None and drops a field.",
        no_smell="Keep an adapter that is the only place an external format with optional keys is read.",
        repair="Name the keys as fields of a model, dataclass or TypedDict and read those.",
    )
