from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

_RULE = "idioms/forbidden-broad-suppress"
_SELECTED = CheckOptions(select=(_RULE,))


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/client.py": source,
        },
    )


@pytest.mark.parametrize(
    ("imports", "call", "exception"),
    [
        ("import contextlib", "contextlib.suppress(Exception)", "Exception"),
        ("import contextlib as c", "c.suppress(Exception)", "Exception"),
        ("from contextlib import suppress", "suppress(Exception)", "Exception"),
        ("from contextlib import suppress as quiet", "quiet(Exception)", "Exception"),
        ("from contextlib import suppress", "suppress(BaseException)", "BaseException"),
        (
            "from contextlib import suppress",
            "suppress(OSError, Exception)",
            "Exception",
        ),
        (
            "import builtins, contextlib",
            "contextlib.suppress(builtins.Exception)",
            "Exception",
        ),
    ],
)
def test_a_broad_exception_is_reported(
    tmp_path: Path, imports: str, call: str, exception: str
) -> None:
    root = _project(tmp_path, f"{imports}\n\nwith {call}:\n    close()\n")

    assert violations(root) == []
    [finding] = violations(root, _SELECTED)

    assert codes_at([finding]) == [(_RULE, "app/client.py", 3)]
    assert finding.expected == {"exception": exception}


@pytest.mark.parametrize(
    "exceptions",
    [
        "BaseException",
        "Exception, BaseException",
        "Exception, asyncio.CancelledError",
        "Cancelled, Exception",
    ],
)
def test_the_hint_preserves_cancellation_of_the_caller(
    tmp_path: Path, exceptions: str
) -> None:
    root = _project(
        tmp_path,
        "import asyncio\n"
        "from asyncio import CancelledError as Cancelled\n"
        "from contextlib import suppress\n\n"
        "async def stop(task):\n"
        "    task.cancel()\n"
        f"    with suppress({exceptions}):\n"
        "        await task\n",
    )

    [finding] = violations(root, _SELECTED)

    assert finding.hint is not None
    assert "cancel" in finding.hint
    assert "gather(task, return_exceptions=True)" in finding.hint
    assert "catch Exception" not in finding.hint


def test_a_regular_cleanup_can_drop_a_redundant_suppress(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from contextlib import suppress\nwith suppress(Exception):\n    close()\n",
    )

    [finding] = violations(root, _SELECTED)

    assert finding.hint is not None
    assert "cannot raise" in finding.hint
    assert "gather" not in finding.hint


@pytest.mark.parametrize(
    "source",
    [
        "from contextlib import suppress\nwith suppress(OSError):\n    close()\n",
        "from contextlib import suppress\nwith suppress(*ERRORS):\n    close()\n",
        "from contextlib import suppress\nwith suppress():\n    close()\n",
        "from app.errors import suppress\nwith suppress(Exception):\n    close()\n",
        "with suppress(Exception):\n    close()\n",
        (
            "from contextlib import suppress\n"
            "class Exception(ValueError): ...\n"
            "with suppress(Exception):\n    close()\n"
        ),
        "try:\n    close()\nexcept Exception:\n    pass\n",
    ],
)
def test_other_calls_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert violations(root, _SELECTED) == []


def test_an_inline_exception_keeps_a_broad_suppress(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from contextlib import suppress\n\n"
        "with suppress(Exception):"
        f"  # smelt: ignore[{_RULE}] -- the process ends here\n"
        "    close()\n",
    )

    assert violations(root, _SELECTED) == []
