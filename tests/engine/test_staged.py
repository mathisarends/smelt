from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from smelt.cli import main
from smelt.engine.check import CheckOptions
from tests.helpers import (
    LAYERED_CONFIG,
    MEMBER_BOUNDARIES,
    add_sample_pack,
    check,
    coverage_of,
    write_project,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

CONFIG = """version: 5
project: {root_packages: [app]}
overrides:
  api: {match: app, rules: {visibility/prefer-private-symbol: on}}
"""


def test_staged_constructor_change_exposes_an_unchanged_provider(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signature = "class Service:\n    def __init__(self, names: list[str]): ...\n"
    original = signature.replace("list[str]", "tuple[str, ...]")
    write_project(
        repo,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            "rules: {sample/redundant-provider: on}\n",
            "app/__init__.py": "",
            "app/service.py": original,
            "app/wiring.py": (
                "from .service import Service\n"
                "from sample import Provider, provide\n"
                "class Wiring(Provider):\n"
                "    @provide\n"
                "    def service(self, names: list[str]) -> Service:\n"
                "        return Service(names)\n"
            ),
        },
    )
    add_sample_pack(repo)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "different dependency types")
    (repo / "app/service.py").write_text(signature, encoding="utf-8")
    _git(repo, "add", "app/service.py")
    (repo / "app/service.py").write_text(original, encoding="utf-8")

    snapshot = repo / ".smelt/sample.json"
    original_pack = snapshot.read_text(encoding="utf-8")
    snapshot.write_text("invalid working copy", encoding="utf-8")
    rule = "sample/redundant-provider"
    monkeypatch.chdir(repo)
    status, data = _check(repo, capsys, "--select", rule)

    assert status == 1, data
    (finding,) = data["violations"]
    assert (finding["path"], finding["line"]) == ("app/wiring.py", 5)
    snapshot.write_text(original_pack, encoding="utf-8")
    assert main(["check", "--changed", "--select", rule]) == 0


