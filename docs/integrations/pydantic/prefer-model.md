# pydantic/prefer-model

A TypedDict with required fields is read by key in a package that uses Pydantic.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Prefer Pydantic models for records read by key and preserve mapping contracts
- **Smell:** A record with required fields is read through literal dictionary keys.
- **No smell:** Keep TypedDict for optional keys, output-only records and mapping contracts.
- **Fix:** Validate the input with a Pydantic model and preserve the external representation.

## Why

A record read as step['at'] can expose a typed attribute and validate input at the boundary. The rule reports a TypedDict with required fields when production code reads a declared field with a literal key and the package already uses Pydantic. It stays quiet when the code needs the mapping itself, for example in **record, .items() or a call to a project function that declares a mapping. Output-only records, optional keys and everything a Protocol supplies are excluded too. Untyped consumers and external callers can hide such requirements.

## Bad

```python
from typing import TypedDict

class Step(TypedDict):
    at: str

def label(step: Step) -> str:
    return step['at']
```

## Good

```python
from pydantic import BaseModel

class Step(BaseModel):
    at: str

def label(step: Step) -> str:
    return step.at
```

## How to fix

Validate input with the project's Pydantic base and use attribute access. For a purely internal value, consider a frozen dataclass. Check numeric coercion, aliases, key order and serialization before changing the contract.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/prefer-model`.
