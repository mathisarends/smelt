from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=("modeling/prefer-str-enum-alias",))
CONTRACTS = """
    from typing import Literal

    type ExportState = Literal["queued", "running", "finished", "failed"]
    """
WORKER = """
    from dataclasses import dataclass

    from app.contracts import ExportState


    @dataclass(frozen=True, slots=True)
    class Export:
        state: ExportState = "queued"
    """
COMPARING_WORKER = (
    WORKER
    + """
    def waiting(state: ExportState) -> bool:
        return state == "running"
    """
)
EVENTS = """
    from dataclasses import dataclass


    @dataclass(frozen=True, slots=True)
    class ExportChanged:
        state: str
    """
DISPLAY = """
    from app.contracts import ExportState


    def is_ready(state: ExportState) -> bool:
        return state == "finished"
    """


def _project(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/contracts.py": CONTRACTS,
            "app/worker.py": WORKER,
            "app/events.py": EVENTS,
            "app/display.py": DISPLAY,
        }
        | (files or {}),
    )


def test_reports_an_alias_that_two_modules_use_as_a_type(tmp_path: Path) -> None:
    root = _project(tmp_path)
    before = (root / "app/contracts.py").read_bytes()

    [finding] = violations(root, OPTIONS)

    assert finding.code == "modeling/prefer-str-enum-alias"
    assert (finding.path, finding.line, finding.column) == ("app/contracts.py", 3, 1)
    assert (finding.end_line, finding.end_column) == (3, 70)
    assert finding.source_module == "app.contracts"
    assert finding.message == (
        "ExportState declares 4 string values. app.worker supplies a raw value and app.display compares one."
    )
    assert finding.expected is not None
    assert finding.expected["alias"] == "ExportState"
    assert finding.expected["defaults"] == ["queued"]
    assert finding.expected["producer"] == "app.worker"
    assert finding.expected["consumer"] == "app.display"
    assert finding.expected["compared"] == ["finished"]
    assert finding.expected["values"] == ["queued", "running", "finished", "failed"]
    assert finding.expected["modules"] == ["app.display", "app.worker"]
    assert finding.expected["uses"] == [
        {"path": "app/display.py", "line": 4, "column": 21},
        {"path": "app/worker.py", "line": 8, "column": 12},
    ]
    assert finding.expected["uses_truncated"] is False
    assert finding.expected["automatic_rewrite"] is False
    assert finding.hint is not None
    assert "StrEnum" in finding.hint
    assert (root / "app/contracts.py").read_bytes() == before


