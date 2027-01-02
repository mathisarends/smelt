from __future__ import annotations

import json
import os
import shutil
import subprocess
import sysconfig
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from smelt.config.models import LIMIT_RULES
from smelt.diagnostics.violation import RuleDomain
from smelt.rules.registry import build_rule_set
from tests.helpers import write_project

if TYPE_CHECKING:
    from collections.abc import Callable

NATIVE = Path(sysconfig.get_path("scripts")) / (
    "smelt.exe" if os.name == "nt" else "smelt"
)
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
PROJECTS = sorted(
    path.name
    for path in FIXTURES.glob("rust_parity*")
    if (path / "smelt.yml").is_file()
)
VARIANTS = {
    "default": (),
    "text": ("--format", "text"),
    "concise": ("--format", "concise", "--select", "ALL"),
    "json": (
        "--format",
        "json",
        "--select",
        "ALL",
        "--strict-coverage",
        "--show-coverage",
    ),
    "github": ("--format", "github"),
}
PYTHON_ONLY = {
    ("rust_parity_syntax_error", "concise"),
    ("rust_parity_syntax_error", "json"),
}
MEMBERS = (
    "rust_parity_member_configs/libs/core",
    "rust_parity_member_configs/libs/tools/src",
    "rust_parity_workspace/services/api",
)
COMPARISONS = {
    "changed": ("--changed",),
    "json": ("--changed", "--format", "json", "--select", "ALL"),
    "base": ("--base", "base", "--format", "sarif"),
    "scoped": ("--changed", "shop", "--format", "concise"),
}
_FALLBACK = b"smelt trace: the Python CLI runs:"


@pytest.fixture
def exceptions_project(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/exceptions.py": (
                "class ParseException(Exception): ...\n\n\n"
                "class LoadException(Exception): ...\n"
            ),
            "app/errors.py": "class SaveException(Exception): ...\n",
        },
    )


@pytest.mark.parametrize("native", [True, False], ids=["native", "python"])
def test_retired_baselines_never_filter_findings_or_change_files(
    exceptions_project: Path, *, native: bool
) -> None:
    config = exceptions_project / "smelt.yml"
    policy = config.read_text(encoding="utf-8")
    stored = write_project(
        exceptions_project, {".smelt/debt.json": "unreadable baseline"}
    )
    baseline = stored / ".smelt/debt.json"
    config.write_text(policy + "debt: .smelt/debt.json\n", encoding="utf-8")
    args = ("--select", "modeling/prefer-error-name", "--format", "json")
    code, error, _ = _check(exceptions_project, args, native=native)
    assert code == 2
    assert b"debt was removed" in error
    assert b"0.40.0" in error
    config.write_text(policy, encoding="utf-8")
    code, report, _ = _check(exceptions_project, args, native=native)
    assert code == 1
    data = json.loads(report)
    assert data["summary"]["in_debt"] == 0
    assert len(data["violations"]) == 4
    assert baseline.read_text(encoding="utf-8") == "unreadable baseline"


def test_callable_review_names_the_reason_for_each_method(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 6\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """
                class ValidateReport:
                    async def execute(self, report): return await check(report)

                class ReportPresenter:
                    def present(self, verdict): return render(verdict)
                """,
        },
    )
    args = ["--config", str(tmp_path / "smelt.yml"), "check", "--select"]
    assert main([*args, "idioms/prefer-callable"]) == 1
    out = capsys.readouterr().out
    assert "ValidateReport.execute adds only a generic verb" in out
    assert "ReportPresenter.present repeats the operation" in out


