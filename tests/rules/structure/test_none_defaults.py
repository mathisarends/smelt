from pathlib import Path

import pytest

from smelt.diagnostics.debt import Debt, DebtEntry, fingerprint
from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, violations, write_project

CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(select=("idioms/fallback-on-falsy-value",))


def test_optional_debt_does_not_hide_a_new_function_after_an_old_one_is_fixed(
    tmp_path: Path,
) -> None:
    before = (
        "def upload(content_type: str | None = None):\n    return content_type or 'default'\n"
        "def download(content_type: str | None = None):\n    return content_type or 'default'\n"
    )
    root = _project(tmp_path, before, CONFIG + "debt: debt.json\n")
    options = OPTIONS
    original = check(root, options)
    debt = Debt.from_violations(original.unfiltered, snippet_reader(original.context))
    debt.write(root / "debt.json")
    assert len({entry.fingerprint for entry in debt.entries}) == 2
    assert check(root, options).report.violations == ()
    write_project(root, {"app/service.py": "\n\n" + before})
    assert check(root, options).report.violations == ()
    write_project(
        root,
        {
            "app/service.py": "def upload(content_type: str | None = None):\n    return content_type or 'default'\n"
            "def download(content_type: str | None = None):\n    return content_type if content_type is not None else 'default'\n"
            "def new_operation(content_type: str | None = None):\n    return content_type or 'default'\n"
        },
    )
    changed = check(root, options)
    assert len(changed.report.violations) == 1
    assert changed.report.violations[0].expected is not None
    assert changed.report.violations[0].expected["scope"] == "new_operation"
    assert changed.report.in_debt == 1
    assert len(changed.resolved_debt) == 1
    assert changed.resolved_debt[0].scope == "download"


def test_unscoped_optional_debt_requires_review_instead_of_hiding_a_function(
    tmp_path: Path,
) -> None:
    source = "def create(value: int | None = None):\n    return value or 7\n"
    root = _project(tmp_path, source, CONFIG + "debt: debt.json\n")
    [finding] = violations(root, OPTIONS)
    old_key = fingerprint(finding, "    return value or 7", legacy=True)
    path = root / "debt.json"
    entry = DebtEntry(old_key, finding.code, finding.path, finding.message)
    Debt((entry,)).write(path)
    current = check(root, OPTIONS)
    assert [item.code for item in current.report.violations] == [
        "idioms/fallback-on-falsy-value"
    ]
    assert current.report.in_debt == 0
    assert len(current.resolved_debt) == 1


def test_optional_scopes_distinguish_same_named_methods_and_nested_functions(
    tmp_path: Path,
) -> None:
    source = (
        "class First:\n    def create(self, value: int | None = None):\n        return value or 7\n"
        "class Second:\n    async def create(self, value: int | None = None):\n        return value or 7\n"
        "def outer():\n    def create(value: int | None = None):\n        return value or 7\n"
    )
    root = _project(tmp_path, source)
    outcome = check(root, OPTIONS)
    assert {item.expected["scope"] for item in outcome.unfiltered if item.expected} == {
        "First.create",
        "Second.create",
        "outer.create",
    }
    debt = Debt.from_violations(outcome.unfiltered, snippet_reader(outcome.context))
    assert len({entry.fingerprint for entry in debt.entries}) == 3


def _project(tmp_path: Path, source: str, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/service.py": source,
        },
    )


@pytest.mark.parametrize(
    "annotation",
    [
        "Options | None",
        "None | Options",
        "int | str | None",
        '"Options | None"',
        "Optional[Options]",
        "typing.Optional[Options]",
        "Union[Options, None]",
        "Annotated[Options | None, 'metadata']",
    ],
)
def test_optional_annotations_report_the_defaulting_expression(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        f"from typing import Optional, Optional as Maybe, Union, Annotated\nimport typing\ndef create(options: {annotation} = None):\n    return options or Options()\n",
    )

    found = violations(root, OPTIONS)

    assert len(found) == 1
    finding = found[0]
    assert (finding.code, finding.path, finding.line, finding.column) == (
        "idioms/fallback-on-falsy-value",
        "app/service.py",
        4,
        12,
    )
    assert finding.expected == {
        "parameter": "options",
        "scope": "create",
        "fix_safety": "unsafe",
    }


