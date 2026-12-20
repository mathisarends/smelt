# tests/redundant-parametrization

A pytest decorator supplies a single fixed scalar to one parameter.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Use a fixed scalar directly in the test when it is the only case

## Why

Reading a constant at its use avoids following a test argument back to a one-row table. The hint requires one resolved pytest.mark.parametrize decorator with only argnames and argvalues. It skips pytest.param wrappers, additional marks or options, dynamic values, request arguments, visible fixture bindings and custom ID hooks. External fixtures and plugins may still depend on the case.

## Bad

```python
@pytest.mark.parametrize("value", [15])
def test_integer_root_rounds_down(value):
    assert isqrt(value) == 3
```

## Good

```python
def test_integer_root_rounds_down():
    assert isqrt(15) == 3
```

## How to fix

Move the fixed value into the test and remove its parameter. Keep parametrization when setup or selection relies on the case.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/redundant-parametrization`.
