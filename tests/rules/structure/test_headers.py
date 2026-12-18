from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.engine.check import CheckOptions
from smelt.engine.fixes import apply_fixes
from smelt.engine.guide import build_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from tests.helpers import check, codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

OPTIONS = CheckOptions(
    select=(
        "layout/module-docstring-convention",
        "typing/forbidden-future-annotations",
        "typing/redundant-future-annotations",
    )
)
_LOGGER_OPTIONS = CheckOptions(select=("layout/misplaced-module-logger",))
_LOGGER_CONFIG = "version: 3\nproject: {root_packages: [app], test_roots: [tests]}\n"


def test_module_logger_after_constants_is_reported_when_enabled(tmp_path: Path) -> None:
    source = (
        '"""Preview frames."""\n'
        "from __future__ import annotations\n"
        "import logging\n"
        "from .state import Session\n\n"
        "_FRAME_RETRY_DELAY_SECONDS = 0.05\n"
        "_logger = logging.getLogger(__name__)\n"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": _LOGGER_CONFIG,
            "app/frames.py": source,
            "app/state.py": "class Session: pass\n",
            "tests/test_frames.py": source,
        },
    )
    assert violations(tmp_path) == []

    write_project(
        tmp_path,
        {
            "smelt.yml": _LOGGER_CONFIG
            + "rules: {layout/misplaced-module-logger: warning}\n"
        },
    )
    [finding] = violations(tmp_path)

    assert (finding.code, finding.path, finding.line) == (
        "layout/misplaced-module-logger",
        "app/frames.py",
        7,
    )
    assert finding.column == 1
    assert finding.expected == {"logger": "_logger", "placement": "after-imports"}
    assert finding.severity.value == "warning"
    assert (tmp_path / "app/frames.py").read_text(encoding="utf-8") == source


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        (
            "import logging as log\n"
            "_logger = log.getLogger(__name__)\n"
            "from .state import Session\n"
            "_TIMEOUT = 5\n",
            [2],
        ),
        (
            "from logging import Logger, getLogger as get_logger\n"
            "_TIMEOUT = 5\n"
            "logger: Logger = get_logger(name=__name__)\n",
            [3],
        ),
        (
            "import logging\n"
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n    from .state import Session\n"
            "try:\n    import fast_codec\nexcept ImportError:\n    pass\n\n"
            "# The module logger.\n"
            "_logger = logging.getLogger(__name__)\n"
            "logger: logging.Logger = logging.getLogger(__name__)\n"
            "_TIMEOUT = 5\n",
            [],
        ),
        (
            "import logging\n"
            "_logger = logging.getLogger(__name__)\n"
            "_TIMEOUT = 5\n"
            "secondary_logger = logging.getLogger(__name__)\n",
            [4],
        ),
        (
            "import logging\n"
            "_TIMEOUT = 5\n"
            "logger = logging.getLogger('workers')\n"
            "if enabled:\n    logger = logging.getLogger(__name__)\n"
            "def get_logger():\n    local = logging.getLogger(__name__)\n"
            "class Worker:\n    local = logging.getLogger(__name__)\n",
            [],
        ),
        (
            "import logging\nlogging = factory()\nlogger = logging.getLogger(__name__)\n",
            [],
        ),
        (
            "from . import logging\n_TIMEOUT = 5\nlogger = logging.getLogger(__name__)\n",
            [],
        ),
        ("import logging\n_TIMEOUT = 5\n", []),
    ],
)
def test_module_logger_order_respects_imports_and_known_bindings(
    tmp_path: Path, source: str, lines: list[int]
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": _LOGGER_CONFIG, "app/frames.py": source},
    )

    assert codes_at(violations(tmp_path, _LOGGER_OPTIONS)) == [
        ("layout/misplaced-module-logger", "app/frames.py", line) for line in lines
    ]


_NAME = "layout/module-logger-name-convention"
_PLACEMENT = "layout/misplaced-module-logger"
_NAMED_CONFIG = _LOGGER_CONFIG + "style: {module_logger_name: logger}\n"


