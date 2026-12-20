from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferPydanticModel(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/prefer-model"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A package that prefers validated models declares a TypedDict.",
        rationale=(
            "A TypedDict declaration alone provides no runtime input validation. "
            "Enable this opt-in review in packages that own validated inputs. "
            "It recognizes top-level classes directly inheriting TypedDict and "
            "single-name assignments to the functional constructor from typing or "
            "typing_extensions, including unshadowed import aliases. It skips "
            "indirect bases, dataclasses, ordinary dictionaries and unresolved names. "
            "It cannot infer whether a consumer needs a mapping or validates elsewhere."
        ),
        bad="from typing import TypedDict\n\nclass UserInput(TypedDict):\n    name: str",
        good=(
            "from pydantic import BaseModel\n\n"
            "class UserInput(BaseModel):\n    name: str\n\n"
            "def read_user(raw: object) -> UserInput:\n    return UserInput.model_validate(raw)"
        ),
        fix="Use the project's Pydantic base and validate incoming data at the boundary. Review required fields, aliases, serialization and consumers before changing a mapping to an object.",
        canonical="Prefer Pydantic models for validated inputs and keep TypedDict for required mapping contracts",
        config=("rules", "overrides"),
        smell="An input contract relies on unvalidated dictionary fields.",
        no_smell="Keep TypedDict for Unpack or an external mapping contract and record that reason locally.",
        repair="Validate the input with a Pydantic model and preserve the external representation.",
        subject="{name}",
    )
