# modeling/prefer-str-enum-dispatch

Branches compare an input with strings also spelled elsewhere in the package.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Consider a shared StrEnum when dispatch repeats project-owned strings used elsewhere
- **Smell:** A misspelled protocol value falls through to the fallback branch without an error.
- **No smell:** Keep one-off dispatches and strings required by an external contract.
- **Fix:** Name the compared values in a StrEnum and compare with its members.

## Why

A decoder that checks relative == 'bridge/devices', 'bridge/groups' and 'bridge/state' spells protocol values that a publisher spells again. When one side changes, a typo drops the message into the fallback branch without an error. The rule reports an if/elif chain, a run of guards that each exit, or a match that compares one input with at least three strings. The same root package must also hold a StrEnum with every value, another dispatch on the same set, or calls in another module that pass all the values. Spelling alone cannot prove who owns the values. An input annotated with a Literal or an enum already names its values and is not reported.

## Bad

```python
# publisher.py
def subscribe():
    listen('bridge/devices')
    listen('bridge/groups')
    listen('bridge/state')

# decoder.py
def route(relative: str, payload: bytes) -> list[Event]:
    if relative == 'bridge/devices':
        return devices(payload)
    if relative == 'bridge/groups':
        return groups(payload)
    if relative == 'bridge/state':
        return state(payload)
    return []
```

## Good

```python
# topics.py
class BridgeTopic(StrEnum):
    DEVICES = 'bridge/devices'
    GROUPS = 'bridge/groups'
    STATE = 'bridge/state'

# publisher.py
from .topics import BridgeTopic

def subscribe():
    listen(BridgeTopic.DEVICES)
    listen(BridgeTopic.GROUPS)
    listen(BridgeTopic.STATE)

# decoder.py
from .topics import BridgeTopic

def route(relative: str, payload: bytes) -> list[Event]:
    match relative:
        case BridgeTopic.DEVICES:
            return devices(payload)
        case BridgeTopic.GROUPS:
            return groups(payload)
        case BridgeTopic.STATE:
            return state(payload)
    return []
```

## How to fix

If the project owns these values, name them in a StrEnum, or use the one the finding names, and let the code that produces the values use the same members. Keep the exact strings as member values and the branch for other input, because StrEnum(value) raises on an unknown value. Keep strings when a third-party contract requires them.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain modeling/prefer-str-enum-dispatch`.
