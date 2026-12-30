# typing/implicit-keyword-contract

A definition or call site hides its keyword contract.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Declare accepted keywords explicitly and pass arguments by name instead of unpacking a mapping

## Why

A caller cannot discover accepted fields or check their types from a ** parameter that is unannotated or annotated with Any or object. The rule reports such a parameter when the function reads fixed keys from it; a function that treats the mapping as data or only forwards it stays quiet. At a call to a project function or class with declared parameters, it reports ** of a value whose type does not name its keys, such as Entry(**text.model_dump()). A renamed or missing field there only fails at run time. A TypedDict names the keys and stays quiet. Whatever the callee, a single-use dictionary with fixed keys that is unpacked at once is reported too.

## Bad

```python
def user_name(**fields: object):
    return fields["name"]
```

## Good

```python
def user_name(*, name: str) -> str:
    return name
```

## How to fix

Use explicit keyword-only parameters or a named options model, or annotate the ** parameter with Unpack of a TypedDict. At a call, spell out the keyword arguments, validate raw data with model_validate, or give the callee the record itself. Where a copy must follow every field of a growing record, keep it with a reasoned exception.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/implicit-keyword-contract`.