@pytest.mark.parametrize(
    "contracts",
    [
        'from typing import Literal, TypeAlias\nExportState: TypeAlias = Literal["a", "b", "c"]',
        'from typing import Literal\nExportState = Literal["a", "b", "c"]',
        'import typing\nExportState: typing.TypeAlias = typing.Literal["a", "b", "c"]',
        'from typing_extensions import Literal\ntype ExportState = Literal["a", "b", "c"]',
        'from typing import Literal\ntype ExportState = Literal[Literal["a", "b"], "c"]',
        'from typing import Literal\ntype ExportState = Literal["a", "b", "c", "a"]',
    ],
)
def test_supported_alias_definitions(tmp_path: Path, contracts: str) -> None:
    root = _project(
        tmp_path,
        {
            "app/contracts.py": contracts,
            "app/display.py": DISPLAY.replace("finished", "b"),
            "app/worker.py": WORKER.replace("queued", "a"),
        },
    )

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["values"] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "display",
    [
        pytest.param(
            'from app.contracts import ExportState\ndef f(state: "ExportState") -> None: ...',
            id="forward-reference",
        ),
        pytest.param(
            "from app.contracts import ExportState\ndef f(state: ExportState | None) -> None: ...",
            id="optional-union",
        ),
        pytest.param(
            "from app.contracts import ExportState\ndef f() -> list[ExportState]: ...",
            id="return-container",
        ),
        pytest.param(
            "from typing import Optional\nfrom app.contracts import ExportState\nstate: Optional[ExportState] = None",
            id="optional-annotation",
        ),
        pytest.param(
            'from typing import Annotated\nfrom app.contracts import ExportState\nstate: Annotated[ExportState, "meta"]',
            id="annotated",
        ),
        pytest.param(
            "from app import contracts\ndef f(*states: contracts.ExportState) -> None: ...",
            id="module-varargs",
        ),
        pytest.param(
            "import app.contracts\ndef f(**states: app.contracts.ExportState) -> None: ...",
            id="qualified-kwargs",
        ),
        pytest.param(
            "from app.contracts import ExportState as State\ndef f(state: State) -> None: ...",
            id="imported-alias",
        ),
        pytest.param(
            "from app.contracts import ExportState\ntype MaybeState = ExportState | None",
            id="type-statement",
        ),
        pytest.param(
            "from typing import TypeAlias\nfrom app.contracts import ExportState\nStates: TypeAlias = list[ExportState]",
            id="explicit-type-alias",
        ),
        pytest.param(
            "from collections.abc import Callable\nfrom app.contracts import ExportState\ndef f(show: Callable[[ExportState], None]) -> None: ...",
            id="callable-parameter",
        ),
        pytest.param(
            "from app.contracts import ExportState\nclass View:\n    def show(self, state: ExportState) -> None: ...",
            id="method-parameter",
        ),
    ],
)
def test_supported_uses(tmp_path: Path, display: str) -> None:
    root = _project(tmp_path, {"app/extra.py": display})

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["modules"] == ["app.display", "app.extra", "app.worker"]


def test_follows_re_exports(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/__init__.py": "from app.contracts import ExportState as State\n__all__ = ['State']\n",
            "app/display.py": "from app import State\ndef f(state: State) -> bool: return state == 'finished'",
        },
    )

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["modules"] == ["app.display", "app.worker"]


def test_counts_the_defining_module_only_when_it_annotates_with_the_alias(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path, {"app/display.py": "from app.contracts import ExportState\n"}
    )
    assert not violations(root, OPTIONS)
    write_project(
        root,
        {
            "app/contracts.py": CONTRACTS
            + "\n    def ready(state: ExportState) -> bool: return state == 'finished'\n"
        },
    )

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["modules"] == ["app.contracts", "app.worker"]


@pytest.mark.parametrize(
    "display",
    [
        "from app.contracts import ExportState\n__all__ = ['ExportState']",
        "from app.contracts import ExportState\nSTATES = (ExportState,)",
        "from app.contracts import ExportState\ntype JobState = ExportState",
        "from app.contracts import ExportState\nJobState = ExportState",
        "from typing import cast\nfrom app.contracts import ExportState\nstate = cast(ExportState, 'queued')",
        "from app.contracts import *\ndef f(state: ExportState) -> None: ...",
        "from app.contracts import ExportState\nExportState = str\ndef f(state: ExportState) -> None: ...",
        "from app.other import ExportState\ndef f(state: ExportState) -> None: ...",
        "from typing import Literal\ndef f(state: Literal['ExportState']) -> None: ...",
    ],
)
def test_other_references_are_no_type_uses(tmp_path: Path, display: str) -> None:
    root = _project(
        tmp_path,
        {
            "app/display.py": display,
            "app/worker.py": COMPARING_WORKER,
            "app/other.py": "from typing import Literal\nExportState = Literal['x', 'y', 'z']\n",
        },
    )

    assert not violations(root, OPTIONS)


def test_uses_in_tests_do_not_count(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/display.py": "",
            "app/worker.py": COMPARING_WORKER,
            "tests/test_worker.py": DISPLAY,
        },
    )

    assert not violations(root, OPTIONS)