def test_one_selected_rule_reports_its_brief_and_grouped_findings(
    exceptions_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = str(exceptions_project / "smelt.yml")

    assert (
        main(["--config", config, "check", "--select", "modeling/prefer-error-name"])
        == 1
    )

    out = capsys.readouterr().out
    assert out.startswith(
        "modeling/prefer-error-name · off\n"
        "Name exception classes with an Error suffix and their module errors\n"
        "  Smell:    An exception class ends in Exception"
    )
    assert "\n4 findings · 2 files · 2 groups\n\nKind: class (3)\n" in out
    assert "\n  app/errors.py  1 SaveException -> SaveError\n" in out
    assert (
        "\n  app/exceptions.py\n"
        "    1 ParseException -> ParseError · 4 LoadException -> LoadError\n"
    ) in out
    assert (
        "\nKind: module (1)\n"
        '  app/exceptions.py  module name "exceptions" names errors as exceptions'
    ) in out
    assert out.endswith(
        "Done when this command reports no findings. "
        "Then enable it: rules: {modeling/prefer-error-name: on}\n"
        "Details: smelt explain modeling/prefer-error-name · evidence per finding: --verbose\n"
    )


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(
            ("--select", "modeling/prefer-error-name", "--verbose"), id="verbose"
        ),
        pytest.param(
            ("--select", "modeling/prefer-error-name", "--format", "concise"),
            id="concise",
        ),
        pytest.param(
            (
                "--select",
                "modeling/prefer-error-name,typing/prefer-unquoted-annotations",
            ),
            id="multiple-rules",
        ),
        pytest.param(("--select", "modeling"), id="whole-family"),
    ],
)
def test_other_selections_and_verbose_keep_the_finding_report(
    exceptions_project: Path,
    args: tuple[str, ...],
    *,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = str(exceptions_project / "smelt.yml")

    assert main(["--config", config, "check", *args]) == 1

    out = capsys.readouterr().out
    assert "Smell:" not in out
    assert 'exception class "ParseException" ends in Exception' in out


@pytest.mark.parametrize(
    ("rule", "reason"),
    [
        (
            "layout/module-logger-name-convention",
            "Missing policy. Requires: style or a package override sets module_logger_name",
        ),
        ("modeling/prefer-error-name", "Disabled explicitly in smelt.yml"),
    ],
)
def test_unchecked_rule_never_looks_clean(
    exceptions_project: Path,
    capsys: pytest.CaptureFixture[str],
    rule: str,
    *,
    reason: str,
) -> None:
    config = exceptions_project / "smelt.yml"
    config.write_text(
        "version: 5\nproject: {root_packages: [app]}\n"
        "rules: {modeling/prefer-error-name: off}\n",
        encoding="utf-8",
    )
    assert main(["--config", str(config), "check", "--select", rule]) == 0
    out = capsys.readouterr().out
    assert f"Not evaluated · {reason}" in out
    assert "0 findings" not in out
    assert "Enable it" not in out


def test_unconfigured_v6_convention_explains_how_to_select_the_default(
    exceptions_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = exceptions_project / "smelt.yml"
    config.write_text("version: 6\nproject: {root_packages: [app]}\n", encoding="utf-8")
    rule = "layout/module-logger-name-convention"
    assert main(["--config", str(config), "style", "check", "--select", rule]) == 0
    out = capsys.readouterr().out
    assert "Not evaluated" in out
    assert f"rules: {{{rule}: on}}" in out
    assert "0 findings" not in out
    assert "None" not in out


def test_an_enabled_rule_without_findings_names_no_entry_to_add(
    exceptions_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = exceptions_project / "smelt.yml"
    config.write_text(
        "version: 5\nproject: {root_packages: [app]}\n"
        "rules: {typing/prefer-unquoted-annotations: on}\n",
        encoding="utf-8",
    )

    assert (
        main(
            [
                "--config",
                str(config),
                "check",
                "--select",
                "typing/prefer-unquoted-annotations",
            ]
        )
        == 0
    )

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == ("typing/prefer-unquoted-annotations · on in smelt.yml")
    assert lines[-4:] == [
        "0 findings",
        "",
        "No typing/prefer-unquoted-annotations findings.",
        "Details: smelt explain typing/prefer-unquoted-annotations · evidence per finding: --verbose",
    ]


@pytest.mark.parametrize(
    ("rule", "reason"),
    [
        ("layout/module-logger-name-convention", "missing_policy"),
        ("modeling/prefer-error-name", "disabled"),
    ],
)
def test_native_and_python_name_the_skipped_rule_in_json(
    exceptions_project: Path, rule: str, reason: str
) -> None:
    config = exceptions_project / "smelt.yml"
    config.write_text(
        "version: 5\nproject: {root_packages: [app]}\n"
        "rules: {modeling/prefer-error-name: off}\n",
        encoding="utf-8",
    )
    args = ("--select", rule, "--format", "json")
    code, report, fell_back = _check(exceptions_project, args, native=True)
    assert not fell_back
    assert (code, report) == _check(exceptions_project, args, native=False)[:2]
    assert code == 0
    assert json.loads(report)["scope"]["not_evaluated"] == {
        "rule": rule,
        "reason": reason,
    }


@pytest.mark.parametrize("native", [True, False], ids=["native", "python"])
def test_repeated_selectors_equal_one_comma_separated_list(
    exceptions_project: Path, *, native: bool
) -> None:
    repeated = (
        *("--select", "modeling/prefer-error-name", "--select", "layout,typing"),
        *("--format", "json"),
    )
    joined = (
        *("--select", "modeling/prefer-error-name,layout,typing"),
        *("--format", "json"),
    )

    code, report, fell_back = _check(exceptions_project, repeated, native=native)

    assert not fell_back
    assert (code, report) == _check(exceptions_project, joined, native=native)[:2]
    assert code == 1
    rules = json.loads(report)["scope"]["rules"]
    assert "modeling/prefer-error-name" in rules
    assert "layout/duplicate-module-prefix" in rules
    assert "layout/definition-order" in rules
    assert any(rule.startswith("typing/") for rule in rules)


def test_redirected_suggestions_apply_to_lf_and_crlf_files(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: {max: 1}}\n"
            ),
            "app/__init__.py": "",
        },
    )
    source = b"def connect(user, run):\n    return user, run\n"
    (root / "app/lf.py").write_bytes(source)
    (root / "app/crlf.py").write_bytes(source.replace(b"\n", b"\r\n"))
    code, patch, _ = _check(root, ("--diff", "--suggestions"), native=True)
    assert code == 1
    assert b"+def connect(user, *, run):\n" in patch
    assert b"+def connect(user, *, run):\r\n" in patch
    subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", "-"],  # noqa: S607 -- Use the Git executable selected by PATH.
        cwd=root,
        input=patch,
        check=True,
        timeout=30,
    )
    expected = source.replace(b"user, run):", b"user, *, run):")
    assert (root / "app/lf.py").read_bytes() == expected
    assert (root / "app/crlf.py").read_bytes() == expected.replace(b"\n", b"\r\n")


def test_fix_reports_when_another_run_can_continue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    steps = "".join(
        f"\n    def step_{i}(self):\n        return self.get() + {i}\n"
        for i in range(1, 15)
    )
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {layout/callee-before-caller: on}\n"
            ),
            "app/__init__.py": "",
            "app/service.py": "class Service:\n    def get(self):\n        return 1\n"
            + steps,
        },
    )
    args = ["check", "--config", str(root / "smelt.yml"), "--fix"]
    assert main(args) == 1
    assert "pass limit reached" in capsys.readouterr().out
    assert main(args) == 1
    assert "run --fix again" in capsys.readouterr().out
    assert main(args) == 0
    assert "pass limit reached" not in capsys.readouterr().out