def test_module_logger_name_is_reported_once_at_its_binding(tmp_path: Path) -> None:
    source = (
        "import logging\n\n"
        "_logger = logging.getLogger(__name__)\n\n\n"
        "def refresh() -> None:\n"
        '    _logger.info("Refreshing the catalog")\n'
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": _NAMED_CONFIG,
            "app/catalog.py": source,
            "tests/test_catalog.py": source,
        },
    )

    [finding] = violations(tmp_path)

    assert (finding.code, finding.path, finding.line, finding.column) == (
        _NAME,
        "app/catalog.py",
        3,
        1,
    )
    assert (finding.end_line, finding.end_column) == (3, 8)
    assert finding.severity.value == "error"
    assert finding.message == "module logger is named _logger instead of logger"
    assert finding.expected == {
        "name": "_logger",
        "module_logger_name": "logger",
        "contract": "style",
        "existing_binding": False,
        "automatic_rename": False,
    }
    assert finding.hint == (
        "Rename _logger to logger and update its references; the logger name "
        "stays __name__."
    )
    assert finding.fix is None


def test_module_logger_name_stays_unchecked_until_it_is_configured(
    tmp_path: Path,
) -> None:
    source = "import logging\n\n_logger = logging.getLogger(__name__)\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": _LOGGER_CONFIG + f"rules: {{{_PLACEMENT}: warning}}\n",
            "app/catalog.py": source,
        },
    )
    assert violations(tmp_path) == []

    write_project(
        tmp_path, {"smelt.yml": _LOGGER_CONFIG + f"rules: {{{_NAME}: error}}\n"}
    )
    with pytest.raises(ConfigError, match="module_logger_name"):
        violations(tmp_path)


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        ("import logging as log\n_logger = log.getLogger(__name__)\n", [2]),
        (
            "from logging import Logger, getLogger as get_logger\n"
            "log: Logger = get_logger(name=__name__)\n",
            [2],
        ),
        (
            "import logging\n"
            "log = logging.getLogger(__name__)\n"
            "_logger = logging.getLogger(__name__)\n",
            [2, 3],
        ),
        ("import logging\nlogger = logging.getLogger(__name__)\n", []),
        ("import logging\n_audit = logging.getLogger('audit')\n", []),
        ("import structlog\n_logger = structlog.get_logger(__name__)\n", []),
        ("from app.logs import get_logger\n_logger = get_logger(__name__)\n", []),
        (
            "import logging\n"
            "def build():\n    _logger = logging.getLogger(__name__)\n"
            "class Worker:\n    _logger = logging.getLogger(__name__)\n",
            [],
        ),
        (
            "import logging\nlogging = factory()\n"
            "_logger = logging.getLogger(__name__)\n",
            [],
        ),
        (
            "import logging\n"
            "if enabled:\n    _logger = logging.getLogger(__name__)\n"
            "try:\n    log = logging.getLogger(__name__)\nexcept OSError:\n    pass\n",
            [],
        ),
        ("from . import logging\n_logger = logging.getLogger(__name__)\n", []),
        ("from logging import *\n_logger = getLogger(__name__)\n", []),
        ("_logger = getLogger(__name__)\n", []),
        ("import logging\n_logger = make_logger(logging.INFO)\n", []),
        ("_logger = None\n", []),
        (
            "import logging\n"
            "_logger = logging.getLogger(__name__)\n"
            "_logger = _logger.getChild('jobs')\n",
            [],
        ),
    ],
)
def test_module_logger_name_needs_a_resolved_module_level_binding(
    tmp_path: Path, source: str, lines: list[int]
) -> None:
    write_project(tmp_path, {"smelt.yml": _NAMED_CONFIG, "app/frames.py": source})

    assert codes_at(violations(tmp_path)) == [
        (_NAME, "app/frames.py", line) for line in lines
    ]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            "import logging\nlogger = logging.getLogger(__name__)\n_TIMEOUT = 5\n",
            set(),
        ),
        (
            "import logging\n_TIMEOUT = 5\nlogger = logging.getLogger(__name__)\n",
            {_PLACEMENT},
        ),
        (
            "import logging\n_logger = logging.getLogger(__name__)\n_TIMEOUT = 5\n",
            {_NAME},
        ),
        (
            "import logging\n_TIMEOUT = 5\n_logger = logging.getLogger(__name__)\n",
            {_PLACEMENT, _NAME},
        ),
    ],
)
def test_module_logger_name_and_placement_are_checked_independently(
    tmp_path: Path, source: str, found: set[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _NAMED_CONFIG + f"rules: {{{_PLACEMENT}: warning}}\n",
            "app/frames.py": source,
        },
    )

    assert {v.code for v in violations(tmp_path)} == found


