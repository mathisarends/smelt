# typing/prefer-self-return

A method returns self or a new instance of its class but names the class as its return type.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** some findings carry a fix
- **Guide:** Annotate methods that return self or cls(...) with Self, not with their own class

## Why

Called on a subclass, such a method returns the subclass, but a type checker sees the class that the annotation names. Self says what the method does and survives a rename. The rule reports a method that is annotated with its own class when every returned value is self or a new instance made with cls(...), type(self)(...) or self.__class__(...). Ruff's PYI034 covers __new__, __enter__ and in-place operators, so this rule leaves them out. A project subclass whose override names another class is listed in the finding; overrides in tests or in classes with unresolved bases are not seen.

## Bad

```python
class ApiError(Exception):
    @classmethod
    def from_response(cls, body: str) -> ApiError:
        return cls(body)
```

## Good

```python
from typing import Self

class ApiError(Exception):
    @classmethod
    def from_response(cls, body: str) -> Self:
        return cls(body)
```

## How to fix

Annotate the result with Self, or Self | None, and change an override the finding names too. Import Self from typing_extensions where the project supports Python 3.10. check --fix --unsafe-fixes can rewrite the annotation when no override is affected; run a type checker afterwards. Keep the class name with a reasoned suppression where a library reads the annotation and does not know Self.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain typing/prefer-self-return`.