@pytest.mark.parametrize(
    "contracts",
    [
        'from typing import Literal\ntype ExportState = Literal["queued", "running"]',
        'from typing import Literal\ntype ExportState = Literal["queued", "running", None]',
        'from typing import Literal\ntype ExportState = Literal["queued", "running", 3]',
        'from typing import Literal\ntype ExportState = Literal["queued", "running"] | Literal["failed"]',
        'from typing import Annotated, Literal\ntype ExportState = Annotated[Literal["a", "b", "c"], "meta"]',
        'from typing import Literal\ntype ExportState[T] = Literal["a", "b", "c"]',
        'from typing import Literal\nExportState = Literal["a", "b", "c"]\nExportState = Literal["a", "b"]',
        'from typing import Literal\nif True:\n    ExportState = Literal["a", "b", "c"]',
        'from typing import Literal\nclass Box:\n    ExportState = Literal["a", "b", "c"]',
        'from enum import StrEnum\nfrom typing import Literal\nclass Kind(StrEnum):\n    A = "a"\ntype ExportState = Literal[Kind.A, "b", "c"]',
    ],
)
def test_other_aliases_are_not_reported(tmp_path: Path, contracts: str) -> None:
    root = _project(tmp_path, {"app/contracts.py": contracts})

    assert not violations(root, OPTIONS)


def test_an_open_keyboard_shortcut_is_a_valid_neighbor(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/contracts.py": (
                "from typing import Literal\n"
                'type Key = Literal["Enter", "Escape", "Tab"] | str\n'
            ),
            "app/worker.py": "from app.contracts import Key\ndef press(key: Key) -> None: ...\n",
            "app/display.py": "from app.contracts import Key\ndef label(key: Key) -> str: ...\n",
        },
    )

    assert not violations(root, OPTIONS)


def test_aliases_with_the_same_name_are_resolved_separately(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/other.py": CONTRACTS,
            "app/worker.py": COMPARING_WORKER,
            "app/display.py": DISPLAY.replace("app.contracts", "app.other"),
        },
    )

    assert not violations(root, OPTIONS)


def test_leaves_an_exact_enum_match_to_literal_duplicates_enum(tmp_path: Path) -> None:
    states = (
        "from enum import StrEnum\n"
        "class State(StrEnum):\n"
        '    QUEUED = "queued"\n'
        '    RUNNING = "running"\n'
        '    FINISHED = "finished"\n'
        "{extra}"
    )
    root = _project(
        tmp_path, {"app/states.py": states.format(extra='    FAILED = "failed"\n')}
    )
    both = CheckOptions(select=(*OPTIONS.select, "typing/literal-duplicates-enum"))

    assert [item.code for item in violations(root, both)] == [
        "typing/literal-duplicates-enum"
    ]

    write_project(root, {"app/states.py": states.format(extra="")})

    assert [item.code for item in violations(root, both)] == [
        "modeling/prefer-str-enum-alias"
    ]


def test_bounds_the_listed_uses(tmp_path: Path) -> None:
    display = "from app.contracts import ExportState\n" + "\n".join(
        f"def show_{index}(state: ExportState) -> None: ..." for index in range(6)
    )
    root = _project(tmp_path, {"app/extra.py": display})

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert len(finding.expected["uses"]) == 5
    assert [use["path"] for use in finding.expected["uses"][:2]] == [
        "app/display.py",
        "app/worker.py",
    ]
    assert finding.expected["uses_truncated"] is True


@pytest.mark.parametrize(("version", "count"), [("3.10", 0), ("3.11", 1)])
def test_declared_python_minimum(tmp_path: Path, version: str, count: int) -> None:
    config = CONFIG.replace(
        "root_packages: [app]", f"root_packages: [app], python_version: '{version}'"
    )
    root = _project(tmp_path, {"smelt.yml": config})

    found = violations(root, OPTIONS)

    assert len(found) == count


