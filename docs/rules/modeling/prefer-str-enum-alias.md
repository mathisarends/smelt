# modeling/prefer-str-enum-alias

One module supplies a raw value of a Literal alias and another compares a different value.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Consider a StrEnum when one module supplies a project-owned Literal value and another compares a different value of that alias
- **Smell:** The project owns the values, and modules that share them spell them as raw strings.
- **No smell:** Keep aliases used only to pass values through or to describe library and protocol contracts.
- **Fix:** Name the values in a shared StrEnum, annotate with it and compare with its members.

## Why

A Literal alias that producers and consumers share is a closed vocabulary without names. An event between them that declares state: str drops the type, and a misspelled comparison then takes the fallback branch without an error. The rule reports an alias of at least three strings when one production module supplies one of its values and another compares a parameter of that type with a different value. A single check of every allowed value is validation and does not count. The rule cannot tell that a plain state: str field carries the same values.

## Bad

```python
# contracts.py
type ExportState = Literal['queued', 'running', 'finished', 'failed']

# worker.py
@dataclass(frozen=True, slots=True)
class Export:
    state: ExportState = 'queued'

# display.py
def is_ready(state: ExportState) -> bool:
    return state == 'finished'
```

## Good

```python
# contracts.py
class ExportState(StrEnum):
    QUEUED = 'queued'
    RUNNING = 'running'
    FINISHED = 'finished'
    FAILED = 'failed'

# worker.py
@dataclass(frozen=True, slots=True)
class Export:
    state: ExportState = ExportState.QUEUED

# display.py
def is_ready(state: ExportState) -> bool:
    return state == ExportState.FINISHED
```

## How to fix

If the project owns these values, name them in a StrEnum in place of the alias, keep the exact strings as member values and review str fields that carry them. StrEnum(value) raises on an unknown string, so check persisted data and the policy for unknown input first. Keep the alias where a library or protocol defines the values.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain modeling/prefer-str-enum-alias`.