def test_native_check_leaves_the_rule_view_to_python(exceptions_project: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    selected = ("--select", "modeling/prefer-error-name")
    code, report, fell_back = _check(exceptions_project, selected, native=True)

    assert fell_back
    assert report.startswith(b"modeling/prefer-error-name")
    assert (code, report) == _check(exceptions_project, selected, native=False)[:2]
    verbose = (*selected, "--verbose")
    code, report, fell_back = _check(exceptions_project, verbose, native=True)
    assert not fell_back
    assert (code, report) == _check(exceptions_project, verbose, native=False)[:2]


def _check(
    root: Path, args: tuple[str, ...], *, native: bool, domain: str | None = None
) -> tuple[int, bytes, bool]:
    env = {**os.environ, "SMELT_TRACE": "1"}
    env.pop("NO_COLOR", None)
    if native:
        env.pop("SMELT_NATIVE_CHECK", None)
    else:
        env["SMELT_NATIVE_CHECK"] = "0"
    done = subprocess.run(
        [str(NATIVE), *([domain] if domain else []), "check", *args],
        cwd=root,
        capture_output=True,
        check=False,
        env=env,
        timeout=120,
    )
    return done.returncode, done.stdout, _FALLBACK in done.stderr


@pytest.mark.parametrize("domain", ["style", "architecture"])
@pytest.mark.parametrize(
    "select",
    [
        pytest.param((), id="configured"),
        pytest.param(("--select", "ALL"), id="all"),
        pytest.param(("--select", "api"), id="mixed-family"),
    ],
)
def test_domain_check_matches_python_and_limits_the_report(
    domain: str, select: tuple[str, ...]
) -> None:
    root = FIXTURES / "rust_parity_layers"
    args = ("--format", "json", *select)
    code, report, fell_back = _check(root, args, native=True, domain=domain)
    assert not fell_back
    assert (code, report) == _check(root, args, native=False, domain=domain)[:2]
    result = json.loads(report)
    allowed = {r.code for r in build_rule_set().checked_in(RuleDomain(domain)).rules}
    scoped = set(result["scope"]["rules"])
    assert scoped <= allowed
    assert {v["rule"] for v in result["violations"]} <= scoped
    combined = json.loads(_check(root, args, native=True)[1])
    assert scoped == set(combined["scope"]["rules"]) & allowed
    assert result["violations"] == [
        item for item in combined["violations"] if item["rule"] in allowed
    ]


@pytest.mark.parametrize("scope", ["--changed", "--staged"])
@pytest.mark.parametrize("domain", ["style", "architecture"])
def test_domain_comparison_filters_both_revisions(
    tmp_path: Path, scope: str, domain: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "architecture: {layer_root: app, layers: {domain: [], ui: [domain]}}\n"
                "rules: {complexity/excess-positional-parameters: {max: 2}}\n"
            ),
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/ui/__init__.py": "class Widget: pass\n",
            "app/domain/original.py": "from app.ui import Widget\ndef f(a, b, c): pass\n",
        },
    )
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    (root / "app/domain/new.py").write_text(
        "from app.ui import Widget\ndef g(a, b, c): pass\n", encoding="utf-8"
    )
    _git(root, "add", "-A")
    args = (scope, "--format", "json")
    code, report, fell_back = _check(root, args, native=True, domain=domain)
    assert not fell_back
    assert (code, report) == _check(root, args, native=False, domain=domain)[:2]
    expected = {
        "style": "complexity/excess-positional-parameters",
        "architecture": "architecture/forbidden-layer-dependency",
    }
    assert [
        (item["path"], item["rule"]) for item in json.loads(report)["violations"]
    ] == [("app/domain/new.py", expected[domain])]


def test_style_audit_does_not_retire_an_architecture_suppression(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "architecture: {layer_root: app, layers: {domain: [], ui: [domain]}}\n"
            ),
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/ui/__init__.py": "class Widget: pass\n",
            "app/domain/widget.py": (
                "from app.ui import Widget  # smelt: ignore[architecture/forbidden-layer-dependency] -- transitional\n"
            ),
        },
    )
    args = ("--format", "json")
    code, report, _ = _check(root, args, native=True, domain="style")
    assert code == 0
    assert json.loads(report)["violations"] == []
    _, architecture, _ = _check(root, args, native=True, domain="architecture")
    assert json.loads(architecture)["summary"]["suppressed"] == 1


def test_style_check_skips_configured_strict_coverage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {architecture/uncovered-source: on}\n"
            ),
            "app/__init__.py": "",
            "app/logic.py": "pass\n",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(root, args, native=True, domain="style")
    assert not fell_back
    assert (code, report) == _check(root, args, native=False, domain="style")[:2]
    assert "architecture/uncovered-source" not in json.loads(report)["scope"]["rules"]
    architecture = _check(root, args, native=True, domain="architecture")
    assert (
        "architecture/uncovered-source" in json.loads(architecture[1])["scope"]["rules"]
    )
    assert main(["style", "check", "--strict-coverage"]) == 2
    assert "--strict-coverage" in capsys.readouterr().err


