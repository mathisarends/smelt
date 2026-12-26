import ast
import codecs
import json
import os
import stat
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from smelt.diagnostics.debt import Debt
from smelt.diagnostics.fixes import Applicability, FixAvailability, FixReport
from smelt.engine.check import CheckOptions, CheckOutcome
from smelt.engine.fixes import apply_fixes, fix_diff
from smelt.engine.snippets import snippet_reader
from smelt.rules.base import RuleContract
from smelt.rules.registry import build_rule_set
from tests.helpers import check, write_project

ORDER_CONFIG = "\nversion: 5\nproject:\n  root_packages:\n  - app\narchitecture:\n  shared:\n  - app\noverrides:\n  order:\n    match: app\n    style:\n      ordering: {}\n    rules:\n      layout/definition-order: on\n"
FIRST_CONFIG = ORDER_CONFIG.replace("ordering: {}", "ordering: {constants_first: true}")
ORDER_SOURCE = "def _helper():\n    return 7\n\ndef api():\n    return _helper()\n"
ORDER = CheckOptions(select=("layout/definition-order",))
DEFAULT_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
DEFAULT_SOURCE = "def create(options: int | None = None):\n    return options or 7\n"
DEFAULTS = CheckOptions(select=("idioms/fallback-on-falsy-value",))


def _project(
    tmp_path: Path, *, source: str = ORDER_SOURCE, config: str = ORDER_CONFIG
) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/service.py": source},
    )


def _defaults(tmp_path: Path, source: str = DEFAULT_SOURCE) -> Path:
    return _project(tmp_path, source=source, config=DEFAULT_CONFIG)


def _fix(
    root: Path,
    options: CheckOptions,
    *,
    outcome: CheckOutcome | None = None,
    unsafe: bool = False,
) -> FixReport:
    initial = outcome or check(root, options)
    _, report = apply_fixes(initial, lambda: check(root, options), unsafe=unsafe)
    return report


def _reasons(report: FixReport) -> list[str]:
    return [item.reason for item in report.skipped]


def test_normal_check_never_changes_source(tmp_path: Path) -> None:
    root = _project(tmp_path)
    source = root / "app/service.py"
    original = source.read_bytes()

    assert check(root, ORDER).report.failed
    assert source.read_bytes() == original


def test_refused_ordering_fix_keeps_source_and_reports_the_exact_trigger(
    tmp_path: Path,
) -> None:
    source = "def _helper(): pass\ndef api():\n    return globals()\n"
    root = _project(tmp_path, source=source)
    outcome = check(root, ORDER)

    report = _fix(root, ORDER, outcome=outcome)

    assert report.files == ()
    finding = outcome.report.violations[0]
    assert finding.fix is None
    assert "app/service.py:3:12: globals" in str((finding.expected or {})["fix_reason"])
    assert (root / "app/service.py").read_text(encoding="utf-8") == source


def test_explicit_fix_and_second_run_are_idempotent(tmp_path: Path) -> None:
    root = _project(tmp_path)

    fixed = _fix(root, ORDER)
    after = check(root, ORDER)

    assert fixed.files == ("app/service.py",)
    assert fixed.applied == 1
    assert not after.report.failed
    assert _fix(root, ORDER).files == ()
    assert (root / "app/service.py").read_text().lstrip().startswith("def api")


def test_builtin_union_fix_preserves_annotations_and_later_rebinding(
    tmp_path: Path,
) -> None:
    source = "from builtins import str as _Text\n\ndef _helper(value: _Text | bytes) -> _Text | bytes:\n    return value\n\ndef api(value):\n    return _helper(value)\n\n_Text = custom\n"
    root = _project(
        tmp_path,
        source=source,
        config=ORDER_CONFIG.replace(
            "project:\n", 'project:\n  python_version: "3.12"\n'
        ),
    )
    assert _fix(root, ORDER).files == ("app/service.py",)
    rewritten = (root / "app/service.py").read_text()
    assert (
        rewritten.index("def api")
        < rewritten.index("def _helper")
        < rewritten.index("_Text = custom")
    )
    assert "value: _Text | bytes) -> _Text | bytes" in rewritten
    assert not check(root, ORDER).report.violations


