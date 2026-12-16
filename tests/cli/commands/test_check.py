"""The native launcher's `smelt check` writes the report of the Python CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sysconfig
from pathlib import Path

import pytest

from smelt.cli import main
from tests.helpers import write_project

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
    "text": ("--show-hints",),
    "concise": ("--format", "concise", "--select", "ALL"),
    "json": (
        "--format",
        "json",
        "--select",
        "ALL",
        "--strict-coverage",
        "--show-coverage",
    ),
    "github": ("--format", "github", "--fail-on", "warning", "--no-debt"),
}
# The Python CLI handles syntax errors and checks of installed re-exports, which
# the package-import fixture's third_party_reexports enables in every variant.
PYTHON_ONLY = {
    ("rust_parity_syntax_error", "concise"),
    ("rust_parity_syntax_error", "json"),
    *(("rust_parity_package_imports", variant) for variant in VARIANTS),
}
# Workspace members a check starts in, with and without their own config.
MEMBERS = (
    "rust_parity_member_configs/libs/core",
    "rust_parity_member_configs/libs/tools/src",
    "rust_parity_workspace/services/api",
)
# Checks that report only what changed since a commit.
COMPARISONS = {
    "changed": ("--changed", "--show-hints"),
    "json": ("--changed", "--format", "json", "--select", "ALL"),
    "base": ("--base", "base", "--format", "sarif"),
    "scoped": ("--changed", "shop", "--format", "concise"),
}
_FALLBACK = b"smelt trace: the Python CLI checks:"

_CLOCK_PLUGIN = """from smelt.rules import Rule, calls

clock = Rule(name="acme/domain-clock",
             match=calls.to("datetime.datetime.now").in_layer("domain"),
             message="Direct clock read", guide="Use acme.clock.now().")
rules = [clock]
"""


@pytest.fixture
def clock_project(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "extends: policy/base.yml\n"
                "architecture: {layers: {domain: {path: domain}, infra: {path: infra}}}\n"
                "rules: {acme/domain-clock: warning}\n"
            ),
            "policy/base.yml": "plugins: [rules.py]\n",
            "policy/rules.py": _CLOCK_PLUGIN,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/infra/__init__.py": "",
            "app/domain/service.py": (
                "from datetime import datetime as DT\n"
                "now = DT.now()\n"
                "known = DT.now()  # smelt: ignore[acme/domain-clock] -- explicit exception\n"
            ),
            "app/domain/other.py": "from datetime import datetime as DT\ndef other(DT): return DT.now()\n",
            "app/infra/service.py": "from datetime import datetime as DT\nnow = DT.now()\n",
        },
    )


def test_project_calls_report_the_alias_and_respect_layer_shadowing_and_ignore(
    clock_project: Path,
) -> None:
    args = ("--select", "acme/domain-clock", "--format", "json", "--fail-on", "warning")
    code, output, _ = _check(clock_project, args, native=True)
    assert (code, output) == _check(clock_project, args, native=False)[:2]
    assert code == 1, output
    report = json.loads(output)
    assert report["scope"]["rules"] == ["acme/domain-clock"]
    assert [
        (v["rule"], v["path"], v["line"], v["severity"]) for v in report["violations"]
    ] == [("acme/domain-clock", "app/domain/service.py", 2, "warning")]


def test_project_calls_resolve_module_and_class_imports(clock_project: Path) -> None:
    sources = {
        "module.py": "import datetime\nnow = datetime.datetime.now()\n",
        "alias.py": "import datetime as dt\nnow = dt.datetime.now()\n",
        "name.py": "from datetime import datetime\nnow = datetime.now()\n",
        "other.py": "from datetime import date\ntoday = date.today()\n",
    }
    for name, source in sources.items():
        (clock_project / "app/domain" / name).write_text(source, encoding="utf-8")
    (clock_project / "app/domain/service.py").write_text("", encoding="utf-8")

    _, output, _ = _check(
        clock_project,
        ("--select", "acme/domain-clock", "--format", "json"),
        native=True,
    )

    assert sorted((v["path"], v["line"]) for v in json.loads(output)["violations"]) == [
        ("app/domain/alias.py", 2),
        ("app/domain/module.py", 2),
        ("app/domain/name.py", 2),
    ]


def test_project_matchers_share_resolution_and_exclude_package_descendants(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 3
                project: {root_packages: [app]}
                plugins: [rules.py]
                architecture: {layers: {domain: {path: domain}}}
                rules: {acme/environment: warning, acme/getenv: warning}
                """,
            "rules.py": """
                from smelt.rules import Rule, calls, references

                rules = [
                    Rule(name="acme/environment",
                         match=references.to("os.environ").in_layer("domain").outside("app.domain.settings"),
                         message="Direct environment read", guide="Use settings."),
                    Rule(name="acme/getenv",
                         match=calls.to("os.getenv").outside("app.domain.settings").in_layer("domain"),
                         message="Direct getenv call", guide="Use settings."),
                ]
                """,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/domain/settings_extra.py": (
                "from os import environ as env, getenv\n"
                "env['HOME']\n'HOME' in env\nenv.get('HOME')\npass_on(env)\ngetenv('HOME')\n"
            ),
            "app/domain/settings/__init__.py": "from os import environ\nvalue = environ\n",
            "app/domain/settings/loader.py": "import os\nos.environ.get('HOME')\nos.getenv('HOME')\n",
            "app/domain/shadow.py": "from os import environ as env\ndef f(env): return env.get('HOME')\n",
            "app/other.py": "from os import environ\nvalue = environ\n",
            "tests/test_env.py": "from os import environ\ndef test_env(): assert 'HOME' in environ\n",
        },
    )
    _, output, _ = _check(root, ("--format", "json"), native=True)
    findings = json.loads(output)["violations"]
    assert {item["path"] for item in findings} == {"app/domain/settings_extra.py"}
    assert [item["line"] for item in findings] == [2, 3, 4, 5, 6]
    assert [item["expected"] for item in findings] == [
        {"reference": "os.environ"},
        {"reference": "os.environ"},
        {"reference": "os.environ"},
        {"reference": "os.environ"},
        {"call": "os.getenv"},
    ]


