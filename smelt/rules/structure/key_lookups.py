from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ExcessLiteralKeyLookups(Rule):
    name = "modeling/excess-literal-key-lookups"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A call fills three or more named arguments with get() reads of one mapping.",
        rationale=(
            "PowerMeter(power_key=key_of(found.get('power')), ...) names its "
            "fields, but the input schema lives in the string keys. A typo such "
            "as found.get('voltge') yields None and silently drops the value, and "
            "a type checker cannot check the spelling. The rule reports a call "
            "when at least three of its keyword arguments read different literal "
            "keys with get() from the same mapping. The mapping must be "
            "recognizable from its annotation or construction in the function. "
            "found['power'], which raises on a misspelled key, a TypedDict and "
            "tests are not reported."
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
            "dataclass or TypedDict, and read them as fields. Read a key the "
            "input always carries as found['power'], so that a wrong name fails. "
            "An adapter may already be the one place that names the optional keys "
            "of an external format: check the spelling and suppress the finding "
            "with a reason."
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
