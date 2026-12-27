# layout/forbidden-nested-class

An independent class is nested inside a class or function.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Define independent classes at module scope. Tests may keep function-local classes
- **Smell:** A nested class uses no bindings from its enclosing function or class.
- **No smell:** A handler method reads the enclosing factory's route table.
- **Fix:** Move the class to module scope and update its references.

## Why

A module-level class gives a type its own name and keeps the containing operation or test class focused. This opt-in convention covers production code. Tests and test support report classes nested in classes, leaving function-local test doubles alone. A class inside a conditional at module scope stays at module scope. Smelt checks enclosing bindings in bases, decorators, annotations, the class body and method bodies. A handler that closes over a route table or subclasses a locally imported base stays quiet. Matching names can hide a candidate. Smelt cannot infer framework contracts, dynamic lookup or whether each call needs a fresh type.

## Bad

```python
class TestResponse:
    class ResponseModel(BaseModel):
        name: str

    def test_name(self):
        assert self.ResponseModel(name='Ada').name == 'Ada'
```

## Good

```python
class _ResponseModel(BaseModel):
    name: str

class TestResponse:
    def test_name(self):
        assert _ResponseModel(name='Ada').name == 'Ada'
```

## How to fix

Move the class to module scope and update qualified references. Keep internal types private. Check public paths, class identity and registration order first. Preserve intentional framework nesting with a reasoned exception.

## Config

- `rules`
- `overrides`
- `project.test_roots`

Explain it in the terminal with `smelt explain layout/forbidden-nested-class`.
