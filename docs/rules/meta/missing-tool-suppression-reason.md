# meta/missing-tool-suppression-reason

A noqa, type: ignore or other tool suppression without a reason.

- **Category:** meta
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Give every noqa and type ignore a -- <reason> and every Pylint suppression a # <reason>

## Why

Silencing a linter or type checker is the quickest way to a passing result, and the directive records only that a finding was hidden, not why. Without the reason a reviewer cannot tell a known stub defect from a real bug, or decide when the suppression can go. The rule reports `noqa`, `type: ignore`, `pyright: ignore`, `mypy` and `pylint: disable` comments and their file-level forms, in tests too. Text after the directive counts as the reason, as does a comment block directly above the line. `pragma: no cover` and `fmt:` are out of scope, and meta/missing-suppression-reason covers Smelt's own suppressions.

## Bad

```python
def log(id):  # pylint: disable=redefined-builtin -- public keyword
    return id
```

## Good

```python
def log(id):  # pylint: disable=redefined-builtin # public keyword
    return id

result = client.fetch()  # type: ignore[no-any-return] -- the SDK stub returns Any, see #123
```

## How to fix

Fix the reported problem so the directive can go. When the suppression must stay, append ` # <reason>` for Pylint, which reads the words after `--` as message names, or ` -- <reason>` for noqa and type ignores. You can also put the reason on the comment line above.

## Config

- `rules`
- `project.exclude`

Explain it in the terminal with `smelt explain meta/missing-tool-suppression-reason`.
