from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

from tests.cli.conftest import run_cli
from tests.helpers import FIXTURES, guide, write_project

GATEWAY = FIXTURES / "gateway"
NATIVE = Path(sysconfig.get_path("scripts")) / (
    "smelt.exe" if os.name == "nt" else "smelt"
)


class TestContext:
    def test_test_support_shows_only_applicable_conventions(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": """\
                    version: 5
                    project: {root_packages: [app], test_roots: [tests]}
                    style: {docstrings: interfaces, comments: forbid}
                    rules:
                      meta/missing-tool-suppression-reason: on
                      api/prefer-facade-import: on
                      tests/private-access: on
                      layout/definition-order: on
                    """,
                "app/__init__.py": "",
                "tests/lifecycles.py": "# Wake the waiter.\n",
            },
        )
        monkeypatch.chdir(tmp_path)
        paths = ("tests/lifecycles.py", "tests/planned.py")
        expected = {
            "layout/forbidden-comment",
            "layout/forbidden-docstring",
            "meta/missing-tool-suppression-reason",
            "api/prefer-facade-import",
        }

        code, out, err = run_cli(capsys, "context", paths[0])
        assert (code, err) == (0, "")
        assert "Write no comments" in out
        assert "Only a Protocol, its members" in out
        assert "Give every noqa" in out

        code, out, err = run_cli(
            capsys, "context", *paths, "--guide", "--format", "json"
        )
        assert (code, err) == (0, "")
        for document in json.loads(out):
            assert {entry["rule"] for entry in document["rules"]} == expected
            assert all(entry["applies_to"] == "tests" for entry in document["rules"])

        code, out, err = run_cli(capsys, "context", paths[0], "--format", "json")
        assert (code, err) == (0, "")
        brief = json.loads(out)
        assert set(brief["rules"]) == expected
        assert brief["violations"]["rules"] == ["layout/forbidden-comment"]

    def test_verbose_test_path_shows_only_test_rules(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (tmp_path / "app").mkdir()
        (tmp_path / "app/__init__.py").write_text("")
        (tmp_path / "tests").mkdir()
        (tmp_path / "smelt.yml").write_text(
            "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"
            "rules: {tests/private-access: on, layout/definition-order: on}\n"
        )
        monkeypatch.chdir(tmp_path)
        code, out, err = run_cli(capsys, "context", "tests/test_store.py", "--verbose")
        assert (code, err) == (0, "")
        assert out.startswith("Test: tests/test_store.py [planned]")
        assert "tests/private-access" in out
        assert "layout/definition-order" not in out
        assert "Current violations:" in out

    def test_planned_paths_share_instructions_without_analysis(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (clean_project / "app/domain/unreadable.py").write_bytes(b"\xff")
        monkeypatch.chdir(clean_project)
        paths = ("app/domain/a.py", "app/domain/b.py", "app/application/c.py")
        code, out, err = run_cli(capsys, "context", *paths)
        assert (code, err) == (0, "")
        assert out.count("From layer domain, import no other layer") == 1
        assert "From layer application, import only domain" in out
        assert out.count("[planned]") == 3
        assert "--guide" in out
        assert len(out.split()) < 130
        code, data, err = run_cli(
            capsys, "context", *paths, "--guide", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert [item["target"]["path"] for item in json.loads(data)] == list(paths)

    def test_invalid_second_path_returns_one_error_without_partial_output(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(clean_project)
        code, data, err = run_cli(
            capsys, "context", "app.domain", "unknown", "--format", "json"
        )
        assert (code, err) == (2, "")
        assert json.loads(data)["error"]["input"]["value"] == "unknown"

    def test_places_a_planned_file_and_dotted_module(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(
            capsys, "context", "app/domain/new_entity.py", "--format", "json"
        )

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert (data["module"], data["layer"], data["planned"]) == (
            "app.domain.new_entity",
            "domain",
            True,
        )
        code, out, err = run_cli(
            capsys, "context", "app.application.service", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert json.loads(out)["module"] == "app.application.service"

    def test_a_guide_skips_analysis(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (clean_project / "app/domain/unreadable.py").write_bytes(b"\xff")
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(
            capsys, "context", "app/domain/new_entity.py", "--guide", "--format", "json"
        )

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert (data["target"]["module"], data["layer"]) == (
            "app.domain.new_entity",
            "domain",
        )
        assert {
            "rule": "architecture/forbidden-layer-dependency",
            "family": "architecture",
            "applies_to": "source",
            "instruction": "From layer domain, import no other layer",
        } in data["rules"]

    def test_reports_the_current_layer_violations(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        module = clean_project / "app/domain/order.py"
        module.write_text("from app.application import service\n", encoding="utf-8")
        monkeypatch.chdir(clean_project)
        code, report, err = run_cli(capsys, "check", "--format", "json")
        assert (code, err) == (1, "")
        assert "architecture/forbidden-layer-dependency" in {
            v["rule"] for v in json.loads(report)["violations"]
        }

        code, output, err = run_cli(
            capsys, "context", "app.domain.order", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert (
            "architecture/forbidden-layer-dependency"
            in json.loads(output)["violations"]["rules"]
        )

        module.write_text("", encoding="utf-8")
        code, output, err = run_cli(
            capsys, "context", "app.domain.order", "--format", "json"
        )
        assert (code, err) == (0, "")
        assert (
            "architecture/forbidden-layer-dependency"
            not in json.loads(output)["violations"]["rules"]
        )

    def test_survives_unrelated_syntax_error(
        self,
        capsys: pytest.CaptureFixture[str],
        clean_project: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (clean_project / "app/application/broken.py").write_text(
            "def broken(:\n", encoding="utf-8"
        )
        monkeypatch.chdir(clean_project)

        code, out, err = run_cli(capsys, "context", "app.domain", "--format", "json")

        data = json.loads(out)
        assert (code, err) == (0, "")
        assert data["layer"] == "domain"
        assert data["violations"] is None
        assert "broken.py" in data["analysis_error"]
        assert (
            "Current violations: unavailable"
            in run_cli(capsys, "context", "app.domain", "--verbose")[1]
        )

    def test_describes_a_feature(self, capsys: pytest.CaptureFixture[str]) -> None:
        code, out, _ = run_cli(
            capsys,
            "--config",
            str(GATEWAY / "smelt.yml"),
            "context",
            "voice",
            "--verbose",
        )

        assert code == 0
        assert out.startswith("Feature: voice   (gateway.features.voice)\n")

    def test_a_path_is_relative_to_cwd(
        self, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(GATEWAY / "src" / "gateway")

        code, out, _ = run_cli(capsys, "context", "shared", "--format", "json")

        assert code == 0
        assert json.loads(out)["module"] == "gateway.shared"

    def test_an_unknown_target_suggests_a_feature(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, _, err = run_cli(
            capsys, "--config", str(GATEWAY / "smelt.yml"), "context", "voic"
        )

        assert code == 2
        assert 'did you mean "voice"?' in err


def test_markdown_context_shares_check_limits_and_handles_planned_targets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {root_packages: [app], exclude: {vendor/**: External}}
docs:
  prose_budgets:
    "docs/**/*.md": 10
    "docs/page.md": 4
rules:
  docs/missing-document-budget: on
  docs/excess-instruction-words: {max: 5}
  layout/definition-order: on
""",
            "app/__init__.py": "",
            "docs/page.md": "one two three",
            "vendor/page.md": "ignored",
        },
    )
    monkeypatch.chdir(tmp_path)
    code, out, err = run_cli(capsys, "context", "docs/page.md")
    assert (code, err) == (0, "")
    assert "Budget 4 words (docs/page.md)" in out
    assert "3 used" in out
    assert "1 left" in out
    assert "docs/excess-document-words" in out
    assert "docs/excess-instruction-words" not in out
    code, out, err = run_cli(
        capsys,
        "context",
        "docs/page.md",
        "docs/new.md",
        "app/__init__.py",
        "--format",
        "json",
    )
    assert (code, err) == (0, "")
    page, planned, module = json.loads(out)
    assert page["scope"] == "document"
    assert page["document"]["remaining"] == 1
    assert page["document"]["instruction_limit"] is None
    assert set(page["rules"]) == {
        "docs/excess-document-words",
        "docs/missing-document-budget",
    }
    assert planned["planned"]
    assert planned["document"]["remaining"] == 10
    assert planned["document"]["words"] is None
    assert module["scope"] == "module"
    code, out, err = run_cli(capsys, "context", "notes.md", "--guide")
    assert (code, err) == (0, "")
    assert "No matching budget" in out
    assert "docs/missing-document-budget" in out
    assert "layout/definition-order" not in out
    code, out, err = run_cli(capsys, "context", "AGENTS.md", "--guide")
    assert (code, err) == (0, "")
    assert "within 5 words" in out
    code, out, err = run_cli(
        capsys, "context", "vendor/page.md", "--guide", "--format", "json"
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["rules"] == []


@pytest.mark.parametrize(
    "view",
    [
        pytest.param((), id="summary"),
        pytest.param(("--guide",), id="guide"),
        pytest.param(("--verbose",), id="python-client"),
    ],
)
def test_context_refuses_a_planned_document_the_project_does_not_permit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    view: tuple[str, ...],
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {root_packages: [app]}
docs: {allow: [README.md]}
""",
            "app/__init__.py": "",
        },
    )
    monkeypatch.chdir(tmp_path)

    code, out, err = run_cli(capsys, "context", "PLAN.md", *view)
    assert (code, err) == (0, "")
    assert "docs/forbidden-document" in out

    code, out, err = run_cli(capsys, "context", "README.md", *view)
    assert (code, err) == (0, "")
    assert "docs/forbidden-document" not in out


@pytest.mark.parametrize(
    "view", [pytest.param((), id="summary"), pytest.param(("--verbose",), id="verbose")]
)
def test_context_permits_a_planned_readme_only_at_the_member_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    view: tuple[str, ...],
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {workspace: uv}
docs:
  allow: ["{member}/README.md"]
  prose_budgets: {"{member}/README.md": 400}
""",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]',
            "libs/api/src/api/__init__.py": "",
        },
    )
    monkeypatch.chdir(tmp_path)

    code, out, err = run_cli(capsys, "context", "libs/api/README.md", *view)
    assert (code, err) == (0, "")
    assert "docs/forbidden-document" not in out
    assert "400" in out

    code, out, err = run_cli(capsys, "context", "libs/api/src/README.md", *view)
    assert (code, err) == (0, "")
    assert "docs/forbidden-document" in out


