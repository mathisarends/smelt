# tests/echoed-expectation

Every outcome check in a test compares a result with a value the test configured itself.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Assert behaviour that transforms the input, not the values the test configured
- **Smell:** The test only proves that a configured value is passed through, so it stays green when the behaviour breaks.
- **No smell:** Identity can be the contract, as for a cache or registry that must return the stored object; keep such a test with a reasoned suppression.
- **Fix:** Delete the test, or assert behaviour that transforms its input.

## Why

A test that expects exactly what it configured stays green when the behaviour breaks; only broken wiring turns it red. The rule reports a test when every outcome check compares a result with a mock's configured return value or reads back a keyword argument from the project class it constructed. One independent check keeps the test. None, booleans, zero and empty literals are too common to count as echoes. Tests named for acceptance, with accept, allow, valid, permit or tolerate in the name, may read back constructor arguments. Values configured in fixtures and helpers are not seen.

## Bad

```python
async def test_create_page():
    client = AsyncMock(spec=Client)
    client.create_page.return_value = page
    result = await Pages(client).create(title='Plan')
    assert result is page
```

## Good

```python
async def test_create_page():
    client = FakeClient()
    await Pages(client).create(title='Plan')
    assert client.pages == [Page(title='Plan', slug='plan')]
```

## How to fix

Delete the test if a public test already covers the behaviour. Otherwise assert behaviour that transforms the input, such as a derived value, a state change at the boundary or a raised error.

## Config

- `rules`
- `tests.assertion_helpers`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/echoed-expectation`.