def test_domain_rejects_a_selector_from_another_domain(
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = FIXTURES / "rust_parity_layers/smelt.yml"
    assert (
        main(
            [
                "--config",
                str(config),
                "style",
                "check",
                "--select",
                "architecture/import-cycle",
            ]
        )
        == 2
    )
    assert "architecture/import-cycle" in capsys.readouterr().err


@pytest.fixture
def in_process_python_report(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> Callable[[Path, tuple[str, ...]], tuple[int, bytes]]:
    def run(root: Path, args: tuple[str, ...]) -> tuple[int, bytes]:
        monkeypatch.chdir(root)
        monkeypatch.delenv("NO_COLOR", raising=False)
        code = main(["check", *args])
        captured = capsysbinary.readouterr().out
        return code, _with_process_line_endings(captured)

    return run


def _with_process_line_endings(captured: bytes) -> bytes:
    return captured.replace(b"\n", os.linesep.encode())


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("project", PROJECTS)
def test_native_check_writes_the_python_report(
    in_process_python_report: Callable[[Path, tuple[str, ...]], tuple[int, bytes]],
    project: str,
    variant: str,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = FIXTURES / project
    code, report, fell_back = _check(root, VARIANTS[variant], native=True)

    assert (code, report) == in_process_python_report(root, VARIANTS[variant])
    assert fell_back == ((project, variant) in PYTHON_ONLY)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("member", MEMBERS)
def test_native_check_in_a_member_writes_the_python_report(
    in_process_python_report: Callable[[Path, tuple[str, ...]], tuple[int, bytes]],
    member: str,
    variant: str,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = FIXTURES / member
    code, report, fell_back = _check(root, VARIANTS[variant], native=True)

    assert (code, report) == in_process_python_report(root, VARIANTS[variant])
    assert not fell_back


def test_native_check_writes_no_report_when_the_interpreter_does_not_answer(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    env = {
        **os.environ,
        "SMELT_TRACE": "1",
        "SMELT_PYTHON": str(tmp_path / "missing-python"),
    }

    done = subprocess.run(
        [str(NATIVE), "check"],
        cwd=FIXTURES / "rust_parity_package_imports",
        capture_output=True,
        check=False,
        env=env,
        timeout=120,
    )

    assert done.returncode == 2
    assert done.stdout == b""
    assert _FALLBACK in done.stderr


@pytest.mark.parametrize(("pattern", "exit_code"), [(r"\p{L}+-\d+", 1), (r"(?=x)", 2)])
def test_native_check_agrees_with_python_on_skip_reason_patterns(
    tmp_path: Path, pattern: str, exit_code: int
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\n"
                "project: {root_packages: [app], test_roots: [tests]}\n"
                f"rules: {{tests/missing-skip-reason: {{state: on, reason_pattern: '{pattern}'}}}}\n"
            ),
            "app/__init__.py": "",
            "tests/test_app.py": "import pytest\n@pytest.mark.skip\ndef test_app(): ...\n",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == exit_code
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert fell_back == (exit_code == 2)


def test_test_support_conventions_have_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project:
                  root_packages: [app]
                  test_roots: [tests]
                  exclude: {tests/generated.py: Generated input.}
                style: {docstrings: interfaces, comments: forbid}
                tests: {quality_exclude: [tests/lifecycles.py]}
                rules:
                  meta/missing-tool-suppression-reason: on
                  tests/missing-outcome-check: on
                ignore:
                  - rule: layout/forbidden-comment
                    paths: [tests/fakes.py]
                    reason: Keep the upstream example.
                """,
            "app/__init__.py": "",
            "tests/lifecycles.py": (
                "def released_on_exit(gate):\n"
                '    """Set the gate on exit."""\n'
                "    # Wake the waiter.\n"
                "    gate.set()\n"
                "    gate.reset()  # pylint: disable=no-member\n"
            ),
            "tests/fakes.py": (
                "# Upstream example.\n"
                "def test_scenario():\n"
                '    """Scenario."""  # smelt: ignore[layout/forbidden-docstring] -- used by the runner\n'
                "    run()\n"
            ),
            "tests/generated.py": "# Generated.\n",
        },
    )
    args = ("--strict-coverage", "--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {
        (v["rule"], v["path"], v["line"]) for v in json.loads(report)["violations"]
    } == {
        ("layout/forbidden-docstring", "tests/lifecycles.py", 2),
        ("layout/forbidden-comment", "tests/lifecycles.py", 3),
        ("meta/missing-tool-suppression-reason", "tests/lifecycles.py", 5),
    }


@pytest.mark.parametrize("output", ["text", "json"])
def test_project_word_reports_keep_prompts_private(tmp_path: Path, output: str) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/words.py]
                rules: {project/domain-text: on}
            """,
            ".smelt/words.py": """
                from smelt.rules import forbid, strings
                forbid("project/domain-text", strings.containing_words("watchlist"),
                       hint="Inject the prompt.")
            """,
            "app/__init__.py": 'PROMPT = "Private instructions for the watchlist"',
        },
    )
    args = ("--format", output)
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert b"watchlist" in report
    assert b"Inject the prompt." in report
    assert b"Private instructions" not in report


def test_opaque_assertion_has_the_same_native_and_python_report(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    source = (
        "def test_export(paths):\n    assert any(p.suffix == '.csv' for p in paths)\n"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "tests: {quality_exclude: ['tests/excluded/**']}\n"
                "rules: {tests/opaque-assertion: on}\n"
            ),
            "app/__init__.py": "",
            "tests/test_export.py": source,
            "tests/excluded/test_export.py": source,
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [finding] = json.loads(report)["violations"]
    assert finding["rule"] == "tests/opaque-assertion"
    assert finding["path"] == "tests/test_export.py"
    assert "severity" not in finding
    assert (finding["line"], finding["column"]) == (2, 5)
    assert finding["fix"] is None
    assert b".csv" not in report


def test_the_native_check_takes_every_limit(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    limits = ", ".join(f"{code}: {{max: 1}}" for code in LIMIT_RULES.values())
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{root_packages: [app]}}\nrules: {{{limits}}}\n",
            "app/__init__.py": "",
            "app/core.py": (
                "def save(first, second): ...\n\n\n"
                "class Order:\n"
                "    def __init__(self, first, second, *, third): ...\n"
            ),
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {v["rule"] for v in json.loads(report)["violations"]} == {
        "complexity/excess-constructor-parameters",
        "complexity/excess-positional-parameters",
    }


def test_document_budgets_have_the_same_native_and_python_report(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
docs:
  prose_budgets:
    "**/SKILL.md": 2
    README.md: 10
""",
            "app/__init__.py": "",
            "README.md": "One word",
            ".agents/skills/run/SKILL.md": "One too many",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert json.loads(report)["violations"][0]["path"] == ".agents/skills/run/SKILL.md"


def test_markdown_rules_have_the_same_native_and_python_report(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {root_packages: [app]}
docs:
  allow: ["docs/*.md"]
  markdown: ["docs/**/*.md"]
  prose_budgets: {"old/*.md": 10}
rules:
  docs/missing-document-budget: on
""",
            "app/__init__.py": "",
            "docs/guide.md": "# Heading\n\nThree words here.",
            "other.md": "Out of scope.",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {(v["rule"], v["path"]) for v in json.loads(report)["violations"]} == {
        ("docs/missing-document-budget", "docs/guide.md"),
        ("docs/forbidden-document", "other.md"),
    }
    assert b"matches no file" in report


def test_document_globs_match_only_declared_member_paths(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {workspace: uv}
docs:
  allow: ["{member}/*.md"]
  markdown: ["{member}/*.md"]
  prose_budgets: {"{member}/README.md": 1}
rules:
  docs/missing-document-budget: on
""",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/v1.0", "tools"]',
            "libs/v1.0/src/lib/__init__.py": "",
            "libs/v1.0/README.md": "two words",
            "libs/v1x0/README.md": "",
            "tools/src/tool/__init__.py": "",
            "tools/guide.md": "",
            "README.md": "",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    data = json.loads(report)
    assert not data["configuration_diagnostics"]
    assert {(v["rule"], v["path"]) for v in data["violations"]} == {
        ("docs/forbidden-document", "README.md"),
        ("docs/excess-document-words", "libs/v1.0/README.md"),
        ("docs/forbidden-document", "libs/v1x0/README.md"),
        ("docs/missing-document-budget", "tools/guide.md"),
    }


@pytest.mark.parametrize("name", ["", "log-ger", "app.logger", "class"])
def test_native_check_rejects_the_logger_names_python_rejects(
    tmp_path: Path, name: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\n"
                "project: {root_packages: [app]}\n"
                f"style: {{module_logger_name: '{name}'}}\n"
            ),
            "app/__init__.py": "",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, fell_back) == (2, True)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]


def test_native_module_names_match_python_and_detect_staged_imports(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
rules:
  layout/excess-module-name-parts: {state: on, max: 2}
overrides:
  - match: app.auth
    rules:
      layout/duplicate-module-prefix: on
      layout/excess-module-name-parts: {max: 1}
""",
            "app/auth/oauth_popup.py": "",
            "app/auth/oauth_state.py": "",
            "app/router.py": "import app.auth.oauth_popup\n",
        },
    )
    args = ("--format", "json", "--show-coverage")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert (code, fell_back) == (1, False)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {(v["rule"], v["path"]) for v in json.loads(report)["violations"]} == {
        ("layout/excess-module-name-parts", "app/auth/oauth_popup.py"),
        ("layout/excess-module-name-parts", "app/auth/oauth_state.py"),
    }

    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "import only the popup")
    write_project(
        tmp_path, {"app/router.py": "from app.auth import oauth_popup, oauth_state\n"}
    )
    _git(tmp_path, "add", "app/router.py")
    write_project(tmp_path, {"app/router.py": ""})
    staged = ("--staged", "--format", "json")
    code, report, fell_back = _check(tmp_path, staged, native=True)
    assert (code, fell_back) == (1, False)
    assert (code, report) == _check(tmp_path, staged, native=False)[:2]
    [finding] = json.loads(report)["violations"]
    assert finding["rule"] == "layout/duplicate-module-prefix"


def test_native_boolean_limits_match_python_and_detect_changed_operands(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    source = "if (\n    enabled and (ready or cached)\n): serve()\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
rules:
  complexity/excess-boolean-terms: {state: on, max: 3}
  complexity/excess-boolean-nesting: on
overrides:
  - match: app.service
    rules:
      complexity/excess-boolean-terms: {max: 2}
      complexity/excess-boolean-nesting: {max: 0}
""",
            "app/__init__.py": source,
            "app/service/__init__.py": source,
        },
    )
    args = ("--format", "json", "--show-coverage")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {(v["rule"], v["path"]) for v in json.loads(report)["violations"]} == {
        ("complexity/excess-boolean-terms", "app/service/__init__.py"),
        ("complexity/excess-boolean-nesting", "app/service/__init__.py"),
    }

    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "record original conditions")
    changed = ("--changed", "--format", "json")
    assert _check(tmp_path, changed, native=True)[0] == 0
    write_project(
        tmp_path, {"app/service/__init__.py": source.replace("cached", "fresh")}
    )
    code, report, fell_back = _check(tmp_path, changed, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, changed, native=False)[:2]
    assert len(json.loads(report)["violations"]) == 2


def test_native_reserved_libraries_match_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture:
                  third_party:
                    app.*.adapter: [yaml]
            """,
            "app/__init__.py": "",
            "app/orders/adapter/parse.py": "import yaml",
            "app/orders/other.py": "import yaml",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert (code, fell_back) == (1, False)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [finding] = json.loads(report)["violations"]
    assert finding["source_module"] == "app.orders.other"
    assert finding["expected"]["modules"] == ["app.*.adapter"]


def test_native_import_rules_match_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/rules.py]
                rules: {project/entry: on}
                architecture:
                  features: {root: app.features}
                  layers:
                    contract: []
                    service: []
                  feature_paths:
                    contract: .
                    service: service
                  packages:
                    accounts:
                      match: app.features.accounts
                      public: [".", service, api]
                      public_by_consumer:
                        app.features.**: [".", service]
                        app.features.orders: [".", api]
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/accounts/__init__.py": "",
            "app/features/accounts/service.py": "",
            "app/features/accounts/api.py": "",
            "app/features/orders/__init__.py": """
                from ..accounts import service
                from ..accounts import api
                import app.features.accounts
            """,
            ".smelt/rules.py": """
                from smelt.rules import imports, require
                require("project/entry", imports.from_layer("contract").cross_feature().through(".", "api"),
                        hint="Use the facade or api.")
            """,
        },
    )
    args = ("--format", "json", "--select", "api/forbidden-module-import,project/entry")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    found = json.loads(report)["violations"]
    assert sorted((item["rule"], item["line"]) for item in found) == [
        ("api/forbidden-module-import", 1),
        ("api/forbidden-module-import", 2),
        ("project/entry", 1),
    ]
    assert [
        item["expected"]["public"] for item in found if item["rule"].startswith("api/")
    ] == [
        ["app.features.accounts"],
        ["app.features.accounts"],
    ]


def test_native_call_placement_matches_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    router = "from fastapi_canon import Router\nrouter = Router()"
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                extensions: [.smelt/rules.py]
            """,
            ".smelt/rules.py": """
                from smelt.rules import calls, require
                require("project/router-placement", calls.to("fastapi_canon.Router")
                        .only_in_modules("app.root", "app.*.presentation.router"),
                        hint="Declare routers in the root or a feature router.")
            """,
            "app/__init__.py": "",
            "app/root/__init__.py": router,
            "app/root/other.py": """
                def build():
                    from fastapi_canon import Router as Api
                    return Api()
            """,
            "app/orders/presentation/router.py": router,
        },
    )
    args = ("--format", "json", "--select", "project/router-placement")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert (code, fell_back) == (1, False)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [finding] = json.loads(report)["violations"]
    assert finding["source_module"] == "app.root.other"
    assert finding["expected"]["allowed"] == ["app.root", "app.*.presentation.router"]


def test_native_project_scope_diagnostics_match_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture: {shared: [app]}
                extensions: [.smelt/rules.py]
                rules: {project/names: on, project/text: on, project/all: on, project/handler: on}
            """,
            "app/__init__.py": "",
            ".smelt/rules.py": """
                from smelt.rules import classes, comments, forbid, require
                forbid("project/names", classes.named("Bad").in_package("old"), hint="Rename.")
                forbid("project/text", comments.containing_words("just").excluding_package("old"), hint="Explain.")
                forbid("project/all", classes.named("Bad").excluding_package("app"), hint="Rename.")
                require("project/handler", classes.named("Handler").method("run").is_async(), hint="Define async run.")
            """,
        },
    )
    args = ("--strict-coverage", "--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert {(v["rule"], v["line"]) for v in json.loads(report)["violations"]} == {
        ("meta/unknown-project-rule-package", 2),
        ("meta/unused-project-rule-exclusion", 3),
        ("meta/empty-project-rule-scope", 4),
        ("meta/empty-project-rule-target", 5),
    }


