# tests/independent-case-loop

A small literal loop repeats a candidate independent arrange/action/assert case.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/independent-case-loop.exception_loops is true. Enable by rule setting or --select to check the built-in default.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Use pytest.mark.parametrize instead of looping over independent cases

## Why

A failure in the first independent case prevents later loop iterations from running and obscures case selection. This opt-in review aid considers top-level loops over 2-12 literal list/tuple cases with per-iteration construction/action and assertions. It excludes branches, context managers, control transfers, accumulated state, attribute writes and calls on pre-existing receivers. These exclusions preserve common replay, ownership-handoff and transaction/stream lifecycles. Independence cannot be proven syntactically; repeated calls alone and line counts are not smells. Set rules.tests/independent-case-loop.exception_loops to true to also review such a loop when its whole body is one pytest.raises block with a single call that reads the loop variable. The call must name a function, a constructor or a class method of a project class, and its arguments must be built from literals, loop variables, parametrized arguments and further calls of this kind. Methods of existing objects, values from setup or fixtures, captured exceptions and cases that are not literals stay out.

## Bad

```python
def test_select():
    for path in ['app/a.py', 'app/b.py']:
        selected = select(path)
        assert selected == ['app']
```

## Good

```python
@pytest.mark.parametrize('path', ['app/a.py', 'app/b.py'], ids=['a', 'b'])
def test_select(path):
    assert select(path) == ['app']
```

## How to fix

Review whether cases are independent, then use pytest.mark.parametrize with meaningful IDs. Retain loops when later actions depend on earlier state. When an exception loop shares its test with setup or later checks, move it into its own test first, so that work does not run once per case. Keep the exception type and match.

## Config

- `rules`
- `rules.tests/independent-case-loop.exception_loops`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/independent-case-loop`.
