from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.engine.fixes import apply_fixes
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = """\
version: 5
project: {root_packages: [app]}
overrides:
  records:
    match: app
    style:
      dataclass_options: [frozen, slots]
"""
SELECT = CheckOptions(select=("modeling/missing-dataclass-option",))
HEADER = "from dataclasses import dataclass\n\n\n"


def _project(
    tmp_path: Path, source: str, *, extra: dict[str, str] | None = None
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": POLICY,
            "app/__init__.py": "",
            "app/records.py": HEADER + source,
            **(extra or {}),
        },
    )


def _missing(root: Path) -> list[tuple[str, list[str]]]:
    return [
        (item.expected["class"], item.expected["missing"])
        for item in violations(root)
        if item.expected is not None
    ]


def test_reports_missing_options_from_the_issue(tmp_path: Path) -> None:
    source = (
        "@dataclass(frozen=True)\nclass Hooks:\n    name: str\n\n\n"
        "@dataclass\nclass Policy:\n    name: str\n"
    )
    root = _project(tmp_path, source)

    first, second = violations(root)

    assert (first.code, first.path, first.line, first.column) == (
        "modeling/missing-dataclass-option",
        "app/records.py",
        5,
        1,
    )
    assert first.expected == {
        "contract": "records",
        "class": "Hooks",
        "dataclass_options": ["frozen", "slots"],
        "missing": ["slots"],
        "automatic_rewrite": True,
    }
    assert second.expected is not None
    assert second.expected["missing"] == ["frozen", "slots"]


@pytest.mark.parametrize(
    "decorator",
    [
        "@dataclass(frozen=True, slots=True)",
        "@dataclasses.dataclass(slots=True, frozen=True, eq=False)",
        "@dataclass(frozen=FROZEN, slots=True)",
    ],
    ids=["exact", "qualified", "non-literal"],
)
def test_accepts_dataclass_with_required_options(
    tmp_path: Path, decorator: str
) -> None:
    source = (
        "import dataclasses\n\nFROZEN = True\n\n\n"
        f"{decorator}\nclass Policy:\n    name: str\n"
    )

    assert _missing(_project(tmp_path, source)) == []


def test_reports_explicitly_disabled_option(tmp_path: Path) -> None:
    source = "@dataclass(frozen=False, slots=True)\nclass Policy:\n    name: str\n"

    assert _missing(_project(tmp_path, source)) == [("Policy", ["frozen"])]


def test_ignores_plain_classes_and_tests(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "class Policy:\n    name: str\n",
        extra={
            "tests/test_records.py": HEADER + "@dataclass\nclass Case:\n    name: str\n"
        },
    )

    assert _missing(root) == []


def test_skips_slots_below_bases_from_outside_the_project(tmp_path: Path) -> None:
    source = (
        "import abc\n"
        "from typing import Generic, TypeVar\n\n"
        "import pydantic\n"
        "from vendor.events import Event\n\n"
        "from app.base import Record\n\n"
        "T = TypeVar('T')\n\n\n"
        "@dataclass(frozen=True)\nclass Changed(Event[None]):\n    tab: str\n\n\n"
        "@dataclass(frozen=True)\nclass Model(pydantic.BaseModel):\n    tab: str\n\n\n"
        "@dataclass(frozen=True)\nclass Failure(Exception):\n    tab: str\n\n\n"
        "@dataclass(frozen=True)\nclass Box(Generic[T]):\n    item: T\n\n\n"
        "@dataclass(frozen=True)\nclass Port(abc.ABC):\n    tab: str\n\n\n"
        "@dataclass(frozen=True)\nclass Child(Record):\n    tab: str\n\n\n"
        "@dataclass\nclass Mutable(Event[None]):\n    tab: str\n"
    )
    root = _project(
        tmp_path,
        source,
        extra={
            "app/base.py": HEADER
            + "@dataclass(frozen=True, slots=True)\nclass Record:\n    id: str\n"
        },
    )

    assert _missing(root) == [
        ("Box", ["slots"]),
        ("Port", ["slots"]),
        ("Child", ["slots"]),
        ("Mutable", ["frozen"]),
    ]


def test_skips_slots_for_cached_properties(tmp_path: Path) -> None:
    source = (
        "import functools\n\n\n"
        "@dataclass(frozen=True)\nclass Index:\n    paths: tuple[str, ...]\n\n"
        "    @functools.cached_property\n"
        "    def by_path(self) -> dict[str, int]:\n"
        "        return {path: index for index, path in enumerate(self.paths)}\n"
    )

    assert _missing(_project(tmp_path, source)) == []


def test_closest_package_policy_wins(tmp_path: Path) -> None:
    config = POLICY + (
        "  state:\n"
        "    match: app.state\n"
        "    style:\n      dataclass_options: [slots]\n"
        "  legacy:\n"
        "    match: app.legacy\n"
        "    style:\n      dataclass_options: []\n"
    )
    source = HEADER + "@dataclass\nclass Holder:\n    name: str\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/state/__init__.py": "",
            "app/state/tabs.py": source,
            "app/legacy/__init__.py": "",
            "app/legacy/old.py": source,
        },
    )

    assert [
        (item.path, item.expected and item.expected["missing"])
        for item in violations(root, SELECT)
    ] == [("app/state/tabs.py", ["slots"])]