def test_nested_sections_are_fixed_in_one_run(tmp_path: Path) -> None:
    source = "class _Store:\n    def _load(self): pass\n    def get(self): return self._load()\n\nclass Api:\n    pass\n"
    root = _project(tmp_path, source=source)

    fixed = _fix(root, ORDER)

    rewritten = (root / "app/service.py").read_text()
    assert fixed.skipped == ()
    assert rewritten.index("class Api") < rewritten.index("class _Store")
    assert rewritten.index("def get") < rewritten.index("def _load")
    assert not check(root, ORDER).report.violations


def test_source_bytes_keep_bom_crlf_and_permissions(tmp_path: Path) -> None:
    root = _project(tmp_path)
    source = root / "app/service.py"
    source.write_bytes(codecs.BOM_UTF8 + ORDER_SOURCE.replace("\n", "\r\n").encode())
    source.chmod(0o755)
    permissions = stat.S_IMODE(source.stat().st_mode)

    fixed = _fix(root, ORDER)
    data = source.read_bytes()

    assert fixed.files == ("app/service.py",)
    assert data.startswith(codecs.BOM_UTF8)
    assert data[len(codecs.BOM_UTF8) :].lstrip(b"\r\n").startswith(b"def api")
    assert data.count(codecs.BOM_UTF8) == 1
    assert b"\n" not in data.replace(b"\r\n", b"")
    assert stat.S_IMODE(source.stat().st_mode) == permissions


def test_only_reported_path_scope_is_fixed(tmp_path: Path) -> None:
    root = _project(tmp_path)
    write_project(root, {"app/other.py": ORDER_SOURCE})

    fixed = _fix(
        root,
        CheckOptions(select=("layout/definition-order",), paths=("app/service.py",)),
    )

    assert fixed.files == ("app/service.py",)
    assert (root / "app/other.py").read_text() == ORDER_SOURCE


def test_disabled_rule_is_not_fixed(tmp_path: Path) -> None:
    root = _project(tmp_path)

    assert (
        _fix(root, CheckOptions(select=("layout/module-name-convention",))).files == ()
    )
    assert (root / "app/service.py").read_text() == ORDER_SOURCE


def test_suppressed_findings_are_not_fixed(tmp_path: Path) -> None:
    source = ORDER_SOURCE
    config = (
        ORDER_CONFIG
        + "ignore: [{rule: layout/definition-order, paths: [app/service.py], reason: Legacy order}]\n"
    )
    root = _project(tmp_path, source=source, config=config)

    assert _fix(root, ORDER).files == ()
    assert (root / "app/service.py").read_text() == source


def test_accepted_debt_is_not_fixed_without_explicit_no_debt(tmp_path: Path) -> None:
    root = _project(tmp_path)
    initial = check(root, ORDER)
    Debt.from_violations(
        initial.report.violations, snippet_reader(initial.context)
    ).write(root / "debt.json")
    write_project(root, {"smelt.yml": ORDER_CONFIG + "\ndebt: debt.json\n"})

    assert _fix(root, ORDER).files == ()
    assert _fix(
        root, CheckOptions(select=("layout/definition-order",), use_debt=False)
    ).files == ("app/service.py",)


@pytest.mark.parametrize(
    ("source", "config", "reason"),
    [
        (
            ORDER_SOURCE,
            ORDER_CONFIG.replace("ordering: {}", "ordering: {fix: off}"),
            "disabled",
        ),
        (
            "if __name__ == '__main__':\n    main()\ndef api(): pass\n",
            ORDER_CONFIG,
            "main guard",
        ),
        ("# fmt: off\n" + ORDER_SOURCE, ORDER_CONFIG, "region"),
        (
            "class Service(Base):\n    def _helper(self): pass\n    def api(self): pass\n",
            ORDER_CONFIG,
            "class bases",
        ),
    ],
)
def test_manual_review_cases_carry_no_fix_and_name_the_reason(
    tmp_path: Path, source: str, config: str, reason: str
) -> None:
    root = _project(tmp_path, source=source, config=config)
    outcome = check(root, ORDER)

    assert _fix(root, ORDER, outcome=outcome).files == ()
    assert all(v.fix is None for v in outcome.report.violations)
    assert any(
        reason in str((v.expected or {}).get("fix_reason"))
        for v in outcome.report.violations
    )
    assert (root / "app/service.py").read_text() == source


