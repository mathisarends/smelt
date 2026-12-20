# tests/fixture-shadowing

[Full rule and examples](../../integrations/pytest/fixture-shadowing.md)

## How to fix

Give a distinct fixture variant its own registered name, then request it explicitly from the tests that use it.
