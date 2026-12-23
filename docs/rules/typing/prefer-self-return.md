# typing/prefer-self-return

A method returns self or a new instance of its class but names the class as its return type.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** some findings carry a fix
- **Guide:** Annotate methods that return self or cls(...) with Self, not with their own class

## Why

Called on a subclass, such a method returns the subclass, but a type checker sees the class that the annotation names. Self says what the method does and survives a rename. This opt-in rule reports a method when every returned value is self, cls(...) in a classmethod, type(self)(...) or self.__class__(...), directly or through a local variable that is assigned once, and the annotation is the enclosing class. The annotation can be quoted, a union with None, or the generic class with its own type parameters: in Box[T], Box[T] is reported and Box[int] is not. A method that also returns None needs Self | None. @final classes are reported too, so that a project has one spelling. Quiet are methods that return another value, rebind or annotate their first parameter, or yield; static methods; and direct subclasses of type, ABCMeta or EnumMeta, where type checkers refuse Self. Ruff's PYI034 covers __new__, __enter__, __aenter__ and in-place operators, so this rule leaves them out. Tests are not checked. With Self in a base class, an override has to return its own class. When a project subclass overrides the method and names another class of the hierarchy, such as the base class, the finding names that override and has no automatic fix. Smelt does not see overrides in tests, in nested classes or in classes whose bases it cannot resolve; run a type checker after the fix.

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

Annotate the result with Self, or Self | None. Import it from typing, or from typing_extensions where the project supports Python 3.10. When the finding names an override, change it too: annotate it with its own class, or with Self when it returns self or cls(...). check --fix --unsafe-fixes rewrites the annotation and adds the import when Python 3.11 is the declared minimum or the module already imports Self. The rewrite is unsafe because a library that reads return annotations at run time may not know Self; keep the class name there with a reasoned suppression. Enable rules: {typing/prefer-self-return: hint}, or select typing/prefer-self-return.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain typing/prefer-self-return`.