def test_constants_first_fix_keeps_comments_header_and_logger(tmp_path: Path) -> None:
    source = (
        '"""Chunking."""\n\nimport logging\n\n__all__ = ["chunk_size"]\n\n'
        "logger = logging.getLogger(__name__)\n\n\n"
        "def chunk_size(requested: int) -> int:\n"
        "    return min(requested, _MAX_CHUNK_SIZE, LIMIT)\n\n\n"
        "# Upper bound the service accepts.\n_MAX_CHUNK_SIZE = 250\nLIMIT = 3\n"
    )
    root = _project(tmp_path, source=source, config=FIRST_CONFIG)

    fixed = _fix(root, ORDER)

    assert fixed.files == ("app/service.py",)
    assert (root / "app/service.py").read_text() == (
        '"""Chunking."""\n\nimport logging\n\n__all__ = ["chunk_size"]\n\n'
        "logger = logging.getLogger(__name__)\n\n\n"
        "# Upper bound the service accepts.\n_MAX_CHUNK_SIZE = 250\nLIMIT = 3\n\n\n"
        "def chunk_size(requested: int) -> int:\n"
        "    return min(requested, _MAX_CHUNK_SIZE, LIMIT)\n"
    )
    assert not check(root, ORDER).report.violations
    assert _fix(root, ORDER).files == ()


def test_constants_first_fix_moves_multiline_strings_unchanged(tmp_path: Path) -> None:
    constants = (
        b'_INTRO = """Describe the input.\n\n  Keep  this indentation.  \n"""\n\n'
        b"_STEPS = '''\n# Not a comment\ndef not_code(): \\\n    pass\n'''\n\n"
        b'_CLOSING = """State what is unknown: \xc3\xa4\\n {name}"""\n'
    )
    function = b"def sections():\n    return [_INTRO, _STEPS, _CLOSING]\n"
    root = _project(tmp_path, config=FIRST_CONFIG)
    path = root / "app/service.py"
    path.write_bytes(b"import textwrap\n\n\n" + function + b"\n\n" + constants)

    [finding] = check(root, ORDER).report.violations
    fixed = _fix(root, ORDER)

    assert finding.expected is not None
    assert finding.expected["order"] == ["_INTRO", "_STEPS", "_CLOSING", "sections"]
    assert fixed.files == ("app/service.py",)
    assert path.read_bytes() == (
        b"import textwrap\n\n\n" + constants + b"\n\n" + function
    )
    assert not check(root, ORDER).report.violations


@pytest.mark.parametrize(
    "source",
    [
        "def api(): pass\nclass _Mode: pass\n_DEFAULT: _Mode = None\n",
        "class _Mode: pass\ndef api(): pass\nclass _Other: pass\n_DEFAULT: _Other = None\n_MODE: _Mode = None\n",
        "def api(): pass\n_LIMIT = 1\ndef _load(limit=_LIMIT): pass\nNAMES = ('a',)\ndef show(): pass\n",
        "def api(): pass\n_LIMIT = 1\nregister(api)\ndef show(): pass\n_NAMES = ()\n",
        "def api(): pass\n_LIMIT = 1\n_LIMIT = 2\nNAME = 'a'\n",
    ],
    ids=["prerequisite", "two-prerequisites", "default", "barrier", "rebound"],
)
def test_constants_with_prerequisites_settle_after_one_fix(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, source=source, config=FIRST_CONFIG)

    assert _fix(root, ORDER).applied >= 1
    assert not check(root, ORDER).report.violations
    assert _fix(root, ORDER).files == ()


def test_a_blocked_constant_move_is_reported_without_rewriting(
    tmp_path: Path,
) -> None:
    source = "def api():\n    return globals()\n\n_LIMIT = 3\n"
    root = _project(tmp_path, source=source, config=FIRST_CONFIG)

    reports = [_fix(root, ORDER) for _ in range(2)]
    [finding] = check(root, ORDER).report.violations

    assert [(report.files, report.applied) for report in reports] == [((), 0)] * 2
    assert finding.fix is None
    assert "introspection" in str((finding.expected or {})["fix_reason"])
    assert (root / "app/service.py").read_text() == source


def test_constants_first_and_the_module_logger_fix_converge(tmp_path: Path) -> None:
    source = (
        "import logging\n\n_TIMEOUT = 5\n"
        "logger = logging.getLogger(__name__)\n\n\n"
        "def fetch():\n    return _TIMEOUT, _RETRIES\n\n\n_RETRIES = 3\n"
    )
    options = CheckOptions(
        select=("layout/definition-order", "layout/misplaced-module-logger")
    )
    root = _project(tmp_path, source=source, config=FIRST_CONFIG)

    _fix(root, options)
    rewritten = (root / "app/service.py").read_text()

    assert (
        rewritten.index("import logging")
        < rewritten.index("logger =")
        < rewritten.index("_TIMEOUT =")
        < rewritten.index("_RETRIES =")
        < rewritten.index("def fetch")
    )
    assert not check(root, options).report.violations
    assert _fix(root, options).files == ()


