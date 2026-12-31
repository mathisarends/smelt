# idioms/prefer-match-type-dispatch

Review a same-subject isinstance/elif chain or run of exiting isinstance guards for match/case under an explicit package policy.

- **Category:** idioms
- **Activation:** explicit — Enable with rules: {idioms/prefer-match-type-dispatch: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Dispatch on the type of one subject with match/case instead of an isinstance chain

## Why

Long type-dispatch chains can be clearer as class patterns and guards. The rule recognizes isinstance tests over the same simple name in an if/elif chain, optionally followed by and guards. Adjacent if statements count as one chain when each body ends in return or raise and has no elif or else. Each chain is reported once. It is a readability suggestion, not proof that class patterns behave the same.

## Bad

```python
if isinstance(event, Started):
    start(event)
elif isinstance(event, Delta | Progress):
    update(event)
elif isinstance(event, Finished) and event.ok:
    finish(event)
```

## Good

```python
match event:
    case Started():
        start(event)
    case Delta() | Progress():
        update(event)
    case Finished() if event.ok:
        finish(event)
```

## How to fix

Turn each test into a class pattern, keep the order of subclasses and move the return or raise after a guard chain into case _:. Keep nested conditions inside their case, because moving them into a case guard can introduce fallthrough. Custom instance checks and dynamic type expressions may behave differently. The rule is quiet when the declared Python minimum is below 3.10.

## Config

- `rules.idioms/prefer-match-type-dispatch`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain idioms/prefer-match-type-dispatch`.
