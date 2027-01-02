# layout/forbidden-nested-class

An independent class is nested inside a class or function.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Define independent classes at module scope. Tests may keep single-use minimal doubles, empty or one-attribute classes without a copy in their file and definitions inside pytest.raises
- **Smell:** A nested class uses no bindings from its enclosing function or class.
- **No smell:** A class that uses enclosing bindings can stay local. Tests need no suppression for a single-use minimal double, an empty or one-attribute class without a copy in the file or a class inside pytest.raises.
- **Fix:** Move the class to module scope and update its references. Suppress a reported test class only if it must stay local, for example when a per-class cache requires a fresh type on each run.

## Why

A module-level class gives a type its own name and keeps the containing code focused. The rule covers production code, tests and test support. In a test, a double with one trivial method constructed once may stay local, and so may an empty or one-attribute class without a copy in the file and a class inside pytest.raises. Set tests: allow to skip files under project.test_roots when most tests define their own example classes, as in a plugin library. Smelt cannot infer framework contracts or whether each call needs a fresh type.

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

Move the class to module scope and update qualified references. Keep internal types private. Keep intentional framework nesting, or a test class that must be fresh on every run, with a reasoned suppression.

## Config

- `rules`
- `rules.layout/forbidden-nested-class.tests`
- `overrides`
- `project.test_roots`

Explain it in the terminal with `smelt explain layout/forbidden-nested-class`.