def test_flags_a_positional_only_parameter(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "async def create(options: Options | None = None, /):\n"
        "    return options or Options()\n",
    )

    assert len(violations(root, OPTIONS)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "def create(options=None):\n    return options or Options()",
        "def create(options: Options = None):\n    return options or Options()",
        "def create(options: list[int | None] = None):\n    return options or Options()",
        "def create(options: Options | None = DEFAULT):\n    return options or Options()",
        "def create(options: Options | None):\n    return options or Options()",
        "def create(options: Options | None = None):\n    return options if options is not None else Options()",
        "def create(options: Options | None = None):\n    if options or ready():\n        pass",
        "def create(options: Options | None = None):\n    assert options or ready()",
        "def create(options: Options | None = None):\n    return not (options or ready())",
        "def create(options: Options | None = None):\n    return [x for x in items if options or ready()]",
        "def create(options: Options | None = None):\n    return options or other or Options()",
        "def create(options: Options | None = None):\n    def nested():\n        return options or Options()\n    return nested",
        "def create(options: Options | None = None):\n    return lambda: options or Options()",
    ],
)
def test_valid_neighbors_and_uncertain_cases_are_left_alone(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    "binding",
    [
        "options = other",
        "options += other",
        "import options",
        "import other as options",
        "def options(): pass",
        "class options: pass",
        "try:\n        work()\n    except Error as options:\n        pass",
        "match item:\n        case {'options': options}: pass",
    ],
)
def test_rebound_parameters_are_skipped(tmp_path: Path, binding: str) -> None:
    if ":=" in binding:
        binding = f"({binding})"
    root = _project(
        tmp_path,
        f"def create(options: Options | None = None):\n    {binding}\n    return options or Options()\n",
    )
    assert violations(root, OPTIONS) == []


def test_nested_function_uses_its_own_parameter_scope(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def create(options: Options | None = None):\n    def nested(options):\n        options = other\n        return options or Options()\n    return options or Options()\n",
    )
    assert [v.line for v in violations(root, OPTIONS)] == [5]


def test_constructor_assignment_from_the_reported_example(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "class FileSystem:\n    def __init__(self, options: FileSystemOptions | None = None, *, download_directory: str | None = None):\n        self._options = options or FileSystemOptions()\n",
    )
    assert [(v.line, v.expected) for v in violations(root, OPTIONS)] == [
        (
            3,
            {
                "parameter": "options",
                "scope": "FileSystem.__init__",
                "fix_safety": "unsafe",
            },
        ),
    ]


def test_rule_is_opt_in_and_can_be_disabled_for_a_package(tmp_path: Path) -> None:
    source = (
        "def create(options: Options | None = None):\n    return options or Options()\n"
    )
    root = _project(tmp_path, source)
    assert violations(root) == []
    write_project(
        root,
        {
            "smelt.yml": CONFIG
            + "rules: {idioms/fallback-on-falsy-value: warning}\noverrides:\n  exception:\n    match: app\n    rules: {idioms/fallback-on-falsy-value: off}\n"
        },
    )
    assert violations(root, OPTIONS) == []


def test_rule_name_selection_and_configuration_enable_the_review(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "def create(options: Options | None = None):\n    return options or Options()\n",
        CONFIG + "rules: {idioms/fallback-on-falsy-value: warning}\n",
    )
    assert [v.code for v in violations(root)] == ["idioms/fallback-on-falsy-value"]
    assert (
        len(violations(root, CheckOptions(select=("idioms/fallback-on-falsy-value",))))
        == 1
    )


@pytest.mark.parametrize(
    ("annotation", "fallback", "suggestion"),
    [
        ("list[str] | None", "[]", "Use an empty default"),
        ("dict[str, str] | None", "{}", "Use an empty default"),
        ("list[str] | None", "['id']", "Use an explicit is not None"),
        ("str | None", "''", "Use an explicit is not None"),
    ],
)
def test_the_hint_offers_an_empty_default_for_an_empty_collection(
    tmp_path: Path, annotation: str, fallback: str, suggestion: str
) -> None:
    source = (
        f"def create(value: {annotation} = None):\n    return value or {fallback}\n"
    )

    [finding] = violations(_project(tmp_path, source, CONFIG), OPTIONS)

    assert finding.hint is not None
    assert finding.hint.startswith(suggestion)