def test_the_placement_fix_moves_the_logger_without_renaming_it(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _NAMED_CONFIG + f"rules: {{{_PLACEMENT}: warning}}\n",
            "app/frames.py": (
                "import logging\n\n_TIMEOUT = 5\n"
                "_logger = logging.getLogger(__name__)\n"
            ),
        },
    )

    _, report = apply_fixes(check(tmp_path), lambda: check(tmp_path), unsafe=True)

    assert report.applied == 1
    assert (tmp_path / "app/frames.py").read_text(encoding="utf-8") == (
        "import logging\n\n_logger = logging.getLogger(__name__)\n\n_TIMEOUT = 5\n"
    )
    assert codes_at(violations(tmp_path)) == [(_NAME, "app/frames.py", 3)]


def test_package_override_sets_another_logger_name(tmp_path: Path) -> None:
    files = {
        "app/__init__.py": "",
        "app/jobs.py": "import logging\n_logger = logging.getLogger(__name__)\n",
        "app/legacy/__init__.py": "",
        "app/legacy/jobs.py": "import logging\n_logger = logging.getLogger(__name__)\n",
        "app/legacy/tasks.py": "import logging\nlogger = logging.getLogger(__name__)\n",
    }
    override = (
        "overrides:\n  legacy:\n    match: app.legacy\n"
        "    style: {module_logger_name: _logger}\n"
    )
    write_project(tmp_path, {"smelt.yml": _NAMED_CONFIG + override, **files})

    found = violations(tmp_path)
    assert [
        (v.path, (v.expected or {})["name"], (v.expected or {})["module_logger_name"])
        for v in found
    ] == [
        ("app/jobs.py", "_logger", "logger"),
        ("app/legacy/tasks.py", "logger", "_logger"),
    ]
    assert (found[1].expected or {})["contract"] == "legacy"

    write_project(tmp_path, {"smelt.yml": _LOGGER_CONFIG + override})
    assert codes_at(violations(tmp_path)) == [(_NAME, "app/legacy/tasks.py", 2)]


@pytest.mark.parametrize(
    ("source", "hint"),
    [
        (
            "import logging\n\nfrom app.audit import logger\n\n"
            "_logger = logging.getLogger(__name__)\n",
            "logger is already bound in this module; rename that binding first, "
            "then rename _logger to logger and update its references.",
        ),
        (
            "import logging\n\nlogger = logging.getLogger(__name__)\n"
            "_logger = logging.getLogger(__name__)\n",
            "logger already holds this module's logger; use it in place of "
            "_logger and delete this binding.",
        ),
    ],
)
def test_module_logger_name_explains_a_collision(
    tmp_path: Path, source: str, hint: str
) -> None:
    write_project(tmp_path, {"smelt.yml": _NAMED_CONFIG, "app/frames.py": source})

    [finding] = violations(tmp_path)

    assert finding.hint == hint
    assert finding.expected is not None
    assert finding.expected["name"] == "_logger"
    assert finding.expected["existing_binding"] is True


@pytest.mark.parametrize(
    "name", ["", "log-ger", "app.logger", "2logger", "class", " logger"]
)
def test_module_logger_name_must_be_a_python_identifier(
    tmp_path: Path, name: str
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": _LOGGER_CONFIG + f"style: {{module_logger_name: '{name}'}}\n"},
    )

    with pytest.raises(
        ConfigError, match="module_logger_name must be a Python identifier"
    ):
        load_config(tmp_path / "smelt.yml")


