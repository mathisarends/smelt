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
            "A record read as step['at'] can expose a typed attribute and validate "
            "input at the boundary. The containing package or a subpackage must "
            "already import Pydantic. A top-level TypedDict from typing or "
            "typing_extensions needs at least one production read of a declared "
            "field with a literal key. The finding names one such read. Smelt "
            "follows annotated parameters, variables and attributes, simple "
            "assignments, project function results and one level of known containers. "
            "It does not infer a record from an unannotated json.loads result. "
            "Write-only reports, optional keys (NotRequired or total=False), "
            "composed mapping bases and Unpack contracts are excluded. So is "
            "everything a Protocol supplies through a method or attribute, "
            "including the fields of a returned TypedDict. "
            "Mapping operations such as **record, .get(), .items(), "
            "record | other, dict(record), isinstance(record, dict), "
            "key iteration, mutation and dynamic indexing also keep the mapping, "
            "as does passing the record to a project function that declares a mapping. "
            "One such use is enough, also through a union or a nested container. "
            "This includes writes through a field such as headers = request['headers'] "
            "followed by headers[key] = value. Validation may copy that collection. "
            "Indirect aliases, untyped consumers and external callers can hide "
            "requirements. Check published data before changing its representation."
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
            "Validate input with the project's Pydantic base and use attribute access. "
            "For a purely internal value, consider a frozen dataclass. Check numeric "
            "coercion, aliases, key order and serialization before changing the contract. "
            "Use model_dump(include={...}) to select output fields from an existing model."
        ),
        canonical="Prefer Pydantic models for records read by key and preserve mapping contracts",
        config=("rules", "overrides"),
        smell="A record with required fields is read through literal dictionary keys.",
        no_smell="Keep TypedDict for optional keys, output-only records and mapping contracts.",
        repair="Validate the input with a Pydantic model and preserve the external representation.",
        subject="{name}",
    )
