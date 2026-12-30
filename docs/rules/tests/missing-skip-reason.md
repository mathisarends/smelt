# tests/missing-skip-reason

A test is skipped, expected to fail or rerun without a tracked reason.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Give every skip, xfail and rerun marker a reason that references an issue

## Why

Switching a failing test off is quicker than fixing it, and without a trace of why, the skip stays long after its cause is gone. The rule reports skip, xfail and flaky markers and calls of pytest and unittest. An environment limit, such as skipif with a runtime condition or a strict xfail, only needs a non-empty reason. Every other one needs a reason that references an issue or a link, in its reason argument or in a comment on its line or directly above. pytest.importorskip is a dependency check and is not reported.

## Bad

```python
import pytest

@pytest.mark.skip
def test_sync(): ...

@pytest.mark.flaky(reruns=3)
def test_stream(): ...
```

## Good

```python
import sys

import pytest

@pytest.mark.skip(reason="#123: the sync API returns stale pages")
def test_sync(): ...

@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")
def test_signals(): ...
```

## How to fix

Fix the test where possible. Otherwise give a quarantine a tracked reason such as reason="#123: <why>", and name the environment limit in the reason of a conditional skip. Set reason_pattern on the rule entry to your tracker's references, for example 'PROJ-\d+'.

## Config

- `rules`
- `rules.tests/missing-skip-reason.reason_pattern`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/missing-skip-reason`.