@pytest.mark.parametrize(
    ("style", "found"),
    [
        ("", {"visibility/prefer-private-symbol"}),
        ("style: {module_logger_name: LOGGER}\n", set()),
        ("style: {module_logger_name: logger}\n", {_NAME}),
    ],
)
def test_a_configured_logger_name_settles_its_visibility(
    tmp_path: Path, style: str, found: set[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _LOGGER_CONFIG
            + style
            + "rules: {visibility/prefer-private-symbol: warning}\n",
            "app/__init__.py": "",
            "app/catalog.py": (
                "import logging\n\n"
                "LOGGER = logging.getLogger(__name__)\n\n\n"
                "def refresh() -> None:\n"
                '    LOGGER.info("Refreshing the catalog")\n'
            ),
            "app/caller.py": "from app.catalog import refresh\n\nrefresh()\n",
        },
    )

    assert {v.code for v in violations(tmp_path)} == found


@pytest.mark.parametrize(
    ("path", "instruction"),
    [
        (
            "app/jobs.py",
            "Name the module logger logger: logger = logging.getLogger(__name__)",
        ),
        (
            "app/legacy/jobs.py",
            "Name the module logger _logger: _logger = logging.getLogger(__name__)",
        ),
    ],
)
def test_the_guide_names_the_configured_module_logger(
    tmp_path: Path, path: str, instruction: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _NAMED_CONFIG
            + "overrides:\n  legacy:\n    match: app.legacy\n"
            "    style: {module_logger_name: _logger}\n",
            "app/__init__.py": "",
            "app/legacy/__init__.py": "",
        },
    )
    loaded = load_config(tmp_path / "smelt.yml")
    ctx = project_context(loaded)

    guide = build_guide(ctx, resolve_guide_target(ctx, path), loaded)

    instructions = {entry.code: entry.instruction for entry in guide.entries}
    assert instructions[_NAME] == instruction


def _project(
    tmp_path: Path,
    source: str,
    *,
    policy: str,
    version: str | None = None,
    extra: str = "",
) -> None:
    minimum = f'\n  python_version: "{version}"' if version else ""
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject:\n  root_packages: [app]{minimum}\noverrides:\n  source:\n    match: app\n    style:\n      {policy}\n{extra}",
            "app/module.py": source,
        },
    )


@pytest.mark.parametrize(
    "docstring", ['"""Module introduction."""', '""""""', "# comment\n'Introduction'"]
)
def test_module_docstring_can_be_forbidden(tmp_path: Path, docstring: str) -> None:
    _project(tmp_path, docstring + "\nVALUE = 1\n", policy="module_docstrings: forbid")

    assert [v.code for v in violations(tmp_path, OPTIONS)] == [
        "layout/module-docstring-convention"
    ]


def test_class_function_and_ordinary_strings_are_preserved(tmp_path: Path) -> None:
    _project(
        tmp_path,
        'VALUE = "text"\nclass C:\n    """Class contract."""\ndef f():\n    """Function contract."""\n',
        policy="module_docstrings: forbid",
    )

    assert violations(tmp_path, OPTIONS) == []


@pytest.mark.parametrize("source", ['"""Introduction."""', "VALUE = 1"])
def test_docstring_allow_policy(tmp_path: Path, source: str) -> None:
    _project(tmp_path, source, policy="module_docstrings: allow")

    assert violations(tmp_path, OPTIONS) == []


@pytest.mark.parametrize(
    "source",
    [
        "",
        "# Module introduction.\n",
        '""""""',
    ],
)
def test_required_docstring_reports_missing_or_blank_introduction(
    tmp_path: Path, source: str
) -> None:
    _project(tmp_path, source, policy="module_docstrings: require")
    before = (tmp_path / "app/module.py").read_bytes()

    [finding] = violations(tmp_path)

    assert finding.code == "layout/module-docstring-convention"
    assert finding.rule == "layout/module-docstring-convention"
    assert finding.severity.value == "error"
    assert (finding.path, finding.line, finding.column) == ("app/module.py", 1, 1)
    assert finding.source_module == "app.module"
    assert finding.expected == {"contract": "source", "module_docstrings": "require"}
    assert (tmp_path / "app/module.py").read_bytes() == before


