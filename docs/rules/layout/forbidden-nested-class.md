# layout/forbidden-nested-class

An independent class is nested inside a class or function.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Define independent classes at module scope. Tests may keep single-use minimal doubles, empty or one-attribute classes without a copy in their file and definitions inside pytest.raises
- **Smell:** A nested class uses no bindings from its enclosing function or class.
- **No smell:** A class that uses enclosing bindings; in tests also a small double, an empty or one-attribute class without a copy in its file or a class inside pytest.raises. Code under test that caches or registers per class needs a new class on every run; keep such a test class with a reasoned suppression.
- **Fix:** Move the class to module scope and update its references.

## Why

A module-level class gives a type its own name and keeps the containing operation or test class focused. This opt-in convention covers production code, tests and test support. In test files, a test_ function or method may keep two kinds of classes. The first is a subclass whose only member is a method with a single raise or a return of a literal. Neither definition may have decorators. The class name must have one direct constructor call and no other uses. Smelt counts call sites without predicting runtime executions. The second is a class whose body is one statement: pass, ... or a single name that is assigned, annotated or both. It may carry dataclasses.dataclass and no other decorator. Its bases and their keyword arguments are free. Such a class is still reported when the file holds a copy: another class statement with the same name, decorators, type parameters, bases, keyword arguments and body, whatever its comments and layout. Every nested copy is reported, including the first, because one shared class can replace them. Definitions inside a recognized pytest.raises block stay local because creating the class itself may raise. A class inside a conditional at module scope stays at module scope. Smelt checks enclosing bindings in bases, decorators, annotations, the class body and method bodies. A handler that closes over a route table or subclasses a locally imported base stays quiet. Matching names can hide a candidate. Smelt cannot infer framework contracts, dynamic lookup or whether each call needs a fresh type.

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
