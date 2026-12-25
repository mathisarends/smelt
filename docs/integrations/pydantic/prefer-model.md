# pydantic/prefer-model

A package that prefers validated models declares a TypedDict.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Prefer Pydantic models for validated inputs and keep TypedDict for required mapping contracts
- **Smell:** An input contract relies on unvalidated dictionary fields.
- **No smell:** Keep TypedDict for inherited mapping fields, Unpack and mappings passed with ** to a declared callee. Document external mapping requirements the checker cannot see.
- **Fix:** Validate the input with a Pydantic model and preserve the external representation.

## Why

A TypedDict declaration alone provides no runtime input validation. Enable this opt-in review in packages that own validated inputs. It reviews a declaration only if the package that directly contains its module, or a subpackage of it, imports pydantic. Elsewhere the repair could add a dependency the package does not have, for example when only a sibling package behind an optional extra uses Pydantic. Unvalidated input in such a package is not reported. It recognizes top-level classes directly inheriting TypedDict and single-name assignments to the functional constructor from typing or typing_extensions, including unshadowed import aliases. It skips indirect bases, dataclasses, ordinary dictionaries and unresolved names. A production function with **kwargs: Unpack[Options] requires a TypedDict. The rule skips that declaration even when the consumer is outside the selected package. It follows direct imports, including aliases and qualified names, and accepts Unpack from typing or typing_extensions. Ambiguous bindings, re-exports and dynamic aliases do not establish a contract. The rule also skips a TypedDict that types a mapping passed with ** to a project callee with declared parameters, as in Record(**fields), because typing/implicit-keyword-contract requires that type. It resolves these calls as that rule does. A TypedDict used as a base of another top-level class keeps its mapping contract, including through project imports and re-exports. Check other mapping requirements manually.

## Bad

```python
from typing import TypedDict

class UserInput(TypedDict):
    name: str
```

## Good

```python
from pydantic import BaseModel

class UserInput(BaseModel):
    name: str

def read_user(raw: object) -> UserInput:
    return UserInput.model_validate(raw)
```

## How to fix

Use the project's Pydantic base and validate incoming data at the boundary. For output from an existing model, return model.model_dump(include={...}) to select the required fields without rebuilding a dictionary. This also satisfies modeling/anonymous-dict-return. Review required fields, aliases, serialization and consumers before changing a mapping to an object.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/prefer-model`.
