# tests/name-convention

A test name matches a pattern the project forbids.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/name-convention.forbidden_patterns lists at least one name pattern.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Name each test after its observable outcome and the relevant condition
- **Smell:** The name points at a ticket or a list number, and only the assertions say what is checked.
- **No smell:** A suite that follows a numbered specification may keep its numbers; leave that form out of forbidden_patterns.
- **Fix:** Read the assertions and name the observable outcome and relevant condition. Preserve external references to the pytest node ID.

## Why

Someone who reads test_issue_42_example in a CI log has to find the old discussion to learn what failed. A name that states the outcome needs no lookup. Projects differ here, and some number their regression tests on purpose, so Smelt ships no pattern. rules.tests/name-convention.forbidden_patterns lists Rust regular expressions, each starting with ^. The check compares them with the function or method name of every recognized test, without the module, class or case ID, and reports a definition once, with the first configured pattern that matches from the start of its name. Fixtures, helpers and nested functions are not tests and stay out. Test-quality exclusions apply. The check cannot tell whether another name is meaningful or whether the test proves what its name says.

## Bad

```python
# rules: {tests/name-convention: {forbidden_patterns: ['^test_issue_[0-9]+_']}}
def test_issue_42_example():
    assert PurePosixPath("bundle.tar.gz").suffix == ".gz"
```

## Good

```python
def test_suffix_returns_only_the_last_extension():
    assert PurePosixPath("bundle.tar.gz").suffix == ".gz"
```

## How to fix

Read the assertions and name the observable outcome and relevant condition. Preserve external references to the pytest node ID: before renaming, search CI files, test selectors and tracked documents for the old name. Keep the ticket reference in the commit message or the pull request. No test is renamed automatically.

## Config

- `rules`
- `rules.tests/name-convention.forbidden_patterns`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/name-convention`.
