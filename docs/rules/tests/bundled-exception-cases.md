# tests/bundled-exception-cases

[Full rule and examples](../../integrations/pytest/bundled-exception-cases.md)

## How to fix

Parametrize cases that share an operation and the shape of the expected error, and name each case with pytest.param(..., id=...). Write separate tests when the operations or the error contracts differ; do not add callbacks or conditional checks to fit them into one table. Keep every exception type, match and relevant side effect.
