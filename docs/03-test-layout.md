# Level 3: Tests that mirror the source

Make "where does the test go?" a rule, then add the test conventions your
reviewers keep asking for.

## Mirror the source tree

```yaml
tests:
  layout: mirror
```

| Source | Test |
| --- | --- |
| `src/shop/application/checkout.py` | `tests/application/test_checkout.py` |
| `src/shop/domain/orders.py` | `tests/domain/test_orders.py` |

The layout activates `tests/misplaced-test`, which checks where the existing
tests live. It does not ask for a test per module.

Change the pattern with `tests.mirror`, for example
`"{root}/{path}/test_{module}.py"` to keep the root package. See
[mirrored source paths](testing.md#mirrored-source-paths).

## Test conventions

```yaml
tests:
  forbidden_mock_paths: ["tests/domain/**"]

rules:
  tests/string-patch-target: on
  tests/excess-patches: {state: on, max: 2}
  tests/missing-outcome-check: on
  tests/unbounded-wait: on
  tests/missing-await-assertion: on
  visibility/prefer-private-symbol: on
```

```text
tests/domain/test_orders.py:5:10 tests/forbidden-mock  mock operation unittest.mock.patch is forbidden in this test path
  -> Exercise the domain with real values and an injected fake instead of a mock.
```

The checks are static and never run your tests. See [test policies](testing.md)
for all settings and the [rule catalog](rules/README.md) for what each rule recognizes.

**Next:** [Level 4: The agent loop](04-agent-loop.md)