def test_user_edit_after_check_is_preserved(tmp_path: Path) -> None:
    root = _project(tmp_path)
    outcome = check(root, ORDER)
    edited = ORDER_SOURCE + "# User edit after analysis.\n"
    (root / "app/service.py").write_text(edited)

    fixed = _fix(root, ORDER, outcome=outcome)

    assert fixed.files == ()
    assert "changed" in _reasons(fixed)[0]
    assert (root / "app/service.py").read_text() == edited


def test_external_source_root_is_checked_but_never_rewritten(tmp_path: Path) -> None:
    config = ORDER_CONFIG.replace(
        "  root_packages:\n  - app\n",
        "  root_packages:\n  - app\n  source_roots: [../library/src]\n",
    )
    write_project(
        tmp_path,
        {"policy/smelt.yml": config, "library/src/app/service.py": ORDER_SOURCE},
    )

    fixed = _fix(tmp_path / "policy", ORDER)

    assert fixed.files == ()
    assert "inside the project root" in _reasons(fixed)[0]
    assert (tmp_path / "library/src/app/service.py").read_text() == ORDER_SOURCE


@pytest.mark.skipif(
    os.name == "nt", reason="symlink creation requires Windows privileges"
)
def test_source_replaced_by_symlink_after_check_is_preserved(tmp_path: Path) -> None:
    root = _project(tmp_path)
    outcome = check(root, ORDER)
    target = root / "original.txt"
    target.write_text(ORDER_SOURCE)
    source = root / "app/service.py"
    source.unlink()
    source.symlink_to(target)

    fixed = _fix(root, ORDER, outcome=outcome)

    assert fixed.files == ()
    assert "inside the project root" in _reasons(fixed)[0]
    assert source.is_symlink()
    assert target.read_text() == ORDER_SOURCE


def test_failed_replacement_leaves_original_and_cleans_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path)
    outcome = check(root, ORDER)

    def fail(_path: Path, _target: Path) -> Path:
        raise PermissionError("target locked")

    monkeypatch.setattr(Path, "replace", fail)
    fixed = _fix(root, ORDER, outcome=outcome)

    assert fixed.files == ()
    assert "locked" in _reasons(fixed)[0]
    assert (root / "app/service.py").read_text() == ORDER_SOURCE
    assert list((root / "app").glob(".smelt-fix-*.tmp")) == []


def test_unsafe_fixes_need_the_explicit_flag(tmp_path: Path) -> None:
    root = _defaults(tmp_path)
    outcome = check(root, DEFAULTS)

    fixed = _fix(root, DEFAULTS, outcome=outcome)

    assert len(outcome.report.violations) == 1
    assert fixed.files == ()
    assert "--unsafe-fixes" in _reasons(fixed)[0]
    assert (root / "app/service.py").read_text() == DEFAULT_SOURCE


def test_unsafe_fix_preserves_falsy_values_and_fallback_laziness(
    tmp_path: Path,
) -> None:
    source = """\
calls = []
def fallback():
    calls.append(1)
    return 7
def create(options: object | None = None):
    return options or fallback()
"""
    root = _defaults(tmp_path, source)
    fixed = _fix(root, DEFAULTS, unsafe=True)
    assert fixed.files == ("app/service.py",)
    assert fixed.applied == 1
    assert check(root, DEFAULTS).report.violations == ()
    script = root / "app/service.py"
    with script.open("a", encoding="utf-8") as handle:
        handle.write(
            "\nclass Falsy:\n    def __bool__(self):\n        raise AssertionError('truthiness must not run')\ncustom = Falsy()\nassert create(custom) is custom\n"
        )
        handle.write(
            "\nimport json\nprint(json.dumps([[create(value) for value in (0, '', [], False, None, 9)], calls]))\n"
        )
    result = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == [[0, "", [], False, 7, 9], [1]]


