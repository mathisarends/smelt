# tests/stubbed-subject

A test replaces a method or a private collaborator of the production object it exercises.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Inject collaborators instead of replacing parts of the object under test
- **Smell:** The test replaces part of the object it tests, so it checks its own stubs and breaks when the object is restructured.
- **No smell:** A deliberate seam test, such as forcing a rare failure path that no injected collaborator can reach; keep it with a reasoned suppression.
- **Fix:** Inject the replaced collaborator through the constructor and assert the observable result.

## Why

A test that stubs parts of the object it tests checks its own stubs, and it breaks when the object is restructured even if its behaviour stays the same. The rule reports a test that replaces a method or a private collaborator on an instance of a project class, or on the class itself, and then calls another method of it. Spies that call the original, non-callable replacements such as a shorter timeout and classes defined in tests are not reported. Replacements in fixtures and helpers and instances of unknown classes are not seen.

## Bad

```python
async def test_create_page():
    pages = Pages(client=Client(token='t'))
    pages._client.create_page = AsyncMock(return_value=page)
    await pages.create(title='Plan')
    pages._client.create_page.assert_awaited_once_with(title='Plan')
```

## Good

```python
async def test_create_page():
    client = FakeClient()
    await Pages(client=client).create(title='Plan')
    assert client.pages == [Page(title='Plan')]
```

## How to fix

Inject the collaborator through the constructor, as a fake or a mock with a spec, and assert the observable result. A replaced method of the subject usually hides a collaborator, such as a clock or a transport: extract it and inject it.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/stubbed-subject`.