def test_requires_kw_only_when_listed(tmp_path: Path) -> None:
    config = POLICY.replace("[frozen, slots]", "[kw_only]")
    source = HEADER + "@dataclass\nclass Policy:\n    name: str\n"
    root = write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/records.py": source},
    )

    assert _missing(root) == [("Policy", ["kw_only"])]


def test_is_inactive_without_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/records.py": HEADER + "@dataclass\nclass Policy:\n    name: str\n",
        },
    )

    assert violations(root) == []


def test_rules_entry_can_turn_it_off(tmp_path: Path) -> None:
    config = POLICY + "rules: {modeling/missing-dataclass-option: off}\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/records.py": HEADER + "@dataclass\nclass Policy:\n    name: str\n",
        },
    )

    assert violations(root) == []


@pytest.mark.parametrize(
    ("usage", "evidence"),
    [
        pytest.param(
            "def stop(state: RunState): state.stopped = True",
            "state.stopped",
            id="parameter",
        ),
        pytest.param(
            "state: RunState = RunState()\nstate.stopped = True",
            "state.stopped",
            id="variable",
        ),
        pytest.param(
            "def stop():\n    state: RunState = fetch()\n    state.stopped = True",
            "state.stopped",
            id="local",
        ),
        pytest.param(
            "    def stop(self): self.stopped = True", "self.stopped", id="self"
        ),
    ],
)
def test_local_writes_block_only_freezing(
    tmp_path: Path, usage: str, evidence: str
) -> None:
    source = "@dataclass\nclass RunState:\n    stopped: bool = False\n" + usage + "\n"
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert finding.fix is not None
    assert finding.fix.description == "Set slots=True on RunState"
    assert finding.hint is not None
    assert evidence in finding.hint
    assert "suppression" in finding.hint


@pytest.mark.parametrize(
    ("usage", "evidence"),
    [
        pytest.param(
            "def convert(state: RunState): return vars(state)", "vars(state)", id="vars"
        ),
        pytest.param(
            "def convert(state: RunState): return state.__dict__",
            "state.__dict__",
            id="dict",
        ),
        pytest.param("    cache: dict[str, int]", "cache", id="mutable-collection"),
    ],
)
def test_incompatible_dataclass_repair_is_withheld(
    tmp_path: Path, usage: str, evidence: str
) -> None:
    source = "@dataclass\nclass RunState:\n    stopped: bool = False\n" + usage + "\n"
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert finding.fix is None
    assert finding.hint is not None
    assert evidence in finding.hint
    assert "suppression" in finding.hint


def test_write_to_unrelated_parameter_does_not_prevent_repair(tmp_path: Path) -> None:
    source = (
        "@dataclass\nclass RunState:\n    stopped: bool = False\n"
        "def read(state: RunState): return state.stopped\n"
        "def stop(state: Other): state.stopped = True\n"
    )
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert finding.fix is not None


@pytest.mark.parametrize(
    "binding",
    [
        "from .records import Circuit\ndef fail(c: Circuit):",
        "from .records import Circuit as State\ndef fail(c: 'State'):",
        "from . import records\ndef fail(c: records.Circuit):",
        "from .records import Circuit\ndef fail():\n    c = Circuit()",
        "from .records import Circuit\ndef fail():\n    c: Circuit = fetch()",
    ],
)
def test_external_write_keeps_the_frozen_finding_after_slotting(
    tmp_path: Path, binding: str
) -> None:
    retry = binding + "\n    c.failures += 1\n"
    root = _project(
        tmp_path,
        "@dataclass\nclass Circuit:\n    failures: int = 0\n",
        extra={"app/retry.py": retry},
    )
    apply_fixes(check(root, SELECT), lambda: check(root, SELECT), unsafe=True)
    assert "@dataclass(slots=True)" in (root / "app/records.py").read_text()
    [finding] = violations(root, SELECT)
    assert finding.fix is None
    assert finding.expected is not None
    assert finding.expected["missing"] == ["frozen"]
    assert finding.hint is not None
    assert f"app/retry.py:{len(retry.splitlines())}" in finding.hint
    assert "c.failures" in finding.hint


def test_namesake_and_read_only_usage_allow_freezing(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "@dataclass\nclass Circuit:\n    failures: int = 0\n",
        extra={
            "app/other.py": "class Circuit: ...\n",
            "app/retry.py": (
                "from .other import Circuit\n"
                "from .records import Circuit as State\n"
                "def fail(c: Circuit): c.failures += 1\n"
                "def read(c: State): return c.failures\n"
            ),
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.fix is not None
    assert finding.fix.description == "Set frozen=True, slots=True on Circuit"


def test_external_write_and_instance_dictionary_block_both_options(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "@dataclass\nclass Circuit:\n    failures: int = 0\n",
        extra={
            "app/retry.py": (
                "from .records import Circuit\n"
                "def fail(c: Circuit):\n"
                "    c.failures += 1\n"
                "    return vars(c)\n"
            )
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.fix is None
    assert finding.hint is not None
    assert "c.failures" in finding.hint
    assert "vars(c)" in finding.hint


def test_undeclared_attribute_needs_an_instance_dictionary(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "@dataclass\nclass Circuit:\n    failures: int = 0\n",
        extra={
            "app/retry.py": (
                "from .records import Circuit\n"
                "def fail(c: Circuit): c.last_error = 'timeout'\n"
            )
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.fix is None
    assert finding.hint is not None
    assert "slots=True" in finding.hint
    assert "c.last_error" in finding.hint
