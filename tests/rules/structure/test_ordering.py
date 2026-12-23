from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "\nversion: 3\nproject:\n  root_packages:\n  - app\noverrides:\n  definitions:\n    match: app\n    style:\n      ordering: {}\n    rules:\n      layout/definition-order: error\n"
OPTIONS = CheckOptions(select=("layout/definition-order",))
FIRST = CONFIG.replace("ordering: {}", "ordering: {constants_first: true}")
BELOW = "def chunk_size(requested):\n    return min(requested, _MAX_CHUNK_SIZE)\n\n_MAX_CHUNK_SIZE = 250\n"
ABOVE = "_MAX_CHUNK_SIZE = 250\n\ndef chunk_size(requested):\n    return min(requested, _MAX_CHUNK_SIZE)\n"


@pytest.mark.parametrize(
    ("source", "line", "expression"),
    [
        ("def _helper(): pass\ndef api():\n    return globals()\n", 3, "globals"),
        (
            "class C(Base):\n    def _helper(self): pass\n    def api(self): pass\n",
            1,
            "Base",
        ),
        (
            "@decorate\nclass C:\n    def _helper(self): pass\n    def api(self): pass\n",
            1,
            "decorate",
        ),
        (
            "from typing import TypeVar\ndef api(): pass\n_T = TypeVar(\n    '_T',\n    bound=Bound,\n)\n",
            5,
            "Bound",
        ),
    ],
)
def test_fix_refusal_identifies_the_trigger_without_changing_source(
    tmp_path: Path, source: str, line: int, expression: str
) -> None:
    write_project(tmp_path, {"smelt.yml": CONFIG, "app/module.py": source})
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["fixable"] is False
    blocker = finding.expected["fix_blocker"]
    assert blocker["path"] == "app/module.py"
    assert blocker["line"] == line
    assert blocker["expression"] == expression
    assert f"app/module.py:{line}:" in finding.expected["fix_reason"]
    assert (tmp_path / "app/module.py").read_text(encoding="utf-8") == source


@pytest.mark.parametrize(
    ("minimum", "future", "count"),
    [(None, False, 0), ("3.13", False, 0), ("3.14", False, 1), ("3.13", True, 1)],
)
def test_declared_version_and_future_control_annotation_dependencies(
    tmp_path: Path, minimum: str | None, future: bool, count: int
) -> None:
    config = (
        CONFIG.replace(
            "  root_packages:\n  - app\n",
            f'  root_packages:\n  - app\n  python_version: "{minimum}"\n',
        )
        if minimum
        else CONFIG
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/module.py": ("from __future__ import annotations\n" if future else "")
            + "_T = int\ndef api(value: _T): pass\n",
        },
    )

    found = violations(tmp_path, OPTIONS)

    assert [
        (finding.expected or {}).get("deferred_annotations") for finding in found
    ] == [True] * count


def test_check_exposes_execution_barriers_and_expected_order(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/module.py": "import sys\ndef _helper(): pass\ndef api(): pass\nregister()\n",
        },
    )

    outcome = check(tmp_path, OPTIONS)
    finding = outcome.report.violations[0]

    assert finding.code == "layout/definition-order"
    assert finding.expected is not None
    assert finding.expected["original"] == ["_helper", "api"]
    assert finding.expected["order"] == ["api", "_helper"]
    assert finding.expected["fixable"]
    assert outcome.report.coverage is not None
    assert outcome.report.coverage["ordering"][0]["barriers"]


def test_inner_disabled_policy_overrides_parent_ordering(tmp_path: Path) -> None:
    config = (
        CONFIG
        + "  legacy:\n    match: app.legacy\n    style:\n      ordering: {}\n    rules:\n      layout/definition-order: 'off'\n"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/legacy/__init__.py": "def _helper(): pass\ndef api(): pass\n",
            "app/module.py": "def _helper(): pass\ndef api(): pass\n",
        },
    )

    assert [v.path for v in violations(tmp_path, OPTIONS)] == ["app/module.py"]


def test_ordering_is_opt_in(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/module.py": "def _helper(): pass\ndef api(): pass\n",
        },
    )

    assert violations(tmp_path) == []
    assert [v.code for v in violations(tmp_path, OPTIONS)] == [
        "layout/definition-order"
    ]


@pytest.mark.parametrize("minimum", ["3.12", "3.13", "3.14"])
@pytest.mark.parametrize(
    "annotation", ["str | bytes", "str | bytes | None", "None | int"]
)
def test_builtin_union_annotations_allow_public_first(
    tmp_path: Path, minimum: str, annotation: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace(
                "project:\n", f'project:\n  python_version: "{minimum}"\n'
            ),
            "app/module.py": f"def _helper(value: {annotation}): return value\ndef api(value): return _helper(value)\n",
        },
    )
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.code == "layout/definition-order"
    assert finding.expected is not None
    assert finding.expected["order"] == ["api", "_helper"]
    assert finding.expected["fixable"]