@pytest.mark.parametrize("native", [True, False], ids=["native", "python"])
def test_strict_coverage_asks_for_layers_alike_in_every_scope(
    tmp_path: Path, *, native: bool
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
            "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\n",
            "services/api/smelt.yml": (
                "architecture:\n  layers:\n    domain: []\n"
                "  root_paths:\n    domain: domain\n"
            ),
            "services/api/src/api/__init__.py": "",
            "services/api/src/api/domain/model.py": "VALUE = 1\n",
            "services/api/src/api/loose.py": "VALUE = 1\n",
            "services/jobs/src/jobs/__init__.py": "",
            "services/jobs/src/jobs/run.py": "VALUE = 1\n",
        },
    )
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "initial")
    changed = tmp_path / "services/jobs/src/jobs/run.py"
    changed.write_text("VALUE = 2\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")

    for scope in ((), ("--changed",), ("--staged",)):
        args = (*scope, "--strict-coverage", "--format", "json")
        code, report, _ = _check(tmp_path, args, native=native)

        assert code == 1, scope
        assert [
            (found["rule"], found["path"]) for found in json.loads(report)["violations"]
        ] == [("architecture/uncovered-source", "services/api/src/api/loose.py")]


def test_native_check_lists_ignore_entries_like_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: on}\n"
                "ignore:\n  - {rule: complexity/excess-positional-parameters, "
                "paths: [app/m.py], reason: External signature.}\n"
            ),
            "app/__init__.py": "",
            "app/m.py": "def f(a, b, c, d, e, g):\n    return 1\n",
        },
    )
    code, report, fell_back = _check(tmp_path, ("--verbose",), native=True)

    assert (code, report) == _check(tmp_path, ("--verbose",), native=False)[:2]
    assert not fell_back
    summary, heading, entry = report.decode().splitlines()[-3:]
    assert summary.endswith("· 1 ignored by policy · 2 modules")
    assert (heading, entry) == (
        "Ignored by policy:",
        "  smelt.yml ignore[0]: 1 complexity/excess-positional-parameters in "
        "app/m.py — External signature.",
    )


