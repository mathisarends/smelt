# modeling/dataclass-field-mutation

A dataclass mutates its own fields after construction.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Compute dataclass values before construction; do not mutate fields afterwards

## Why

A dataclass reads as a value: its generated __init__ is the constructor and its fields are what callers may rely on. When methods keep writing to self, callers can construct it in a half-built state or share instances whose contents change underneath them. The rule reports a @dataclass without frozen=True when a method other than __post_init__ assigns, deletes or changes a field in place. Mutation through other objects, classes that are not dataclasses and tests are not reported.

## Bad

```python
@dataclass
class InterruptedActivity:
    turn: str | None = None
    started: set[str] = field(default_factory=set)

    @classmethod
    def scan(cls, events: Iterable[Event]) -> Self:
        activity = cls()
        for event in events:
            activity._observe(event)
        return activity

    def _observe(self, event: Event) -> None:
        if isinstance(event, TurnStarted):
            self.turn = event.turn_id
        elif isinstance(event, ToolStarted):
            self.started.add(event.call_id)
```

## Good

```python
@dataclass(frozen=True)
class InterruptedActivity:
    turn: str | None
    started: frozenset[str]

    @classmethod
    def scan(cls, events: Iterable[Event]) -> Self:
        turn = None
        started: set[str] = set()
        for event in events:
            if isinstance(event, TurnStarted):
                turn = event.turn_id
            elif isinstance(event, ToolStarted):
                started.add(event.call_id)
        return cls(turn=turn, started=frozenset(started))
```

## How to fix

Compute the field values first and pass them to the constructor of a frozen dataclass with immutable field types. When the object genuinely accumulates state, make it a plain class with private attributes or move the accumulation into a separate builder.

## Config

- `rules`

Explain it in the terminal with `smelt explain modeling/dataclass-field-mutation`.
