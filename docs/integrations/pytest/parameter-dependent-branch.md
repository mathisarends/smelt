# tests/parameter-dependent-branch

A parametrized test checks an outcome only in a branch on its parameter.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/parameter-dependent-branch.expected_values configures conditional expectations. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep one scenario per parametrized test and pass expectations as parameters
- **Smell:** Cases that run different checks hide behind one test name.
- **No smell:** Keep a branch whose cases share a real scenario and differ in one optional detail; suppress it with that reason.
- **Fix:** Pass the differing expectation as a parameter, or split the test by scenario.

## Why

Parametrization promises one scenario with different data. A branch on the parameter turns the test into several scenarios that share one body, so a reader cannot see which checks belong to which case. The rule reports a test when an if or match that reads only names from a direct pytest.mark.parametrize decorator encloses an outcome check. Branches that only prepare input and marks on a class or module are outside the check. Set expected_values on the rule entry to true to also review an assert whose expected value is a conditional expression on a parameter.

## Bad

```python
@pytest.mark.parametrize('kind', ['file', 'directory'])
def test_delete(kind):
    request = delete(kind)
    assert request.method == 'DELETE'
    if kind == 'directory':
        assert request.params['recursive'] == 'true'
```

## Good

```python
@pytest.mark.parametrize(
    ('kind', 'params'),
    [('file', {}), ('directory', {'recursive': 'true'})],
)
def test_delete(kind, params):
    request = delete(kind)
    assert request.method == 'DELETE'
    assert request.params == params
```

## How to fix

Pass the differing expectation as a parameter so every case runs the same checks, or write one test per scenario when setup or assertions differ.

## Config

- `rules`
- `rules.tests/parameter-dependent-branch.expected_values`
- `tests.quality_exclude`
- `tests.assertion_helpers`

Explain it in the terminal with `smelt explain tests/parameter-dependent-branch`.