@pytest.mark.parametrize("version", ["", "version: 5\n"], ids=["inherited", "legacy"])
def test_native_check_applies_workspace_default_to_member_layers(
    tmp_path: Path, version: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nextends: base.yml\nproject: {workspace: uv}\n",
            "base.yml": "architecture: {third_party: {}}\n",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["api"]\n',
            "api/smelt.yml": version
            + """\
architecture:
  layers:
    domain: []
    web: []
    cli: []
  layer_modules:
    domain: [api.domain]
    web: [api.web]
    cli: [api.cli]
  third_party:
    web: [httpx]
    cli: any
""",
            "api/src/api/__init__.py": "",
            "api/src/api/domain.py": "import httpx\n",
            "api/src/api/web.py": "import httpx\n",
            "api/src/api/cli.py": "import httpx\n",
        },
    )

    args = ("--format", "concise")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert not fell_back
    assert code == 1
    assert b"domain.py:1:" in report
    assert b"architecture/forbidden-layer-dependency" in report
    assert b"web.py:" not in report
    assert b"cli.py:" not in report


def test_native_check_names_unjudged_ignore_entries_like_python(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {workspace: uv, root_packages: [alpha]}\n"
                "rules: {modeling/duplicate-str-enum: on}\n"
                "ignore:\n  - {rule: modeling/duplicate-str-enum, "
                "paths: [a/src/alpha/gone.py], reason: Probe.}\n"
            ),
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["a", "b"]\n',
            "a/src/alpha/__init__.py": "",
            "b/src/beta/__init__.py": "",
        },
    )
    code, report, fell_back = _check(tmp_path, ("--verbose",), native=True)

    assert (code, report) == _check(tmp_path, ("--verbose",), native=False)[:2]
    assert not fell_back
    assert report.decode().splitlines()[-2:] == [
        "Not checked for being unused, because workspace members are missing from "
        "the analysis: ignore[0]",
        "  b: not in project.root_packages: beta",
    ]


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        pytest.param(
            "local.yml", b"local.yml uses version 7, which smelt", id="newer-release"
        ),
        pytest.param(
            "pkg:house_policy/base.yml", b"run `smelt style sync`", id="package"
        ),
    ],
)
def test_native_check_leaves_an_unreadable_base_to_python(
    tmp_path: Path, base: str, expected: bytes
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "local.yml": "version: 7\n",
            "smelt.yml": (
                f"version: 5\nextends: [{base}]\nproject: {{root_packages: [app]}}\n"
            ),
            "app/__init__.py": "",
        },
    )
    args = ("--format", "json")

    code, report, fell_back = _check(tmp_path, args, native=True)

    assert fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert code == 2
    assert expected in report


def test_native_check_writes_workspace_layout_findings(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\n"
                "project: {workspace: uv, workspace_layout: src}\n"
                "rules:\n"
                "  architecture/undeclared-member-dependency: on\n"
                "  layout/workspace-layout-convention: on\n"
            ),
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
            "services/backend/pyproject.toml": '[project]\nname = "backend"\n',
            "services/backend/backend/__init__.py": "",
        },
    )

    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == 1
    assert b"layout/workspace-layout-convention" in report
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert not fell_back


