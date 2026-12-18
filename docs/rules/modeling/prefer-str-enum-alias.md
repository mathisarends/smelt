# modeling/prefer-str-enum-alias

Several modules use one Literal alias of three or more strings as a type.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Name a closed set of strings that several modules share in a StrEnum, not in a Literal alias
- **Smell:** The project owns the values, and modules that share them spell them as raw strings.
- **No smell:** Keep an alias whose values a library or protocol defines or that must accept future ones; suppress it with that reason.
- **Fix:** Name the values in a shared StrEnum, annotate with it and compare with its members.

## Why

A Literal alias that producers and consumers share is a closed vocabulary without names. An event between them that declares state: str drops the type, and a misspelled comparison then takes the fallback branch without an error. This opt-in review reports a top-level alias once, at its definition, when it holds at least three distinct strings and nothing else and at least two production modules use it as a type. It reads type statements, explicit TypeAlias annotations and plain assignments of Literal from typing or typing_extensions. A use is a parameter, return, variable or field annotation, also quoted, inside another type or in another type alias, and it is followed through imports and re-exports. The defining module counts only if it uses the alias this way. Imports, re-exports, renames, runtime uses such as get_args and tests do not count. Literals that hold other values or enum members, unions with str, Annotated and generic aliases, names bound twice in a module, wildcard imports and declared Python minima before 3.11, which have no StrEnum, are excluded. An alias with exactly the values of a StrEnum in the same root package is left to typing/literal-duplicates-enum. The finding covers the shared alias only. It cannot tell that a plain state: str field carries the same values, and it does not find raw string comparisons that remain after a migration.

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

If the project owns these values, name them in a StrEnum in place of the alias, annotate with it and compare with its members. Also review fields declared as str that carry the same values. Keep the exact strings as member values. Check defaults, constructors, persisted events, configuration schemas and the policy for unknown input before changing a public type: an annotation does not convert an incoming string, and StrEnum(value) raises on an unknown one. Keep the alias where a library or protocol defines the values, where they are the names of attributes, or where the boundary must accept future ones, and suppress the finding with that reason: a library parameter typed as its own Literal does not accept the enum. No automatic rewrite is performed.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain modeling/prefer-str-enum-alias`.
