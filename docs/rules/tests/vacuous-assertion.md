# tests/vacuous-assertion

Every recognized outcome can be skipped or pass trivially on empty input.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Check expected presence or the complete result, not only checks that pass on empty data

## Why

Assertions confined to a loop over a result never execute if the result is empty. A positive all(...) assertion also accepts an empty collection. The rule reports a test when all its recognized checks have such a shape, or sit in an if or match that can skip them all. One additional independent check keeps the test, and so do branches that check something in every case. The rule does not prove whether a collection can be empty, so it can flag intentional universal properties.

## Bad

```python
def test_codegen():
    for name, content in generate().items():
        assert committed[name] == content
```

## Good

```python
def test_codegen():
    assert generate() == independently_loaded_committed_files()
```

## How to fix

Compare the complete result with an independent expectation, check expected presence before universal checks or assert the expected condition before checking its fields.

## Config

- `rules`
- `tests.assertion_helpers`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/vacuous-assertion`.