def test_bom_crlf_unicode_comments_and_surrounding_source_are_preserved(
    tmp_path: Path,
) -> None:
    source = "# café\ndef create(ä: int | None = None):\n    label = 'ö'; return ä or 7  # default\n"
    root = _defaults(tmp_path, source)
    target = root / "app/service.py"
    target.write_bytes(codecs.BOM_UTF8 + source.replace("\n", "\r\n").encode())
    fixed = _fix(root, DEFAULTS, unsafe=True)
    assert fixed.files == ("app/service.py",)
    expected = source.replace("ä or 7", "ä if ä is not None else 7")
    assert (
        target.read_bytes() == codecs.BOM_UTF8 + expected.replace("\n", "\r\n").encode()
    )


@pytest.mark.parametrize(
    "expression",
    [
        "options or (\n        # intentional fallback\n        7\n    )",
        "options or \\\n        7",
    ],
)
def test_comments_and_continuations_inside_expression_carry_no_fix(
    tmp_path: Path, expression: str
) -> None:
    source = f"def create(options: int | None = None):\n    return {expression}\n"
    root = _defaults(tmp_path, source)
    outcome = check(root, DEFAULTS)
    assert outcome.report.violations[0].fix is None
    assert _fix(root, DEFAULTS, outcome=outcome, unsafe=True).files == ()
    assert (root / "app/service.py").read_text() == source


def test_nested_and_same_line_fixes_are_all_applied(tmp_path: Path) -> None:
    root = _defaults(
        tmp_path,
        "def create(options: int | None = None, other: int | None = None):\n    return [options or (other or 7), 2 * (options or (1 if ready else 3))]\n",
    )
    fixed = _fix(root, DEFAULTS, unsafe=True)
    assert fixed.applied == 3
    assert fixed.skipped == ()
    assert check(root, DEFAULTS).report.violations == ()


def test_scope_ignores_and_suppressions_bound_the_fix(tmp_path: Path) -> None:
    root = _defaults(tmp_path)
    suppressed = DEFAULT_SOURCE.replace(
        "options or 7",
        "options or 7  # smelt: ignore[idioms/fallback-on-falsy-value] -- intentional falsy fallback",
    )
    write_project(root, {"app/other.py": DEFAULT_SOURCE, "app/legacy.py": suppressed})
    ignored = CheckOptions(
        select=("idioms/fallback-on-falsy-value",),
        ignore=("idioms/fallback-on-falsy-value",),
    )
    assert _fix(root, ignored, unsafe=True).files == ()
    scoped = CheckOptions(
        select=("idioms/fallback-on-falsy-value",),
        paths=("app/service.py", "app/legacy.py"),
    )
    assert _fix(root, scoped, unsafe=True).files == ("app/service.py",)
    assert (root / "app/other.py").read_text() == DEFAULT_SOURCE
    assert (root / "app/legacy.py").read_text() == suppressed


def test_overlapping_rules_are_applied_after_a_recheck(tmp_path: Path) -> None:
    source = "def _default():\n    return 7\ndef create(options: int | None = None):\n    return options or _default()\n"
    root = _project(
        tmp_path,
        source=source,
        config=ORDER_CONFIG.replace(
            "project:\n", 'project:\n  python_version: "3.12"\n'
        ),
    )
    options = CheckOptions(
        select=("layout/definition-order", "idioms/fallback-on-falsy-value")
    )

    fixed = _fix(root, options, unsafe=True)

    rewritten = (root / "app/service.py").read_text()
    assert fixed.applied == 2
    assert fixed.skipped == ()
    assert rewritten.startswith("def create")
    assert "options if options is not None else" in rewritten


def test_diff_previews_permitted_fixes_without_writing(tmp_path: Path) -> None:
    root = _defaults(tmp_path)
    outcome = check(root, DEFAULTS)

    assert fix_diff(outcome) == ""
    diff = fix_diff(outcome, unsafe=True)

    assert diff.startswith("--- a/app/service.py\n+++ b/app/service.py\n")
    assert f"-    return options or 7{os.linesep}" in diff
    assert f"+    return options if options is not None else 7{os.linesep}" in diff
    assert (root / "app/service.py").read_text() == DEFAULT_SOURCE


@dataclass(frozen=True, slots=True)
class _Example:
    config: str = ""
    path: str = "app/service.py"
    files: tuple[tuple[str, str], ...] = ()
    source: str | None = None
    expected: str | None = None


def _rules(entry: str, *, project: str = "") -> str:
    return (
        f"version: 5\nproject: {{root_packages: [app]{project}}}\nrules: {{{entry}}}\n"
    )


