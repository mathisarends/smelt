# typing/prefer-narrow-string-parameter

A private method branches on a str parameter that only receives literals.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Annotate a str parameter that only takes a fixed set of values with a Literal or StrEnum
- **Smell:** A misspelled value type-checks and silently takes the wrong branch.
- **No smell:** Keep str where the values are open input and the calls only sample them.
- **Fix:** Annotate the parameter with a Literal or StrEnum of the supported values.

## Why

_move(self, command: str) accepts every string, so a typo such as 'OPNE' passes the 'STOP' guard and takes the wrong branch without an error. The rule reports a str parameter of a private method when the method compares it with a literal and every call passes one of at least three distinct literals. It stays quiet when a call passes anything else, when the method is used outside its class and when the class has subclasses in the project. The observed calls do not prove the full contract. Public methods, which accept open input, and tests are not reported.

## Bad

```python
class Cover:
    async def open(self) -> None:
        await self._move('OPEN')

    async def close(self) -> None:
        await self._move('CLOSE')

    async def stop(self) -> None:
        await self._move('STOP')

    async def _move(self, command: str) -> None:
        if command == 'STOP':
            ...
```

## Good

```python
class CoverCommand(StrEnum):
    OPEN = 'OPEN'
    CLOSE = 'CLOSE'
    STOP = 'STOP'

class Cover:
    async def open(self) -> None:
        await self._move(CoverCommand.OPEN)

    async def _move(self, command: CoverCommand) -> None:
        if command is CoverCommand.STOP:
            ...
```

## How to fix

If the reported values are the supported ones, annotate the parameter with a Literal of them, or with a StrEnum when other code shares the values, and update every call in the same change. Leave the parameter a str when it accepts open input that the calls only sample.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/prefer-narrow-string-parameter`.