def test_staged_project_rule_and_source_come_from_the_index(
    clock_project: Path,
) -> None:
    source = clock_project / "app/domain/service.py"
    contents = source.read_bytes()
    source.write_bytes(b"")
    _git(clock_project, "init", "-q")
    _git(clock_project, "add", "-A")
    _git(clock_project, "commit", "-qm", "base")
    source.write_bytes(contents)
    _git(clock_project, "add", "app/domain/service.py")
    (clock_project / "policy/rules.py").write_text("rules = []\n", encoding="utf-8")
    source.write_bytes(b"")
    code, output, _ = _check(
        clock_project,
        ("--staged", "--format", "json", "--fail-on", "warning"),
        native=True,
    )
    assert code == 1, output
    assert [v["rule"] for v in json.loads(output)["violations"]] == [
        "acme/domain-clock"
    ]


def test_exported_rules_need_individual_activation(clock_project: Path) -> None:
    plugin = clock_project / "policy/rules.py"
    second = (
        'other = Rule(name="team/clock", match=calls.to("datetime.datetime.now").in_layer("domain"), '
        'message="Direct read", guide="Use the clock.")\n'
        "rules = [clock, other]"
    )
    plugin.write_text(
        _CLOCK_PLUGIN.replace("rules = [clock]", second), encoding="utf-8"
    )
    _, output, _ = _check(clock_project, ("--format", "json"), native=True)
    assert "team/clock" not in json.loads(output)["scope"]["rules"]
    _, selected, _ = _check(
        clock_project, ("--select", "team/clock", "--format", "json"), native=True
    )
    report = json.loads(selected)
    assert report["scope"]["rules"] == ["team/clock"]
    assert [entry["line"] for entry in report["violations"]] == [2, 3]