_PACKAGE_API = (
    ("app/observation/__init__.py", "from .models import Observe, Snapshot\n"),
    ("app/observation/models.py", "class Observe: ...\n\n\nclass Snapshot: ...\n"),
)

_EXAMPLES = {
    "layout/definition-order": _Example(ORDER_CONFIG),
    "idioms/fallback-on-falsy-value": _Example(DEFAULT_CONFIG),
    "meta/unused-suppression": _Example(DEFAULT_CONFIG),
    "typing/deprecated-async-contextmanager-return": _Example(
        _rules("typing/deprecated-async-contextmanager-return: on")
    ),
    "typing/prefer-unquoted-annotations": _Example(
        _rules("typing/prefer-unquoted-annotations: on")
    ),
    "api/reexport-convention": _Example(
        _rules("api/reexport-convention: on") + "style: {reexports: all}\n",
        path="app/events/__init__.py",
    ),
    "layout/import-style-convention": _Example(
        _rules("layout/import-style-convention: on")
        + "style:\n  imports: {style: relative, max_relative_level: 1}\n",
        path="app/storage/service.py",
        files=(
            ("app/storage/__init__.py", ""),
            ("app/storage/models.py", "class Record: ...\n"),
            ("app/domain/__init__.py", "class Entity: ...\n"),
        ),
    ),
    "typing/prefer-inline-type-parameters": _Example(
        _rules(
            "typing/prefer-inline-type-parameters: on",
            project=', python_version: "3.12"',
        )
    ),
    "typing/prefer-self-return": _Example(
        _rules(
            "typing/prefer-self-return: on",
            project=', python_version: "3.12"',
        )
    ),
    "typing/prefer-type-statement": _Example(
        _rules(
            "typing/prefer-type-statement: on",
            project=', python_version: "3.12"',
        )
    ),
    "pydantic/prefer-copy-replace": _Example(
        _rules(
            "pydantic/prefer-copy-replace: on",
            project=', python_version: "3.13"',
        )
    ),
    "idioms/bundled-instance-assignment": _Example(
        _rules("idioms/bundled-instance-assignment: on")
    ),
    "layout/callee-before-caller": _Example(_rules("layout/callee-before-caller: on")),
    "layout/misplaced-module-logger": _Example(
        _rules("layout/misplaced-module-logger: on")
    ),
    "modeling/str-enum-value-convention": _Example(
        _rules("modeling/str-enum-value-convention: on"),
        source="from enum import StrEnum, auto\n\n\nclass SignalingMessageType(StrEnum):\n    DESCRIPTION = auto()\n    READY = auto()\n",
        expected='from enum import StrEnum\n\n\nclass SignalingMessageType(StrEnum):\n    DESCRIPTION = "description"\n    READY = "ready"\n',
    ),
    "api/prefer-facade-import": _Example(
        _rules("api/prefer-facade-import: on"),
        path="app/client.py",
        files=_PACKAGE_API,
        source="from app.observation import Observe\nfrom app.observation.models import Snapshot\n",
        expected="from app.observation import Observe, Snapshot\n",
    ),
    "modeling/missing-dataclass-option": _Example(
        _rules("modeling/missing-dataclass-option: on")
        + "style: {dataclass_options: [frozen, slots]}\n"
    ),
    "layout/misplaced-private-constant": _Example(
        _rules("layout/misplaced-private-constant: on")
    ),
    "complexity/excess-positional-parameters": _Example(
        _rules("complexity/excess-positional-parameters: {state: on, max: 1}")
    ),
}


def _suggested(root: Path, outcome: CheckOutcome) -> int:
    count = 0
    for violation in outcome.report.violations:
        fix = violation.fix
        if fix is None or violation.path is None:
            continue
        assert fix.applicability is Applicability.DISPLAY
        path = root / violation.path
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        for edit in sorted(fix.edits, key=lambda e: (e.line, e.column), reverse=True):
            start = sum(map(len, lines[: edit.line - 1])) + edit.column - 1
            end = sum(map(len, lines[: edit.end_line - 1])) + edit.end_column - 1
            text = "".join(lines)
            assert text[start:end] == edit.original
            lines = (text[:start] + edit.replacement + text[end:]).splitlines(
                keepends=True
            )
        path.write_text("".join(lines), encoding="utf-8")
        count += 1
    return count