def test_markdown_context_resolves_relative_paths_and_exceptions(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {root_packages: [app]}
docs:
  allow: [README.md, docs/start.md]
  markdown: ["docs/*.md"]
  prose_budgets: {docs/start.md: 2}
rules:
  docs/missing-document-budget: on
ignore:
  - rule: docs/missing-document-budget
    paths: [docs/changes.md]
    reason: Release history grows with every version.
""",
            "app/__init__.py": "",
            "docs/start.md": "one two three",
        },
    )
    monkeypatch.chdir(tmp_path / "docs")
    code, out, err = run_cli(capsys, "context", "start.md", "--verbose")
    assert (code, err) == (0, "")
    assert "docs/start.md" in out
    assert "3 used" in out
    assert "1 over" in out
    code, out, err = run_cli(
        capsys, "context", "changes.md", "../README.md", "--guide", "--format", "json"
    )
    assert (code, err) == (0, "")
    changes, outside = json.loads(out)
    assert [rule["rule"] for rule in changes["rules"]] == ["docs/forbidden-document"]
    assert outside["rules"] == []


class TestNative:
    @pytest.mark.parametrize(
        "args",
        [
            pytest.param((), id="project"),
            pytest.param(("voice", "gateway.shared"), id="names"),
            pytest.param(
                ("src/gateway/main.py", "tests/planned.py", "README.md", "--guide"),
                id="paths",
            ),
            pytest.param(("billing", "--guide", "--format=json"), id="json"),
            pytest.param(("voice", "--config", "smelt.yml"), id="config"),
        ],
    )
    def test_the_native_command_writes_what_python_writes(
        self, args: tuple[str, ...]
    ) -> None:
        code, out, fell_back = _context(GATEWAY, *args)

        assert (code, fell_back) == (0, False)
        assert (code, out) == _context(GATEWAY, *args, python=True)[:2]

    @pytest.mark.parametrize(
        ("directory", "target"),
        [
            ("rust_parity_workspace/services/api", "src"),
            ("rust_parity_member_configs/libs/core", "."),
        ],
    )
    def test_a_member_directory_gets_the_guide_of_its_workspace(
        self, directory: str, target: str
    ) -> None:
        root = FIXTURES / directory
        code, out, fell_back = _context(root, target, "--guide")

        assert (code, out) == _context(root, target, "--guide", python=True)[:2]
        assert fell_back == (code == 2)

    @pytest.mark.parametrize(
        ("rules", "target", "message"),
        [
            pytest.param(
                "{}", "app/domian", r"did you mean \"app/domain\"?", id="unknown-target"
            ),
            pytest.param(
                "{complexity/excess-positional-parameters: {max: -1}}",
                "app/domain",
                "complexity/excess-positional-parameters",
                id="invalid-limit",
            ),
            pytest.param(
                "{layout/definition-ordr: on}",
                "app/domain",
                r"did you mean \"layout/definition-order\"?",
                id="unknown-rule",
            ),
        ],
    )
    def test_python_explains_what_the_core_refuses(
        self, tmp_path: Path, rules: str, target: str, *, message: str
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
                f"rules: {rules}\n",
                "app/__init__.py": "",
                "app/domain/__init__.py": "",
            },
        )

        code, out, fell_back = _context(tmp_path, target, "--guide", "--format=json")

        assert (code, fell_back) == (2, True)
        assert message in out

    def test_no_plugin_of_the_environment_is_loaded(self, tmp_path: Path) -> None:
        installed = write_project(
            tmp_path / "installed",
            {
                "noisy_plugin.py": "print('plugin loaded')\nplugin = None\n",
                "noisy-1.0.dist-info/METADATA": "Name: noisy\nVersion: 1.0\n",
                "noisy-1.0.dist-info/entry_points.txt": (
                    "[pydantic]\nnoisy = noisy_plugin:plugin\n"
                ),
            },
        )

        code, out, fell_back = _context(
            GATEWAY, "voice", "--verbose", environment={"PYTHONPATH": str(installed)}
        )

        assert (code, fell_back) == (0, True)
        assert out.startswith("Feature: voice")


@pytest.mark.parametrize(
    "target",
    [
        ".",
        "voice",
        "gateway.features.voice.domain",
        "gateway.main",
        "src/gateway/shared",
        "src/gateway/features/voice/api/routes.py",
        "src/gateway/features/voice/domain/planned/__init__.py",
        "src/gateway/features/planned/api/routes.py",
        "tests/test_planned.py",
    ],
)
def test_the_guide_and_the_briefing_place_a_target_alike(
    target: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(GATEWAY)
    code, out, err = run_cli(capsys, "context", target, "--format", "json")
    assert (code, err) == (0, "")
    briefing = json.loads(out)

    document = guide(GATEWAY, target)

    assert document["target"] == {
        "kind": briefing["scope"],
        **{key: briefing[key] for key in ("feature", "module", "path", "planned")},
    }
    assert document["layer"] == briefing["layer"]


def _context(
    root: Path,
    *args: str,
    python: bool = False,
    environment: dict[str, str] | None = None,
) -> tuple[int, str, bool]:
    if not NATIVE.is_file():
        pytest.skip("install the native client")
    completed = subprocess.run(
        [str(NATIVE), "context", *args],
        cwd=root,
        env={
            **os.environ,
            "SMELT_TRACE": "1",
            "SMELT_NATIVE_CHECK": "0" if python else "1",
            **(environment or {}),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    fell_back = "smelt trace: interpreter:" in completed.stderr
    return completed.returncode, completed.stdout, fell_back