@pytest.mark.parametrize("minimum", [None, "3.9"])
def test_builtin_unions_remain_unknown_without_a_supported_declared_target(
    tmp_path: Path, minimum: str | None
) -> None:
    config = (
        CONFIG
        if minimum is None
        else CONFIG.replace("project:\n", f'project:\n  python_version: "{minimum}"\n')
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/module.py": "def _helper(value: str | bytes): pass\ndef api(): pass\n",
        },
    )
    outcome = check(tmp_path, OPTIONS)
    assert outcome.report.violations == ()
    assert outcome.report.coverage is not None
    assert (
        "eager annotation"
        in outcome.report.coverage["ordering"][0]["barriers"][0]["reason"]
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "from other import Text\ndef _helper(value: Text | bytes): pass\ndef api(): pass\n",
            id="imported-type",
        ),
        pytest.param(
            "class Text: pass\ndef _helper(value: Text | bytes): pass\ndef api(): pass\n",
            id="local-type",
        ),
        pytest.param(
            "str = custom\ndef _helper(value: str | bytes): pass\ndef api(): pass\n",
            id="shadowed-builtin",
        ),
        pytest.param(
            "def _helper(value=str | bytes): pass\ndef api(): pass\n",
            id="default-expression",
        ),
        pytest.param(
            "def _helper(value: str | 1): pass\ndef api(): pass\n", id="literal-operand"
        ),
        pytest.param(
            "def _helper(value: None | None | int): pass\ndef api(): pass\n",
            id="repeated-none",
        ),
        pytest.param(
            "class Service:\n    str = custom\n    def _helper(self, value: str | bytes): pass\n    def api(self): pass\n",
            id="class-shadowing",
        ),
        pytest.param(
            "def _replace():\n    global str\n    str = custom\n_replace()\ndef _helper(value: str | bytes): pass\ndef api(): pass\n",
            id="global-rebinding",
        ),
        pytest.param(
            "import builtins as b\ndef _replace():\n    b.str = custom\n_replace()\ndef _helper(value: str | bytes): pass\ndef api(): pass\n",
            id="patched-builtin",
        ),
    ],
)
def test_unknown_union_operands_shadowing_and_defaults_stay_pinned(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace(
                "project:\n", 'project:\n  python_version: "3.12"\n'
            ),
            "app/module.py": source,
        },
    )
    outcome = check(tmp_path, OPTIONS)
    assert outcome.report.violations == ()
    assert outcome.report.coverage is not None
    assert any(item["barriers"] for item in outcome.report.coverage["ordering"])


def test_builtin_import_aliases_and_method_return_unions_are_supported(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace(
                "project:\n", 'project:\n  python_version: "3.12"\n'
            ),
            "app/module.py": "from builtins import str as Text\nclass Service:\n    def _helper(self) -> Text | bytes: pass\n    def api(self): pass\n",
        },
    )
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["order"] == ["api", "_helper"]


@pytest.mark.parametrize(
    ("header", "decorator"),
    [
        ("from abc import abstractmethod", "abstractmethod"),
        ("import abc", "abc.abstractmethod"),
        ("from functools import cached_property", "cached_property"),
        ("from typing import override", "override"),
        ("from typing_extensions import final", "final"),
    ],
)
def test_marker_decorators_do_not_pin_private_methods(
    tmp_path: Path, header: str, decorator: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/module.py": f"{header}\nclass Service:\n    @{decorator}\n    def _helper(self): pass\n    def api(self): pass\n",
        },
    )
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["order"] == ["api", "_helper"]
    assert finding.expected["fixable"]


def test_unknown_and_shadowed_decorators_still_pin_methods(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/module.py": "from app.hooks import abstractmethod, validator\nclass Service:\n    @validator\n    def _check(self): pass\n    @abstractmethod\n    def _helper(self): pass\n    def api(self): pass\n",
        },
    )
    outcome = check(tmp_path, OPTIONS)
    assert outcome.report.violations == ()
    assert outcome.report.coverage is not None
    reasons = [
        barrier["reason"]
        for item in outcome.report.coverage["ordering"]
        for barrier in item["barriers"]
        if barrier["scope"] != "module"
    ]
    assert reasons == ["unrecognized decorators execute at definition time"] * 2


def test_public_first_retains_a_needed_future_import(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace(
                "project:\n", 'project:\n  python_version: "3.12"\n'
            ).replace(
                "      ordering: {}",
                "      ordering: {}\n      future_annotations: when-needed",
            ),
            "app/module.py": "from __future__ import annotations\nclass Keyboard:\n    def press(self, value: _Stroke): pass\nclass _Stroke: pass\n",
        },
    )
    assert (
        violations(
            tmp_path,
            CheckOptions(
                select=(
                    "typing/redundant-future-annotations",
                    "layout/definition-order",
                )
            ),
        )
        == []
    )


