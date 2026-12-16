# layout/forbidden-comment

A comment where the package's comments convention forbids it.

- **Category:** layout
- **Activation:** policy — Enabled when style or a package override sets comments to forbid.
- **Severity when active:** error
- **Automatic fix:** none; repair by hand
- **Guide:** Write no comments; say it in names, types and tests, and keep only one-line references to an issue or link
- **Smell:** Prose in a comment explains or excuses code that could say it itself, and the excuse is copied to the next workaround.
- **No smell:** A comment that points to an external source stays as one line with its issue reference or link; any other exception is a scoped ignore entry in smelt.yml with its reason.
- **Fix:** Move what the comment says into a name, a type, a test or smelt.yml, or shorten it to one line with an issue reference or link.

## Why

Comments are where code explains or excuses itself. A comment that justifies a workaround is copied next to the next workaround, and prose drifts from the code it describes. Smelt cannot judge whether a comment is relevant, so this rule does not try: under comments: forbid every comment is a finding unless it is recognizably not prose. It reads the # comments of analyzed production modules and test modules. Consecutive comment lines on lines of their own are one finding; a trailing comment is its own. Not reported: a comment that carries a tool directive (noqa, nosec, type:, pyright:, mypy:, pylint:, pragma:, fmt:, isort:, ruff:, smelt: and similar), including the reason after it, which meta/missing-tool-suppression-reason and meta/missing-suppression-reason govern; a shebang or an encoding declaration on the first two lines; a license or copyright block before the first statement; and a comment of one line that contains an issue reference such as #123 or a link. A block of several lines is reported even when it contains a reference. Docstrings and other strings are not comments here. An inline suppression does not hide a finding of this rule, because it would be a comment excusing the code; exceptions are scoped ignore entries in smelt.yml. allow exempts a more specific package.

## Bad

```python
# The SDK drops the first request after a reconnect, so try twice.
for _ in range(2):
    response = client.fetch()

TIMEOUT = 5  # seconds
```

## Good

```python
for _ in range(FETCH_ATTEMPTS):  # https://github.com/org/sdk/issues/412
    response = client.fetch()

TIMEOUT_SECONDS = 5
```

## How to fix

Say in code what the comment says: rename or extract so a name states what the code does, give a value a name or type that carries its meaning, and pin the reason for a special case in a test named after it. Record an exception to another rule as a scoped ignore entry in smelt.yml and open work as an issue. Keep a comment only as one line with an issue reference or link. No source is rewritten. Set style.comments: forbid, or the option in a package override, to enable the rule.

## Config

- `style.comments`
- `overrides`

Explain it in the terminal with `smelt explain layout/forbidden-comment`.
