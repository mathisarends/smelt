# tests/private-access

A test imports or reads a private production name through a known module or instance.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Test public behavior; do not import or read private production names

## Why

Testing an observable public contract lets internal helpers change without rewriting tests. The rule reports imports of private production names, private accesses through a production module and private reads, calls and patches on an instance of a known production class. Smelt knows the class from constructors, annotations, fixtures and helpers in the same file, and follows one public attribute of the instance. Replacing a private constant with a literal, such as a shorter timeout, is allowed. Unknown factories and getattr or setattr are not seen.

## Bad

```python
from app.service import _normalize
def test_normalize():
    assert _normalize('A') == 'a'
```

## Good

```python
from app.service import normalize
def test_normalize():
    assert normalize('A') == 'a'
```

## How to fix

Exercise the supported behavior that uses the helper. A patched private collaborator, such as _connect or _create_client, is a seam: inject it through the constructor or a parameter and pass a fake. Keep a reasoned exception for a deliberate implementation test, on the affected name in a multiline import.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/private-access`.