def test_review_is_opt_in_and_suppressible(tmp_path: Path) -> None:
    root = _project(tmp_path)
    assert not violations(root)
    write_project(
        root, {"smelt.yml": CONFIG + "rules: {modeling/prefer-str-enum-alias: on}\n"}
    )
    assert len(violations(root)) == 1
    write_project(
        root,
        {
            "app/contracts.py": CONTRACTS.replace(
                '"failed"]',
                '"failed"]  # smelt: ignore[modeling/prefer-str-enum-alias] -- Vendor status codes.',
            )
        },
    )

    outcome = check(root)

    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1


@pytest.mark.parametrize(
    "body",
    [
        "return True",
        'return state == "queued"',
        'return state == "unrecognized"',
        'return other == "finished"',
        'state = other\n    return state == "finished"',
        'def nested(): return state == "finished"\n    return nested()',
        'return (lambda: state == "finished")()',
    ],
)
def test_requires_distinct_values_and_a_comparison_on_the_typed_parameter(
    tmp_path: Path, body: str
) -> None:
    display = (
        "from app.contracts import ExportState\n"
        f"def ready(state: ExportState, other: str) -> bool:\n    {body}\n"
    )
    root = _project(tmp_path, {"app/display.py": display})
    assert not violations(root, OPTIONS)


def test_two_defaults_do_not_make_a_pass_through_alias_actionable(
    tmp_path: Path,
) -> None:
    display = 'from app.contracts import ExportState\ndef f(state: ExportState = "finished"): ...'
    root = _project(tmp_path, {"app/display.py": display})
    assert not violations(root, OPTIONS)


@pytest.mark.parametrize(
    "annotation", ["list[State]", "State | str", "dict[str, State]"]
)
def test_container_or_open_type_is_not_a_direct_subject(
    tmp_path: Path, annotation: str
) -> None:
    display = (
        "from app.contracts import ExportState as State\n"
        f'def show(v: {annotation}): return v == "finished"'
    )
    root = _project(tmp_path, {"app/display.py": display})
    assert not violations(root, OPTIONS)


@pytest.mark.parametrize(
    "body",
    [
        'return "running" == item or item != "failed"',
        'return item in {"failed", "running"}',
        'return item not in ("running", "failed")',
        'match item:\n        case "running" | "failed": return True',
    ],
)
def test_compares_a_renamed_quoted_alias_without_defaults(
    tmp_path: Path, body: str
) -> None:
    display = (
        "from app.contracts import ExportState as State\n"
        f'def show(item: "State | None"):\n    {body}'
    )
    root = _project(
        tmp_path,
        {
            "app/display.py": display,
            "app/worker.py": "from app.contracts import ExportState\ndef create() -> ExportState: return 'queued'",
        },
    )
    [finding] = violations(root, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["compared"] == ["failed", "running"]
    assert finding.expected["defaults"] == []
    assert finding.expected["returned"] == ["queued"]


def test_typed_default_and_comparison_in_one_function_are_not_independent(
    tmp_path: Path,
) -> None:
    display = DISPLAY.replace("state: ExportState", 'state: ExportState = "running"')
    root = _project(
        tmp_path,
        {"app/display.py": display, "app/worker.py": WORKER.replace(' = "queued"', "")},
    )
    assert not violations(root, OPTIONS)


@pytest.mark.parametrize(
    "producer",
    [
        "def pass_through(state: ExportState) -> ExportState: return state",
        'def producer() -> str: return "queued"',
        'def producer() -> ExportState: return "not_an_alias_value"',
        'def producer() -> list[ExportState]: return ["queued"]',
        'def producer() -> ExportState:\n    def inner(): return "queued"\n    return inner()',
        'def producer(state: ExportState): return state == "queued"',
    ],
)
def test_comparisons_alone_are_not_production(tmp_path: Path, producer: str) -> None:
    display = DISPLAY.replace('state == "finished"', 'state in ("finished", "failed")')
    worker = "from app.contracts import ExportState\n" + producer
    root = _project(tmp_path, {"app/worker.py": worker, "app/display.py": display})
    assert not violations(root, OPTIONS)


def test_does_not_count_a_producer_in_tests(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/worker.py": WORKER.replace(' = "queued"', ""),
            "app/display.py": DISPLAY.replace(
                'state == "finished"', 'state in ("finished", "failed")'
            ),
            "tests/test_worker.py": WORKER,
        },
    )
    assert not violations(root, OPTIONS)


