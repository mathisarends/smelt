# modeling/duplicate-str-enum

Several StrEnum classes declare the same complete mapping of names to strings.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Review StrEnums with identical explicit member mappings

## Why

Adding a member to one class can break conversions into another. This opt-in check compares at least three explicit string members, regardless of order, across project modules. It highlights direct conversions of unchanged typed parameters, with or without .value. Dynamic members and unresolved bases are skipped. Methods, iteration order, schema names and class identities can differ even when the mappings match.

## Bad

```python
class State(StrEnum):
    NEW = "new"
    SENT = "sent"
    LOST = "lost"

class ReplyState(StrEnum):
    NEW = "new"
    SENT = "sent"
    LOST = "lost"

def reply(state: State) -> ReplyState:
    return ReplyState(state.value)
```

## Good

```python
class State(StrEnum):
    NEW = "new"
    SENT = "sent"
    LOST = "lost"

def reply(state: State) -> State:
    return state
```

## How to fix

Share a type only when the contracts, allowed dependencies, behavior and schema permit it. At independently versioned boundaries keep distinct classes and test an explicit mapping for complete coverage.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain modeling/duplicate-str-enum`.