@pytest.mark.parametrize(
    "source",
    [
        '"""Module introduction."""',
    ],
)
def test_required_docstring_accepts_initial_text(tmp_path: Path, source: str) -> None:
    _project(tmp_path, source, policy="module_docstrings: require")

    assert violations(tmp_path, OPTIONS) == []


@pytest.mark.parametrize(
    "path", ["app/__init__.py", "app/__main__.py", "app/nested/__init__.py"]
)
def test_required_docstring_includes_empty_initializers_and_entry_points(
    tmp_path: Path, path: str
) -> None:
    _project(tmp_path, '"""Introduction."""', policy="module_docstrings: require")
    write_project(tmp_path, {path: ""})

    assert [(v.path, v.code) for v in violations(tmp_path)] == [
        (path, "layout/module-docstring-convention")
    ]


@pytest.mark.parametrize(
    ("mode", "source", "code"),
    [
        ("require", "VALUE = 1", "layout/module-docstring-convention"),
        ("forbid", '"""Introduction."""', "layout/module-docstring-convention"),
    ],
)
def test_docstring_file_exceptions_require_a_reason(
    tmp_path: Path, mode: str, source: str, code: str
) -> None:
    _project(
        tmp_path,
        f"# smelt: ignore-file[{code}] -- Compatibility facade documented elsewhere.\n{source}",
        policy=f"module_docstrings: {mode}",
    )

    outcome = check(tmp_path)
    assert {v.code for v in outcome.report.violations} == {
        code,
        "meta/unused-suppression",
    }
    assert outcome.report.suppressed == 0
    write_project(tmp_path, {"app/module.py": source})
    path = tmp_path / "smelt.yml"
    path.write_text(
        path.read_text()
        + "\nignore: [{rule: layout/module-docstring-convention, paths: [app/module.py], reason: Documented elsewhere}]\n"
    )
    assert violations(tmp_path) == []


@pytest.mark.parametrize("outer", ["require", "forbid"])
def test_nested_docstring_convention_overrides_outer_in_both_directions(
    tmp_path: Path, outer: str
) -> None:
    inner = "forbid" if outer == "require" else "require"
    _project(
        tmp_path,
        "VALUE = 1" if outer == "require" else '"""Introduction."""',
        policy=f"module_docstrings: {outer}",
        extra=f"  nested:\n    match: app.nested\n    style:\n      module_docstrings: {inner}\n  ",
    )
    write_project(
        tmp_path,
        {"app/nested/__init__.py": '"""Introduction."""' if inner == "forbid" else ""},
    )

    assert {
        v.path: (v.expected or {})["module_docstrings"]
        for v in violations(tmp_path, OPTIONS)
    } == {"app/module.py": outer, "app/nested/__init__.py": inner}


def test_nested_allow_exempts_required_docstrings(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '"""Introduction."""',
        policy="module_docstrings: require",
        extra="  nested:\n    match: app.nested\n    style:\n      module_docstrings: allow\n  ",
    )
    write_project(tmp_path, {"app/nested/__init__.py": ""})

    assert violations(tmp_path, OPTIONS) == []


def test_required_docstrings_respect_source_inventory_and_exclusions(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\n"
            "project:\n"
            "  root_packages: [app]\n"
            "  exclude:\n"
            "    - {path: app/generated.py, reason: Generated source.}\n"
            "style: {module_docstrings: require}\n",
            "app/module.py": '"""Introduction."""',
            "app/generated.py": "VALUE = 1",
            "tests/test_module.py": "VALUE = 1",
        },
    )

    assert violations(tmp_path, OPTIONS) == []