def test_project_rule_discovery_and_scoped_guide(
    clock_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = str(clock_project / "smelt.yml")
    assert (
        main(["--config", config, "explain", "acme/domain-clock", "--format", "json"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["canonical"] == "Use acme.clock.now()."
    assert main(["--config", config, "explain", "acme/domain-clock"]) == 0
    explained = capsys.readouterr().out
    assert "How to fix:\n  Use acme.clock.now()." in explained
    assert "Why:" not in explained
    assert "Good:" not in explained
    assert main(["--config", config, "rules", "--format", "json"]) == 0
    assert "acme/domain-clock" in {
        r["name"] for r in json.loads(capsys.readouterr().out)
    }
    assert main(["--config", config, "context", "app/domain/future.py", "--guide"]) == 0
    assert "Use acme.clock.now()." in capsys.readouterr().out
    assert main(["--config", config, "context", "app/infra/future.py", "--guide"]) == 0
    assert "Use acme.clock.now()." not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("contents", "error"),
    [
        ("rules = [missing]", "rules.py: line 1: NameError"),
        (_CLOCK_PLUGIN.replace("[clock]", "[clock, clock]"), "duplicate rule"),
        ("raise RuntimeError('failed')", "rules.py: line 1: RuntimeError: failed"),
        (
            _CLOCK_PLUGIN.replace("acme/domain-clock", "architecture/domain-clock"),
            "reserved rule namespace: architecture/domain-clock",
        ),
    ],
)
def test_invalid_project_rule_is_a_config_error(
    clock_project: Path,
    contents: str,
    error: str,
    *,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (clock_project / "policy/rules.py").write_text(contents, encoding="utf-8")
    assert main(["--config", str(clock_project / "smelt.yml"), "check"]) == 2
    assert error in capsys.readouterr().err


@pytest.fixture
def exceptions_project(tmp_path: Path) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/exceptions.py": (
                "class ParseException(Exception): ...\n\n\n"
                "class LoadException(Exception): ...\n"
            ),
            "app/errors.py": "class SaveException(Exception): ...\n",
        },
    )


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
        "modeling/prefer-error-name · error · off\n"
        "Name exception classes with an Error suffix and their module errors\n"
        "  Smell:    An exception class ends in Exception"
    )
    assert "\n4 findings · 2 files · 2 groups\n\nKind: class (3)\n" in out
    assert "\n  app/errors.py  1 SaveException -> SaveError\n" in out
    assert (
        "\n  app/exceptions.py\n"
        "    1 ParseException -> ParseError · 4 LoadException -> LoadError\n"
    ) in out
    # errors.py exists, so the module has no suggested name and keeps its message.
    assert (
        "\nKind: module (1)\n"
        '  app/exceptions.py  module name "exceptions" names errors as exceptions'
    ) in out
    assert out.endswith(
        "Done when this command reports no findings. "
        "Then enable it: rules: {modeling/prefer-error-name: error}\n"
        "Details: smelt explain modeling/prefer-error-name · evidence per finding: --verbose\n"
    )


