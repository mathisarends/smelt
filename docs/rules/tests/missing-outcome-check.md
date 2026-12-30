# tests/missing-outcome-check

A collected test has no recognized explicit outcome assertion.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Assert a concrete outcome in every test

## Why

A test that merely calls production code can pass when its result is wrong. The rule reports a test without a recognized check: an assert, a pytest or unittest assertion, a mock assertion method, a bounded wait for an event or a helper listed in tests.assertion_helpers. It also follows one direct call to a helper in the same file. Imported helpers, fixtures and callbacks are not followed, so list an imported assertion helper in the configuration. The rule neither proves that assertions execute nor judges their strength.

## Bad

```python
def test_deactivate():
    deactivate_user(1)
```

## Good

```python
def test_deactivate():
    user = deactivate_user(1)
    assert user.status == 'inactive'
```

## How to fix

Assert a concrete result or observable state, check the expected exception or warning, or configure a known assertion helper. Use a reasoned exception for deliberate smoke tests. Do not add a meaningless assertion to silence the finding. helper_review in the finding says why a called helper gave no evidence.

## Config

- `rules`
- `tests.assertion_helpers`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/missing-outcome-check`.
