# layout/forbidden-comment

A comment where the package's comments convention forbids it.

- **Category:** layout
- **Activation:** explicit — Enable with rules: {layout/forbidden-comment: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Write no comments; say it in names, types and tests
- **Smell:** Prose in a comment explains or excuses code that could say it itself, and the excuse is copied to the next workaround.
- **No smell:** A tool directive in its own syntax, a shebang, an encoding line and a license header stay; any other exception is a scoped ignore entry in smelt.yml with its reason.
- **Fix:** Move what the comment says into a name, a type, a test, smelt.yml, an issue or the commit message, and keep a tool directive alone.

## Why

A comment that justifies a workaround is copied next to the next workaround, and prose drifts from the code it describes. Smelt cannot judge whether a comment is relevant, so with the rule enabled every comment in production modules, tests and test support files is a finding. Tool directives in their own syntax with the reason of a suppression, a shebang, an encoding line and a license header stay. Links and issue references get no exception. An inline suppression does not hide the finding; use an ignore entry in smelt.yml.

## Bad

```python
# The SDK drops the first request after a reconnect, so try twice.
for _ in range(2):  # https://github.com/org/sdk/issues/412
    response = client.fetch()

TIMEOUT = 5  # seconds
```

## Good

```python
for _ in range(FETCH_ATTEMPTS_AFTER_RECONNECT):
    response = client.fetch()

TIMEOUT_SECONDS = 5
```

## How to fix

Rename or extract so a name states what the code does, and pin the reason for a special case in a test named after it. Record an exception to another rule as an ignore entry in smelt.yml, open work as an issue, and why the code changed in the commit message.

## Config

- `rules.layout/forbidden-comment`
- `overrides`

Explain it in the terminal with `smelt explain layout/forbidden-comment`.
