# tests/opaque-assertion

A membership assertion hides the compared values inside any().

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Show the values behind membership checks or add a safe failure message

## Why

When any() fails, pytest can show a boolean and a generator object. A membership check over a small list of safe fields shows what the test saw. This opt-in hint reviews assert any(...) and assert not any(...) without a message. It requires the resolved builtin, one unfiltered synchronous generator with a simple target, and a single == comparison. The left side reads a field or literal key of the target. The right side is a constant or a reference independent of that name. References and the iterable may use attributes and literal subscripts. Calls, computed keys and all() are outside the check. It cannot infer size, sensitivity or side effects.

## Bad

```python
def test_export_includes_csv(paths):
    assert any(path.suffix == '.csv' for path in paths)
```

## Good

```python
def test_export_includes_csv(paths):
    assert '.csv' in [path.suffix for path in paths]
```

## How to fix

Use in or not in on a small list of safe fields. Materializing a list reads every item and may expose data in logs. For streams, expensive reads or sensitive values, keep short-circuiting and add a safe assertion message.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/opaque-assertion`.