def test_staged_removal_of_open_mapping_exposes_unchanged_consumer(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    alias = "type Arguments = dict[str, object]\n"
    declared = "# smelt: open-mapping -- Handler parameters vary\n" + alias
    write_project(
        repo,
        {
            "app/types.py": declared,
            "app/handler.py": "from .types import Arguments\ndef read() -> Arguments: ...\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "declare handler arguments")
    path = repo / "app/types.py"
    path.write_text(alias, encoding="utf-8")
    _git(repo, "add", "app/types.py")
    path.write_text(declared, encoding="utf-8")
    monkeypatch.chdir(repo)

    rule = "typing/untyped-dict-return"
    status, data = _check(repo, capsys, "--select", rule)
    assert status == 1
    [finding] = data["violations"]
    assert (finding["path"], finding["line"]) == ("app/handler.py", 2)
    assert main(["check", "--changed", "--select", rule]) == 0


def test_staged_member_dependencies_use_index_metadata(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        repo,
        {
            **MEMBER_BOUNDARIES,
            "services/api/src/api/http.py": "",
            "services/api/pyproject.toml": '[project]\nname = "web-api"\n',
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "workspace without imports")
    write_project(
        repo, {"services/api/src/api/http.py": "from core.model import Order\n"}
    )
    _git(repo, "add", "services/api/src/api/http.py")
    write_project(
        repo,
        {
            "services/api/pyproject.toml": MEMBER_BOUNDARIES[
                "services/api/pyproject.toml"
            ]
        },
    )
    monkeypatch.chdir(repo)

    status, data = _check(
        repo, capsys, "--select", "architecture/undeclared-member-dependency"
    )
    assert status == 1
    [found] = data["violations"]
    assert (found["rule"], found["member"]) == (
        "architecture/undeclared-member-dependency",
        "services/api",
    )

    _git(repo, "add", "services/api/pyproject.toml")
    status, data = _check(
        repo, capsys, "--select", "architecture/undeclared-member-dependency"
    )
    assert status == 0
    assert data["violations"] == []


def test_staged_member_reason_cannot_be_supplied_by_an_unstaged_repair(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        repo,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "rules: {complexity/excess-positional-parameters: on,"
            + " architecture/member-boundary: on,"
            + " architecture/undeclared-member-dependency: on}\n",
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: off}\n",
        },
    )
    _git(repo, "add", ".")
    write_project(
        repo,
        {
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: {state: off, reason: Migration review.}}\n"
        },
    )
    monkeypatch.chdir(repo)

    code = main(["check", "--staged", "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 2
    assert "reason" in json.dumps(data["error"])
    assert "services/api/smelt.yml" in json.dumps(data["error"])

    _git(repo, "add", "services/api/smelt.yml")
    code, data = _check(repo, capsys)
    assert code == 0
    assert data["violations"] == []


@pytest.mark.parametrize("explicit", [False, True])
def test_staged_member_scope_uses_workspace_paths_and_metadata(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    explicit: bool,
) -> None:
    files = {
        **MEMBER_BOUNDARIES,
        "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\nrules: {complexity/excess-positional-parameters: {state: on, max: 1}}\n",
        "services/api/src/api/http.py": "def helper(first, second):\n    return first\n",
        "packages/core/src/core/model.py": "def helper(first, second):\n    return first\n",
    }
    if explicit:
        files["services/api/smelt.yml"] = "{}\n"
    write_project(repo, files)
    _git(repo, "add", ".")
    monkeypatch.chdir(repo / "services/api")
    options = ["--config", "smelt.yml"] if explicit else []

    status = main(["check", "--staged", "--format", "json", *options])
    report = json.loads(capsys.readouterr().out)

    assert status == 1
    assert report["scope"]["paths"] == ["services/api"]
    assert [v["path"] for v in report["violations"]] == ["services/api/src/api/http.py"]
    assert report["project"]["root"] == repo.as_posix()
    assert report["project"]["config"] == (repo / "smelt.yml").as_posix()


def test_staged_literal_groups_use_staged_sources_and_policy(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    source = "from typing import Literal\ndef click(x: Literal[1, 2]): pass\n"
    write_project(
        repo,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {typing/duplicate-literal-type: on}\n",
            "app/first.py": source,
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "single literal contract")
    write_project(repo, {"app/second.py": source})
    _git(repo, "add", "app/second.py")
    write_project(repo, {"app/second.py": "", "smelt.yml": CONFIG})
    monkeypatch.chdir(repo)
    status, data = _check(repo, capsys, "--select", "typing/duplicate-literal-type")
    assert status == 1
    assert [v["path"] for v in data["violations"]] == [
        "app/first.py",
        "app/second.py",
    ]
    _git(repo, "add", "app/second.py")
    status, data = _check(repo, capsys, "--select", "typing/duplicate-literal-type")
    assert status == 0
    assert not data["violations"]


def test_staged_private_symbols_use_index_definitions_and_callers(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        repo,
        {
            "app/service.py": "def _helper(): pass\n",
            "app/caller.py": "import app.service as s\ns._helper()\n",
        },
    )
    _git(repo, "add", ".")
    write_project(repo, {"app/service.py": "", "app/caller.py": ""})
    monkeypatch.chdir(repo)
    status, data = _check(repo, capsys, "--select", "visibility/foreign-private-access")
    assert status == 1
    [finding] = data["violations"]
    assert finding["rule"] == "visibility/foreign-private-access"
    assert finding["path"] == "app/caller.py"
    assert finding["expected"]["private_target"] == "app.service._helper"


def test_staged_optional_default_uses_staged_function_identity(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = "def upload(value: int | None = None):\n    return value or 7\n"
    write_project(
        repo,
        {
            "smelt.yml": CONFIG + "rules: {idioms/fallback-on-falsy-value: on}\n",
            "app/storage.py": original,
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "add scoped optional default")
    write_project(
        repo,
        {
            "app/storage.py": "def upload(value: int | None = None):\n    return value if value is not None else 7\n"
            "def download(value: int | None = None):\n    return value or 7\n"
        },
    )
    _git(repo, "add", "app/storage.py")
    write_project(repo, {"app/storage.py": original})
    monkeypatch.chdir(repo)
    status, data = _check(repo, capsys, "--select", "idioms/fallback-on-falsy-value")
    assert status == 1
    [finding] = data["violations"]
    assert finding["rule"] == "idioms/fallback-on-falsy-value"
    assert finding["expected"]["scope"] == "download"


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],  # noqa: S607 -- Use the Git executable selected by PATH.
        cwd=root,
        check=True,
        capture_output=True,
        timeout=10,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/browser.py": "class Browser:\n    def emit(self): pass\n    def run(self): return self.emit()\n",
            "app/consumer.py": "from .browser import Browser\nBrowser().emit()\n",
        },
    )
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "initial")
    return tmp_path


def test_gitignore_filters_inventory_but_keeps_index_and_new_sources(
    repo: Path,
) -> None:
    write_project(
        repo,
        {
            "smelt.yml": (
                "version: 5\nproject: {source_roots: ['.']}\n"
                "style: {file_naming: {yaml_extension: yml}}\n"
                "docs: {prose_budgets: {'**/*.md': 10}}\n"
            ),
            ".gitignore": "build/\nignored/\napp/generated/\ntests/temp/\n.harnessed/\n",
            "app/.gitignore": "*.tmp.py\n/drop*.py\n!drop_keep.py\n",
            "ignored/__init__.py": "invalid python!",
            "app/drop_it.py": "invalid python!",
            "app/drop_keep.py": "",
            "app/generated/tracked.py": "",
            "app/generated/ignored.py": "invalid python!",
            "app/new.py": "",
            "tests/temp/test_bad.py": "invalid python!",
            "tests/test_new.py": "",
            "build/copy.py": "",
            ".harnessed/tmp.yaml": "",
            "build/README.md": "",
            "docs/guide.md": "",
            "deploy.yml": "",
            ".git/info/exclude": "app/new.py\n",
        },
    )
    _git(repo, "add", "-f", "app/generated/tracked.py")
    outcome = check(repo, CheckOptions(strict_coverage=True, show_coverage=True))
    files = outcome.context.files
    assert set(files.sources) == {
        "app",
        "app.browser",
        "app.consumer",
        "app.drop_keep",
        "app.generated.tracked",
        "app.new",
    }
    assert set(files.tests) == {"tests/test_new.py"}
    assert files.yaml_paths == ("deploy.yml", "smelt.yml")
    assert files.document_paths == ("docs/guide.md",)
    coverage = coverage_of(outcome.report)
    assert "build/copy.py" not in {item["path"] for item in coverage["inventory"]}


def test_redundant_exclusion_reports_only_proven_git_ignores(repo: Path) -> None:
    write_project(
        repo,
        {
            ".gitignore": "build/\n.harnessed/\napp/generated/\ncache/*\n!cache/keep.py\n/assets/**\n",
            "app/.gitignore": "/debug.py\n",
            "app/generated/tracked.py": "",
            "smelt.yml": (
                "version: 5\nproject:\n  root_packages: [app]\n  exclude:\n"
                "    build/**: Wheels.\n    .harnessed/**: Sessions.\n"
                "    app/generated/**: Checked in.\n    cache/**: Includes keep.py.\n"
                "    app/debug.py: Local.\n    scripts/**: Tools.\n"
                "    assets/**: Generated assets.\n"
            ),
        },
    )
    _git(repo, "add", "-f", "app/generated/tracked.py")
    findings = check(repo).report.violations
    assert [(v.code, v.path, v.line, v.expected) for v in findings] == [
        (
            "meta/redundant-exclusion",
            "smelt.yml",
            line,
            {"path": path, "gitignore": source, "line": number},
        )
        for line, path, source, number in [
            (5, "build/**", ".gitignore", 1),
            (6, ".harnessed/**", ".gitignore", 2),
            (9, "app/debug.py", "app/.gitignore", 1),
            (11, "assets/**", ".gitignore", 6),
        ]
    ]
    scoped = CheckOptions(select=("meta/redundant-exclusion",), paths=("app",))
    assert check(repo, scoped).report.violations == ()


def test_redundant_exclusion_points_to_the_inherited_template(repo: Path) -> None:
    write_project(
        repo,
        {
            ".gitignore": "/service/build/\n",
            "service/smelt.yml": "version: 5\nextends: base.yml\n",
            "service/base.yml": (
                "version: 5\nproject:\n  root_packages: [app]\n"
                "  exclude:\n    build/**: Wheels.\n"
            ),
            "service/app/__init__.py": "",
        },
    )
    [finding] = check(repo / "service").report.violations
    assert (finding.code, finding.path, finding.line) == (
        "meta/redundant-exclusion",
        "base.yml",
        5,
    )
    assert finding.expected == {
        "path": "build/**",
        "gitignore": "../.gitignore",
        "line": 1,
    }


def test_nested_worktree_has_its_own_inventory(repo: Path) -> None:
    _git(repo, "worktree", "add", "--detach", ".claude/worktrees/agent", "HEAD")
    write_project(
        repo,
        {
            "smelt.yml": CONFIG + "style: {file_naming: {yaml_extension: yml}}\n",
            ".claude/settings.yaml": "",
            ".claude/worktrees/agent/bad.yaml": "",
        },
    )
    assert check(repo).context.files.yaml_paths == (
        ".claude/settings.yaml",
        "smelt.yml",
    )


def _check(
    root: Path, capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, dict[str, Any]]:
    code = main(
        [
            "check",
            "--staged",
            "--config",
            str(root / "smelt.yml"),
            "--format",
            "json",
            *args,
        ]
    )
    captured = capsys.readouterr()
    assert not captured.err
    return code, json.loads(captured.out)


@pytest.mark.parametrize("mode", ["--changed", "--staged"])
def test_tracked_directory_link_preserves_new_findings(
    repo: Path,
    mode: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link = repo / ".claude/skills"
    link.parent.mkdir()
    (repo / ".agents/skills").mkdir(parents=True)
    (repo / ".agents/skills/SKILL.md").write_text(
        "Shared instructions", encoding="utf-8"
    )
    try:
        link.symlink_to("../.agents/skills", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")
    _git(repo, "add", ".agents", ".claude")
    _git(repo, "commit", "-qm", "shared skills")
    (repo / "app/consumer.py").write_text("", encoding="utf-8")
    _git(repo, "add", "app/consumer.py")
    monkeypatch.chdir(repo)

    status = main(["check", mode, "--format", "json"])
    report = json.loads(capsys.readouterr().out)

    assert status == 1
    assert [(v["rule"], v["path"]) for v in report["violations"]] == [
        ("visibility/prefer-private-symbol", "app/browser.py")
    ]


def test_staged_redundant_module_name_uses_index_paths(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = """version: 5
project: {root_packages: [app]}
rules: {layout/redundant-module-name: on}
"""
    write_project(repo, {"smelt.yml": config, "app/cars/application/exporter.py": ""})
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "concise module name")
    original = repo / "app/cars/application/exporter.py"
    redundant = original.with_name("car_exporter.py")
    original.rename(redundant)
    _git(repo, "add", "app/cars")
    redundant.rename(original)
    write_project(repo, {"smelt.yml": CONFIG})
    monkeypatch.chdir(repo)

    code, data = _check(repo, capsys, "--select", "layout/redundant-module-name")
    assert code == 1
    [finding] = data["violations"]
    assert finding["rule"] == "layout/redundant-module-name"
    assert finding["path"] == "app/cars/application/car_exporter.py"
    assert finding["expected"]["suggested_name"] == "exporter.py"


def test_staged_filename_policy_uses_the_index_and_tracks_renames(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = "style: {file_naming: {yaml_extension: yml, compose_basename: compose}}\n"
    write_project(
        repo,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n" + policy,
            "deploy/compose.yml": "services: {}\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "canonical filenames")
    monkeypatch.chdir(repo)
    (repo / "deploy/compose.yml").rename(repo / "deploy/docker-compose.yaml")
    _git(repo, "add", "deploy")
    (repo / "deploy/docker-compose.yaml").rename(repo / "deploy/compose.yml")
    write_project(repo, {"smelt.yml": CONFIG, ".gitignore": "deploy/*.yaml\n"})
    code, data = _check(repo, capsys, "--select", "layout/file-name-convention")
    assert code == 1
    assert [(v["rule"], v["path"]) for v in data["violations"]] == [
        ("layout/file-name-convention", "deploy/docker-compose.yaml"),
    ]
    _git(repo, "add", "deploy")
    code, data = _check(repo, capsys, "--select", "layout/file-name-convention")
    assert code == 0
    assert not data["violations"]


def test_staged_check_reports_a_new_forbidden_directory_once(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = (
        "version: 5\nproject:\n  root_packages: [app]\n"
        "  forbidden_directories: [examples]\n"
    )
    write_project(repo, {"smelt.yml": policy, "tests/examples/case.json": "{}"})
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "accepted directory")
    monkeypatch.chdir(repo)
    write_project(
        repo, {"tests/examples/other.json": "{}", "examples/demo.sh": "", "x.txt": ""}
    )
    _git(repo, "add", ".")

    code, data = _check(repo, capsys)

    assert code == 1
    assert [(v["rule"], v["path"]) for v in data["violations"]] == [
        ("layout/forbidden-directory", "examples"),
    ]


def test_staged_document_budget_reads_the_index(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(repo, {"smelt.yml": CONFIG, "README.md": "Two words.\n"})
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "short readme")
    monkeypatch.chdir(repo)
    staged = CONFIG + "docs:\n  prose_budgets:\n    README.md: 2\n"
    write_project(repo, {"smelt.yml": staged, "README.md": "Three staged words.\n"})
    _git(repo, "add", ".")
    write_project(repo, {"smelt.yml": CONFIG, "README.md": "Short.\n"})

    code, data = _check(repo, capsys)

    assert code == 1
    assert [
        (v["rule"], v["path"], v["expected"]["words"]) for v in data["violations"]
    ] == [
        ("docs/excess-document-words", "README.md", 3),
    ]


def test_staged_check_reports_a_new_document_outside_the_list(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = CONFIG + "docs: {allow: [README.md]}\n"
    write_project(repo, {"smelt.yml": config, "OLD_PLAN.md": "Committed.\n"})
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "old plan")
    monkeypatch.chdir(repo)
    write_project(repo, {"SUMMARY.md": "Staged.\n"})
    _git(repo, "add", ".")
    write_project(repo, {"NOTES.md": "Not staged.\n"})

    code, data = _check(repo, capsys)

    assert code == 1
    assert [(v["rule"], v["path"]) for v in data["violations"]] == [
        ("docs/forbidden-document", "SUMMARY.md"),
    ]


def test_staged_readmes_use_the_staged_workspace_members(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        repo,
        {
            "smelt.yml": """
version: 5
project: {workspace: uv}
docs: {allow: ["{member}/README.md"]}
""",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/api"]',
            "libs/api/src/api/__init__.py": "",
            "libs/api/README.md": "",
            "libs/other/README.md": "",
        },
    )
    _git(repo, "add", ".")
    write_project(repo, {"pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]'})
    monkeypatch.chdir(repo)

    code, data = _check(repo, capsys, "--select", "docs/forbidden-document")

    assert code == 1
    assert [v["path"] for v in data["violations"]] == ["libs/other/README.md"]


def test_staged_instruction_budget_reads_the_staged_markdown(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    budget = "rules: {docs/excess-instruction-words: {max: 3}}\n"
    write_project(repo, {"smelt.yml": CONFIG + budget, "AGENTS.md": "Run the tests.\n"})
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "short instructions")
    monkeypatch.chdir(repo)
    write_project(repo, {"docs/agents.md": "Restated policy words.\n"})
    write_project(repo, {"AGENTS.md": "Run the tests. @docs/agents.md\n"})
    _git(repo, "add", ".")
    write_project(repo, {"AGENTS.md": "Run tests.\n"})
    code, data = _check(repo, capsys, "--select", "docs/excess-instruction-words")
    assert code == 1
    assert [(v["path"], v["expected"]["words"]) for v in data["violations"]] == [
        ("AGENTS.md", 7),
    ]


@pytest.mark.parametrize("legacy_only", [False, True])
def test_staged_discovery_prefers_the_current_config_name(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    legacy_only: bool,
) -> None:
    (repo / "smelt.yaml").write_text(CONFIG, encoding="utf-8")
    if legacy_only:
        (repo / "smelt.yml").unlink()
    else:
        (repo / "smelt.yaml").write_text("invalid: [", encoding="utf-8")
    _git(repo, "add", ".")
    monkeypatch.chdir(repo)

    code = main(["check", "--staged", "--format", "json"])
    captured = capsys.readouterr()
    assert code in {0, 1}
    assert not captured.err
    assert json.loads(captured.out)["scope"]["mode"] == "staged"


def test_staged_inheritance_uses_parent_blobs(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        repo,
        {
            "policy/base.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on}\n",
            "smelt.yml": "extends: policy/base.yml\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "shared policy")
    (repo / "app/consumer.py").write_text("", encoding="utf-8")
    _git(repo, "add", "app/consumer.py")
    staged = _check(repo, capsys)
    assert staged[0] == 1
    assert [v["rule"] for v in staged[1]["violations"]] == [
        "visibility/prefer-private-symbol"
    ]

    (repo / "policy/base.yml").write_text("invalid: [", encoding="utf-8")
    assert _check(repo, capsys) == staged

    (repo / "policy/base.yml").write_text(
        "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: off}\n",
        encoding="utf-8",
    )
    _git(repo, "add", "policy/base.yml")
    changed = _check(repo, capsys)
    assert changed[0] == 0
    assert changed[1]["violations"] == []

    _git(repo, "rm", "--cached", "policy/base.yml")
    code, error = _check(repo, capsys)
    assert code == 2
    assert error["error"]["config"]["issues"][0]["location"] == "extends"


def test_changed_inheritance_checks_old_and_new_sources_with_current_policy(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        repo,
        {
            "base.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {visibility/prefer-private-symbol: on}\n",
            "smelt.yml": "extends: base.yml\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "shared policy")
    (repo / "app/consumer.py").write_text("", encoding="utf-8")

    code = main(
        [
            "check",
            "--config",
            str(repo / "smelt.yml"),
            "--changed",
            "--format",
            "json",
        ]
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [(v["rule"], v["path"]) for v in report["violations"]] == [
        ("visibility/prefer-private-symbol", "app/browser.py")
    ]


def test_staged_facade_gap_uses_index_callers_and_exports(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    caller = "from app.api.impl import Item\n"
    write_project(
        repo,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture:\n  packages:\n    api: {match: app.api, min_importers_to_export: 2}\n",
            "app/api/__init__.py": "",
            "app/api/impl.py": "class Item: pass\n",
            "app/first.py": caller,
            "app/second.py": "",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "facade baseline")
    write_project(repo, {"app/second.py": caller})
    _git(repo, "add", "app/second.py")
    write_project(
        repo, {"app/api/__init__.py": "from .impl import Item\n", "app/second.py": ""}
    )
    code, report = _check(repo, capsys, "--select", "api/missing-facade-export")
    assert code == 1
    [finding] = report["violations"]
    assert finding["path"] == "app/api/impl.py"
    assert finding["expected"]["count"] == 2
    _git(repo, "add", "app/api/__init__.py")
    _, exported = _check(repo, capsys, "--select", "api/missing-facade-export")
    assert exported["violations"] == []


@pytest.mark.parametrize(
    ("code", "count"),
    [
        ("api/forbidden-module-import", 2),
        ("api/excess-package-import-paths", 1),
        ("api/prefer-facade-import", 1),
    ],
)
def test_staged_test_imports_use_index_callers_policy_and_exports(
    repo: Path, capsys: pytest.CaptureFixture[str], code: str, *, count: int
) -> None:
    config = "version: 5\nproject: {root_packages: [app]}\narchitecture:\n  packages:\n    api: {match: app.api, public: ['.'], min_imports_to_bundle: 2}\n"
    write_project(
        repo,
        {
            "smelt.yml": config,
            "app/api/__init__.py": "from .impl import Item\n",
            "app/api/impl.py": "class Item: pass\n",
            "app/api/other.py": "class Other: pass\n",
            "tests/test_api.py": "from app.api import Item\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "public API baseline")
    write_project(
        repo,
        {
            "tests/test_api.py": "from app.api.impl import Item\nfrom app.api.other import Other\n"
        },
    )
    _git(repo, "add", "tests/test_api.py")
    write_project(
        repo,
        {
            "tests/test_api.py": "from app.api import Item\n",
            "app/api/__init__.py": "",
            "smelt.yml": config + f"rules: {{{code}: off}}\n",
        },
    )
    _, report = _check(repo, capsys, "--select", code)
    assert [(v["rule"], v["path"]) for v in report["violations"]] == [
        (code, "tests/test_api.py")
    ] * count


def test_staged_change_finds_unchanged_definition(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "app/consumer.py").write_text("")
    _git(repo, "add", "app/consumer.py")
    (repo / "app/consumer.py").write_text(
        "from .browser import Browser\nBrowser().emit()"
    )
    (repo / "app/untracked.py").write_text(
        "from .browser import Browser\nBrowser().emit()"
    )

    code, report = _check(repo, capsys)
    assert code == 1
    assert [(v["rule"], v["path"]) for v in report["violations"]] == [
        ("visibility/prefer-private-symbol", "app/browser.py")
    ]
    assert report["scope"]["mode"] == "staged"
    assert report["comparison"]["working_tree"] is False
    assert report["comparison"]["index_hash"]
    assert report["project"]["root"] == repo.resolve().as_posix()
    assert (repo / "app/consumer.py").read_text().endswith("Browser().emit()")


def test_staged_config_is_used_even_when_working_config_is_invalid(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "smelt.yml").write_text("invalid: [")
    (repo / "app/browser.py").write_text("invalid python :")
    code, report = _check(repo, capsys)
    assert code == 0
    assert report["violations"] == []


def test_reasoned_api_exception_survives_caching_and_staging(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "app/consumer.py").write_text("")
    (repo / "app/browser.py").write_text(
        "class Browser:\n    def emit(self):  # smelt: ignore[visibility/prefer-private-symbol] -- Called by plugin hosts.\n        pass\n    def run(self): return self.emit()\n"
    )
    _git(repo, "add", "app")
    for _ in range(2):
        code, report = _check(repo, capsys)
        assert code == 0
        assert report["violations"] == []
        assert report["summary"]["suppressed"] == 1


def test_exception_without_reason_blocks_the_commit(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "app/consumer.py").write_text("")
    (repo / "app/browser.py").write_text(
        "class Browser:\n    def emit(self):  # smelt: ignore[visibility/prefer-private-symbol]\n        pass\n    def run(self): return self.emit()\n"
    )
    _git(repo, "add", "app")
    code, report = _check(repo, capsys)
    assert code == 1
    assert {v["rule"] for v in report["violations"]} == {
        "meta/missing-suppression-reason",
        "visibility/prefer-private-symbol",
    }


def test_first_commit_and_removed_working_config(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty = write_project(
        repo / "new",
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/api.py": "def helper(): pass\nprint(helper())",
        },
    )
    _git(empty, "init", "-q")
    _git(empty, "add", ".")
    (empty / "smelt.yml").unlink()
    monkeypatch.chdir(empty)
    code = main(["check", "--staged", "--format", "json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["comparison"]["head"] is None
    assert [v["rule"] for v in report["violations"]] == [
        "visibility/prefer-private-symbol"
    ]


def test_nested_config_and_sibling_source_roots(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_project(
        repo,
        {
            "policy/architecture.yml": CONFIG.replace(
                "root_packages: [app]", "root_packages: [app], source_roots: ['..']"
            ),
            "app/consumer.py": "",
        },
    )
    _git(repo, "add", "policy", "app")
    code = main(
        [
            "check",
            "--staged",
            "--config",
            str(repo / "policy/architecture.yml"),
            "--format",
            "json",
        ]
    )
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["project"]["repository_prefix"] == "policy"
    assert [v["path"] for v in report["violations"]] == ["../app/browser.py"]


def test_staged_fixes_and_conflicting_modes_are_usage_errors(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for args in (("--fix",), ("--changed",)):
        code, report = _check(repo, capsys, *args)
        assert code == 2
        assert report["error"]["kind"] == "usage"


def test_staged_python_metadata_determines_version_aware_findings(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "smelt.yml").write_text(
        CONFIG.replace(
            "rules: {visibility/prefer-private-symbol: on}",
            "style: {future_annotations: when-needed},"
            " rules: {typing/forbidden-future-annotations: on}",
        )
    )
    (repo / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14"\n')
    (repo / "app/browser.py").write_text(
        "from __future__ import annotations\nVALUE = 1\n"
    )
    _git(repo, "add", "smelt.yml", "pyproject.toml", "app/browser.py")
    (repo / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.12"\n')
    code, report = _check(repo, capsys)
    assert code == 1
    assert [v["rule"] for v in report["violations"]] == [
        "typing/forbidden-future-annotations"
    ]


def test_staged_analyses_do_not_materialize_sources(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("staged analysis must not create a temporary source tree")

    monkeypatch.setattr(tempfile, "TemporaryDirectory", unexpected)
    monkeypatch.setattr(tempfile, "mkdtemp", unexpected)
    (repo / "app/consumer.py").write_text("")
    _git(repo, "add", "app/consumer.py")
    code, report = _check(repo, capsys)
    assert code == 1
    assert report["violations"][0]["path"] == "app/browser.py"


def test_staged_check_reads_each_git_input_once(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(repo)
    monkeypatch.setenv("SMELT_NATIVE_GIT", "0")
    expected = _check(repo, capsys)
    calls: list[list[str]] = []
    original = subprocess.run

    def run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    assert _check(repo, capsys) == expected
    git_calls = [call[1:] for call in calls if Path(call[0]).stem == "git"]
    assert git_calls == [
        ["rev-parse", "--show-toplevel", "--verify", "--quiet", "HEAD"],
        ["ls-files", "--stage", "-z"],
        ["cat-file", "--batch"],
    ]


def test_committed_findings_leave_the_staged_check(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "app/consumer.py").write_text("")
    _git(repo, "add", "app/consumer.py")
    assert _check(repo, capsys)[0] == 1
    _git(repo, "commit", "-qm", "accept existing finding")
    assert _check(repo, capsys)[0] == 0


@pytest.mark.parametrize(
    ("staged", "base_checks"),
    [
        pytest.param("app/notes.txt", 0, id="changed-unread-file"),
        pytest.param("app/added.txt", 1, id="added-unread-file"),
        pytest.param("app/consumer.py", 1, id="changed-python-source"),
    ],
)
def test_base_revision_is_checked_only_when_it_mounts_other_files(
    repo: Path,
    staged: str,
    base_checks: int,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (repo / "app/consumer.py").write_text("")
    (repo / "app/notes.txt").write_text("first\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "accept existing finding")
    with (repo / staged).open("a", encoding="utf-8") as file:
        file.write("\n")
    _git(repo, "add", staged)
    monkeypatch.setenv("SMELT_PROFILE", "1")

    code = main(
        ["check", "--staged", "--config", str(repo / "smelt.yml"), "--format", "json"]
    )

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["violations"] == []
    scans = [
        line.split()[-3]
        for line in captured.err.splitlines()
        if line.endswith(" discover files")
    ]
    assert scans.count("baseline") == base_checks


def test_staged_policy_wins_over_its_working_tree_copy(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "app/consumer.py").write_text("")
    _git(repo, "add", "app/consumer.py")
    assert _check(repo, capsys)[0] == 1
    config = repo / "smelt.yml"
    config.write_text(
        CONFIG.replace(
            "visibility/prefer-private-symbol: on",
            "visibility/prefer-private-symbol: off",
        )
    )
    _git(repo, "add", "smelt.yml")
    config.write_text("invalid: [")
    assert _check(repo, capsys)[0] == 0


def test_staged_results_and_baseline_follow_installed_package_exports(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        repo,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            "style: {third_party_reexports: [vendor]}\n"
            "rules: {api/prefer-facade-import: on}\n",
            "app/existing.py": "from vendor.routing import Router\n",
            "README.md": "Original notes.\n",
        },
    )
    site = repo / "site"
    package = site / "vendor"
    package.mkdir(parents=True)
    facade = package / "__init__.py"
    facade.write_text("", encoding="utf-8")
    (package / "routing.py").write_text("class Router: ...\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(site))
    _git(repo, "add", "smelt.yml", "app/existing.py", "README.md")
    _git(repo, "commit", "-qm", "existing import")
    (repo / "app/new.py").write_text(
        "from vendor.routing import Router\n", encoding="utf-8"
    )
    _git(repo, "add", "app/new.py")
    before, _ = _check(repo, capsys)
    assert before == 0

    facade.write_text("from .routing import Router\n", encoding="utf-8")
    added, report = _check(repo, capsys)
    assert added == 1
    assert [(item["rule"], item["path"]) for item in report["violations"]] == [
        ("api/prefer-facade-import", "app/new.py")
    ]

    facade.write_text("", encoding="utf-8")
    removed, report = _check(repo, capsys)
    assert removed == 0
    assert report["violations"] == []


def test_staged_native_import_graph_ignores_unstaged_repairs_and_missing_working_files(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        repo,
        {
            "smelt.yml": LAYERED_CONFIG,
            "app/domain/__init__.py": "",
            "app/domain/leak.py": "from app.application import service\n",
            "app/application/__init__.py": "",
            "app/application/service.py": "VALUE = 1\n",
        },
    )
    _git(repo, "add", "smelt.yml", "app")
    (repo / "app/domain/leak.py").write_text("")
    (repo / "app/application/service.py").unlink()
    _, report = _check(repo, capsys)
    assert any(
        v["rule"] == "architecture/forbidden-layer-dependency"
        and v["path"] == "app/domain/leak.py"
        for v in report["violations"]
    )


def test_explicit_staged_config_can_be_deleted_from_the_working_tree(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = repo / "nested/smelt.yml"
    config.parent.mkdir()
    config.write_text(
        CONFIG.replace(
            "root_packages: [app]", "root_packages: [app], source_roots: ['..']"
        )
    )
    _git(repo, "add", "nested/smelt.yml")
    config.unlink()
    config.parent.rmdir()
    assert _check(repo, capsys, "--config", str(config))[0] in {0, 1}


def test_text_feedback_names_the_decision_and_shows_the_staged_source(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / "app/browser.py").write_text(
        "class Browser:\n    def callback(self): pass\n    def run(self): return self.callback()\n"
    )
    _git(repo, "add", "app/browser.py")
    (repo / "app/browser.py").write_text(
        "class Browser:\n    def _callback(self): pass\n"
    )
    for _ in range(2):
        code = main(
            [
                "check",
                "--staged",
                "--config",
                str(repo / "smelt.yml"),
                "--format",
                "text",
            ]
        )
        output = capsys.readouterr().out
        assert code == 1
        assert "def callback(self)" in output
        assert "smelt: ignore[visibility/prefer-private-symbol]" in output
        assert "staged Git index" in output


@pytest.mark.parametrize("mode", ["--changed", "--staged"])
def test_last_unpack_use_changes_unchanged_declarations(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    monkeypatch.chdir(repo)
    write_project(
        repo,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app]}
                rules: {pydantic/prefer-model: on, meta/unused-suppression: on}
                """,
            "app/validation.py": "import pydantic\n",
            "app/options.py": """\
                from typing import TypedDict
                class Before(TypedDict): name: str
                class After(TypedDict): name: str  # smelt: ignore[pydantic/prefer-model] -- mapping required
                def read(before: Before, after: After):
                    return before["name"], after["name"]
                """,
            "app/consumer.py": """\
                from typing import Unpack
                from app.options import Before, After
                def run(**options: Unpack[Before]): ...
                """,
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "keyword contract")
    consumer = repo / "app/consumer.py"
    original = consumer.read_text(encoding="utf-8")
    consumer.write_text(original.replace("[Before]", "[After]"), encoding="utf-8")
    _git(repo, "add", "app/consumer.py")
    if mode == "--staged":
        consumer.write_text(original, encoding="utf-8")

    assert main(["check", mode, "--format", "json"]) == 1
    findings = json.loads(capsys.readouterr().out)["violations"]
    assert [(item["rule"], item["path"], item["line"]) for item in findings] == [
        ("pydantic/prefer-model", "app/options.py", 2),
        ("meta/unused-suppression", "app/options.py", 3),
    ]


def test_staged_markdown_coverage_uses_the_index_policy(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(repo)
    staged = CONFIG + "rules: {docs/missing-document-budget: on}\n"
    write_project(repo, {"smelt.yml": staged, "README.md": "Three staged words.\n"})
    _git(repo, "add", ".")
    write_project(repo, {"smelt.yml": CONFIG, "README.md": "Short.\n"})
    code, data = _check(repo, capsys)
    assert code == 1
    assert [(v["rule"], v["path"]) for v in data["violations"]] == [
        ("docs/missing-document-budget", "README.md"),
    ]


@pytest.mark.parametrize("mode", ["--changed", "--staged"])
def test_new_cycle_behind_an_accepted_import_is_reported(
    repo: Path,
    mode: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    accepted = "# smelt: ignore[architecture/import-cycle] -- accepted"
    config = """version: 5
project: {root_packages: [app]}
rules: {architecture/import-cycle: on, meta/unused-suppression: on}
"""
    write_project(
        repo,
        {
            "smelt.yml": config,
            "app/a.py": f"from app import b  {accepted}\n",
            "app/b.py": "from app import a\n",
            "app/c.py": "from app import b\n",
        },
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "accepted cycle")
    monkeypatch.chdir(repo)
    assert main(["check", mode]) == 0
    capsys.readouterr()

    write_project(repo, {"app/b.py": "from app import a, c\n"})
    _git(repo, "add", "app/b.py")
    status = main(["check", mode, "--format", "json"])

    assert status == 1
    [finding] = json.loads(capsys.readouterr().out)["violations"]
    assert finding["expected"]["cycle"] == ["b", "c", "b"]
