# tests/missing-case-id

At least two container cases in a pytest table lack explicit IDs.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/missing-case-id.max_string_length sets the limit for single-column text or bytes. Enable by rule setting or --select to check the built-in default.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Name container cases with pytest.param(..., id=...) so a failure identifies the scenario

## Why

A failure such as samples1 can send a reader back to count rows. This hint groups unnamed rows of a direct pytest.mark.parametrize list or tuple when every value in a row is a list, tuple, dictionary or set expression. A single string name takes the entire row as its value. A sequence of names unpacks it. Set max_string_length to also count single-column strings or bytes longer than that many characters or bytes. No length limit applies by default. Explicit ids, indirect parameters, uncertain arity, unpacked rows and visible pytest_make_parametrize_id hooks are excluded. Rows with pytest.param(id=...) are already named. External plugins may change the IDs pytest displays.

## Bad

```python
@pytest.mark.parametrize("samples", [[], [7]])
def test_stdev_requires_two_samples(samples):
    with pytest.raises(StatisticsError):
        stdev(samples)
```

## Good

```python
@pytest.mark.parametrize(
    "samples",
    [
        pytest.param([], id="empty"),
        pytest.param([7], id="one-sample"),
    ],
)
def test_stdev_requires_two_samples(samples):
    with pytest.raises(StatisticsError):
        stdev(samples)
```

## How to fix

Name the difference between these cases with pytest.param(..., id=...). Check any saved node IDs after renaming.

## Config

- `rules`
- `rules.tests/missing-case-id.max_string_length`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/missing-case-id`.