def test_v4_checks_the_declared_imports_and_closest_rule(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
architecture:
  layer_root: app
  layers:
    domain: []
    application: [domain]
    presentation: [application]
  third_party:
    application: [pydantic]
    presentation: [fastapi]
overrides:
  - match: [app.application, app.presentation]
    rules: {complexity/excess-positional-parameters: {state: on, max: 1}}
  - match: app.presentation
    rules: {complexity/excess-positional-parameters: {state: on, max: 2}}
  - match: app.*
    rules: {complexity/excess-positional-parameters: off}
""",
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/application/__init__.py": "import pydantic\nimport fastapi\ndef run(a, b): return a + b\n",
            "app/presentation/__init__.py": "import fastapi\nimport sqlalchemy\ndef view(a, b): return a + b\n",
        },
    )
    args = ("--format", "concise")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert code == 1
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert not fell_back
    assert report.count(b"architecture/forbidden-layer-dependency") == 2
    assert report.count(b"complexity/excess-positional-parameters") == 1


@pytest.mark.parametrize("variant", COMPARISONS)
def test_native_changed_check_writes_the_python_report(
    tmp_path: Path, variant: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root, _ = _changed_repository(tmp_path)
    code, report, fell_back = _check(root, COMPARISONS[variant], native=True)

    assert (code, report) == _check(root, COMPARISONS[variant], native=False)[:2]
    assert not fell_back


@pytest.mark.parametrize("variant", COMPARISONS)
def test_native_staged_check_writes_the_python_report(
    tmp_path: Path, variant: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root, restored = _changed_repository(tmp_path)
    staged = restored[: len(restored) // 2 + 1]
    for path in staged:
        _git(root, "add", path.relative_to(root).as_posix())
    with staged[0].open("a", encoding="utf-8") as source:
        source.write("\nimport os\nvalue = eval('1')\n")
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write("\nnot: [valid\n")
    args = ("--staged", *(arg for arg in COMPARISONS[variant] if arg != "--changed"))
    code, report, fell_back = _check(root, args, native=True)

    assert (code, report) == _check(root, args, native=False)[:2]
    assert not fell_back


@pytest.mark.parametrize("variant", COMPARISONS)
def test_native_staged_check_of_an_unread_file_writes_the_python_report(
    tmp_path: Path, variant: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = tmp_path / "project"
    shutil.copytree(FIXTURES / "rust_parity_architecture", root)
    (root / "notes.txt").write_text("first\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "base")
    (root / "notes.txt").write_text("second\n")
    _git(root, "add", "notes.txt")
    args = ("--staged", *(arg for arg in COMPARISONS[variant] if arg != "--changed"))
    code, report, fell_back = _check(root, args, native=True)

    assert (code, report) == _check(root, args, native=False)[:2]
    assert not fell_back


@pytest.mark.parametrize(
    "scope",
    [
        pytest.param(("--changed",), id="changed"),
        pytest.param(("--staged",), id="staged"),
        pytest.param(("app/orders",), id="path-filter"),
    ],
)
def test_partial_checks_leave_allowances_unassessed(
    tmp_path: Path, scope: tuple[str, ...]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              features: {root: app}
              layers: {domain: []}
              feature_paths: {domain: domain}
              cross_feature: {allow: ["domain -> domain"]}
            rules: {meta/unused-allowance: on}
        """,
            "app/__init__.py": "",
            "app/orders/__init__.py": "",
            "app/orders/domain/__init__.py": "",
            "app/users/__init__.py": "",
            "app/users/domain/__init__.py": "",
        },
    )
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    write_project(root, {"app/orders/domain/model.py": "class Model: pass\n"})
    _git(root, "add", "-A")
    args = ("--show-coverage", "--format", "json", *scope)
    code, report, fell_back = _check(root, args, native=True)
    assert (code, report) == _check(root, args, native=False)[:2]
    assert not fell_back
    data = json.loads(report)
    assert data["coverage"]["allowance_usage"][0]["status"] == "unassessed"
    assert "meta/unused-allowance" not in {v["rule"] for v in data["violations"]}


@pytest.mark.parametrize("output", ["text", "json"])
def test_native_feature_dependencies_match_python(tmp_path: Path, output: str) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              features: app.features
              layers: {contracts: [], application: [contracts]}
              cross_feature:
                dependencies: {orders: [users]}
                exposes: {users: [contracts]}
            rules: {meta/unused-allowance: on}
        """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            "app/features/orders/__init__.py": "",
            "app/features/orders/application/__init__.py": "",
            "app/features/orders/application/place.py": "import app.features.users.application\n",
            "app/features/users/__init__.py": "",
            "app/features/users/application/__init__.py": "",
            "app/features/users/contracts/__init__.py": "",
        },
    )
    args = ("--show-coverage", "--format", output)
    code, report, fell_back = _check(root, args, native=True)

    assert (code, report) == _check(root, args, native=False)[:2]
    assert not fell_back
    assert b"users does not expose application" in report
    assert b"exposes.users[0]" in report


def _changed_repository(tmp_path: Path) -> tuple[Path, list[Path]]:
    root = tmp_path / "project"
    shutil.copytree(FIXTURES / "rust_parity_architecture", root)
    sources = sorted(root.rglob("*.py"))[::2]
    contents = {path: path.read_bytes() for path in sources}
    for path in sources:
        path.write_bytes(b"")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "branch", "base")
    for path, content in contents.items():
        path.write_bytes(content)
    return root, sources


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],  # noqa: S607 -- Use the Git executable selected by PATH.
        cwd=root,
        check=True,
        capture_output=True,
        timeout=30,
    )


def test_static_rules_run_natively_and_read_the_index(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    file = ".smelt/rules/names.py"
    declarations = """
        from smelt.rules import classes, forbid
        forbid("project/forbidden-name", classes.named("Helper"), hint="Choose a specific name.")
    """
    write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            extensions: [.smelt/rules/*.py]
            rules: {project/forbidden-name: on}
        """,
            "app/__init__.py": "",
            file: declarations.replace("Helper", "Other"),
        },
    )
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    write_project(
        tmp_path, {file: declarations, "app/__init__.py": "class Helper: pass\n"}
    )
    _git(tmp_path, "add", file, "app/__init__.py")
    args = ("--format", "json", "--show-coverage")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert not fell_back
    assert code == 1
    assert b"project/forbidden-name" in report
    assert (code, report) == _check(tmp_path, args, native=False)[:2]

    write_project(tmp_path, {file: "raise RuntimeError()"})
    staged = ("--staged", *args)
    code, report, fell_back = _check(tmp_path, staged, native=True)
    assert not fell_back
    assert code == 1
    assert b"project/forbidden-name" in report
    assert (code, report) == _check(tmp_path, staged, native=False)[:2]


def test_native_check_reports_unmatched_policy_names_like_python(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "architecture:\n  third_party:\n    app.other: [yamll]\n"
            ),
            "app/__init__.py": "",
            "app/m.py": "import yaml\n",
            "app/other.py": "",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert not fell_back
    assert json.loads(report)["configuration_diagnostics"] == [
        {
            "path": "smelt.yml",
            "key": "architecture.third_party.app.other",
            "message": "yamll matches no analyzed import, installed module or "
            "declared dependency; did you mean yaml?",
        }
    ]


def test_native_check_lets_a_child_off_cancel_a_base_rule_without_its_policy(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {typing/redundant-future-annotations: on}\n",
            "smelt.yml": "version: 5\nextends: [base.yml]\nproject: {root_packages: [app]}\n"
            "style: {future_annotations: forbid}\n"
            "rules: {typing/redundant-future-annotations: off}\n",
            "app/__init__.py": "",
        },
    )
    args = ("--format", "json")

    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, fell_back) == (0, False)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]