def test_conflicting_docstring_conventions_are_configuration_errors(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        "VALUE = 1",
        policy="module_docstrings: require",
        extra="  other:\n    match: app\n    style:\n      module_docstrings: forbid\n  ",
    )

    with pytest.raises(ConfigError, match="conflicting module docstring policies"):
        check(tmp_path, OPTIONS)


@pytest.mark.parametrize(
    "setting",
    [
        "rules: {layout/module-docstring-convention: off}\n",
    ],
)
def test_required_docstring_respects_explicit_off(tmp_path: Path, setting: str) -> None:
    _project(tmp_path, "VALUE = 1", policy="module_docstrings: require", extra=setting)

    assert violations(tmp_path, OPTIONS) == []


def test_future_can_be_forbidden_unconditionally(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\ndef f(value: Later): pass\nclass Later: pass",
        policy="future_annotations: forbid",
        version="3.12",
    )

    assert [v.code for v in violations(tmp_path, OPTIONS)] == [
        "typing/forbidden-future-annotations"
    ]


@pytest.mark.parametrize("version", [None, "3.12", "3.13"])
def test_forward_references_before_314_are_retained(
    tmp_path: Path, version: str | None
) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\ndef f(value: Later): pass\nclass Later: pass",
        policy="future_annotations: when-needed",
        version=version,
    )

    assert violations(tmp_path, OPTIONS) == []


@pytest.mark.parametrize(
    "source", ["VALUE = 1", "def f(value: int) -> int: return value"]
)
def test_review_hint_for_plain_boilerplate(tmp_path: Path, source: str) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\n" + source,
        policy="future_annotations: when-needed",
        version="3.13",
    )

    found = violations(tmp_path, OPTIONS)

    assert [v.code for v in found] == ["typing/redundant-future-annotations"]
    assert found[0].severity.value == "hint"


@pytest.mark.parametrize(
    "source",
    [
        "def f(value: Later): pass\nclass Later: pass",
    ],
)
def test_314_flags_future_even_with_typing_signals(tmp_path: Path, source: str) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\n" + source,
        policy="future_annotations: when-needed",
        version="3.14",
    )

    found = violations(tmp_path, OPTIONS)

    assert [v.code for v in found] == ["typing/forbidden-future-annotations"]
    assert found[0].expected is not None
    assert found[0].expected["python"]["minimum"] == "3.14"
    assert found[0].expected["automatic_removal"] is False


def test_explicit_allow_exception_on_314(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\nVALUE = 1",
        policy="future_annotations: allow",
        version="3.14",
    )

    assert violations(tmp_path, OPTIONS) == []


def test_other_future_features_are_unaffected(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "from __future__ import generator_stop\n",
        policy="future_annotations: forbid",
    )

    assert violations(tmp_path, OPTIONS) == []


def test_nested_allow_overrides_outer_policy(tmp_path: Path) -> None:
    _project(
        tmp_path,
        '"""Forbidden here."""',
        policy="module_docstrings: forbid",
        extra="  documented:\n    match: app.documented\n    style:\n      module_docstrings: allow\n  ",
    )
    write_project(tmp_path, {"app/documented/__init__.py": '"""Allowed here."""'})

    assert [v.path for v in violations(tmp_path, OPTIONS)] == ["app/module.py"]


@pytest.mark.parametrize(
    "source", ["", '"""Introduction."""\nfrom __future__ import annotations']
)
def test_absent_policy_preserves_existing_behavior(tmp_path: Path, source: str) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/module.py": source,
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            "architecture: {packages: {api: {match: app, required: [module]}}}\n",
        },
    )

    assert violations(tmp_path, OPTIONS) == []


def test_requires_python_enables_version_check(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "from __future__ import annotations\ndef f(x: Later): pass\nclass Later: pass",
        policy="future_annotations: when-needed",
    )
    write_project(
        tmp_path, {"pyproject.toml": '[project]\nrequires-python = ">=3.14"\n'}
    )

    found = violations(tmp_path, OPTIONS)

    assert [v.code for v in found] == ["typing/forbidden-future-annotations"]
    assert found[0].expected is not None
    assert found[0].expected["python"]["source"] == "pyproject.toml"
