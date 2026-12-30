# tests/bundled-exception-cases

A test consists of several pytest.raises blocks with separate calls.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Give each expected exception its own test or pytest.param case
- **Smell:** The blocks check separate inputs, and the order of the blocks does not matter.
- **No smell:** Keep a sequence whose later call depends on what the first rejection left behind; suppress it with that reason.
- **Fix:** Parametrize the cases of one operation with IDs, or write one test per operation.

## Why

When the first input stops raising, pytest ends the test. The later cases get no result, and none of them can be selected on its own. The rule reports a test whose whole body is two or more pytest.raises blocks, each with exactly one call to a function, constructor or class method and no two calls alike. Methods of an existing object, fixture values, setup and later checks are outside the check, because they often belong to one lifecycle. A function can still keep hidden state, so the rule cannot determine that the cases are independent.

## Bad

```python
from datetime import date

def test_month_bounds():
    with pytest.raises(ValueError, match='month'):
        date(2024, 0, 1)
    with pytest.raises(ValueError, match='month'):
        date(2024, 13, 1)
```

## Good

```python
from datetime import date

@pytest.mark.parametrize(
    'month',
    [pytest.param(0, id='below-minimum'), pytest.param(13, id='above-maximum')],
)
def test_date_rejects_month_outside_calendar_range(month):
    with pytest.raises(ValueError, match='month'):
        date(2024, month, 1)
```

## How to fix

Parametrize cases that share an operation and the shape of the expected error, and name each case with pytest.param(..., id=...). Write separate tests when the operations or the error contracts differ. Keep every exception type and match.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/bundled-exception-cases`.
