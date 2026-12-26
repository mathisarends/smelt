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

A record read as step['at'] can expose a typed attribute and validate input at the boundary. The containing package or a subpackage must already import Pydantic. A top-level TypedDict from typing or typing_extensions needs at least one production read of a declared field with a literal key. The finding names one such read. Smelt follows annotated parameters, variables and attributes, simple assignments, project function results and one level of known containers. It does not infer a record from an unannotated json.loads result. Write-only reports, optional keys (NotRequired or total=False), composed mapping bases and Unpack contracts are excluded. So is everything a Protocol supplies through a method or attribute, including the fields of a returned TypedDict. Mapping operations such as **record, .get(), .items(), record | other, dict(record), isinstance(record, dict), key iteration, mutation and dynamic indexing also keep the mapping, as does passing the record to a project function that declares a mapping. One such use is enough, also through a union or a nested container. This includes writes through a field such as headers = request['headers'] followed by headers[key] = value. Validation may copy that collection. Indirect aliases, untyped consumers and external callers can hide requirements. Check published data before changing its representation.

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

Validate input with the project's Pydantic base and use attribute access. For a purely internal value, consider a frozen dataclass. Check numeric coercion, aliases, key order and serialization before changing the contract. Use model_dump(include={...}) to select output fields from an existing model.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/prefer-model`.
