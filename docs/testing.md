# Test policies

Set the test conventions of a project. The [rule catalog](rules/README.md) shows an
example and a repair for every rule. Smelt never runs your tests.

## Mirrored source paths

```yaml
tests:
  layout: mirror
  mirror_exclude: ["tests/e2e/**"]
```

```text
src/app/billing/invoice.py  ->  tests/billing/test_invoice.py
src/app/billing/            ->  tests/billing/test_billing.py
```

A test must sit at the path of its source. A module without a test is no finding.

## Another path pattern

```yaml
tests:
  layout: mirror
  mirror: "unit/{path}/{module}_test.py"
  mirror_suffixes: true
```

The pattern starts at the test root, and `{root}` adds the root package. With
`mirror_suffixes`, `invoice_rounding_test.py` can also cover `invoice.py`.

## Equal file names in pytest

```toml
[tool.pytest.ini_options]
addopts = ["--import-mode=importlib"]
```

Without this mode or an `__init__.py` in each test directory, pytest stops with
`import file mismatch` when two directories contain a `test_router.py`.

## Test quality rules

```yaml
rules:
  tests/missing-outcome-check: on
  tests/private-access: on
  tests/excess-patches: {max: 2}
```

Each rule works without the mirror layout.

## Rules with options

```yaml
rules:
  tests/duplicate-test-double: {min_modules: 2}
  tests/independent-case-loop: {exception_loops: true}
  tests/inline-cleanup: {repeated_cleanup: {min_tests: 3}}
  tests/missing-case-id: {max_string_length: 100}
  tests/missing-skip-reason: {reason_pattern: 'SHOP-\d+'}
  tests/parameter-dependent-branch: {expected_values: true}
  tests/unbounded-wait: {polling_loops: true}
```

`repeated_cleanup` narrows its rule to cleanup that several tests repeat. The other
options are explained on the rule pages.

## Paths without mocks

```yaml
tests:
  forbidden_mock_paths: ["tests/domain/**"]
```

This covers fixtures in a `conftest.py` below the path. A mock from a fixture
elsewhere is not found.

## Your own helpers

```yaml
tests:
  assertion_helpers: [tests.assertions.assert_paid]
  timeout_helpers: [tests.timing.deadline]
```

```python
def test_invoice_is_paid() -> None:
    assert_paid(total())


async def test_worker_finishes(done: asyncio.Event) -> None:
    async with deadline():
        await done.wait()
    assert done.is_set()
```

Smelt does not look into imported helpers. List those that assert a result or limit
an async wait.

## Exempt tests from quality rules

```yaml
tests:
  quality_exclude: ["tests/generated/**"]
```

The mirror layout and the package import rules still apply there.

## Test discovery

```text
tests/billing/test_invoice.py   test
tests/billing/invoice_test.py   test
tests/conftest.py               fixtures
tests/fakes.py                  test support
```

In test support files, Smelt checks comments, docstrings, suppressions and package
imports. `smelt context tests/fakes.py` lists the active conventions.
