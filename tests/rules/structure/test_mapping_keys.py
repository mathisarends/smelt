from pathlib import Path

import pytest

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

_RULE = "typing/prefer-named-mapping-key"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
_PRODUCER = """\
    from app.domain import RunSummary

    def load_summaries() -> dict[str, RunSummary]: ...
    """
_CONSUMER = """\
    from collections.abc import Mapping
    from app.domain import RunSummary

    class Report:
        summaries: Mapping[str, RunSummary]
    """


def _project(root: Path, third: str, **modules: str) -> Path:
    """A project with two modules that key RunSummary by str, and a third one."""
    files = {
        "smelt.yml": _CONFIG,
        "app/__init__.py": "",
        "app/domain.py": "class RunSummary: ...\n",
        "app/processing.py": third,
        "app/report.py": _CONSUMER,
        "app/storage.py": _PRODUCER,
    }
    files.update({f"app/{name}.py": source for name, source in modules.items()})
    return write_project(root, files)


def test_mappings_in_three_modules_are_reported_once_with_each_location(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from collections.abc import Mapping
        from app.domain import RunSummary

        async def process(
            *, known: Mapping[str, RunSummary] | None = None
        ) -> dict[str, RunSummary]: ...
        """,
    )

    [found] = violations(root, _SELECTED)

    assert found.severity is Severity.HINT
    assert found.message == "4 mappings of RunSummary use str keys across 3 modules"
    assert (found.path, found.line, found.column) == ("app/processing.py", 5, 15)
    assert found.expected == {
        "value": "app.domain.RunSummary",
        "module_count": 3,
        "locations": [
            {
                "path": "app/processing.py",
                "line": 5,
                "column": 15,
                "annotation": "Mapping[str, RunSummary] | None",
            },
            {
                "path": "app/processing.py",
                "line": 6,
                "column": 6,
                "annotation": "dict[str, RunSummary]",
            },
            {
                "path": "app/report.py",
                "line": 5,
                "column": 16,
                "annotation": "Mapping[str, RunSummary]",
            },
            {
                "path": "app/storage.py",
                "line": 3,
                "column": 25,
                "annotation": "dict[str, RunSummary]",
            },
        ],
        "automatic_rewrite": False,
    }


@pytest.mark.parametrize(
    ("imports", "annotation"),
    [
        ("from app.domain import RunSummary as Run", "dict[str, Run]"),
        ("from .domain import RunSummary", "dict[str, RunSummary]"),
        ("from app import domain", "dict[str, domain.RunSummary]"),
        ("from app.public import RunSummary", "dict[str, RunSummary]"),
        ("from app.public import Summary", "dict[str, Summary]"),
        ("import typing as t\nimport app.domain", "t.Dict[str, app.domain.RunSummary]"),
        (
            "from typing import MutableMapping as M\nfrom app.domain import RunSummary",
            "M[str, RunSummary]",
        ),
        (
            "from typing import Optional\nfrom app.domain import RunSummary",
            "Optional[dict[str, RunSummary]]",
        ),
        (
            "from typing import Annotated\nfrom app.domain import RunSummary",
            "Annotated[dict[str, RunSummary], 'by run']",
        ),
        ("from app.domain import RunSummary", '"dict[str, RunSummary] | None"'),
        ("from app.domain import RunSummary", 'dict[str, "RunSummary"]'),
    ],
)
def test_every_spelling_of_one_class_joins_its_group(
    tmp_path: Path, imports: str, annotation: str
) -> None:
    root = _project(
        tmp_path,
        f"{imports}\n\ndef process(known: {annotation}) -> None: ...\n",
        public="from app.domain import RunSummary\n\ntype Summary = RunSummary\n",
    )

    [found] = violations(root, _SELECTED)

    assert found.message == "3 mappings of RunSummary use str keys across 3 modules"


def test_two_modules_are_not_enough(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def process() -> None: ...\n",
        report="""\
        from app.domain import RunSummary

        class Report:
            current: dict[str, RunSummary]
            previous: dict[str, RunSummary]
        """,
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "key",
    [
        "type RunId = str",
        "from typing import TypeAlias\nRunId: TypeAlias = str",
        "RunId = str",
        "from typing import NewType\nRunId = NewType('RunId', str)",
    ],
)
def test_a_named_key_is_quiet(tmp_path: Path, key: str) -> None:
    root = _project(
        tmp_path,
        """\
        from app.domain import RunSummary
        from app.keys import RunId

        def process(known: dict[RunId, RunSummary]) -> None: ...
        """,
        keys=f"{key}\n",
    )

    assert violations(root, _SELECTED) == []


def test_classes_that_only_share_a_name_stay_apart(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        class RunSummary: ...

        def process(known: dict[str, RunSummary]) -> None: ...
        """,
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "use",
    [
        "def process() -> None:\n    known: dict[str, RunSummary] = {}",
        "class Cache:\n    def __init__(self) -> None:\n"
        "        self.known: dict[str, RunSummary] = {}",
        "class Cache:\n    known: ClassVar[dict[str, RunSummary]] = {}",
        "def process(known: dict[int, RunSummary]) -> None: ...",
        "def process(known: dict[str, list[RunSummary]]) -> None: ...",
        "def process(known: list[dict[str, RunSummary]]) -> None: ...",
        "type Summaries = dict[str, RunSummary]\n\n"
        "def process(known: Summaries) -> None: ...",
    ],
)
def test_other_uses_of_the_class_do_not_count(tmp_path: Path, use: str) -> None:
    root = _project(
        tmp_path,
        f"from typing import ClassVar\nfrom app.domain import RunSummary\n\n{use}\n",
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize("value", ["int", "Any", "JsonValue", "Remote", "Payload"])
def test_values_that_are_no_project_class_are_quiet(tmp_path: Path, value: str) -> None:
    source = (
        "from typing import Any\nfrom library import Remote\n"
        "from pydantic import JsonValue\n\ntype Payload = dict[str, Any]\n\n"
        f"def process(known: dict[str, {value}]) -> None: ...\n"
    )
    root = _project(tmp_path, source, report=source, storage=source)

    assert violations(root, _SELECTED) == []


def test_tests_and_other_root_packages_do_not_count(tmp_path: Path) -> None:
    root = _project(tmp_path, "")
    write_project(
        root,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app, tool], test_roots: [tests]}\n",
            "tool/__init__.py": _PRODUCER,
            "tests/test_storage.py": _PRODUCER,
        },
    )

    assert violations(root, _SELECTED) == []


def test_separate_indexes_of_one_class_are_reported_for_review(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from app.domain import RunSummary

        def by_job_name() -> dict[str, RunSummary]: ...
        """,
    )

    [found] = violations(root, _SELECTED)

    assert found.hint is not None
    assert "If the mappings share one key" in found.hint
    assert "separate aliases" in found.hint