def test_typed_parameter_default_in_another_module_produces_a_value(
    tmp_path: Path,
) -> None:
    worker = "from app.contracts import ExportState\ndef emit(state: ExportState = 'running'): ..."
    root = _project(tmp_path, {"app/worker.py": worker})
    [finding] = violations(root, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["defaults"] == ["running"]


def test_lists_the_pair_first_even_when_other_annotations_fill_the_limit(
    tmp_path: Path,
) -> None:
    files = {
        "app/aaa.py": "from app.contracts import ExportState\ndef emit() -> 'ExportState | None': return 'queued'",
        "app/worker.py": "",
        "app/bbb.py": "from app.contracts import ExportState\n"
        + "\n".join(f"state{i}: ExportState" for i in range(6)),
    }
    [finding] = violations(_project(tmp_path, files), OPTIONS)
    assert finding.expected is not None
    assert finding.expected["uses_truncated"]
    assert finding.expected["consumer"] == "app.display"
    assert finding.expected["producer"] == "app.aaa"
    assert [site["path"] for site in finding.expected["uses"][:2]] == [
        "app/display.py",
        "app/aaa.py",
    ]


@pytest.mark.parametrize(
    "body",
    [
        'if state not in {"queued", "running", "finished", "failed"}:\n        raise ValueError(state)',
        'return state in ("failed", "finished", "running", "queued", "failed")',
        'return state not in ["failed", "queued", "running", "finished"]',
        'match state:\n        case "queued" | "running" | "finished" | "failed": return True',
        'return state in {"finished", "unknown"}',
        'return state in ("finished", other)',
    ],
)
def test_validation_does_not_distinguish_alias_values(
    tmp_path: Path, body: str
) -> None:
    display = (
        "from app.contracts import ExportState\n"
        f"def validate(state: ExportState, other: str):\n    {body}\n"
    )
    assert not violations(_project(tmp_path, {"app/display.py": display}), OPTIONS)


def test_validation_does_not_hide_a_separate_decision(tmp_path: Path) -> None:
    display = """
        from app.contracts import ExportState

        def ready(state: ExportState) -> bool:
            if state not in {"queued", "running", "finished", "failed"}:
                raise ValueError(state)
            return state == "finished"
    """
    [finding] = violations(_project(tmp_path, {"app/display.py": display}), OPTIONS)
    assert finding.expected is not None
    assert finding.expected["compared"] == ["finished"]


def test_separate_cases_can_cover_the_alias(tmp_path: Path) -> None:
    display = """
        from app.contracts import ExportState

        def ready(state: ExportState) -> bool:
            match state:
                case "queued" | "running":
                    return False
                case "finished" | "failed":
                    return True
    """
    [finding] = violations(_project(tmp_path, {"app/display.py": display}), OPTIONS)
    assert finding.expected is not None
    assert finding.expected["compared"] == ["failed", "finished", "queued", "running"]


def test_shared_alias_has_one_recommendation_when_its_literal_repeats(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        {
            "app/contracts.py": CONTRACTS
            + """
    type Extra = Literal["failed", "finished", "running", "queued"]
    """
        },
    )
    options = CheckOptions(select=(*OPTIONS.select, "typing/duplicate-literal-type"))
    assert [item.code for item in violations(root, options)] == [
        "modeling/prefer-str-enum-alias"
    ]
