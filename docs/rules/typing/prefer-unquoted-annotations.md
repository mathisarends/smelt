# typing/prefer-unquoted-annotations

An annotation is quoted where deferred evaluation makes quotes unnecessary.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** some findings carry a fix
- **Guide:** Write annotations without quotes and rely on deferred evaluation
- **Smell:** An annotation is quoted although the module's annotations are deferred, or one future import would defer them.
- **No smell:** A package that forbids the future import before Python 3.14 keeps its quotes; set future_annotations: forbid for it. Strings in Literal and Annotated metadata are not reported.
- **Fix:** Remove the quotes; before Python 3.14 add from __future__ import annotations first and verify runtime annotation consumers.

## Why

Quoted annotations such as list["BrowserWorkspaceTab"] are invisible to rename refactorings, read differently from their neighbors and need a decision at every forward reference. One module-level from __future__ import annotations, or a declared Python 3.14+ minimum, defers every annotation instead. The rule reports one finding per module that quotes annotations of parameters, returns or annotated assignments. Strings in Literal, Annotated metadata and runtime expressions such as cast() are ignored, and tests are not checked. A package contract with future_annotations: forbid keeps quotes on targets before 3.14.

## Bad

```python
class BrowserHandoff(ABC):
    @abstractmethod
    async def tabs(self) -> list["BrowserWorkspaceTab"]: ...
```

## Good

```python
from __future__ import annotations

class BrowserHandoff(ABC):
    @abstractmethod
    async def tabs(self) -> list[BrowserWorkspaceTab]: ...
```

## How to fix

Remove the quotes; before Python 3.14 add from __future__ import annotations first. The import makes every annotation a string at runtime, so verify runtime consumers such as Pydantic, FastAPI and dependency injection. check --fix removes the quotes when the import already exists; the other cases need --unsafe-fixes.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain typing/prefer-unquoted-annotations`.
