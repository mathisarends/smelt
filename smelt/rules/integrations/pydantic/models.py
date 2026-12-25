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
        summary="A package that prefers validated models declares a TypedDict.",
        rationale=(
            "A TypedDict declaration alone provides no runtime input validation. "
            "Enable this opt-in review in packages that own validated inputs. "
            "It reviews a declaration only if the package that directly contains "
            "its module, or a subpackage of it, imports pydantic. Elsewhere the "
            "repair could add a dependency the package does not have, for example "
            "when only a sibling package behind an optional extra uses Pydantic. "
            "Unvalidated input in such a package is not reported. "
            "It recognizes top-level classes directly inheriting TypedDict and "
            "single-name assignments to the functional constructor from typing or "
            "typing_extensions, including unshadowed import aliases. It skips "
            "indirect bases, dataclasses, ordinary dictionaries and unresolved names. "
            "A production function with **kwargs: Unpack[Options] requires a "
            "TypedDict. The rule skips that declaration even when the consumer "
            "is outside the selected package. It follows direct imports, including "
            "aliases and qualified names, and accepts Unpack from typing or "
            "typing_extensions. Ambiguous bindings, re-exports and dynamic aliases "
            "do not establish a contract. The rule also skips a TypedDict that "
            "types a mapping passed with ** to a project callee with declared "
            "parameters, as in Record(**fields), because "
            "typing/implicit-keyword-contract requires that type. It resolves "
            "these calls as that rule does. A TypedDict used as a base of another "
            "top-level class keeps its mapping contract, including through project "
            "imports and re-exports. Check other mapping requirements manually."
        ),
        bad="from typing import TypedDict\n\nclass UserInput(TypedDict):\n    name: str",
        good=(
            "from pydantic import BaseModel\n\n"
            "class UserInput(BaseModel):\n    name: str\n\n"
            "def read_user(raw: object) -> UserInput:\n    return UserInput.model_validate(raw)"
        ),
        fix="Use the project's Pydantic base and validate incoming data at the boundary. For output from an existing model, return model.model_dump(include={...}) to select the required fields without rebuilding a dictionary. This also satisfies modeling/anonymous-dict-return. Review required fields, aliases, serialization and consumers before changing a mapping to an object.",
        canonical="Prefer Pydantic models for validated inputs and keep TypedDict for required mapping contracts",
        config=("rules", "overrides"),
        smell="An input contract relies on unvalidated dictionary fields.",
        no_smell="Keep TypedDict for inherited mapping fields, Unpack and mappings passed with ** to a declared callee. Document external mapping requirements the checker cannot see.",
        repair="Validate the input with a Pydantic model and preserve the external representation.",
        subject="{name}",
    )
