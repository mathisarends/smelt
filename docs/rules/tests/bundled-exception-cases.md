# tests/bundled-exception-cases

[Full rule and examples](../../integrations/pytest/bundled-exception-cases.md)

## How to fix

Parametrize cases that share an operation and the shape of the expected error, and name each case with pytest.param(..., id=...). Write separate tests when the operations or the error contracts differ. Keep every exception type and match.