@pytest.mark.parametrize(
    ("project", "exit_code", "skipped"),
    [
        pytest.param("", 0, "missing_policy", id="dormant"),
        pytest.param("rules: {modeling: off}\n", 0, "disabled", id="family-off"),
        pytest.param(
            "rules: {modeling/prefer-domain-exception: off}\n", 0, "disabled", id="off"
        ),
        pytest.param("style: {errors: {base: app.E}}\n", 1, None, id="awake"),
        pytest.param(
            "overrides: [{match: app, style: {errors: {base: app.E}}}]\n",
            1,
            None,
            id="awake-in-a-package",
        ),
    ],
)
def test_native_check_treats_dormant_rules_like_python(
    tmp_path: Path, project: str, exit_code: int, skipped: str | None
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    rule = "modeling/prefer-domain-exception"
    write_project(
        tmp_path,
        {
            "base.yml": f"rules: {{{rule}: on}}\n",
            "smelt.yml": "version: 5\nextends: [base.yml]\n"
            f"project: {{root_packages: [app]}}\n{project}",
            "app/__init__.py": "class E(Exception): ...\n"
            "def f(): raise RuntimeError('x')\n",
        },
    )
    results = {}
    for args in (("--format", "json"), ("--select", rule, "--format", "json")):
        code, report, fell_back = _check(tmp_path, args, native=True)
        assert (code, report) == _check(tmp_path, args, native=False)[:2]
        assert (code, fell_back) == (exit_code, False)
        results[args] = json.loads(report)

    full, selected = results.values()
    assert (rule in full["scope"]["rules"]) == (skipped is None)
    assert selected["scope"].get("not_evaluated") == (
        {"rule": rule, "reason": skipped} if skipped else None
    )


def test_native_check_reports_an_own_entry_without_its_policy(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {modeling/prefer-domain-exception: on}\n",
            "smelt.yml": "version: 5\nextends: [base.yml]\n"
            "project: {root_packages: [app]}\n"
            "rules: {modeling/prefer-domain-exception: on}\n",
            "app/__init__.py": "",
        },
    )
    args = ("--format", "json")

    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, fell_back) == (2, True)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]


def test_native_check_reads_extended_lists_like_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {layout/module-name-convention: on}\n"
            "style: {forbidden_names: [utils]}\n",
            "smelt.yml": "version: 5\nextends: [base.yml]\n"
            "project: {root_packages: [app]}\n"
            "style: {forbidden_names: {extend: [manager]}}\n",
            "app/__init__.py": "",
            "app/manager.py": "",
            "app/utils.py": "",
        },
    )
    args = ("--format", "json")

    code, report, fell_back = _check(tmp_path, args, native=True)

    assert (code, fell_back) == (1, False)
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    paths = {item["path"] for item in json.loads(report)["violations"]}
    assert paths == {"app/manager.py", "app/utils.py"}


def test_inline_dict_lookup_has_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {idioms/inline-dict-lookup: on}\n",
            "app/__init__.py": "rate = amount * {'': 1, 'k': 1000, 'm': 1000000}[scale]\n",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [item] = json.loads(report)["violations"]
    assert item["rule"] == "idioms/inline-dict-lookup"
    assert item["expected"] == {"form": "subscript", "entries": 3}


def test_discriminator_policy_has_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nstyle: {discriminator_name: type}\n",
            "app/__init__.py": "from typing import Annotated\nfrom pydantic import Field\nEvent = Annotated[A | B, Field(discriminator='kind')]\n",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [item] = json.loads(report)["violations"]
    assert item["expected"] == {"actual": "kind", "discriminator_name": "type"}


def test_discriminator_position_has_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nstyle: {discriminator_position: first}\n",
            "app/__init__.py": "from dataclasses import dataclass\nfrom typing import Literal\n@dataclass\nclass Started:\n    sensor: str\n    kind: Literal['started'] = 'started'\n@dataclass\nclass Stopped:\n    kind: Literal['stopped']\n    reason: str\ntype Event = Started | Stopped\n",
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [item] = json.loads(report)["violations"]
    assert item["rule"] == "modeling/misplaced-discriminator"
    assert item["expected"] == {
        "class": "Started",
        "field": "kind",
        "position": 2,
        "fields": 2,
        "discriminator_position": "first",
        "needs_constructor_change": True,
    }


def test_type_adapter_names_have_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "import pydantic as p\n_TRADES = p.TypeAdapter(list[Trade])\n",
        },
    )
    args = ("--select", "pydantic/type-adapter-naming-convention", "--format", "json")

    code, report, fell_back = _check(tmp_path, args, native=True)

    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [item] = json.loads(report)["violations"]
    assert item["expected"]["suggested_name"] == "_TRADES_ADAPTER"


def test_keyword_contract_and_final_actions_have_native_parity(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app]}
                rules:
                  pydantic/prefer-model: on
                  idioms/prefer-explicit-else: on
                """,
            "app/__init__.py": "import pydantic\n",
            "app/options.py": """\
                from typing import TypedDict
                class Options(TypedDict): name: str
                class Payload(TypedDict): name: str
                def read(options: Options, payload: Payload):
                    return options["name"], payload["name"]
                """,
            "app/send.py": """\
                from typing import Unpack
                from app.options import Options
                def run(**kw: Unpack[Options]):
                    if ready():
                        send(**kw)
                        return
                    defer(**kw)
                """,
        },
    )
    args = ("--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert code == 1
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    assert [
        (item["rule"], item["line"]) for item in json.loads(report)["violations"]
    ] == [
        ("pydantic/prefer-model", 3),
        ("idioms/prefer-explicit-else", 4),
    ]


def test_ignore_usage_counts_actual_files_for_globs(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: on}\n"
                "ignore:\n  - {rule: complexity/excess-positional-parameters, "
                "paths: ['app/*.py'], reason: External signatures.}\n"
            ),
            "app/__init__.py": "",
            "app/a.py": "def f(a, b, c, d, e, g): pass\ndef g(a, b, c, d, e, g): pass\n",
            "app/b.py": "def f(a, b, c, d, e, g): pass\n",
        },
    )
    args = ("--show-coverage", "--format", "json")
    code, report, fell_back = _check(tmp_path, args, native=True)
    assert not fell_back
    assert (code, report) == _check(tmp_path, args, native=False)[:2]
    [entry] = json.loads(report)["coverage"]["ignores"]
    assert entry["ignored_by_path"] == {"app/a.py": 2, "app/b.py": 1}
    assert entry["ignored"] == 3


def test_selecting_the_unused_rule_explains_the_inline_scope(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
        },
    )
    _, report, _ = _check(
        tmp_path, ("--select", "meta/unused-suppression"), native=False
    )
    text = " ".join(report.decode().split())
    assert "inline comments only" in text
    assert "smelt check --show-coverage" in text
