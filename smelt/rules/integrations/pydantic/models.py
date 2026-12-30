from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferPydanticModel(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/prefer-model"
    code = name
    category = Category.PYDANTIC
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A TypedDict with required fields is read by key in a package that uses Pydantic.",
        rationale=(
            "A record read as step['at'] can expose a typed attribute and "
            "validate input at the boundary. The rule reports a TypedDict with "
            "required fields when production code reads a declared field with a "
            "literal key and the package already uses Pydantic. It stays quiet "
            "when the code needs the mapping itself, for example in **record, "
            ".items() or a call to a project function that declares a mapping. "
            "Output-only records, optional keys and everything a Protocol "
            "supplies are excluded too. Untyped consumers and external callers "
            "can hide such requirements."
        ),
        bad=(
            "from typing import TypedDict\n\nclass Step(TypedDict):\n    at: str\n\n"
            "def label(step: Step) -> str:\n    return step['at']"
        ),
        good=(
            "from pydantic import BaseModel\n\nclass Step(BaseModel):\n    at: str\n\n"
            "def label(step: Step) -> str:\n    return step.at"
        ),
        fix=(
            "Validate input with the project's Pydantic base and use attribute "
            "access. For a purely internal value, consider a frozen dataclass. "
            "Check numeric coercion, aliases, key order and serialization before "
            "changing the contract."
        ),
        canonical="Prefer Pydantic models for records read by key and preserve mapping contracts",
        config=("rules", "overrides"),
        smell="A record with required fields is read through literal dictionary keys.",
        no_smell="Keep TypedDict for optional keys, output-only records and mapping contracts.",
        repair="Validate the input with a Pydantic model and preserve the external representation.",
        subject="{name}",
    )