@pytest.mark.parametrize(
    "args",
    [
        ("--select", "modeling/prefer-error-name", "--verbose"),
        ("--select", "modeling/prefer-error-name", "--format", "concise"),
        ("--select", "modeling/prefer-error-name,typing/prefer-unquoted-annotations"),
        ("--select", "modeling"),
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


def test_an_enabled_rule_without_findings_names_no_entry_to_add(
    exceptions_project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = exceptions_project / "smelt.yml"
    config.write_text(
        "version: 3\nproject: {root_packages: [app]}\n"
        "rules: {typing/prefer-unquoted-annotations: warning}\n",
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
    assert lines[0] == (
        "typing/prefer-unquoted-annotations · warning · on in smelt.yml"
    )
    assert lines[-4:] == [
        "0 findings",
        "",
        "No typing/prefer-unquoted-annotations findings.",
        "Details: smelt explain typing/prefer-unquoted-annotations · evidence per finding: --verbose",
    ]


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
    root: Path, args: tuple[str, ...], *, native: bool
) -> tuple[int, bytes, bool]:
    env = {**os.environ, "SMELT_TRACE": "1"}
    env.pop("NO_COLOR", None)
    if native:
        env.pop("SMELT_NATIVE_CHECK", None)
    else:
        env["SMELT_NATIVE_CHECK"] = "0"
    done = subprocess.run(  # noqa: S603 - the installed launcher
        [str(NATIVE), "check", *args],
        cwd=root,
        capture_output=True,
        check=False,
        env=env,
        timeout=120,
    )
    return done.returncode, done.stdout, _FALLBACK in done.stderr


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("project", PROJECTS)
def test_native_check_writes_the_python_report(project: str, variant: str) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = FIXTURES / project
    code, report, fell_back = _check(root, VARIANTS[variant], native=True)

    assert (code, report) == _check(root, VARIANTS[variant], native=False)[:2]
    assert fell_back == ((project, variant) in PYTHON_ONLY)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("member", MEMBERS)
def test_native_check_in_a_member_writes_the_python_report(
    member: str, variant: str
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    root = FIXTURES / member
    code, report, fell_back = _check(root, VARIANTS[variant], native=True)

    assert (code, report) == _check(root, VARIANTS[variant], native=False)[:2]
    assert not fell_back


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
                "version: 3\n"
                "project: {root_packages: [app], test_roots: [tests]}\n"
                f"rules: {{tests/missing-skip-reason: {{severity: error, reason_pattern: '{pattern}'}}}}\n"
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


def test_native_check_lists_ignore_entries_like_python(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: error}\n"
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


@pytest.fixture
def packaged_policy_project(tmp_path: Path) -> Path:
    write_project(
        tmp_path,
        {
            "site/house_policy/base.yml": "rules: {idioms/redundant-name-alias: error}\n",
            "project/smelt.yml": (
                "version: 3\n"
                "extends: [pkg:house_policy/base.yml, local.yml]\n"
                "project: {root_packages: [app]}\n"
            ),
            "project/local.yml": "rules: {idioms/fallback-on-falsy-value: warning}\n",
            "project/app/__init__.py": "class Password:\n    pass\n\n\nSecret = Password\n",
        },
    )
    return tmp_path


def test_native_check_reads_installed_bases_like_python(
    packaged_policy_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    monkeypatch.setenv("PYTHONPATH", str(packaged_policy_project / "site"))
    project = packaged_policy_project / "project"
    args = ("--format", "json")

    code, report, fell_back = _check(project, args, native=True)

    assert not fell_back
    assert (code, report) == _check(project, args, native=False)[:2]
    assert [v["rule"] for v in json.loads(report)["violations"]] == [
        "idioms/redundant-name-alias"
    ]


def test_native_check_leaves_a_missing_installed_base_to_python(
    packaged_policy_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    project = packaged_policy_project / "project"
    args = ("--format", "json")

    code, report, fell_back = _check(project, args, native=True)

    assert fell_back
    assert (code, report) == _check(project, args, native=False)[:2]
    assert code == 2
    assert b"cannot find pkg:house_policy/base.yml" in report


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("version: 4\n", b"base.yml uses version 4, which smelt"),
        (
            "version: 2\nrules: {CPX003: error}\n",
            b"base.yml uses version 2, which smelt",
        ),
        (
            "version: 3\nrules: {CPX003: error, IDM001: warning}\n",
            b"base.yml uses former settings (rules.CPX003, rules.IDM001)",
        ),
    ],
)
def test_native_check_leaves_a_base_for_another_release_to_python(
    packaged_policy_project: Path,
    monkeypatch: pytest.MonkeyPatch,
    base: str,
    expected: bytes,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    (packaged_policy_project / "site/house_policy/base.yml").write_text(
        base, encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(packaged_policy_project / "site"))
    project = packaged_policy_project / "project"
    args = ("--format", "json")

    code, report, fell_back = _check(project, args, native=True)

    assert fell_back
    assert (code, report) == _check(project, args, native=False)[:2]
    assert code == 2
    assert expected in report
    assert b"renamed to" not in report


def test_native_check_writes_workspace_layout_findings(tmp_path: Path) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\n"
                "project: {workspace: uv, workspace_layout: src}\n"
                "rules:\n"
                "  architecture/undeclared-member-dependency: error\n"
                "  layout/workspace-layout-convention: error\n"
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
    # Edits only the working tree has, which a staged check must not read.
    with staged[0].open("a", encoding="utf-8") as source:
        source.write("\nimport os\nvalue = eval('1')\n")
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write("\nnot: [valid\n")
    args = ("--staged", *(arg for arg in COMPARISONS[variant] if arg != "--changed"))
    code, report, fell_back = _check(root, args, native=True)

    assert (code, report) == _check(root, args, native=False)[:2]
    assert not fell_back


@pytest.mark.parametrize("scope", [("--changed",), ("--staged",), ("app/orders",)])
def test_partial_checks_leave_allowances_unassessed(
    tmp_path: Path, scope: tuple[str, ...]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            architecture:
              features: {root: app}
              layers: {domain: {path: domain}}
              cross_feature: {allow: ["domain -> domain"]}
            rules: {meta/unused-allowance: hint}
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


def _changed_repository(tmp_path: Path) -> tuple[Path, list[Path]]:
    """A fixture project committed with every other source emptied, then restored."""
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
    # The restored files are what changed since the commit.
    for path, content in contents.items():
        path.write_bytes(content)
    return root, sources


def _git(root: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 -- Git receives a list of arguments without shell expansion.
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],  # noqa: S607 -- Use the Git executable selected by PATH.
        cwd=root,
        check=True,
        capture_output=True,
        timeout=30,
    )


def test_native_check_reports_unmatched_policy_names_like_python(
    tmp_path: Path,
) -> None:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "architecture:\n  importers:\n    yamll: {only: [app.other]}\n"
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
            "key": "architecture.importers.yamll",
            "message": "yamll matches no analyzed import, installed module or "
            "declared dependency; did you mean yaml?",
            "severity": "warning",
        }
    ]
