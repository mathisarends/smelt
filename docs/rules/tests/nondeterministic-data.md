# tests/nondeterministic-data

A test module calls a known random or time-derived data generator, or reads the wall clock.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Use fixed test data such as UUID(int=1) and fixed instants, not random values or the wall clock

## Why

Fixed IDs, values and instants keep ordinary test setup reproducible and make failures easier to replay. Tests that read the real clock also fail around midnight, month ends and DST changes. The rule reports direct calls of uuid1, uuid4, os.urandom, secrets and common module-level random functions, and wall-clock reads such as datetime.now and time.time. Clock reads under freezegun, time_machine or pytest-freezer are not reported, and neither are time.monotonic, time.perf_counter and seeded Random instances. The rule cannot tell whether randomness or the clock is the behavior under test.

## Bad

```python
from datetime import datetime, timedelta

def test_expired():
    lease = Lease(expires_at=datetime.now() - timedelta(seconds=1))
    assert lease.expired(now=datetime.now())
```

## Good

```python
from datetime import UTC, datetime, timedelta

NOW = datetime(2026, 1, 1, tzinfo=UTC)

def test_expired():
    lease = Lease(expires_at=NOW - timedelta(seconds=1))
    assert lease.expired(now=NOW)
```

## How to fix

Use fixed inputs such as UUID(int=1), or a local random.Random(seed) when generated variation matters. Pass a fixed instant such as datetime(2026, 1, 1, tzinfo=UTC) or an injected clock instead of reading the clock. Keep tests of randomness and clock adapters with a reasoned suppression.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/nondeterministic-data`.