@pytest.mark.parametrize(
    ("config", "source", "count"),
    [
        (FIRST, BELOW, 1),
        (FIRST, ABOVE, 0),
        (CONFIG, BELOW, 0),
        (
            CONFIG.replace("ordering: {}", "ordering: {constants_exempt: true}"),
            BELOW,
            0,
        ),
        (
            CONFIG.replace(
                "ordering: {}",
                "ordering: {constants_exempt: true, constants_first: true}",
            ),
            BELOW,
            1,
        ),
    ],
    ids=["below", "above", "unset", "exempt", "first-over-exempt"],
)
def test_constants_first_requires_module_constants_above_definitions(
    tmp_path: Path, config: str, source: str, count: int
) -> None:
    write_project(tmp_path, {"smelt.yml": config, "app/module.py": source})

    found = violations(tmp_path, OPTIONS)

    assert [finding.expected["order"] for finding in found if finding.expected] == [
        ["_MAX_CHUNK_SIZE", "chunk_size"]
    ] * count


@pytest.mark.parametrize(
    "constant",
    [
        "LIMIT = 3",
        "_LIMIT: int = 3",
        "_CODES = {'a': (1, 2), 'b': [3, None], 'c': {b'x', 1.5}}",
        "_HTTP_2 = True",
        "_PROMPT = 'Answer briefly.'",
    ],
)
def test_literal_constants_rank_first(tmp_path: Path, constant: str) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": FIRST, "app/module.py": f"def api(): pass\n{constant}\n"},
    )

    [finding] = violations(tmp_path, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["order"][-1] == "api"
    assert finding.expected["fixable"]


@pytest.mark.parametrize(
    "source",
    [
        "def api(): pass\n_DEFAULT = build_default()\n",
        "def api(): pass\n_ALIAS = api\n",
        "def api(): pass\n_HANDLERS = {'a': api}\n",
        "def api(): pass\n_limit = 3\n",
        "def api(): pass\n_LIMIT: int\n",
        "def api(): pass\n_LIMIT = _OTHER = 3\n",
        "def api(): pass\n_LIMIT = -1\n",
        "def api(): pass\n_LIMIT = 3\n_LIMIT = 4\n",
        "def api(): pass\n_LIMIT = 3\nif flag:\n    _LIMIT = 4\n",
        "def api():\n    global _LIMIT\n    _LIMIT = 4\n_LIMIT = 3\n",
        "def api(): return _LIMIT\nregister(api)\n_LIMIT = 3\n",
    ],
    ids=[
        "call",
        "name",
        "nested-name",
        "lowercase",
        "declaration",
        "chained",
        "operator",
        "rebound",
        "conditional-rebinding",
        "global",
        "barrier",
    ],
)
def test_other_assignments_keep_their_category(tmp_path: Path, source: str) -> None:
    write_project(tmp_path, {"smelt.yml": FIRST, "app/module.py": source})

    assert [
        finding.expected["order"]
        for finding in violations(tmp_path, OPTIONS)
        if finding.expected
    ] == []


def test_constants_follow_the_module_header_and_keep_their_order(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": FIRST,
            "app/module.py": "from typing import TypeVar\ndef api(): pass\n_SECOND = 2\nT = TypeVar('T')\n__all__ = ['api']\nFIRST = 1\n",
        },
    )

    [finding] = violations(tmp_path, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["order"] == ["__all__", "T", "_SECOND", "FIRST", "api"]


def test_annotation_prerequisites_move_with_a_constant(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": FIRST,
            "app/module.py": "def api(): pass\nclass _Mode: pass\n_DEFAULT: _Mode = None\n",
        },
    )

    [finding] = violations(tmp_path, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["order"] == ["_Mode", "_DEFAULT", "api"]


def test_package_overrides_choose_constants_first(tmp_path: Path) -> None:
    config = (
        FIRST
        + "  legacy:\n    match: app.legacy\n    style:\n      ordering: {constants_exempt: true}\n"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/legacy/__init__.py": BELOW,
            "app/module.py": BELOW,
        },
    )

    assert [v.path for v in violations(tmp_path, OPTIONS)] == ["app/module.py"]


def test_class_attributes_keep_the_class_order(tmp_path: Path) -> None:
    config = FIRST.replace(
        "ordering: {constants_first: true}",
        "ordering: {constants_first: true, class: [init, dunders, public, private, class-attributes]}",
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/module.py": "class Api:\n    def run(self): pass\n    _LIMIT = 3\n",
        },
    )

    assert violations(tmp_path, OPTIONS) == []