@pytest.mark.parametrize(
    "rule",
    [
        rule
        for rule in build_rule_set().rules
        if getattr(rule, "fix_availability", FixAvailability.NONE)
        is not FixAvailability.NONE
    ],
    ids=lambda rule: rule.code,
)
def test_fix_turns_the_bad_example_into_the_good_one(
    tmp_path: Path, rule: RuleContract
) -> None:
    doc = rule.explain()
    example = _EXAMPLES[rule.code]
    files = {
        "smelt.yml": example.config,
        "app/__init__.py": "",
        **dict(example.files),
        example.path: doc.bad if example.source is None else example.source,
    }
    root = write_project(tmp_path, files)
    options = CheckOptions(select=(rule.code,))

    fixed = _fix(root, options, unsafe=True)
    if not fixed.applied:
        fixed = replace(fixed, applied=_suggested(root, check(root, options)))
    rewritten = (root / example.path).read_text()

    assert fixed.applied >= 1
    expected = doc.good if example.expected is None else example.expected
    assert ast.dump(ast.parse(rewritten)) == ast.dump(ast.parse(expected))
    assert check(root, options).report.violations == ()
    assert _fix(root, options, unsafe=True).files == ()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "    return options or 7  # smelt: ignore[complexity/constructor-logic] -- x",
            "    return options or 7  # smelt: ignore[complexity/excess-constructor-decisions] -- x",
        ),
        (
            "    return options or 7  # smelt: ignore[layout/callee-before-caller] -- legacy",
            "    return options or 7",
        ),
    ],
    ids=["retired-name", "whole-directive"],
)
def test_suppression_fixes_keep_what_is_still_needed(
    tmp_path: Path, line: str, expected: str
) -> None:
    root = _defaults(tmp_path, f"def create(options: int | None = None):\n{line}\n")
    options = CheckOptions(
        select=(
            "idioms/fallback-on-falsy-value",
            "layout/callee-before-caller",
            "meta/unused-suppression",
        )
    )

    report = _fix(
        root,
        CheckOptions(select=("meta/unused-suppression",)),
        outcome=check(root, options),
    )

    assert report.applied == 1
    assert (root / "app/service.py").read_text().splitlines()[1] == expected


def test_split_argument_rule_does_not_guess_which_suppression_to_write(
    tmp_path: Path,
) -> None:
    source = "show(sum(x for x in xs))  # smelt: ignore[complexity/inline-call-argument] -- keep order\n"
    root = _defaults(tmp_path, source)
    options = CheckOptions(select=("meta/unused-suppression",))
    [finding] = check(root, options).report.violations
    assert finding.hint is not None
    assert "complexity/inline-await-argument" in finding.hint
    assert "complexity/inline-aggregate-argument" in finding.hint
    assert _fix(root, options, unsafe=True).applied == 0
    assert (root / "app/service.py").read_text(encoding="utf-8") == source


def test_unknown_suppression_identifier_is_only_suggested(tmp_path: Path) -> None:
    source = "x = 1  # smelt: ignore[TYP999] -- legacy\n"
    root = _defaults(tmp_path, source)
    outcome = check(root, CheckOptions(select=("meta/unused-suppression",)))

    [violation] = outcome.report.violations
    assert violation.fix is not None
    assert violation.fix.applicability is Applicability.DISPLAY
    assert (
        _fix(
            root, CheckOptions(select=("meta/unused-suppression",)), unsafe=True
        ).applied
        == 0
    )
    assert (
        f"-x = 1  # smelt: ignore[TYP999] -- legacy{os.linesep}+x = 1{os.linesep}"
        in fix_diff(outcome, suggestions=True)
    )
    assert (root / "app/service.py").read_text() == source


@pytest.mark.parametrize(
    "selector", ["modeling/forbidden-base-class-affix", "no-base-class-prefix"]
)
def test_class_affix_suppression_is_migrated(tmp_path: Path, selector: str) -> None:
    source = f"class BaseClient:  # smelt: ignore[{selector}] -- stable API\n    pass\n"
    root = _defaults(tmp_path, source)
    options = CheckOptions(
        select=("modeling/forbidden-class-affix", "meta/unused-suppression")
    )

    report = _fix(
        root,
        CheckOptions(select=("meta/unused-suppression",)),
        outcome=check(root, options),
    )

    assert report.applied == 1
    assert (root / "app/service.py").read_text(encoding="utf-8") == source.replace(
        selector, "modeling/forbidden-class-affix"
    )
    assert check(root, options).report.violations == ()


