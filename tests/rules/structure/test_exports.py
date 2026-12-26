from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"
OPTIONS = CheckOptions(select=("api/misplaced-dunder-all",))
_REEXPORT_OPTIONS = CheckOptions(select=("api/reexport-only-module",))


def test_only_literal_public_paths_allow_forwarding_modules(tmp_path: Path) -> None:
    config = (
        CONFIG
        + """
architecture:
  packages:
    - match: app
      public: ['.', legacy, '*']
"""
    )
    forwarding = 'from .order import Order\n__all__ = ["Order"]\n'
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/order.py": "class Order: ...\n",
            "app/legacy.py": forwarding,
            "app/other.py": forwarding,
        },
    )
    rules = ("api/reexport-only-module", "api/misplaced-dunder-all")
    found = violations(root, CheckOptions(select=rules))
    assert [(item.path, item.code) for item in found] == [
        ("app/other.py", "api/reexport-only-module"),
        ("app/other.py", "api/misplaced-dunder-all"),
    ]


@pytest.mark.parametrize(
    "source",
    [
        '__all__ = ["run"]\n',
        "__all__: list[str] = []\n",
        '__all__ += ["run"]\n',
        "from .api import __all__\n",
        "(__all__, other) = [], 1\n",
    ],
)
def test_module_export_declarations_are_reported_without_rewriting(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path, {"smelt.yml": CONFIG, "app/__init__.py": "", "app/api.py": source}
    )
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.code == "api/misplaced-dunder-all"
    assert finding.path == "app/api.py"
    assert finding.line == (2 if source.startswith("if ") else 1)
    assert (tmp_path / "app/api.py").read_text() == source


def test_package_exports_local_names_and_tests_remain_valid(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": '__all__ = ["run"]\n',
            "app/api.py": "class Options:\n    __all__ = []\ndef run():\n    __all__ = []\n",
            "tests/test_api.py": "__all__ = []\n",
        },
    )
    assert violations(tmp_path, OPTIONS) == []


def test_rule_is_opt_in_and_closest_off_wins(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", "app/api.py": "__all__ = []\n"},
    )
    assert violations(tmp_path) == []
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG + "rules: {api/misplaced-dunder-all: on}\n"},
    )
    assert [v.code for v in violations(tmp_path)] == ["api/misplaced-dunder-all"]
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "overrides:\n  legacy: {match: app, rules: {api/misplaced-dunder-all: off}}\n"
        },
    )
    assert violations(tmp_path, OPTIONS) == []


def test_reasoned_suppression_is_supported(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/api.py": "__all__ = []  # smelt: ignore[api/misplaced-dunder-all] -- Retain published star-import behavior.\n",
        },
    )
    assert violations(tmp_path, OPTIONS) == []


@pytest.mark.parametrize(
    ("source", "names", "line"),
    [
        (
            "from .models import Event as Event\nfrom .service import open_events as open_events\n",
            ["Event", "open_events"],
            1,
        ),
        (
            '"""Published events."""\nfrom __future__ import annotations\n'
            'from .models import OldEvent as Event, Snapshot\n__all__ = ("Snapshot", "Event")\n',
            ["Event", "Snapshot"],
            3,
        ),
        ('import events\n__all__ = ["events"]\n', ["events"], 1),
        ("import events as events\n", ["events"], 1),
    ],
)
def test_module_with_only_explicit_reexports_is_reported_once(
    tmp_path: Path, source: str, *, names: list[str], line: int
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": source,
            "app/events_api.py": source,
            "tests/test_events_api.py": source,
        },
    )

    [finding] = violations(tmp_path, _REEXPORT_OPTIONS)

    assert (finding.code, finding.path, finding.line) == (
        "api/reexport-only-module",
        "app/events_api.py",
        line,
    )
    assert finding.expected == {"reexported_names": names}


@pytest.mark.parametrize(
    "source",
    [
        "import registrations\n",
        "from .models import Event\n",
        "from .models import Event as Event\nimport registrations\n",
        'from .models import Event as Event, Snapshot as Snapshot\n__all__ = ["Event"]\n',
        "from .models import Event as Event\n__all__ = load_exports()\n",
        "from .models import *\n__all__ = ['Event']\n",
        "if enabled:\n    from .models import Event as Event\n",
        "from .models import Event as Event\nfrom .local import Event as Event\n",
        "from .hooks import __getattr__ as __getattr__\n",
        "from .models import Event as Event\n\ndef create_event():\n    return Event()\n",
    ],
)
def test_modules_with_behavior_or_uncertain_exports_are_valid(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", "app/events_api.py": source},
    )

    assert violations(tmp_path, _REEXPORT_OPTIONS) == []


def test_reexport_module_review_is_opt_in_and_accepts_a_compatibility_exception(
    tmp_path: Path,
) -> None:
    source = "from .models import Event as Event\n"
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", "app/events_api.py": source},
    )
    assert violations(tmp_path) == []

    write_project(
        tmp_path, {"smelt.yml": CONFIG + "rules: {api/reexport-only-module: on}\n"}
    )
    assert [finding.code for finding in violations(tmp_path)] == [
        "api/reexport-only-module"
    ]

    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "rules: {api/reexport-only-module: on}\nignore: [{rule: api/reexport-only-module, paths: [app/events_api.py], reason: Published path}]\n",
        },
    )
    assert violations(tmp_path) == []
