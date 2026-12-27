# typing/prefer-type-statement

A type alias is a plain assignment on a Python 3.12+ target.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** every finding carries a fix
- **Guide:** Declare type aliases with a type statement (type Pixel = Annotated[...])

## Why

Pixel = Annotated[int, ...] looks like any other module variable. type Pixel = Annotated[int, ...] says that the name is a type, and the value can refer to classes defined further down. This opt-in rule reports a single, unconditional module-level assignment whose value can only be a type: Annotated[...], Callable[...], Literal[...], Optional[...] or Union[...], and a union written with | that contains one of them or None. Imports from typing, typing_extensions and collections.abc are resolved, including aliases. Other values stay quiet because they can be ordinary objects, such as Names = list[str], Model = User or Mode = READ | WRITE. Also quiet are aliases that stop working as a type statement: Annotated metadata from Typer, and pydantic.Field with an argument that belongs to one field, such as alias or default; aliases that the same module calls, subclasses, reads attributes of or passes to isinstance, issubclass, get_args or get_origin; aliases passed directly as values to a call, including helpers inside Annotated metadata (the type positions of typing.cast and typing.assert_type are fine); and generic aliases over a TypeVar. Tests are not checked. The rule uses project.python_version or the owning project's requires-python and is quiet when the minimum is below 3.12 or unknown. Ruff's UP040 reports the TypeAlias annotation but not the plain assignment.

## Bad

```python
from typing import Annotated, Literal

Pixel = Annotated[int, "px"]
State = Literal["checked", "unchecked"]
```

## Good

```python
from typing import Annotated, Literal

type Pixel = Annotated[int, "px"]
type State = Literal["checked", "unchecked"]
```

## How to fix

Write type before the name. For Annotated aliases with pydantic.Field metadata the edit is a suggestion only, even with --unsafe-fixes. For other findings, check --fix --unsafe-fixes applies the edit. The rewrite is unsafe because the name becomes a TypeAliasType. In other modules, get_args(Alias) then returns an empty tuple and needs Alias.__value__, and isinstance(value, Alias) raises TypeError. Check runtime consumers such as discriminator factories, which can silently select a fallback model when they see no variants. Test the concrete models and compare generated OpenAPI and tool schemas, where Pydantic can publish even a private alias name under $defs. A $ref can also move a field description away from a tool parameter. If a published schema would change, keep the assignment with a reasoned suppression. Enable rules: {typing/prefer-type-statement: on}, or select typing/prefer-type-statement.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain typing/prefer-type-statement`.