def test_diff_shows_suggestions_only_when_asked(tmp_path: Path) -> None:
    source = "def connect(user_id: int, run_id: int) -> None:\n    ...\n"
    root = _project(
        tmp_path,
        source=source,
        config=_EXAMPLES["complexity/excess-positional-parameters"].config,
    )
    outcome = check(
        root, CheckOptions(select=("complexity/excess-positional-parameters",))
    )

    assert fix_diff(outcome, unsafe=True) == ""
    assert (
        f"+def connect(user_id: int, *, run_id: int) -> None:{os.linesep}"
        in fix_diff(outcome, suggestions=True)
    )
    assert (root / "app/service.py").read_text() == source


def test_assignment_fix_requires_opt_in_to_partial_writes(tmp_path: Path) -> None:
    source = """class Inbox:
    def populate(self):
        try:
            self.first, self.second = 1, missing
        except NameError:
            pass
"""
    root = _project(
        tmp_path,
        source=source,
        config=_EXAMPLES["idioms/bundled-instance-assignment"].config,
    )
    options = CheckOptions(select=("idioms/bundled-instance-assignment",))
    outcome = check(root, options)

    assert _fix(root, options, outcome=outcome).applied == 0
    assert (root / "app/service.py").read_text() == source
    assert fix_diff(outcome) == ""
    assert f"+            self.first = 1{os.linesep}" in fix_diff(outcome, unsafe=True)
    assert _fix(root, options, unsafe=True).applied == 1


@pytest.mark.parametrize(
    ("code", "source"),
    [
        (
            "complexity/excess-positional-parameters",
            "def connect(user_id, run_id, *rest):\n    ...\n",
        ),
        (
            "complexity/excess-positional-parameters",
            "def connect(user_id, run_id, /):\n    ...\n",
        ),
        (
            "layout/misplaced-private-constant",
            "class Client:\n    _LIMIT = 3\n\n    def run(self):\n        return self._LIMIT\n\n\nprint(Client()._LIMIT)\n",
        ),
        (
            "modeling/missing-dataclass-option",
            "from dataclasses import dataclass\n\nOPTIONS = {}\n\n\n@dataclass(**OPTIONS)\nclass Point:\n    x: int\n",
        ),
        (
            "modeling/str-enum-value-convention",
            "from enum import StrEnum, auto\n\n\nclass Kind(StrEnum):\n    @staticmethod\n    def _generate_next_value_(name, start, count, last_values):\n        return name\n\n    FIRST = auto()\n    SECOND = 'second'\n",
        ),
        (
            "idioms/bundled-instance-assignment",
            "class Point:\n    def __init__(self, x, y):\n        self.x, self.y = x(), y()\n",
        ),
        (
            "layout/callee-before-caller",
            "def parse():\n    return 1\n\nLIMIT = 3\n\ndef load(limit=LIMIT):\n    return parse()\n",
        ),
    ],
    ids=[
        "star-args",
        "positional-only",
        "outside-access",
        "unpacked-options",
        "custom-values",
        "call-values",
        "bound-default",
    ],
)
def test_findings_that_cannot_be_rewritten_carry_no_fix(
    tmp_path: Path, code: str, source: str
) -> None:
    root = _project(tmp_path, source=source, config=_EXAMPLES[code].config)

    found = check(root, CheckOptions(select=(code,))).report.violations

    assert found
    assert [violation.fix for violation in found] == [None] * len(found)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        pytest.param(
            "options or now()", "options if options is not None else now()", id="call"
        ),
        pytest.param(
            "options or fallback",
            "options if options is not None else fallback",
            id="name",
        ),
        pytest.param(
            "2 * (options or 7)",
            "2 * (options if options is not None else 7)",
            id="precedence",
        ),
        pytest.param(
            "options or 7 if ready else 5",
            "(options if options is not None else 7) if ready else 5",
            id="conditional",
        ),
    ],
)
def test_fallback_parentheses_preserve_precedence(
    tmp_path: Path, expression: str, expected: str
) -> None:
    root = _defaults(
        tmp_path, f"def create(options: int | None = None):\n    return {expression}\n"
    )
    assert _fix(root, DEFAULTS, unsafe=True).applied == 1
    assert (root / "app/service.py").read_text().endswith(f"return {expected}\n")
